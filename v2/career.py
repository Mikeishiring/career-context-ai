"""Unified CLI entrypoint for Career Context AI v2.

Usage:
  python -m v2.career init <db> --name "Maya Lin" --goal "..."
  python -m v2.career ingest <db> --channel folder|github|slack|notion|linkedin|x|substack|direct ...
  python -m v2.career search <db> "noisy neighbor" [--channel slack]
  python -m v2.career status <db>
  python -m v2.career timeline <db>
  python -m v2.career upsert-role <db> --title ... --org ...
  python -m v2.career upsert-episode <db> --title ... --summary ...
  python -m v2.career upsert-claim <db> --statement ... --quote source_id::"exact quote"
  python -m v2.career sensitive add|list|remove <db> ...
  python -m v2.career draft-tier <db> <episode_id> --tier L2|L3
  python -m v2.career set-tier <db> <episode_id> --tier L2|L3 --title ... --summary ...
  python -m v2.career leak-check <db> --tier L2|L3
  python -m v2.career export <db> --tier L1|L2|L3 --format html|json|markdown|resume --out FILE
  python -m v2.career serve <db> [--port 8765]
  python -m v2.career mcp <db> [--tier L2|L3|L1] [--rw]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .db import CareerVault
from .exporters import export_vault
from .importers import (
    import_folder,
    import_github,
    import_linkedin,
    import_notion,
    import_slack,
    import_substack,
    import_v1,
    import_x,
)
from .mcp_server import CareerMCPServer, build_mcp_config, install_mcp_client_config
from .reflection import QUESTIONS, propose_pattern, work_evidence, work_profile
from .semantic import hybrid_search, semantic_triage_unlinked, sync_embeddings
from .server import create_server


def _print(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _parse_quote_args(items: list[str] | None) -> list[dict[str, str]]:
    out = []
    for raw in items or []:
        if "::" not in raw:
            raise ValueError(f"Expected 'source_id::exact quote', got: {raw}")
        sid, quote = raw.split("::", 1)
        out.append({"source_id": sid.strip(), "quote": quote.strip()})
    return out


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="career-v2", description="Career Context AI v2 local knowledge vault CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    # init
    s = sub.add_parser("init", help="Initialize a new local SQLite career vault")
    s.add_argument("db")
    s.add_argument("--name", default="")
    s.add_argument("--headline", default="")
    s.add_argument("--goal", default="")

    # status / timeline / search
    s = sub.add_parser("status", help="Compact agent/human briefing of vault state")
    s.add_argument("db")

    s = sub.add_parser("timeline", help="Dynamic chronological timeline")
    s.add_argument("db")

    s = sub.add_parser("search", help="Instant SQLite FTS5 or cached hybrid semantic search")
    s.add_argument("db")
    s.add_argument("query")
    s.add_argument("--channel", default=None)
    s.add_argument("--limit", type=int, default=12)
    s.add_argument("--model-dir", default=None, help="Enable SQLite-cached ONNX hybrid semantic search")

    s = sub.add_parser("sync-embeddings", help="Precompute and cache local ONNX embeddings in SQLite")
    s.add_argument("db")
    s.add_argument("--model-dir", required=True)

    # ingest
    s = sub.add_parser("ingest", help="Ingest raw material into L0 vault (collect-first)")
    s.add_argument("db")
    s.add_argument("--channel", required=True, choices=["folder", "github", "slack", "notion", "linkedin", "x", "substack", "direct", "v1"])
    s.add_argument("--path", help="File or folder path to import")
    s.add_argument("--title", default="")
    s.add_argument("--text", default="")
    s.add_argument("--subchannel", default="doc", help="Channel label for folder/direct imports (e.g. resume, gdocs, voice_note)")
    s.add_argument("--author", default="")
    s.add_argument("--date", default="")
    s.add_argument("--url", default="")
    s.add_argument("--scope", default="")
    s.add_argument("--sensitivity", default="L0", choices=["L0", "L1", "L2", "L3"])
    s.add_argument("--handle", default="", help="X handle for URL construction")
    s.add_argument("--group-by", default="auto", choices=["auto", "thread", "quarter"], help="Slack import grouping: auto (>400 msgs uses channel-quarter digests), thread, or quarter")

    # upsert-role
    s = sub.add_parser("upsert-role", help="Create or update a role")
    s.add_argument("db")
    s.add_argument("--id", dest="role_id", default=None)
    s.add_argument("--title", required=True)
    s.add_argument("--org", default="")
    s.add_argument("--start", default="")
    s.add_argument("--end", default="")
    s.add_argument("--current", action="store_true")
    s.add_argument("--summary", default="")
    s.add_argument("--scope-l2", default="", help="Plain-English outsider-safe role scope for L2 sharing")
    s.add_argument("--portfolio-stat", action="append", default=[], help="Aggregate role-level stat from trackers (repeatable)")
    s.add_argument("--source", action="append", default=[])

    # upsert-episode
    s = sub.add_parser("upsert-episode", help="Create or update an L1 private episode")
    s.add_argument("db")
    s.add_argument("--id", dest="episode_id", default=None)
    s.add_argument("--role-id", default=None)
    s.add_argument("--parent", dest="parent_episode_id", default=None, help="Optional parent Major Story episode_id for nested sub-stories")
    s.add_argument("--title", required=True)
    s.add_argument("--scan-line", default="", help="Plain-English Zoom-1 scan line (<=45 words)")
    s.add_argument("--summary", required=True)
    s.add_argument("--start", default="")
    s.add_argument("--end", default="")
    s.add_argument("--period-label", default="")
    s.add_argument("--status", default="shipped")
    s.add_argument("--context", default="")
    s.add_argument("--contribution", default="")
    s.add_argument("--decision", action="append", default=[])
    s.add_argument("--credit", default="")
    s.add_argument("--outcome", default="")
    s.add_argument("--limit", action="append", default=[])
    s.add_argument("--question", action="append", default=[])
    s.add_argument("--tag", action="append", default=[])
    s.add_argument("--capability", action="append", default=[], help="Skill, practice, or tool demonstrated (repeatable)")
    s.add_argument("--importance", type=int, default=0, choices=[0, 1, 2, 3])
    s.add_argument("--source", action="append", default=[])

    # upsert-claim
    s = sub.add_parser("upsert-claim", help="Create or update a claim with automatic quote anchoring")
    s.add_argument("db")
    s.add_argument("--id", dest="claim_id", default=None)
    s.add_argument("--episode-id", default=None)
    s.add_argument("--statement", required=True)
    s.add_argument("--kind", default="fact")
    s.add_argument("--status", default="candidate")
    s.add_argument("--actor", default="")
    s.add_argument("--action-state", default="unknown")
    s.add_argument("--rationale", default="")
    s.add_argument("--quote", action="append", default=[], help="Format: source_id::exact quote")
    s.add_argument("--counter-quote", action="append", default=[], help="Format: source_id::exact quote")

    # sensitive
    s = sub.add_parser("sensitive", help="Manage registered confidential terms for leak detection")
    s.add_argument("action", choices=["add", "list", "remove", "suggest"])
    s.add_argument("db")
    s.add_argument("--term", default="")
    s.add_argument("--replacement", default="[redacted]")
    s.add_argument("--category", default="other")
    s.add_argument("--limit", type=int, default=30)

    s = sub.add_parser("compact", help="Checkpoint WAL and VACUUM SQLite database")
    s.add_argument("db")

    s = sub.add_parser("knowledge", help="Aggregate capabilities, tools, themes, and decisions across episodes")
    s.add_argument("db")

    s = sub.add_parser("triage", help="Cluster unlinked L0 inbox sources into episode matches vs new stories")
    s.add_argument("db")
    s.add_argument("--model-dir", default=None, help="Use cached float16 ONNX embeddings for semantic triage")
    s.add_argument("--threshold", type=float, default=0.70)
    s.add_argument("--cursor", help="Continue after the last triage page")
    s.add_argument("--limit", type=int, default=80)

    s = sub.add_parser("next-round", help="Show the next batch of collection and evidence work")
    s.add_argument("db")
    s.add_argument("--limit", type=int, default=8)
    s.add_argument("--previous-checkpoint")

    s = sub.add_parser("work-profile", help="Read the private work review and next question")
    s.add_argument("db")
    s.add_argument("--topic", choices=list(QUESTIONS))

    s = sub.add_parser("work-evidence", help="Check a private reading and find uncited sources by year and channel")
    s.add_argument("db")
    s.add_argument("--topic", choices=list(QUESTIONS), required=True)
    s.add_argument("--unlinked", action="store_true", help="Skip sources and recognised copies used in any story or work review")
    s.add_argument("--query", default="", help="Optional full-text search terms")
    s.add_argument("--offset", type=int, default=0)
    s.add_argument("--limit", type=int, default=12)

    s = sub.add_parser("propose-pattern", help="Read a private, evidence-linked draft from JSON on stdin")
    s.add_argument("db")

    s = sub.add_parser("review-source", help="Record background evidence without deleting it")
    s.add_argument("db")
    s.add_argument("source_id")
    s.add_argument("content_sha256")
    review = s.add_mutually_exclusive_group(required=True)
    review.add_argument("--reason", default="")
    review.add_argument("--reopen", action="store_true")
    review.add_argument("--next-offset", type=int)

    s = sub.add_parser("read-source", help="Read one source or continue from next_offset")
    s.add_argument("db")
    s.add_argument("source_id")
    s.add_argument("--offset", type=int, default=0)
    s.add_argument("--max-chars", type=int)

    s = sub.add_parser("audit-gaps", help="Deterministically audit coverage, story depth, voice quality, and sharing gaps")
    s.add_argument("db")
    s.add_argument("--max-examples", type=int, default=8)

    s = sub.add_parser("channels", help="Track work/communication channels and MCP scan progress")
    s.add_argument("action", choices=["list", "set"])
    s.add_argument("db")
    s.add_argument("--channel", default="")
    s.add_argument("--label", default="")
    s.add_argument("--method", choices=["mcp", "connector", "export", "manual"])
    s.add_argument("--status", choices=["declared", "scanning", "scanned", "skipped"])
    s.add_argument("--dates", default="")
    s.add_argument("--query", action="append", default=[])
    s.add_argument("--remaining")
    s.add_argument("--window", default="", help="Four-digit year or undated")
    s.add_argument("--window-state", choices=["more", "blocked", "exhausted"], default="")
    s.add_argument("--resume", default="", help="Next page or blocker for the current window")

    # draft-tier / set-tier / leak-check
    s = sub.add_parser("draft-tier", help="Generate deterministic sanitized L2/L3 draft from L1")
    s.add_argument("db")
    s.add_argument("episode_id")
    s.add_argument("--tier", required=True, choices=["L2", "L3"])

    s = sub.add_parser("set-tier", help="Save a leak-checked L2 or L3 projection")
    s.add_argument("db")
    s.add_argument("episode_id")
    s.add_argument("--tier", required=True, choices=["L2", "L3"])
    s.add_argument("--title", required=True)
    s.add_argument("--scan-line", default="", help="Plain-English Zoom-1 scan line (<=45 words)")
    s.add_argument("--summary", required=True)
    s.add_argument("--decision", action="append", default=[])
    s.add_argument("--outcome", default="")
    s.add_argument("--credit", default="")
    s.add_argument("--limits", default="", help="What the figures do and do not cover, or 'none' after checking")
    s.add_argument("--approved", action="store_true")

    s = sub.add_parser("leak-check", help="Audit L2 or L3 projections for confidential leaks and staleness")
    s.add_argument("db")
    s.add_argument("--tier", required=True, choices=["L2", "L3"])

    # export
    s = sub.add_parser("export", help="Export clean static HTML, Resume, Forwardable blurb, or exhaustive AI Context Pack")
    s.add_argument("db")
    s.add_argument("--tier", default="L2", choices=["L1", "L2", "L3"])
    s.add_argument("--format", dest="fmt", default="html", choices=["html", "json", "markdown", "resume", "forwardable", "agent_pack", "agent_json"])
    s.add_argument("--target", action="append", default=[], help="Optional company of interest (repeatable, used by forwardable format)")
    s.add_argument("--out", required=True)
    s.add_argument("--approved-only", action="store_true")

    # serve
    s = sub.add_parser("serve", help="Run localhost Studio UI backed directly by SQLite")
    s.add_argument("db")
    s.add_argument("--port", type=int, default=8765)

    # mcp
    s = sub.add_parser("mcp", help="Run stdio MCP server (--tier L2|L3 RO or --tier L1 --rw)")
    s.add_argument("db")
    s.add_argument("--tier", default="L2", choices=["L1", "L2", "L3"])
    s.add_argument("--rw", action="store_true")

    # mcp-config
    s = sub.add_parser("mcp-config", help="Print ready-to-paste OS-aware MCP JSON config for Claude Desktop / Cursor")
    s.add_argument("db", nargs="?", default=str(Path.home() / ".career-context" / "career.sqlite"))
    s.add_argument("--mode", default="both", choices=["both", "private", "share"])

    # setup (one-command onboarding & optional client MCP registration)
    s = sub.add_parser("setup", help="Initialize your local vault and print/install exact MCP setup for Claude Code, Codex, Cursor, or Claude Desktop")
    s.add_argument("db", nargs="?", default=str(Path.home() / ".career-context" / "career.sqlite"))
    s.add_argument("--install", choices=["claude-desktop", "cursor"], default=None, help="Optionally merge career-context-private into Claude Desktop or Cursor config (backs up existing file first)")
    s.add_argument("--json", dest="as_json", action="store_true", help="Print machine-readable setup output")

    # backup
    s = sub.add_parser("backup", help="Write a consistent live SQLite backup snapshot")
    s.add_argument("db")
    s.add_argument("--out", required=True)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.cmd == "mcp-config":
            cfg = build_mcp_config(args.db)
            if args.mode == "private":
                _print(cfg["private_mcp"])
            elif args.mode == "share":
                _print(cfg["share_mcp"])
            else:
                _print(cfg)
            return 0

        if args.cmd == "setup":
            db_path = Path(args.db).expanduser().resolve()
            db_path.parent.mkdir(parents=True, exist_ok=True)
            created = not db_path.exists()
            # Validate an existing database before offering to connect to it.
            with CareerVault(db_path, readonly=not created) as v:
                if created:
                    v.init()
            cfg = build_mcp_config(db_path)
            installed = install_mcp_client_config(args.install, db_path) if args.install else None
            if args.as_json:
                _print({"created": created, "installed": installed, **cfg})
                return 0
            print(f"\nCareer Context AI — Local Vault Ready")
            print(f"  Vault: {cfg['db_path']} ({'created' if created else 'existing'})")
            print(f"  Skill: {cfg['skill_path']}\n")
            if installed:
                print(f"  Installed MCP entry into {installed['client']}: {installed['config_path']}")
                if installed["backup_path"]:
                    print(f"  Previous config backed up to: {installed['backup_path']}")
                print("  Restart the app, then paste the starter prompt below.\n")
            default_db = (Path.home() / ".career-context" / "career.sqlite").resolve()
            db_arg = "" if db_path == default_db else f' "{cfg["db_path"]}"'
            print("1) Connect your assistant (pick one):")
            print(f"   Claude Code : {cfg['claude_code_cmd']}")
            print(f"   Codex CLI   : {cfg['codex_cmd']}")
            print(f"   Cursor      : python -m v2.career setup{db_arg} --install cursor")
            print(f"   Claude App  : python -m v2.career setup{db_arg} --install claude-desktop\n")
            print("2) Open the Studio in your browser:")
            print(f"   python -m v2.launch{db_arg} --open\n")
            print("3) Give your assistant this prompt")
            print(f'   "Read {cfg["skill_path"]}. Map my authorized channels and run career_next_round')
            print('    after each batch. Keep going wider and deeper in this session, saving checkpoints.')
            print('    Report any remaining blockers and verify coverage with career_audit_gaps.')
            print('    Offer a private How I work review. If I opt in, ask about one real example at a time."')
            return 0

        if args.cmd == "mcp":
            srv = CareerMCPServer(args.db, tier=args.tier, read_write=args.rw)
            try:
                srv.serve_stdio()
            finally:
                srv.close()
            return 0

        if args.cmd == "serve":
            http_srv, _token, vault = create_server(args.db, port=args.port)
            host, port = http_srv.server_address
            print(f"Career Context Studio v2 running at http://{host}:{port}/  (Ctrl+C to stop)", flush=True)
            try:
                http_srv.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                http_srv.server_close()
                vault.close()
            return 0

        with CareerVault(args.db, readonly=args.cmd in ("work-profile", "work-evidence")) as vault:
            if args.cmd == "init":
                _print(vault.init(name=args.name, headline=args.headline, goal=args.goal))
            elif args.cmd == "status":
                _print(vault.get_status())
            elif args.cmd == "timeline":
                _print(vault.get_timeline())
            elif args.cmd == "search":
                if args.model_dir:
                    _print(hybrid_search(vault, args.query, args.model_dir, channel=args.channel, limit=args.limit))
                else:
                    _print(vault.search(args.query, channel=args.channel, limit=args.limit))
            elif args.cmd == "sync-embeddings":
                _print(sync_embeddings(vault, args.model_dir))
            elif args.cmd == "ingest":
                ch = args.channel
                if ch == "v1":
                    _print(import_v1(vault, args.path))
                elif ch == "direct":
                    text = args.text if args.text else sys.stdin.read()
                    _print(vault.ingest_source(
                        title=args.title or "Direct capture",
                        raw_text=text,
                        channel=args.subchannel,
                        author=args.author,
                        event_date=args.date,
                        url=args.url,
                        scope=args.scope or "Direct capture",
                        sensitivity=args.sensitivity,
                    ))
                elif ch == "folder":
                    _print(import_folder(vault, args.path, channel=args.subchannel, sensitivity=args.sensitivity, scope=args.scope))
                elif ch == "github":
                    _print(import_github(vault, args.path, author_filter=args.author, sensitivity=args.sensitivity))
                elif ch == "slack":
                    _print(import_slack(vault, args.path, sensitivity=args.sensitivity, author_filter=args.author, group_by=args.group_by))
                elif ch == "notion":
                    _print(import_notion(vault, args.path, sensitivity=args.sensitivity))
                elif ch == "linkedin":
                    _print(import_linkedin(vault, args.path))
                elif ch == "x":
                    _print(import_x(vault, args.path, handle=args.handle))
                elif ch == "substack":
                    _print(import_substack(vault, args.path, author=args.author))
            elif args.cmd == "upsert-role":
                _print(vault.upsert_role(
                    role_id=args.role_id, title=args.title, organization=args.org,
                    start_date=args.start, end_date=args.end, is_current=args.current,
                    summary_l1=args.summary, scope_l2=args.scope_l2,
                    portfolio_stats=args.portfolio_stat, source_refs=args.source,
                ))
            elif args.cmd == "upsert-episode":
                _print(vault.upsert_episode(
                    episode_id=args.episode_id, role_id=args.role_id,
                    parent_episode_id=args.parent_episode_id, title=args.title,
                    summary_l1=args.summary, start_date=args.start, end_date=args.end,
                    period_label=args.period_label, status=args.status, context_l1=args.context,
                    contribution_l1=args.contribution, decisions=args.decision,
                    shared_credit_l1=args.credit, outcome_l1=args.outcome,
                    limits=args.limit, questions=args.question, tags=args.tag,
                    capabilities=args.capability, importance=args.importance,
                    source_refs=args.source,
                ))
            elif args.cmd == "upsert-claim":
                _print(vault.upsert_claim(
                    claim_id=args.claim_id, episode_id=args.episode_id, statement=args.statement,
                    kind=args.kind, status=args.status, actor=args.actor,
                    action_state=args.action_state, rationale=args.rationale,
                    evidence_quotes=_parse_quote_args(args.quote),
                    counter_quotes=_parse_quote_args(args.counter_quote),
                ))
            elif args.cmd == "sensitive":
                if args.action == "add":
                    _print(vault.add_sensitive_term(args.term, replacement=args.replacement, category=args.category))
                elif args.action == "list":
                    _print(vault.list_sensitive_terms())
                elif args.action == "remove":
                    _print({"deleted": vault.remove_sensitive_term(args.term)})
                elif args.action == "suggest":
                    _print(vault.suggest_sensitive_terms(limit=args.limit))
            elif args.cmd == "compact":
                _print({"bytes": vault.compact()})
            elif args.cmd == "backup":
                data = vault.export_backup_bytes()
                out = Path(args.out).expanduser().resolve()
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(data)
                _print({"backup_path": str(out), "bytes": len(data)})
            elif args.cmd == "knowledge":
                _print(vault.get_knowledge_graph())
            elif args.cmd == "triage":
                if args.model_dir:
                    _print(semantic_triage_unlinked(vault, args.model_dir, attach_threshold=args.threshold,
                                                    limit=args.limit, cursor=args.cursor))
                else:
                    _print(vault.triage_unlinked_sources(limit=args.limit, cursor=args.cursor))
            elif args.cmd == "next-round":
                _print(vault.next_round(limit=args.limit, previous_checkpoint=args.previous_checkpoint))
            elif args.cmd == "work-profile":
                _print(work_profile(vault, args.topic))
            elif args.cmd == "work-evidence":
                _print(work_evidence(vault, args.topic, query=args.query, offset=args.offset, limit=args.limit,
                                     unlinked=args.unlinked))
            elif args.cmd == "propose-pattern":
                _print(propose_pattern(vault, **json.load(sys.stdin)))
            elif args.cmd == "read-source":
                _print(vault.get_source(args.source_id, offset=args.offset, max_chars=args.max_chars))
            elif args.cmd == "review-source":
                _print(vault.review_source(args.source_id, args.content_sha256, reason=args.reason,
                                           reopen=args.reopen, next_offset=args.next_offset))
            elif args.cmd == "audit-gaps":
                _print(vault.audit_gaps(max_examples=args.max_examples))
            elif args.cmd == "channels":
                if args.action == "list":
                    _print(vault.list_channel_scans())
                else:
                    _print(vault.upsert_channel_scan(
                        channel=args.channel,
                        label=args.label,
                        access_method=args.method,
                        status=args.status,
                        date_range_covered=args.dates,
                        queries_run=args.query,
                        remaining_notes=args.remaining,
                        window=args.window,
                        window_state=args.window_state,
                        resume=args.resume,
                    ))
            elif args.cmd == "draft-tier":
                _print(vault.draft_sanitized_projection(args.episode_id, args.tier))
            elif args.cmd == "set-tier":
                _print(vault.set_tier_projection(
                    episode_id=args.episode_id, tier=args.tier, title=args.title,
                    scan_line=args.scan_line, summary=args.summary, decisions=args.decision,
                    outcome=args.outcome, shared_credit=args.credit, limits=args.limits, approved=args.approved,
                ))
            elif args.cmd == "leak-check":
                _print(vault.audit_tier_leaks(args.tier))
            elif args.cmd == "export":
                _print(export_vault(
                    vault, tier=args.tier, fmt=args.fmt, out_path=args.out,
                    approved_only=args.approved_only,
                    targets=args.target or None,
                ))
        return 0
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
