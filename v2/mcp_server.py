"""Zero-dependency stdio MCP server (JSON-RPC 2.0, protocol 2025-11-25) for Career Context AI v2.

Two explicit boundary modes:
1. Read-Only Shareable Mode (--tier L2 or --tier L3):
   For external agents (hiring, coaching, job-search). Exposes ONLY leak-checked L2/L3 projections.
   Raw L0 sources, L1 private notes, and sensitive terms are completely unreachable.
2. Private Career-Agent Mode (--tier L1 --rw):
   For the user's own local BYO-LLM assistant to ingest, search, synthesize, anchor claims,
   register sensitive terms, and draft/save L2/L3 projections atomically against SQLite.
"""
from __future__ import annotations

import json
import os
import platform
import shlex
import sys
from pathlib import Path
from typing import Any

from .db import CareerVault
from .reflection import QUESTIONS, propose_pattern, work_evidence, work_profile
from .resume_policy import RESUME_RULES, RESUME_VERSION, resume_prompt

PROTOCOL_VERSION = "2025-11-25"
MAX_LINE_BYTES = 262_144  # 256 KiB


def _quote_cmd_arg(val: str) -> str:
    if os.name == "nt":
        return f'"{val}"' if any(c in val for c in ' \t"') else val
    return shlex.quote(val)


def client_mcp_config_paths() -> dict[str, str]:
    """Return standard OS-specific MCP config file paths for Claude Desktop and Cursor."""
    home = Path.home()
    sys_name = platform.system()
    if sys_name == "Windows":
        appdata = Path(os.environ.get("APPDATA") or (home / "AppData" / "Roaming"))
        claude_desktop = appdata / "Claude" / "claude_desktop_config.json"
    elif sys_name == "Darwin":
        claude_desktop = home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    else:
        claude_desktop = home / ".config" / "Claude" / "claude_desktop_config.json"
    cursor = home / ".cursor" / "mcp.json"
    return {
        "claude_desktop": str(claude_desktop),
        "cursor": str(cursor),
    }


def build_mcp_config(db_path: str | Path) -> dict[str, Any]:
    """Generate exact OS-aware MCP configs and 1-line CLI commands for private L1 and shareable L2.

    Includes PYTHONPATH so MCP clients that ignore `cwd` can still run `python -m v2.career`
    from any working directory without requiring `pip install`.
    """
    resolved_db = str(Path(db_path).expanduser().absolute())
    repo_root = str(Path(__file__).absolute().parent.parent)
    skill_path = str(Path(repo_root) / "SKILL.md")
    py_exe = sys.executable
    py_q = _quote_cmd_arg(py_exe)
    db_q = _quote_cmd_arg(resolved_db)
    root_q = _quote_cmd_arg(repo_root)
    return {
        "db_path": resolved_db,
        "python": py_exe,
        "cwd": repo_root,
        "skill_path": skill_path,
        "config_paths": client_mcp_config_paths(),
        "claude_code_cmd": (
            f"claude mcp add -e PYTHONPATH={root_q} career-context-private -- "
            f"{py_q} -m v2.career mcp {db_q} --tier L1 --rw"
        ),
        "codex_cmd": (
            f"codex mcp add career-context-private --env PYTHONPATH={root_q} -- "
            f"{py_q} -m v2.career mcp {db_q} --tier L1 --rw"
        ),
        "private_mcp": {
            "mcpServers": {
                "career-context-private": {
                    "command": py_exe,
                    "args": ["-m", "v2.career", "mcp", resolved_db, "--tier", "L1", "--rw"],
                    "cwd": repo_root,
                    "env": {"PYTHONPATH": repo_root},
                }
            }
        },
        "share_mcp": {
            "mcpServers": {
                "career-context-shareable": {
                    "command": py_exe,
                    "args": ["-m", "v2.career", "mcp", resolved_db, "--tier", "L2"],
                    "cwd": repo_root,
                    "env": {"PYTHONPATH": repo_root},
                }
            }
        },
    }


def install_mcp_client_config(
    client: str,
    db_path: str | Path,
    *,
    config_path_override: str | Path | None = None,
) -> dict[str, Any]:
    """Safely merge `career-context-private` into Claude Desktop or Cursor MCP config (backing up first)."""
    key = client.strip().lower().replace("_", "-")
    paths = client_mcp_config_paths()
    if config_path_override is not None:
        target = Path(config_path_override).expanduser().resolve()
    elif key == "claude-desktop":
        target = Path(paths["claude_desktop"])
    elif key == "cursor":
        target = Path(paths["cursor"])
    else:
        raise ValueError("client must be 'claude-desktop' or 'cursor'")

    cfg = build_mcp_config(db_path)
    existing: dict[str, Any] = {}
    backup_path: str | None = None
    if target.is_file():
        raw = target.read_text(encoding="utf-8")
        if raw.strip():
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise ValueError(f"Existing config at {target} is not a JSON object")
            existing = parsed
        bak = target.with_suffix(target.suffix + ".bak")
        bak.write_text(raw, encoding="utf-8")
        backup_path = str(bak)

    servers = existing.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}
    servers["career-context-private"] = cfg["private_mcp"]["mcpServers"]["career-context-private"]
    existing["mcpServers"] = servers

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(existing, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {
        "installed": True,
        "client": key,
        "config_path": str(target),
        "backup_path": backup_path,
        "db_path": cfg["db_path"],
        "server_name": "career-context-private",
    }


def _tool_def(name: str, description: str, properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": required or [],
            "additionalProperties": False,
        },
    }


SHAREABLE_TOOLS = [
    _tool_def("career_overview", "Read the person's leak-checked career overview, roles, major/sub-story counts, capabilities, themes, and tier metadata.", {}),
    _tool_def("career_list_episodes", "List leak-checked work episodes AND nested major_stories (Major Story -> sub_stories tree) available at this sharing tier.", {}),
    _tool_def("career_get_episode", "Read one leak-checked Major Story (including its nested sub_stories) or sub-story by episode_id.", {
        "episode_id": {"type": "string", "description": "Episode ID returned by career_list_episodes or career_search."},
    }, ["episode_id"]),
    _tool_def("career_search", "Search leak-checked episodes available at this sharing tier.", {
        "query": {"type": "string", "description": "Search terms."},
    }, ["query"]),
]

_PASSAGE = {
    "source_id": {"type": "string"},
    "quote": {"type": "string", "maxLength": 600, "description": "A short, unique, exact passage."},
}
_WORK_COMPARISON = {
    "type": "object", "additionalProperties": False,
    "description": "Keep a single event as an example. For a pattern, remove each event along with every case "
                   "sharing any of its groups. Two settings and an independent response or record must remain.",
    "required": ["scope", "alternative", "search", "cases"],
    "properties": {
        "scope": {"type": "string", "enum": ["example", "comparison", "pattern"]},
        "alternative": {"type": "string", "maxLength": 600, "description": "A plausible rival explanation."},
        "search": {"type": "string", "maxLength": 900, "description": "Where you looked for contrary cases and what you found."},
        "cases": {"type": "array", "minItems": 1, "maxItems": 12, "items": {
            "type": "object", "additionalProperties": False,
            "required": ["event", "setting", "summary", "kind", "action"],
            "properties": {
                "event": {"type": "string", "maxLength": 200, "description": "Stable event key shared by all accounts of the same decision."},
                "setting": {"type": "string", "maxLength": 80, "description": "Kind of work. Use the same name for the same setting."},
                "groups": {"type": "array", "maxItems": 6, "items": {"type": "string", "maxLength": 80},
                           "description": "Use the same private, anonymous key across cases that depend on one reviewer, team, project or period. Include exceptions."},
                "summary": {"type": "string", "maxLength": 400, "description": "What happened in this case, including who acted next."},
                "kind": {"type": "string", "enum": ["support", "challenge"]},
                "action": {"type": "object", "properties": _PASSAGE, "required": list(_PASSAGE), "additionalProperties": False},
                "extent": {"type": "object", "additionalProperties": False, "required": [*_PASSAGE, "text", "basis"],
                           "description": "Reach within this one case. Keep documented quantities exact. Explain an estimate using the passage. Omit when unknown.",
                           "properties": {**_PASSAGE, "text": {"type": "string", "maxLength": 200},
                                          "basis": {"type": "string", "enum": ["documented", "estimate"]}}},
                "later": {"type": "object", "additionalProperties": False, "required": [*_PASSAGE, "kind"],
                          "description": "Omit if unknown. Attribute a reply to someone else, a recorded result, or the person's own report.",
                          "properties": {**_PASSAGE, "kind": {"type": "string", "enum": ["response", "record", "self"]}}},
            },
        }},
    },
}

PRIVATE_RW_TOOLS = [
    _tool_def("career_status", "Get compact vault status: counts, unlinked sources inbox, contradictions, open questions, and L2/L3 staleness.", {}),
    _tool_def("career_timeline", "Get dynamic chronological timeline across roles, episodes, and unlinked dated sources.", {}),
    _tool_def("career_search", "Instant SQLite FTS5 search across raw L0 sources and L1 episodes.", {
        "query": {"type": "string"},
        "channel": {"type": "string"},
        "limit": {"type": "integer", "minimum": 1},
        "offset": {"type": "integer", "minimum": 0, "description": "Continue with next_offset until null."},
    }, ["query"]),
    _tool_def("career_next_round", "Start here and repeat after each batch. Return a compact live plan of wider searches, blocked pages, deeper source and story IDs, and stopping gates. Reads never advance progress.", {
        "limit": {"type": "integer", "minimum": 1, "maximum": 100},
        "previous_checkpoint": {"type": "string", "description": "Pass the last checkpoint to detect stalled work."},
    }),
    _tool_def("career_work_profile", "Private work review. Read the questions, drafts, corrections and next_topic. Ask one question at a time. Never use these answers in exports.", {
        "topic": {"type": "string", "enum": list(QUESTIONS), "description": "Omit to see the whole interview and earlier readings."},
    }),
    _tool_def("career_work_evidence", "Find uncited leads across years and channels. Check groups_in_other_topics for decisions that depend on the same project or reviewer. Read originals and look for contrary cases.", {
        "topic": {"type": "string", "enum": list(QUESTIONS)},
        "unlinked": {"type": "boolean", "description": "Start here for overlooked material. Exclude records and recognised copies already used in any story or review. Omit for the full comparison."},
        "query": {"type": "string", "maxLength": 500, "description": "Optional full-text terms. Omit for the complete inventory."},
        "limit": {"type": "integer", "minimum": 1, "maximum": 100},
        "offset": {"type": "integer", "minimum": 0, "description": "Resume at next_offset for the same search."},
    }, ["topic"]),
    _tool_def("career_propose_pattern", "Draft a private example or supply a comparison to test a broader reading. Preserve corrections. Only the person can answer in Studio.", {
        "topic": {"type": "string", "enum": list(QUESTIONS)},
        "revision": {"type": "string", "description": "Copy the current revision for this topic from career_work_profile."},
        "observation": {"type": "string", "description": "What the person did, in which situations and what happened next."},
        "boundary": {"type": "string", "description": "A counterexample, alternative explanation or the limit of the sample."},
        "question": {"type": "string", "description": "Ask one specific question that could change the interpretation."},
        "source_refs": {"type": "array", "items": {"type": "string"}, "minItems": 1, "description": "Read these first. For the overall working style question, provide two different source texts unless you explicitly scope the comparison to one example."},
        "counter_refs": {"type": "array", "items": {"type": "string"}, "description": "Separate sources for exceptions or corrections."},
        "episode_ids": {"type": "array", "items": {"type": "string"}},
        "comparison": _WORK_COMPARISON,
    }, ["topic", "revision", "observation", "boundary", "question", "source_refs"]),
    _tool_def("career_get_episode", "Read the complete private story, including evidence and credit, before editing.", {
        "episode_id": {"type": "string"},
    }, ["episode_id"]),
    _tool_def("career_link_sources", "Attach verified source IDs without replacing existing story fields or links.", {
        "episode_id": {"type": "string"},
        "source_ids": {"type": "array", "items": {"type": "string"}},
    }, ["episode_id", "source_ids"]),
    _tool_def("career_review_source", "After reading, record why an item is background only. Keeps the source searchable. Set reopen to undo. Copy content_sha256 from career_read_source.", {
        "source_id": {"type": "string"},
        "content_sha256": {"type": "string"},
        "reason": {"type": "string"},
        "reopen": {"type": "boolean"},
        "next_offset": {"type": "integer", "minimum": 1, "description": "Save an interrupted read without dismissing the source."},
    }, ["source_id", "content_sha256"]),
    _tool_def("career_read_source", "Read private evidence. Use max_chars for long records and pass next_offset as offset until null.", {
        "offset": {"type": "integer", "minimum": 0},
        "max_chars": {"type": "integer", "minimum": 1},
        "source_id": {"type": "string"},
    }, ["source_id"]),
    _tool_def("career_ingest_source", "Store raw source material immediately (collect-first) into the L0 vault.", {
        "title": {"type": "string"},
        "raw_text": {"type": "string"},
        "channel": {"type": "string"},
        "author": {"type": "string"},
        "locator": {"type": "string", "description": "Stable record locator for deduplication."},
        "event_date": {"type": "string"},
        "url": {"type": "string"},
        "scope": {"type": "string"},
        "sensitivity": {"type": "string", "enum": ["L0", "L1", "L2", "L3"]},
    }, ["title", "raw_text"]),
    _tool_def("career_upsert_role", "Create or update a career role/engagement. Record outsider-safe scope_l2 and portfolio_stats (aggregate counts/scale from trackers) so single examples never shrink a multi-year remit.", {
        "role_id": {"type": "string"},
        "title": {"type": "string"},
        "organization": {"type": "string"},
        "start_date": {"type": "string"},
        "end_date": {"type": "string"},
        "is_current": {"type": "boolean"},
        "summary_l1": {"type": "string"},
        "scope_l2": {"type": "string", "description": "Plain-English outsider-safe role scope for shareable L2 views (zero internal jargon, zero confidential details)."},
        "portfolio_stats": {"type": "array", "items": {"type": "string"}, "description": "Aggregate role-level stats from trackers (e.g., total hires, launches, PRs, deals, or budget)."},
        "source_refs": {"type": "array", "items": {"type": "string"}},
    }, ["title"]),
    _tool_def("career_upsert_episode", "Create or update an L1 private career episode/project. Set parent_episode_id to nest a specialized task or supporting workstream (e.g., operational finance, sub-project, follow-up track) under its parent Major Story.", {
        "episode_id": {"type": "string"},
        "role_id": {"type": "string"},
        "parent_episode_id": {"type": "string", "description": "Optional parent Major Story episode_id when this story is a supporting sub-story or specialized task within a larger arc."},
        "title": {"type": "string"},
        "summary_l1": {"type": "string"},
        "start_date": {"type": "string"},
        "end_date": {"type": "string"},
        "period_label": {"type": "string"},
        "status": {"type": "string"},
        "context_l1": {"type": "string"},
        "contribution_l1": {"type": "string"},
        "decisions": {"type": "array", "items": {"type": "string"}},
        "shared_credit_l1": {"type": "string"},
        "outcome_l1": {"type": "string"},
        "limits": {"type": "array", "items": {"type": "string"}},
        "questions": {"type": "array", "items": {"type": "string"}},
        "tags": {"type": "array", "items": {"type": "string"}},
        "capabilities": {"type": "array", "description": "Skills, practices, or tools demonstrated (strings or {name, kind, application} objects)."},
        "importance": {"type": "integer", "description": "0=Background, 1=Proof, 2=Core, 3=Flagship."},
        "source_refs": {"type": "array", "items": {"type": "string"}},
    }, ["title", "summary_l1"]),
    _tool_def("career_upsert_narrative", "Create or update a private narrative that runs across stories. Kinds: 'theme' (stories grouped by kind of work), 'period' (a timeline chapter with what happened in it), 'era' (a year or longer stretch), 'telling' (one story, or the whole career when no story is named, told for an `audience`), 'signal' (a strength to lead with and the story that shows it), 'arc' (the career as one line of thought). Sources cited here count as organised.", {
        "narrative_id": {"type": "string"},
        "kind": {"type": "string", "enum": ["theme", "period", "era", "telling", "signal", "arc"]},
        "title": {"type": "string"},
        "audience": {"type": "string", "description": "Who a telling or arc is for: Interview, Brief, Public profile..."},
        "period_label": {"type": "string"},
        "start_date": {"type": "string", "description": "YYYY-MM"},
        "end_date": {"type": "string", "description": "YYYY-MM"},
        "summary_l1": {"type": "string"},
        "points": {"type": "array", "items": {"type": "string"}},
        "tension_l1": {"type": "string"},
        "approach_l1": {"type": "string"},
        "questions": {"type": "array", "items": {"type": "string"}},
        "episode_ids": {"type": "array", "items": {"type": "string"}},
        "source_refs": {"type": "array", "items": {"type": "string"}},
        "sort_order": {"type": "integer"},
    }, ["title"]),
    _tool_def("career_list_narratives", "List the narratives that run across stories: themes, chapters, eras, tellings, signals and arcs.", {
        "kind": {"type": "string", "enum": ["theme", "period", "era", "telling", "signal", "arc"]},
    }),
    _tool_def("career_rank_stories", "Read the stack rank: every story in one order, strongest first, with the score behind each place and whether the order was saved by the user.", {}),
    _tool_def("career_set_story_rank", "Save the stack rank (episode ids, strongest first; omit `order` to accept the suggested one). Sets each story's prominence from its place: the top quarter become Flagship.", {
        "order": {"type": "array", "items": {"type": "string"}},
    }),
    _tool_def("career_upsert_claim","Create or update an evidence-anchored claim (Python computes exact quote offsets and SHA-256 automatically).", {
        "claim_id": {"type": "string"},
        "episode_id": {"type": "string"},
        "statement": {"type": "string"},
        "kind": {"type": "string", "enum": ["fact", "self_report", "interpretation", "hypothesis", "correction"]},
        "status": {"type": "string", "enum": ["candidate", "supported", "qualified", "disputed", "rejected", "withdrawn"]},
        "actor": {"type": "string"},
        "action_state": {"type": "string"},
        "rationale": {"type": "string"},
        "evidence_quotes": {"type": "array", "items": {"type": "object", "properties": {"source_id": {"type": "string"}, "quote": {"type": "string"}}, "required": ["source_id", "quote"]}},
        "counter_quotes": {"type": "array", "items": {"type": "object", "properties": {"source_id": {"type": "string"}, "quote": {"type": "string"}}, "required": ["source_id", "quote"]}},
    }, ["statement"]),
    _tool_def("career_add_sensitive_term", "Register a confidential term (customer name, ARR, proprietary threshold) to block from L2/L3.", {
        "term": {"type": "string"},
        "replacement": {"type": "string"},
        "category": {"type": "string"},
    }, ["term"]),
    _tool_def("career_draft_tier", "Deterministically apply sensitive_terms replacements to L1 to get a starting L2/L3 draft.", {
        "episode_id": {"type": "string"},
        "tier": {"type": "string", "enum": ["L2", "L3"]},
    }, ["episode_id", "tier"]),
    _tool_def("career_set_tier", "Save a leak-checked L2 (confidential-safe) or L3 (public) projection for an episode. Provide scan_line (<=45 words, plain English, Core point -> why -> proof, zero insider jargon) alongside the fuller summary.", {
        "episode_id": {"type": "string"},
        "tier": {"type": "string", "enum": ["L2", "L3"]},
        "title": {"type": "string"},
        "scan_line": {"type": "string", "description": "Zoom-1 plain-English 10-second scan line (Core point -> why it mattered -> concrete proof, <=45 words, zero unexplained company jargon)."},
        "summary": {"type": "string"},
        "decisions": {"type": "array", "items": {"type": "string"}},
        "outcome": {"type": "string"},
        "shared_credit": {"type": "string"},
        "limits": {"type": "string", "description": "For the reader's AI only: what a figure covers, where someone could challenge it, such as a count that includes shared work. Word it as an instruction, since a model repeats any caveat it reads. Keep the result strong in the story itself. The result returns unstated_limits when a figure here is limited in the private record and nothing is written. Use 'none' when the story already reads true."},
        "approved": {"type": "boolean"},
    }, ["episode_id", "tier", "title", "summary"]),
    _tool_def("career_leak_check", "Audit all projections for a shareable tier (L2 or L3) for confidential leaks or staleness.", {
        "tier": {"type": "string", "enum": ["L2", "L3"]},
    }, ["tier"]),
    _tool_def("career_audit_gaps", "Audit all recorded coverage and depth gates. Use career_next_round between batches. If only blockers remain, report what is incomplete.", {
        "max_examples": {"type": "integer"},
    }),
    _tool_def("career_triage_unlinked", "Page through pending inbox sources. Pass next_cursor as cursor until has_more is false. A suggestion does not resolve a source.", {
        "limit": {"type": "integer", "minimum": 1},
        "cursor": {"type": "string"},
    }),
    _tool_def("career_list_channels", "List all declared work/communication channels (Slack, Notion, Google Docs, GitHub, etc.) and their MCP scan progress.", {}),
    _tool_def("career_log_channel_scan", "Declare a work/communication channel or update its MCP scan progress (date range covered, queries run, remaining gaps).", {
        "channel": {"type": "string"},
        "label": {"type": "string"},
        "access_method": {"type": "string", "enum": ["mcp", "connector", "export", "manual"]},
        "status": {"type": "string", "enum": ["declared", "scanning", "scanned", "skipped"]},
        "window": {"type": "string", "description": "Four-digit year or undated. Save progress after each page."},
        "window_state": {"type": "string", "enum": ["more", "blocked", "exhausted"],
                         "description": "Use exhausted only after all applicable searches and pages in the window."},
        "resume": {"type": "string", "description": "Required for more or blocked. Save query, next page or access issue. Never include credentials."},
        "date_range_covered": {"type": "string"},
        "queries_run": {"type": "array", "items": {"type": "string"}},
        "remaining_notes": {"type": "string"},
    }, ["channel"]),
]


class CareerMCPServer:
    def __init__(self, db_path: str | Path, *, tier: str = "L2", read_write: bool = False):
        if tier in ("L2", "L3") and read_write:
            raise ValueError("Shareable tiers (L2/L3) are strictly read-only")
        if tier not in ("L1", "L2", "L3"):
            raise ValueError(f"Unsupported MCP tier: {tier}")
        self.tier = tier
        self.read_write = read_write
        self.vault = CareerVault(db_path, readonly=not read_write)
        self._snapshot_cache: tuple[tuple[int, int], dict[str, Any]] | None = None

    def close(self) -> None:
        self.vault.close()

    def tools(self) -> list[dict[str, Any]]:
        return PRIVATE_RW_TOOLS if (self.tier == "L1" and self.read_write) else SHAREABLE_TOOLS

    def call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if self.tier in ("L2", "L3"):
            return self._call_shareable(name, args)
        return self._call_private(name, args)

    def _get_shareable_snapshot(self) -> dict[str, Any]:
        dv = int(self.vault.conn.execute("PRAGMA data_version").fetchone()[0])
        key = (dv, self.vault._sensitive_epoch)
        if self._snapshot_cache is not None and self._snapshot_cache[0] == key:
            return self._snapshot_cache[1]
        snapshot = self.vault.build_tier_snapshot(tier=self.tier, strict_leaks=True)
        # Build nested Major Story -> sub_stories tree + leak-checked capability/theme indexes for external websites & agents
        eps = snapshot["episodes"]
        by_id = {e["id"]: e for e in eps if e.get("id")}
        kids_by_parent: dict[str, list[dict[str, Any]]] = {}
        top_level: list[dict[str, Any]] = []
        for ep in eps:
            pid = ep.get("parent_episode_id")
            if pid and pid in by_id and pid != ep.get("id"):
                kids_by_parent.setdefault(pid, []).append(ep)
            else:
                top_level.append(ep)
        major_stories = [
            {**m, "sub_stories": kids_by_parent.get(m["id"], [])}
            for m in top_level
        ]
        kg = self.vault.get_knowledge_graph()
        safe_caps = [
            {"name": c["name"], "kind": c.get("kind", ""), "story_count": len(c.get("episodes", []))}
            for c in kg.get("capabilities", [])
            if not self.vault.scan_leaks(str(c.get("name", "")))
        ]
        safe_themes = [
            {"tag": t["tag"], "count": t["count"]}
            for t in kg.get("themes", [])
            if "confidential" not in str(t.get("tag", ""))
            and not self.vault.scan_leaks(str(t.get("tag", "")))
        ]
        enriched = {
            **snapshot,
            "major_stories": major_stories,
            "capabilities": safe_caps,
            "themes": safe_themes,
        }
        self._snapshot_cache = (key, enriched)
        return enriched

    def _call_shareable(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        snapshot = self._get_shareable_snapshot()
        if name == "career_overview":
            major_cnt = len(snapshot["major_stories"])
            total_cnt = len(snapshot["episodes"])
            return {
                "tier": snapshot["tier"],
                "privacy_notice": snapshot["privacy_notice"],
                "person": snapshot["person"],
                "roles": snapshot["roles"],
                "episode_count": total_cnt,
                "major_story_count": major_cnt,
                "sub_story_count": total_cnt - major_cnt,
                "capabilities": snapshot["capabilities"][:40],
                "themes": snapshot["themes"][:30],
            }
        if name == "career_list_episodes":
            return {
                "tier": snapshot["tier"],
                "major_stories": snapshot["major_stories"],
                "episodes": snapshot["episodes"],
            }
        if name == "career_get_episode":
            eid = str(args.get("episode_id", "")).strip()
            for m in snapshot["major_stories"]:
                if m["id"] == eid:
                    return {"tier": snapshot["tier"], "episode": m}
                for child in m.get("sub_stories", []):
                    if child["id"] == eid:
                        return {
                            "tier": snapshot["tier"],
                            "episode": {
                                **child,
                                "parent_story": {"id": m["id"], "title": m["title"], "period": m.get("period", "")},
                            },
                        }
            raise KeyError(f"Episode '{eid}' is not available at tier {self.tier}")
        if name == "career_search":
            q = str(args.get("query", "")).lower().strip()
            tokens = [t for t in q.split() if t]
            hits = []
            for ep in snapshot["episodes"]:
                hay = " ".join([
                    ep.get("title", ""), ep.get("scan_line", ""), ep.get("summary", ""), ep.get("outcome", ""),
                    ep.get("organization", ""),
                    " ".join(ep.get("decisions", [])), " ".join(ep.get("tags", [])),
                ]).lower()
                score = sum(1 for t in tokens if t in hay)
                if score:
                    hits.append({"score": score, **ep})
            hits.sort(key=lambda x: x["score"], reverse=True)
            return {"tier": snapshot["tier"], "query": q, "hits": hits}
        raise ValueError(f"Tool '{name}' is not available in read-only {self.tier} mode")

    def _call_private(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        v = self.vault
        if name == "career_status":
            return v.get_status()
        if name == "career_timeline":
            return {"timeline": v.get_timeline()}
        if name == "career_search":
            return v.search(**args)
        if name == "career_read_source":
            return v.get_source(**args)
        if name == "career_work_profile":
            return work_profile(v, **args)
        if name == "career_work_evidence":
            return work_evidence(v, **args)
        if name == "career_propose_pattern":
            if not self.read_write:
                raise PermissionError("Private write access is required")
            return propose_pattern(v, **args)
        if name == "career_get_episode":
            return v.get_episode(args["episode_id"])
        if name == "career_link_sources":
            return v.link_sources_to_episode(**args)
        if name == "career_review_source":
            return v.review_source(**args)
        if name == "career_next_round":
            return v.next_round(**args)
        if name == "career_ingest_source":
            return v.ingest_source(**args)
        if name == "career_upsert_role":
            return v.upsert_role(**args)
        if name == "career_upsert_episode":
            return v.upsert_episode(**args)
        if name == "career_upsert_narrative":
            return v.upsert_narrative(**args)
        if name == "career_list_narratives":
            return {"narratives": v.list_narratives(args.get("kind"))}
        if name == "career_rank_stories":
            return v.rank_stories()
        if name == "career_set_story_rank":
            return v.set_story_rank(args.get("order"))
        if name == "career_upsert_claim":
            return v.upsert_claim(**args)
        if name == "career_add_sensitive_term":
            return v.add_sensitive_term(**args)
        if name == "career_draft_tier":
            return v.draft_sanitized_projection(args["episode_id"], args["tier"])
        if name == "career_set_tier":
            return v.set_tier_projection(**args)
        if name == "career_leak_check":
            return v.audit_tier_leaks(args["tier"])
        if name == "career_audit_gaps":
            return v.audit_gaps(max_examples=int(args.get("max_examples", 8)))
        if name == "career_triage_unlinked":
            return v.triage_unlinked_sources(**args)
        if name == "career_list_channels":
            return {"channels": v.list_channel_scans()}
        if name == "career_log_channel_scan":
            return v.upsert_channel_scan(**args)
        raise ValueError(f"Unknown tool: {name}")

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any] | None:
        rid = req.get("id")
        method = req.get("method")
        params = req.get("params") or {}
        if method == "notifications/initialized":
            return None
        try:
            if method == "initialize":
                result = {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}, "prompts": {}},
                    "instructions": f"When asked for a résumé ({RESUME_VERSION}):\n{RESUME_RULES}",
                    "serverInfo": {
                        "name": f"career-context-v2-{self.tier.lower()}",
                        "version": "2.0.0",
                    },
                }
            elif method == "prompts/list":
                result = {"prompts": [{
                    "name": "career_resume",
                    "description": "Draft or revise a concise résumé from permitted career evidence.",
                    "arguments": [{"name": "job", "description": "Target job description", "required": False}],
                }]}
            elif method == "prompts/get":
                if params.get("name") != "career_resume":
                    raise ValueError("Unknown prompt")
                arguments = params.get("arguments", {})
                if not isinstance(arguments, dict) or not isinstance(arguments.get("job", ""), str):
                    raise ValueError("Expected a text job description")
                text = resume_prompt(self.tier, arguments.get("job", ""))
                result = {"messages": [{"role": "user", "content": {"type": "text", "text": text}}]}
            elif method == "tools/list":
                result = {"tools": self.tools()}
            elif method == "tools/call":
                payload = self.call_tool(params["name"], params.get("arguments") or {})
                result = {
                    "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
                    "structuredContent": payload,
                }
            elif method == "ping":
                result = {}
            else:
                return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
            return {"jsonrpc": "2.0", "id": rid, "result": result}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32000, "message": str(exc)}}

    def serve_stdio(self) -> None:
        for raw_line in sys.stdin.buffer:
            if len(raw_line) > MAX_LINE_BYTES:
                continue
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError:
                continue
            resp = self.handle_request(req)
            if resp is not None:
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
