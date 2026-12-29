"""SQLite FTS5 career knowledge vault, dynamic timeline, artifacts, and L0-L3 granularity engine.

Zero external dependencies (Python 3.11+ stdlib only).
- L0: Raw ingested source vault (never exported; collect-first without forced interpretation).
- L1: Private candid synthesis (roles, episodes, claims, contradictions, voice; default mode).
- L2: Confidential-safe overview (decisions, architecture, generalized scope; leak-checked).
- L3: Public / high-signal summary (approved public facts & public links; leak-checked).
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import sqlite3
import tempfile
from collections import Counter
from datetime import datetime, timezone
from itertools import islice
from pathlib import Path
from typing import Any, Iterator

from . import rounds, triage

APPLICATION_ID = 0x43435632  # 'CCV2'
SCHEMA_VERSION = 3

VALID_CHANNELS = {
    "resume", "github", "slack", "notion", "gdocs", "gdoc", "linkedin",
    "x", "substack", "blog", "doc", "voice_note", "email", "gmail",
    "calendar", "transcript", "linear", "slides", "figma", "youtube", "other",
    *rounds.HIGH_VOLUME,
}
VALID_TIERS = ("L0", "L1", "L2", "L3")
EXPORTABLE_TIERS = ("L1", "L2", "L3")
SHAREABLE_TIERS = ("L2", "L3")
VALID_CLAIM_KINDS = {"fact", "self_report", "interpretation", "hypothesis", "correction"}
VALID_CLAIM_STATUS = {"candidate", "supported", "qualified", "disputed", "rejected", "withdrawn"}
# A figure in one of these claims should not be repeated in a shared story without its limit.
LIMITED_CLAIM_STATUSES = {"qualified", "disputed", "rejected", "withdrawn"}
# Saved as a shared story's limits once someone has checked that nothing changes how its figures read.
NO_LIMITS = "none"
VALID_RELATIONS = {"supports", "qualifies", "contradicts", "supersedes"}
VALID_SENSITIVITY_CATEGORIES = {
    "customer", "metric", "proprietary", "person", "internal_id", "compensation", "other",
}

_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
          r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?")
_DATE_TEXT = re.compile(
    rf"\b{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?\b|\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH}"
    r"|\b(?:19|20)\d\d(?:-\d\d){0,2}\b", re.I)
_FIGURE = re.compile(r"(?<![\w.#])[$£€]?\d[\d,]*(?:\.\d+)?(?:[%x]|\s?per\s?cent\b)?", re.I)


def _figures(text: str) -> set[str]:
    """Figures stated as facts, such as '47%' or '1128'. Dates, '#130' and bare single digits are left out."""
    found = set()
    for match in _FIGURE.finditer(_DATE_TEXT.sub(" ", text)):
        figure = re.sub(r"\s?per\s?cent$", "%", match[0].lower()).replace(",", "")
        if len(re.sub(r"\D", "", figure)) > 1 or not figure.isdigit():
            found.add(figure)
    return found


def _employer(role: dict[str, Any] | None) -> dict[str, str]:
    """Where a story was done, carried on the story itself so it is never credited to another job."""
    return {"role_title": role["title"] if role else "", "organization": role["organization"] if role else ""}


CHUNK_SIZE = 1200
CHUNK_OVERLAP = 150

BUILTIN_LEAK_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("token_or_key", re.compile(
        r"(?:api[_-]?key|access[_-]?token|secret|bearer|x-amz-signature|sk-[a-zA-Z0-9]{12,}|ghp_[a-zA-Z0-9]{20,})",
        re.IGNORECASE,
    )),
    ("email_address", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("slack_channel_ref", re.compile(r"(?:^|\s)#[a-z][a-z0-9_-]{2,}\b")),
]

# Common non-sensitive capitalized words ignored by suggest_sensitive_terms
COMMON_CAP_WORDS = {
    "The", "This", "That", "These", "Those", "There", "Their", "They", "When", "Where", "What",
    "Which", "While", "With", "Without", "After", "Before", "During", "From", "Into", "Over",
    "Under", "Between", "Through", "About", "Across", "Also", "Both", "Each", "Some", "Many",
    "Most", "More", "Less", "First", "Second", "Third", "Later", "Early", "Earlier", "Still",
    "Only", "Even", "Because", "However", "Instead", "Rather", "Other", "Another", "Built",
    "Led", "Made", "Used", "Kept", "Moved", "Ran", "Wrote", "Created", "Designed", "Worked",
    "Helped", "Started", "Turned", "Shared", "Reviewed", "Tested", "Proposed", "Authored",
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
    "Saturday", "Sunday", "Present", "Draft", "Note", "Notes", "Summary", "Outcome", "Context",
    "Team", "Teams", "Role", "Roles", "Work", "Project", "Projects", "Hiring", "Recruiting",
    "Engineering", "Product", "Design", "Operations", "Leadership", "Management", "Staff",
    "Senior", "Principal", "Founder", "Founding", "Engineer", "Manager", "Director", "Head",
    "Python", "Postgres", "PostgreSQL", "SQLite", "JavaScript", "TypeScript", "React", "Go",
    "Rust", "Git", "GitHub", "Slack", "Notion", "LinkedIn", "Substack", "Google", "Drive",
    "HTML", "JSON", "CSV", "API", "MCP", "AI", "LLM", "LLMs", "ATS", "EU", "US", "UK", "OK",
    "PR", "RFC", "Q1", "Q2", "Q3", "Q4", "H1", "H2",
}

# Additive migration for existing writable vaults. Read-only snapshots need no DDL.
COLLECTION_DDL = """
CREATE INDEX IF NOT EXISTS sources_by_hash ON sources(content_sha256);
CREATE INDEX IF NOT EXISTS sources_by_date ON sources(event_date DESC, captured_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS sources_by_channel ON sources(channel);

CREATE TABLE IF NOT EXISTS source_reviews (
    source_id TEXT PRIMARY KEY REFERENCES sources(id) ON DELETE CASCADE,
    content_sha256 TEXT NOT NULL,
    reason TEXT NOT NULL,
    next_offset INTEGER
);

-- Private reflection stays out of person, stories, search indexes and shareable projections.
CREATE TABLE IF NOT EXISTS work_reflections (
    topic TEXT PRIMARY KEY,
    draft TEXT NOT NULL DEFAULT '{}',
    answer TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS work_readings (
    digest TEXT PRIMARY KEY,
    payload TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scan_windows (
    channel TEXT NOT NULL REFERENCES channel_scans(channel) ON DELETE CASCADE,
    window TEXT NOT NULL,
    state TEXT NOT NULL,
    resume TEXT NOT NULL,
    PRIMARY KEY(channel, window)
);
"""

DDL = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS person (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    name TEXT NOT NULL DEFAULT '',
    headline TEXT NOT NULL DEFAULT '',
    overview_l1 TEXT NOT NULL DEFAULT '',
    overview_l2 TEXT NOT NULL DEFAULT '',
    overview_l3 TEXT NOT NULL DEFAULT '',
    background_json TEXT NOT NULL DEFAULT '[]',
    preferences_json TEXT NOT NULL DEFAULT '{}',
    goal TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

-- Layer 0: Collect-first raw source vault
CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY,
    channel TEXT NOT NULL,
    title TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT '',
    event_date TEXT NOT NULL DEFAULT '',
    captured_at TEXT NOT NULL,
    url TEXT NOT NULL DEFAULT '',
    locator TEXT NOT NULL DEFAULT '',
    scope TEXT NOT NULL DEFAULT '',
    raw_text TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    sensitivity TEXT NOT NULL DEFAULT 'L0',
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS source_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    start_offset INTEGER NOT NULL,
    end_offset INTEGER NOT NULL,
    text TEXT NOT NULL,
    chunk_sha256 TEXT NOT NULL,
    UNIQUE(source_id, chunk_index)
);

-- External-content FTS5: stores ONLY the inverted index, ZERO duplicate text copy!
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    text,
    content='source_chunks',
    content_rowid='id',
    tokenize='porter unicode61'
);

CREATE TRIGGER IF NOT EXISTS source_chunks_ai AFTER INSERT ON source_chunks BEGIN
    INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS source_chunks_ad AFTER DELETE ON source_chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
CREATE TRIGGER IF NOT EXISTS source_chunks_au AFTER UPDATE ON source_chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
    INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
END;

-- Compact float16 cached embeddings keyed by content hash (shared by chunks AND episodes)
CREATE TABLE IF NOT EXISTS embeddings_cache (
    content_sha256 TEXT NOT NULL,
    model_id TEXT NOT NULL,
    dim INTEGER NOT NULL,
    dtype TEXT NOT NULL DEFAULT 'float16',
    vector BLOB NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (content_sha256, model_id)
);

-- Content-addressed binary artifacts (screenshots/images stored ONCE, never duplicated)
CREATE TABLE IF NOT EXISTS artifacts (
    sha256 TEXT PRIMARY KEY,
    media_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    data BLOB NOT NULL,
    created_at TEXT NOT NULL
);

-- Channel & MCP Scan Ledger (tracks what channels the user works on & what has been scanned)
CREATE TABLE IF NOT EXISTS channel_scans (
    channel TEXT PRIMARY KEY,
    label TEXT NOT NULL DEFAULT '',
    access_method TEXT NOT NULL DEFAULT 'mcp',      -- mcp | connector | export | manual
    status TEXT NOT NULL DEFAULT 'declared',        -- declared | scanning | scanned | skipped
    date_range_covered TEXT NOT NULL DEFAULT '',
    queries_run_json TEXT NOT NULL DEFAULT '[]',
    items_ingested INTEGER NOT NULL DEFAULT 0,
    remaining_notes TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

-- Layer 1: Private canonical knowledge graph
CREATE TABLE IF NOT EXISTS roles (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    organization TEXT NOT NULL DEFAULT '',
    start_date TEXT NOT NULL DEFAULT '',
    end_date TEXT NOT NULL DEFAULT '',
    period_label TEXT NOT NULL DEFAULT '',
    is_current INTEGER NOT NULL DEFAULT 0,
    summary_l1 TEXT NOT NULL DEFAULT '',
    scope_l2 TEXT NOT NULL DEFAULT '',
    portfolio_stats_json TEXT NOT NULL DEFAULT '[]',
    source_refs_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS episodes (
    id TEXT PRIMARY KEY,
    role_id TEXT REFERENCES roles(id) ON DELETE SET NULL,
    parent_episode_id TEXT REFERENCES episodes(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    start_date TEXT NOT NULL DEFAULT '',
    end_date TEXT NOT NULL DEFAULT '',
    period_label TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'shipped',
    summary_l1 TEXT NOT NULL,
    context_l1 TEXT NOT NULL DEFAULT '',
    contribution_l1 TEXT NOT NULL DEFAULT '',
    decisions_json TEXT NOT NULL DEFAULT '[]',
    shared_credit_l1 TEXT NOT NULL DEFAULT '',
    outcome_l1 TEXT NOT NULL DEFAULT '',
    limits_json TEXT NOT NULL DEFAULT '[]',
    questions_json TEXT NOT NULL DEFAULT '[]',
    tags_json TEXT NOT NULL DEFAULT '[]',
    capabilities_json TEXT NOT NULL DEFAULT '[]',
    source_refs_json TEXT NOT NULL DEFAULT '[]',
    review_status TEXT NOT NULL DEFAULT 'draft',
    importance INTEGER NOT NULL DEFAULT 0,
    content_sha256 TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS episode_artifacts (
    id TEXT PRIMARY KEY,
    episode_id TEXT NOT NULL REFERENCES episodes(id) ON DELETE CASCADE,
    artifact_sha256 TEXT NOT NULL REFERENCES artifacts(sha256),
    title TEXT NOT NULL DEFAULT '',
    caption TEXT NOT NULL DEFAULT '',
    share_l2 INTEGER NOT NULL DEFAULT 0,
    share_l3 INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

-- Narratives: themes and timeline chapters that run across several stories
CREATE TABLE IF NOT EXISTS narratives (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL DEFAULT 'theme',
    title TEXT NOT NULL,
    audience TEXT NOT NULL DEFAULT '',
    period_label TEXT NOT NULL DEFAULT '',
    start_date TEXT NOT NULL DEFAULT '',
    end_date TEXT NOT NULL DEFAULT '',
    summary_l1 TEXT NOT NULL DEFAULT '',
    points_json TEXT NOT NULL DEFAULT '[]',
    tension_l1 TEXT NOT NULL DEFAULT '',
    approach_l1 TEXT NOT NULL DEFAULT '',
    questions_json TEXT NOT NULL DEFAULT '[]',
    episode_ids_json TEXT NOT NULL DEFAULT '[]',
    source_refs_json TEXT NOT NULL DEFAULT '[]',
    sort_order INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS episodes_fts USING fts5(
    episode_id UNINDEXED,
    title,
    summary_l1,
    decisions,
    outcome_l1,
    tags,
    tokenize='porter unicode61'
);

CREATE TABLE IF NOT EXISTS claims (
    id TEXT PRIMARY KEY,
    episode_id TEXT REFERENCES episodes(id) ON DELETE SET NULL,
    statement TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'fact',
    status TEXT NOT NULL DEFAULT 'candidate',
    actor TEXT NOT NULL DEFAULT '',
    action_state TEXT NOT NULL DEFAULT 'unknown',
    rationale TEXT NOT NULL DEFAULT '',
    next_question TEXT NOT NULL DEFAULT '',
    anchors_json TEXT NOT NULL DEFAULT '[]',
    counter_anchors_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS claim_relations (
    from_claim_id TEXT NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
    to_claim_id TEXT NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
    relation_type TEXT NOT NULL,
    PRIMARY KEY (from_claim_id, to_claim_id, relation_type)
);

-- Layer 2 & 3: Explicit Granularity Projections + Sensitivity Registry
CREATE TABLE IF NOT EXISTS sensitive_terms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    term TEXT NOT NULL UNIQUE,
    replacement TEXT NOT NULL DEFAULT '[redacted]',
    category TEXT NOT NULL DEFAULT 'other',
    case_sensitive INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tier_projections (
    episode_id TEXT NOT NULL REFERENCES episodes(id) ON DELETE CASCADE,
    tier TEXT NOT NULL CHECK (tier IN ('L2', 'L3')),
    title TEXT NOT NULL,
    scan_line TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL,
    decisions_json TEXT NOT NULL DEFAULT '[]',
    outcome TEXT NOT NULL DEFAULT '',
    shared_credit TEXT NOT NULL DEFAULT '',
    limits TEXT NOT NULL DEFAULT '',
    public_links_json TEXT NOT NULL DEFAULT '[]',
    approved INTEGER NOT NULL DEFAULT 0,
    derived_from_sha256 TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (episode_id, tier)
);

CREATE TABLE IF NOT EXISTS activity_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    action TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}'
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_hash(obj: Any) -> str:
    return sha256_text(json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")))


def slugify(value: str, fallback: str = "item") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:64] or fallback


def chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[tuple[int, int, str]]:
    if not text:
        return [(0, 0, "")]
    if len(text) <= size:
        return [(0, len(text), text)]
    chunks: list[tuple[int, int, str]] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(n, start + size)
        if end < n:
            cut = text.rfind("\n\n", start + size // 2, end)
            if cut == -1:
                cut = text.rfind(". ", start + size // 2, end)
                if cut != -1:
                    cut += 1
            if cut == -1:
                cut = text.rfind(" ", start + size // 2, end)
            if cut > start:
                end = cut
        piece = text[start:end]
        chunks.append((start, end, piece))
        if end >= n:
            break
        start = max(start + 1, end - overlap)
    return chunks


FTS_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "between", "but", "by", "can", "could",
    "did", "do", "does", "for", "from", "give", "had", "has", "have", "he", "her", "him", "his",
    "how", "i", "if", "in", "into", "is", "it", "its", "just", "make", "me", "my", "no", "not",
    "of", "on", "or", "our", "out", "over", "say", "she", "so", "some", "take", "tell", "than",
    "that", "the", "their", "them", "then", "there", "these", "they", "this", "to", "two", "up",
    "us", "was", "we", "were", "what", "when", "where", "which", "who", "whose", "will", "with",
    "without", "would", "you", "your",
}


def _fts_query(raw: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9_]+", raw.lower())
    filtered = [t for t in tokens if len(t) >= 2 and t not in FTS_STOPWORDS]
    use = filtered or tokens
    if not use:
        return '""'
    return " OR ".join(f'"{t}"' for t in dict.fromkeys(use))


class CareerVault:
    """Direct local SQLite interface for Career Context AI v2."""

    def __init__(self, path: str | Path, *, readonly: bool = False):
        self.path = Path(path).expanduser().resolve()
        self.readonly = readonly
        if readonly:
            if not self.path.is_file():
                raise FileNotFoundError(f"No career database at {self.path}")
            self.conn = sqlite3.connect(f"{self.path.as_uri()}?mode=ro", uri=True, check_same_thread=False)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA trusted_schema = OFF")
        # A v1 HTML revision archive can have exactly the same filename as a Studio vault.
        # Refuse it before additive migrations, setup or any other writes.
        if self._has_table("revisions") and self._has_table("metadata"):
            self.conn.close()
            raise ValueError("This is an HTML revision archive. Use a different Studio database "
                             "and import the private Career Context HTML into a fresh vault.")
        self._sensitive_epoch: int = 0
        self._sensitive_cache: tuple[
            int,
            int,
            list[dict[str, Any]],
            list[tuple[dict[str, Any], re.Pattern[str]]],
            re.Pattern[str] | None,
            re.Pattern[str] | None,
        ] | None = None
        if not readonly:
            self._ensure_episodes_columns()
            if self._has_table("sources"):
                self.conn.executescript(COLLECTION_DDL)

    def _has_table(self, name: str) -> bool:
        return bool(self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone())

    def _has_episode_parent_col(self) -> bool:
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(episodes)")}
        return "parent_episode_id" in cols

    def _ensure_episodes_columns(self) -> None:
        if self.readonly:
            return
        exists = self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='episodes'"
        ).fetchone()
        if not exists:
            return
        if not self._has_episode_parent_col():
            with self.conn:
                self.conn.execute(
                    "ALTER TABLE episodes ADD COLUMN parent_episode_id TEXT REFERENCES episodes(id) ON DELETE SET NULL"
                )

    def _ensure_roles_columns(self) -> None:
        if self.readonly:
            return
        exists = self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='roles'"
        ).fetchone()
        if not exists:
            return
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(roles)")}
        with self.conn:
            if "scope_l2" not in cols:
                self.conn.execute("ALTER TABLE roles ADD COLUMN scope_l2 TEXT NOT NULL DEFAULT ''")
            if "portfolio_stats_json" not in cols:
                self.conn.execute(
                    "ALTER TABLE roles ADD COLUMN portfolio_stats_json TEXT NOT NULL DEFAULT '[]'"
                )

    def _ensure_tier_projection_columns(self) -> None:
        if self.readonly:
            return
        exists = self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='tier_projections'"
        ).fetchone()
        if not exists:
            return
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(tier_projections)")}
        for column in ("scan_line", "limits"):
            if column not in cols:
                with self.conn:
                    self.conn.execute(
                        f"ALTER TABLE tier_projections ADD COLUMN {column} TEXT NOT NULL DEFAULT ''"
                    )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "CareerVault":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.close()

    def compact(self) -> int:
        """Checkpoint WAL and VACUUM SQLite for minimal disk footprint."""
        if self.readonly:
            return self.path.stat().st_size
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.conn.execute("VACUUM")
        return self.path.stat().st_size

    # ── Initialization & Person ──────────────────────────────────────────────

    def init(self, name: str = "", goal: str = "", headline: str = "") -> dict[str, Any]:
        if self.readonly:
            raise PermissionError("Cannot initialize a read-only vault")
        with self.conn:
            self.conn.executescript(DDL + COLLECTION_DDL)
            self._ensure_episodes_columns()
            self.conn.execute(f"PRAGMA application_id = {APPLICATION_ID}")
            self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            ts = now_iso()
            self.conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('schema', 'career-vault/v2')")
            self.conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('created_at', ?)", (ts,))
            self.conn.execute(
                """INSERT INTO person(id, name, headline, goal, updated_at)
                   VALUES (1, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     name = CASE WHEN excluded.name != '' THEN excluded.name ELSE person.name END,
                     headline = CASE WHEN excluded.headline != '' THEN excluded.headline ELSE person.headline END,
                     goal = CASE WHEN excluded.goal != '' THEN excluded.goal ELSE person.goal END,
                     updated_at = excluded.updated_at""",
                (name.strip(), headline.strip(), goal.strip(), ts),
            )
            self._log("init", {"name": name, "goal": goal})
        return self.get_person()

    def get_person(self) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM person WHERE id = 1").fetchone()
        if not row:
            return {"name": "", "headline": "", "overview_l1": "", "overview_l2": "", "overview_l3": "",
                    "background": [], "preferences": {}, "goal": "", "updated_at": ""}
        return {
            "name": row["name"],
            "headline": row["headline"],
            "overview_l1": row["overview_l1"],
            "overview_l2": row["overview_l2"],
            "overview_l3": row["overview_l3"],
            "background": json.loads(row["background_json"]),
            "preferences": json.loads(row["preferences_json"]),
            "goal": row["goal"],
            "updated_at": row["updated_at"],
        }

    def update_person(self, **fields: Any) -> dict[str, Any]:
        current = self.get_person()
        ts = now_iso()
        with self.conn:
            self.conn.execute(
                """UPDATE person SET name=?, headline=?, overview_l1=?, overview_l2=?, overview_l3=?,
                   background_json=?, preferences_json=?, goal=?, updated_at=? WHERE id=1""",
                (
                    fields.get("name", current["name"]),
                    fields.get("headline", current["headline"]),
                    fields.get("overview_l1", current["overview_l1"]),
                    fields.get("overview_l2", current["overview_l2"]),
                    fields.get("overview_l3", current["overview_l3"]),
                    json.dumps(fields.get("background", current["background"]), ensure_ascii=False),
                    json.dumps(fields.get("preferences", current["preferences"]), ensure_ascii=False),
                    fields.get("goal", current["goal"]),
                    ts,
                ),
            )
            self._log("update_person", {"fields": sorted(fields.keys())})
        return self.get_person()

    # ── Layer 0: Collect-First Source Vault ──────────────────────────────────

    def ingest_source(
        self,
        *,
        title: str,
        raw_text: str,
        channel: str = "doc",
        source_id: str | None = None,
        author: str = "",
        event_date: str = "",
        url: str = "",
        locator: str = "",
        scope: str = "",
        sensitivity: str = "L0",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        channel = channel.lower().strip()
        if channel not in VALID_CHANNELS:
            channel = "other"
        if sensitivity not in VALID_TIERS:
            raise ValueError(f"Invalid sensitivity tier: {sensitivity}")
        raw_text = raw_text.strip()
        if not raw_text:
            raise ValueError("Source raw_text cannot be empty")
        digest = sha256_text(raw_text)
        ts = now_iso()

        if not source_id:
            # Identical words can describe distinct events. Replays of the same
            # record deduplicate, while different permalinks retain provenance.
            query = "SELECT id, title, channel, content_sha256 FROM sources WHERE content_sha256 = ?"
            params = [digest]
            if url.strip() or locator.strip():
                query += " AND channel=? AND url=? AND locator=?"
                params.extend([channel, url.strip(), locator.strip()])
            existing = self.conn.execute(query, params).fetchone()
            if existing:
                return {
                    "id": existing["id"],
                    "title": existing["title"],
                    "channel": existing["channel"],
                    "content_sha256": existing["content_sha256"],
                    "deduplicated": True,
                }
            source_id = f"{channel}-{slugify(title)[:40]}-{digest[:8]}"
            if self.conn.execute("SELECT 1 FROM sources WHERE id=?", (source_id,)).fetchone():
                source_id += "-" + canonical_hash([url.strip(), locator.strip(), digest])[:16]

        chunks = chunk_text(raw_text)
        with self.conn:
            self.conn.execute(
                """INSERT INTO sources(
                     id, channel, title, author, event_date, captured_at, url, locator,
                     scope, raw_text, content_sha256, sensitivity, metadata_json
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     channel=excluded.channel, title=excluded.title, author=excluded.author,
                     event_date=excluded.event_date, captured_at=excluded.captured_at,
                     url=excluded.url, locator=excluded.locator, scope=excluded.scope,
                     raw_text=excluded.raw_text, content_sha256=excluded.content_sha256,
                     sensitivity=excluded.sensitivity, metadata_json=excluded.metadata_json""",
                (source_id, channel, title.strip(), author.strip(), event_date.strip(), ts,
                 url.strip(), locator.strip(), scope.strip(), raw_text, digest, sensitivity,
                 json.dumps(metadata or {}, ensure_ascii=False)),
            )
            self.conn.execute("DELETE FROM source_chunks WHERE source_id = ?", (source_id,))
            self.conn.executemany(
                """INSERT INTO source_chunks(source_id, chunk_index, start_offset, end_offset, text, chunk_sha256)
                   VALUES (?,?,?,?,?,?)""",
                ((source_id, i, start, end, piece, sha256_text(piece))
                 for i, (start, end, piece) in enumerate(chunks)),
            )
            self._log("ingest_source", {"source_id": source_id, "channel": channel, "chunks": len(chunks)})
        return {
            "id": source_id,
            "title": title.strip(),
            "channel": channel,
            "event_date": event_date.strip(),
            "chunks": len(chunks),
            "content_sha256": digest,
            "deduplicated": False,
        }

    def _source_rows(
        self, fields: str, *, channel: str | None = None, cursor: str | None = None,
        limit: int | None = None,
    ) -> sqlite3.Cursor:
        # fields is an internal projection. All external values are bound parameters.
        clauses, params = [], []
        if channel:
            clauses.append("channel = ?")
            params.append(channel.lower())
        if cursor is not None:
            clauses.append("(event_date, captured_at, id) < (?, ?, ?)")
            params.extend(triage.decode_cursor(cursor))
        sql = f"SELECT {fields} FROM sources"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        # Empty dates sort last. The unique final key handles same-second imports.
        sql += " ORDER BY event_date DESC, captured_at DESC, id DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        return self.conn.execute(sql, params)

    def list_sources(
        self, *, channel: str | None = None, unlinked_only: bool = False,
        include_raw: bool = False, limit: int | None = 100,
    ) -> list[dict[str, Any]]:
        linked, _ = self._source_links()
        fields = "*" if include_raw else (
            "id, channel, title, author, event_date, captured_at, url, locator, scope, sensitivity, "
            "content_sha256, metadata_json, substr(raw_text,1,240) AS preview, length(raw_text) AS chars"
        )
        # Stop streaming once enough *eligible* rows have been returned.
        rows = self._source_rows(fields, channel=channel, limit=None if unlinked_only else limit)
        out = []
        for row in rows:
            if limit is not None and limit >= 0 and len(out) >= limit:
                break
            if unlinked_only and row["id"] in linked:
                continue
            item = dict(row)
            item["linked"] = row["id"] in linked
            item["metadata"] = json.loads(item.pop("metadata_json"))
            if include_raw:
                item["chars"] = len(item["raw_text"])
            elif item["chars"] > 240:
                item["preview"] += "..."
            out.append(item)
        return out

    def _source_reviews(self) -> dict[str, int | None]:
        """A null offset denotes a completed review of this exact version."""
        if not self._has_table("source_reviews"):
            return {}
        return dict(self.conn.execute(
            """SELECT r.source_id, r.next_offset FROM source_reviews r JOIN sources s ON s.id=r.source_id
               WHERE r.content_sha256=s.content_sha256"""
        ))

    def review_source(self, source_id: str, content_sha256: str, *, reason: str = "",
                      reopen: bool = False, next_offset: int | None = None) -> dict[str, Any]:
        """Record background evidence without inventing a story or hiding the raw source."""
        if self.readonly:
            raise PermissionError("Cannot review a read-only vault")
        if next_offset is not None and (reopen or next_offset <= 0):
            raise ValueError("Use a positive next_offset for a partial read, or reopen the source")
        if not reopen and next_offset is None and not reason.strip():
            raise ValueError("Explain why the source is background only")
        with self.conn:
            if reopen:
                changed = self.conn.execute(
                    "DELETE FROM source_reviews WHERE source_id=? AND content_sha256=?", (source_id, content_sha256)
                )
            else:
                changed = self.conn.execute(
                    """INSERT OR REPLACE INTO source_reviews(source_id, content_sha256, reason, next_offset)
                       SELECT id, content_sha256, ?, ? FROM sources WHERE id=? AND content_sha256=?
                       AND (? IS NULL OR ? < length(raw_text))""",
                    (reason.strip(), next_offset, source_id, content_sha256, next_offset, next_offset),
                )
            if not changed.rowcount:
                raise ValueError("Check the source version and offset. Read it again before reviewing.")
            self._log("review_source", {"source_id": source_id, "reopen": reopen, "next_offset": next_offset})
        return {"source_id": source_id, "reviewed": not reopen and next_offset is None, "next_offset": next_offset}

    def source_inventory(self, *, previews: bool = True, cursor: str | None = None,
                         pending_only: bool = False) -> Iterator[dict[str, Any]]:
        """Stream the small projection used by status, Studio and the audit."""
        linked, in_story = self._source_links()
        reviews = self._source_reviews()
        fields = "id, channel, title, event_date, captured_at"
        if previews:
            fields += ", content_sha256, length(raw_text) AS chars, substr(raw_text, 1, 240) AS preview"
        for row in self._source_rows(fields, cursor=cursor):
            sid = row["id"]
            reviewed = sid in reviews and reviews[sid] is None
            # A role or chapter citation alone does not resolve a source for
            # story review. Exclude generated digests of saved periods.
            digest = sid in linked and row["title"].lower().startswith("saved career period:")
            needs_review = not reviewed and sid not in in_story and not digest
            if pending_only and not needs_review:
                continue
            item = {**row, "linked": sid in linked, "reviewed": reviewed, "needs_review": needs_review}
            if reviews.get(sid):
                item["resume_offset"] = reviews[sid]
            yield item

    def inbox_page(self, limit: int, cursor: str | None = None) -> tuple[list[dict[str, Any]], str | None]:
        if limit <= 0:
            raise ValueError("limit must be positive")
        page = []
        for source in self.source_inventory(cursor=cursor, pending_only=True):
            if len(page) == limit:
                return page, triage.page_cursor(page[-1])
            page.append(source)
        return page, None

    def get_source(self, source_id: str, *, offset: int = 0, max_chars: int | None = None) -> dict[str, Any]:
        if offset < 0 or (max_chars is not None and max_chars <= 0):
            raise ValueError("Use a nonnegative offset and positive max_chars")
        r = self.conn.execute(
            """SELECT id, channel, title, author, event_date, captured_at, url, locator, scope,
                      sensitivity, content_sha256, metadata_json, length(raw_text) AS chars,
                      substr(raw_text, ?, coalesce(?, length(raw_text))) AS page
               FROM sources WHERE id = ?""",
            (offset + 1, max_chars, source_id),
        ).fetchone()
        if not r:
            raise KeyError(f"Unknown source_id: {source_id}")
        end = offset + len(r["page"])
        review = self.conn.execute(
            "SELECT reason, next_offset FROM source_reviews WHERE source_id=? AND content_sha256=?",
            (source_id, r["content_sha256"]),
        ).fetchone() if self._has_table("source_reviews") else None
        return {
            "id": r["id"],
            "channel": r["channel"],
            "title": r["title"],
            "author": r["author"],
            "event_date": r["event_date"],
            "captured_at": r["captured_at"],
            "url": r["url"],
            "locator": r["locator"],
            "scope": r["scope"],
            "sensitivity": r["sensitivity"],
            "content_sha256": r["content_sha256"],
            "raw_text": r["page"],
            "chars": r["chars"],
            "offset": offset,
            "next_offset": end if end < r["chars"] else None,
            "review_reason": review[0] if review and review[1] is None else "",
            "resume_offset": review[1] if review else None,
            "metadata": json.loads(r["metadata_json"]),
        }

    def _source_links(self) -> tuple[set[str], set[str]]:
        """Return all cited sources and the subset backing individual stories."""
        linked: set[str] = set()
        in_story: set[str] = set()
        for r in self.conn.execute("SELECT source_refs_json FROM roles"):
            linked.update(json.loads(r["source_refs_json"]))
        for r in self.conn.execute("SELECT source_refs_json FROM episodes"):
            in_story.update(json.loads(r["source_refs_json"]))
        for r in self.conn.execute("SELECT episode_id, anchors_json, counter_anchors_json FROM claims"):
            target = in_story if r["episode_id"] else linked
            for a in json.loads(r["anchors_json"]) + json.loads(r["counter_anchors_json"]):
                if isinstance(a, dict) and a.get("source_id"):
                    target.add(a["source_id"])
        if self._has_narratives_table():
            for r in self.conn.execute("SELECT source_refs_json FROM narratives"):
                linked.update(json.loads(r["source_refs_json"]))
        linked.update(in_story)
        return linked, in_story

    # ── Content-Addressed Visual Artifacts ───────────────────────────────────

    def add_artifact(
        self,
        *,
        episode_id: str,
        data: bytes,
        media_type: str,
        title: str = "",
        caption: str = "",
        artifact_link_id: str | None = None,
        share_l2: bool = False,
        share_l3: bool = False,
    ) -> dict[str, Any]:
        if not self.conn.execute("SELECT 1 FROM episodes WHERE id = ?", (episode_id,)).fetchone():
            raise KeyError(f"Unknown episode_id: {episode_id}")
        if media_type not in ("image/png", "image/jpeg", "image/webp", "image/gif"):
            raise ValueError(f"Unsupported artifact media_type: {media_type}")
        digest = sha256_bytes(data)
        lid = artifact_link_id or f"{episode_id}-{digest[:10]}"
        ts = now_iso()
        with self.conn:
            self.conn.execute(
                """INSERT OR IGNORE INTO artifacts(sha256, media_type, size_bytes, data, created_at)
                   VALUES (?,?,?,?,?)""",
                (digest, media_type, len(data), data, ts),
            )
            self.conn.execute(
                """INSERT INTO episode_artifacts(id, episode_id, artifact_sha256, title, caption, share_l2, share_l3, created_at)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     title=excluded.title, caption=excluded.caption,
                     share_l2=excluded.share_l2, share_l3=excluded.share_l3""",
                (lid, episode_id, digest, title.strip(), caption.strip(), int(bool(share_l2)), int(bool(share_l3)), ts),
            )
            self._log("add_artifact", {"episode_id": episode_id, "sha256": digest, "bytes": len(data)})
        return {
            "id": lid,
            "episode_id": episode_id,
            "sha256": digest,
            "media_type": media_type,
            "size_bytes": len(data),
            "title": title.strip(),
            "caption": caption.strip(),
            "share_l2": bool(share_l2),
            "share_l3": bool(share_l3),
        }

    def set_artifact_sharing(self, link_id: str, *, share_l2: bool | None = None, share_l3: bool | None = None) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM episode_artifacts WHERE id = ?", (link_id,)).fetchone()
        if not row:
            raise KeyError(f"Unknown artifact link id: {link_id}")
        l2 = int(row["share_l2"] if share_l2 is None else bool(share_l2))
        l3 = int(row["share_l3"] if share_l3 is None else bool(share_l3))
        with self.conn:
            self.conn.execute("UPDATE episode_artifacts SET share_l2=?, share_l3=? WHERE id=?", (l2, l3, link_id))
        return {"id": link_id, "share_l2": bool(l2), "share_l3": bool(l3)}

    def get_artifact_bytes(self, digest: str) -> tuple[str, bytes]:
        row = self.conn.execute("SELECT media_type, data FROM artifacts WHERE sha256 = ?", (digest,)).fetchone()
        if not row:
            raise KeyError(f"Unknown artifact sha256: {digest}")
        return row["media_type"], bytes(row["data"])

    def _list_episode_artifacts(self, episode_id: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """SELECT ea.id, ea.episode_id, ea.artifact_sha256, ea.title, ea.caption,
                      ea.share_l2, ea.share_l3, a.media_type, a.size_bytes
               FROM episode_artifacts ea
               JOIN artifacts a ON a.sha256 = ea.artifact_sha256
               WHERE ea.episode_id = ?
               ORDER BY ea.created_at ASC""",
            (episode_id,),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "sha256": r["artifact_sha256"],
                "media_type": r["media_type"],
                "size_bytes": r["size_bytes"],
                "title": r["title"],
                "caption": r["caption"],
                "share_l2": bool(r["share_l2"]),
                "share_l3": bool(r["share_l3"]),
            }
            for r in rows
        ]

    # ── Automatic Quote Anchoring ────────────────────────────────────────────

    def anchor_quote(self, source_id: str, quote: str) -> dict[str, Any]:
        src = self.get_source(source_id)
        text = src["raw_text"]
        quote_clean = quote.strip()
        if not quote_clean:
            raise ValueError("Quote cannot be empty")
        idx = text.find(quote_clean)
        if idx == -1:
            idx = text.lower().find(quote_clean.lower())
        if idx == -1:
            raise ValueError(f"Quote not found verbatim in source '{source_id}': {quote_clean[:80]!r}")
        exact_quote = text[idx : idx + len(quote_clean)]
        return {
            "source_id": source_id,
            "source_sha256": src["content_sha256"],
            "start": idx,
            "end": idx + len(exact_quote),
            "quote": exact_quote,
        }

    # ── Fast External-Content FTS5 Search ────────────────────────────────────

    def search(
        self,
        query: str,
        *,
        channel: str | None = None,
        limit: int = 12,
        include_episodes: bool = True,
        offset: int = 0,
    ) -> dict[str, Any]:
        if limit < 1 or offset < 0:
            raise ValueError("Use a positive limit and nonnegative offset")
        fts_q = _fts_query(query)
        source_hits: list[dict[str, Any]] = []
        sql = """
            SELECT sc.source_id, s.channel, s.title,
                   snippet(chunks_fts, 0, '[', ']', '...', 24) AS snippet,
                   bm25(chunks_fts) AS score,
                   s.event_date, s.sensitivity, s.url
            FROM chunks_fts
            JOIN source_chunks sc ON sc.id = chunks_fts.rowid
            JOIN sources s ON s.id = sc.source_id
            WHERE chunks_fts MATCH ?
        """
        params: list[Any] = [fts_q]
        if channel:
            sql += " AND s.channel = ?"
            params.append(channel.lower())
        # Rank chunks lazily and stop after enough distinct sources. A single
        # long document can occupy any number of the top-ranked chunk hits.
        sql += " ORDER BY chunks_fts.rank"
        seen_sources: set[str] = set()
        for r in self.conn.execute(sql, params):
            if r["source_id"] in seen_sources:
                continue
            seen_sources.add(r["source_id"])
            if len(seen_sources) <= offset:
                continue
            if len(source_hits) == limit:
                break
            source_hits.append({
                "source_id": r["source_id"],
                "channel": r["channel"],
                "title": r["title"],
                "event_date": r["event_date"],
                "sensitivity": r["sensitivity"],
                "url": r["url"],
                "snippet": r["snippet"],
                "bm25": round(float(r["score"]), 4),
            })

        episode_hits: list[dict[str, Any]] = []
        if include_episodes:
            ep_sql = """
                SELECT f.episode_id, f.title,
                       snippet(episodes_fts, 2, '[', ']', '...', 24) AS snippet,
                       bm25(episodes_fts) AS score,
                       e.period_label, e.status, e.role_id
                FROM episodes_fts f
                JOIN episodes e ON e.id = f.episode_id
                WHERE episodes_fts MATCH ?
                ORDER BY score, f.episode_id LIMIT ? OFFSET ?
            """
            for r in self.conn.execute(ep_sql, (fts_q, limit + 1, offset)):
                episode_hits.append({
                    "episode_id": r["episode_id"],
                    "title": r["title"],
                    "period_label": r["period_label"],
                    "status": r["status"],
                    "role_id": r["role_id"],
                    "snippet": r["snippet"],
                    "bm25": round(float(r["score"]), 4),
                })

        return {
            "query": query,
            "method": "sqlite_fts5_bm25",
            "sources": source_hits,
            "episodes": episode_hits[:limit],
            "next_offset": offset + limit if len(seen_sources) > offset + limit or len(episode_hits) > limit else None,
        }

    # ── Layer 1: Roles, Episodes, Claims ─────────────────────────────────────

    def upsert_role(
        self,
        *,
        role_id: str | None = None,
        title: str,
        organization: str = "",
        start_date: str = "",
        end_date: str = "",
        period_label: str = "",
        is_current: bool = False,
        summary_l1: str = "",
        scope_l2: str = "",
        portfolio_stats: list[str] | None = None,
        source_refs: list[str] | None = None,
    ) -> dict[str, Any]:
        self._ensure_roles_columns()
        rid = role_id or slugify(f"{organization}-{title}", "role")
        refs = self._validate_source_refs(source_refs or [])
        stats_l = [s.strip() for s in (portfolio_stats or []) if str(s).strip()]
        ts = now_iso()
        label = period_label or self._format_period(start_date, end_date, is_current)
        with self.conn:
            self.conn.execute(
                """INSERT INTO roles(id, title, organization, start_date, end_date, period_label,
                                     is_current, summary_l1, scope_l2, portfolio_stats_json,
                                     source_refs_json, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     title=excluded.title, organization=excluded.organization,
                     start_date=excluded.start_date, end_date=excluded.end_date,
                     period_label=excluded.period_label, is_current=excluded.is_current,
                     summary_l1=excluded.summary_l1, scope_l2=excluded.scope_l2,
                     portfolio_stats_json=excluded.portfolio_stats_json,
                     source_refs_json=excluded.source_refs_json,
                     updated_at=excluded.updated_at""",
                (rid, title.strip(), organization.strip(), start_date.strip(), end_date.strip(),
                 label, int(bool(is_current)), summary_l1.strip(), scope_l2.strip(),
                 json.dumps(stats_l, ensure_ascii=False), json.dumps(refs), ts),
            )
            self._log("upsert_role", {"role_id": rid})
        return self.get_role(rid)

    def get_role(self, role_id: str) -> dict[str, Any]:
        r = self.conn.execute("SELECT * FROM roles WHERE id = ?", (role_id,)).fetchone()
        if not r:
            raise KeyError(f"Unknown role_id: {role_id}")
        return self._role_record(r)

    @staticmethod
    def _role_record(r: sqlite3.Row) -> dict[str, Any]:
        keys = set(r.keys())
        return {
            "id": r["id"],
            "title": r["title"],
            "organization": r["organization"],
            "start_date": r["start_date"],
            "end_date": r["end_date"],
            "period_label": r["period_label"],
            "is_current": bool(r["is_current"]),
            "summary_l1": r["summary_l1"],
            "scope_l2": r["scope_l2"] if "scope_l2" in keys else "",
            "portfolio_stats": json.loads(r["portfolio_stats_json"]) if "portfolio_stats_json" in keys else [],
            "source_refs": json.loads(r["source_refs_json"]),
            "updated_at": r["updated_at"],
        }

    def list_roles(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM roles ORDER BY is_current DESC, start_date DESC, title ASC"
        ).fetchall()
        return [self._role_record(r) for r in rows]

    def delete_role(self, role_id: str) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM roles WHERE id = ?", (role_id,))
            self._log("delete_role", {"role_id": role_id})
        return cur.rowcount > 0

    def delete_source(self, source_id: str) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))
            self._log("delete_source", {"source_id": source_id})
        return cur.rowcount > 0

    def delete_episode(self, episode_id: str) -> bool:
        with self.conn:
            self.conn.execute("DELETE FROM episodes_fts WHERE episode_id = ?", (episode_id,))
            cur = self.conn.execute("DELETE FROM episodes WHERE id = ?", (episode_id,))
            self._log("delete_episode", {"episode_id": episode_id})
        return cur.rowcount > 0

    def delete_claim(self, claim_id: str) -> bool:
        with self.conn:
            cur = self.conn.execute("DELETE FROM claims WHERE id = ?", (claim_id,))
            self._log("delete_claim", {"claim_id": claim_id})
        return cur.rowcount > 0

    def unlink_source_from_episode(self, episode_id: str, source_id: str) -> dict[str, Any]:
        ep = self.get_episode(episode_id)
        remaining = [sid for sid in ep["source_refs"] if sid != source_id]
        return self.upsert_episode(
            episode_id=ep["id"], role_id=ep["role_id"], parent_episode_id=ep["parent_episode_id"],
            title=ep["title"], summary_l1=ep["summary_l1"],
            start_date=ep["start_date"], end_date=ep["end_date"], period_label=ep["period_label"],
            status=ep["status"], context_l1=ep["context_l1"], contribution_l1=ep["contribution_l1"],
            decisions=ep["decisions"], shared_credit_l1=ep["shared_credit_l1"], outcome_l1=ep["outcome_l1"],
            limits=ep["limits"], questions=ep["questions"], tags=ep["tags"],
            capabilities=ep["capabilities"], source_refs=remaining,
            review_status=ep["review_status"], importance=ep["importance"],
        )

    def upsert_episode(
        self,
        *,
        episode_id: str | None = None,
        title: str,
        summary_l1: str,
        role_id: str | None = None,
        parent_episode_id: str | None = None,
        start_date: str = "",
        end_date: str = "",
        period_label: str = "",
        status: str = "shipped",
        context_l1: str = "",
        contribution_l1: str = "",
        decisions: list[str] | None = None,
        shared_credit_l1: str = "",
        outcome_l1: str = "",
        limits: list[str] | None = None,
        questions: list[str] | None = None,
        tags: list[str] | None = None,
        capabilities: list[dict[str, Any]] | None = None,
        source_refs: list[str] | None = None,
        review_status: str = "draft",
        importance: int = 0,
    ) -> dict[str, Any]:
        self._ensure_episodes_columns()
        eid = episode_id or slugify(title, "episode")
        refs = self._validate_source_refs(source_refs or [])
        if role_id:
            self.get_role(role_id)
        parent_id = (parent_episode_id or "").strip() or None
        if parent_id is not None:
            if parent_id == eid:
                raise ValueError(f"Episode '{eid}' cannot be its own parent")
            parent_row = self.conn.execute(
                "SELECT id, parent_episode_id FROM episodes WHERE id = ?", (parent_id,)
            ).fetchone()
            if not parent_row:
                raise KeyError(f"Unknown parent_episode_id: {parent_id}")
            seen = {eid, parent_id}
            cur_anc = parent_row["parent_episode_id"]
            while cur_anc:
                if cur_anc in seen:
                    raise ValueError(f"Parenting '{eid}' under '{parent_id}' would create a cycle")
                seen.add(cur_anc)
                anc_row = self.conn.execute(
                    "SELECT parent_episode_id FROM episodes WHERE id = ?", (cur_anc,)
                ).fetchone()
                cur_anc = anc_row["parent_episode_id"] if anc_row else None
        label = period_label or self._format_period(start_date, end_date, status == "ongoing")
        decisions_l = [d.strip() for d in (decisions or []) if d.strip()]
        limits_l = [x.strip() for x in (limits or []) if x.strip()]
        questions_l = [q.strip() for q in (questions or []) if q.strip()]
        tags_l = [t.strip().lower() for t in (tags or []) if t.strip()]
        caps_l = capabilities or []
        content_payload = {
            "title": title.strip(),
            "summary_l1": summary_l1.strip(),
            "context_l1": context_l1.strip(),
            "contribution_l1": contribution_l1.strip(),
            "decisions": decisions_l,
            "shared_credit_l1": shared_credit_l1.strip(),
            "outcome_l1": outcome_l1.strip(),
            "limits": limits_l,
            "source_refs": sorted(refs),
        }
        c_hash = canonical_hash(content_payload)
        ts = now_iso()

        with self.conn:
            self.conn.execute(
                """INSERT INTO episodes(
                     id, role_id, parent_episode_id, title, start_date, end_date, period_label, status,
                     summary_l1, context_l1, contribution_l1, decisions_json, shared_credit_l1,
                     outcome_l1, limits_json, questions_json, tags_json, capabilities_json,
                     source_refs_json, review_status, importance, content_sha256, updated_at
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     role_id=excluded.role_id, parent_episode_id=excluded.parent_episode_id,
                     title=excluded.title,
                     start_date=excluded.start_date, end_date=excluded.end_date,
                     period_label=excluded.period_label, status=excluded.status,
                     summary_l1=excluded.summary_l1, context_l1=excluded.context_l1,
                     contribution_l1=excluded.contribution_l1, decisions_json=excluded.decisions_json,
                     shared_credit_l1=excluded.shared_credit_l1, outcome_l1=excluded.outcome_l1,
                     limits_json=excluded.limits_json, questions_json=excluded.questions_json,
                     tags_json=excluded.tags_json, capabilities_json=excluded.capabilities_json,
                     source_refs_json=excluded.source_refs_json, review_status=excluded.review_status,
                     importance=excluded.importance, content_sha256=excluded.content_sha256,
                     updated_at=excluded.updated_at""",
                (eid, role_id, parent_id, title.strip(), start_date.strip(), end_date.strip(), label, status.strip(),
                 summary_l1.strip(), context_l1.strip(), contribution_l1.strip(),
                 json.dumps(decisions_l, ensure_ascii=False), shared_credit_l1.strip(),
                 outcome_l1.strip(), json.dumps(limits_l, ensure_ascii=False),
                 json.dumps(questions_l, ensure_ascii=False), json.dumps(tags_l, ensure_ascii=False),
                 json.dumps(caps_l, ensure_ascii=False), json.dumps(refs), review_status,
                 int(importance), c_hash, ts),
            )
            self.conn.execute("DELETE FROM episodes_fts WHERE episode_id = ?", (eid,))
            self.conn.execute(
                "INSERT INTO episodes_fts(episode_id, title, summary_l1, decisions, outcome_l1, tags) VALUES (?,?,?,?,?,?)",
                (eid, title.strip(), f"{summary_l1} {context_l1} {contribution_l1}",
                 " ".join(decisions_l), outcome_l1.strip(), " ".join(tags_l)),
            )
            self._log("upsert_episode", {"episode_id": eid, "parent_episode_id": parent_id, "content_sha256": c_hash})
        return self.get_episode(eid)

    def get_episode(self, episode_id: str) -> dict[str, Any]:
        r = self.conn.execute("SELECT * FROM episodes WHERE id = ?", (episode_id,)).fetchone()
        if not r:
            raise KeyError(f"Unknown episode_id: {episode_id}")
        claims = self.list_claims(episode_id=r["id"])
        tiers = self._get_episode_tiers(
            r["id"], r["content_sha256"], self._limited_figures(json.loads(r["limits_json"]), claims)
        )
        artifacts = self._list_episode_artifacts(r["id"])
        has_parent_col = "parent_episode_id" in r.keys()
        parent_id = r["parent_episode_id"] if has_parent_col else None
        parent_title = ""
        if parent_id:
            prow = self.conn.execute("SELECT title FROM episodes WHERE id = ?", (parent_id,)).fetchone()
            if prow:
                parent_title = prow["title"]
        sub_stories: list[dict[str, Any]] = []
        if has_parent_col:
            child_rows = self.conn.execute(
                """SELECT id, title, period_label, status, importance, start_date, end_date
                   FROM episodes
                   WHERE parent_episode_id = ?
                   ORDER BY importance DESC, CASE WHEN start_date = '' THEN 1 ELSE 0 END, start_date DESC, title ASC""",
                (r["id"],),
            ).fetchall()
            sub_stories = [
                {
                    "id": cr["id"],
                    "title": cr["title"],
                    "period_label": cr["period_label"],
                    "status": cr["status"],
                    "importance": cr["importance"],
                    "start_date": cr["start_date"],
                    "end_date": cr["end_date"],
                }
                for cr in child_rows
            ]
        return {
            "id": r["id"],
            "role_id": r["role_id"],
            "parent_episode_id": parent_id,
            "parent_title": parent_title,
            "sub_stories": sub_stories,
            "title": r["title"],
            "start_date": r["start_date"],
            "end_date": r["end_date"],
            "period_label": r["period_label"],
            "status": r["status"],
            "summary_l1": r["summary_l1"],
            "context_l1": r["context_l1"],
            "contribution_l1": r["contribution_l1"],
            "decisions": json.loads(r["decisions_json"]),
            "shared_credit_l1": r["shared_credit_l1"],
            "outcome_l1": r["outcome_l1"],
            "limits": json.loads(r["limits_json"]),
            "questions": json.loads(r["questions_json"]),
            "tags": json.loads(r["tags_json"]),
            "capabilities": json.loads(r["capabilities_json"]),
            "source_refs": json.loads(r["source_refs_json"]),
            "review_status": r["review_status"],
            "importance": r["importance"],
            "content_sha256": r["content_sha256"],
            "updated_at": r["updated_at"],
            "tiers": tiers,
            "claims": claims,
            "artifacts": artifacts,
        }

    def list_episodes(self, *, role_id: str | None = None) -> list[dict[str, Any]]:
        if role_id:
            ep_rows = self.conn.execute(
                "SELECT * FROM episodes WHERE role_id = ? ORDER BY start_date DESC, title ASC", (role_id,)
            ).fetchall()
        else:
            ep_rows = self.conn.execute(
                "SELECT * FROM episodes ORDER BY importance DESC, CASE WHEN start_date = '' THEN 1 ELSE 0 END, start_date DESC, title ASC"
            ).fetchall()
        if not ep_rows:
            return []

        has_parent_col = "parent_episode_id" in ep_rows[0].keys()
        # Batch-load all titles & parent-child links in 1 query (needed even when filtered by role_id)
        all_titles: dict[str, str] = {}
        children_by_parent: dict[str, list[dict[str, Any]]] = {}
        if has_parent_col:
            meta_rows = self.conn.execute(
                """SELECT id, parent_episode_id, title, period_label, status, importance, start_date, end_date
                   FROM episodes
                   ORDER BY importance DESC, CASE WHEN start_date = '' THEN 1 ELSE 0 END, start_date DESC, title ASC"""
            ).fetchall()
            for mr in meta_rows:
                all_titles[mr["id"]] = mr["title"]
                pid = mr["parent_episode_id"]
                if pid:
                    children_by_parent.setdefault(pid, []).append({
                        "id": mr["id"],
                        "title": mr["title"],
                        "period_label": mr["period_label"],
                        "status": mr["status"],
                        "importance": mr["importance"],
                        "start_date": mr["start_date"],
                        "end_date": mr["end_date"],
                    })

        # Batch-load all tier projections, claims, and episode artifacts
        sha_by_ep = {r["id"]: r["content_sha256"] for r in ep_rows}
        limits_by_ep = {r["id"]: json.loads(r["limits_json"]) for r in ep_rows}
        claims_by_ep: dict[str, list[dict[str, Any]]] = {}
        for cl in self.list_claims():
            ceid = cl.get("episode_id")
            if ceid and ceid in sha_by_ep:
                claims_by_ep.setdefault(ceid, []).append(cl)

        tiers_by_ep: dict[str, dict[str, dict[str, Any]]] = {}
        for tr in self.conn.execute("SELECT * FROM tier_projections").fetchall():
            eid = tr["episode_id"]
            if eid not in sha_by_ep:
                continue
            tiers_by_ep.setdefault(eid, {})[tr["tier"]] = self._tier_view(
                tr, sha_by_ep[eid], self._limited_figures(limits_by_ep[eid], claims_by_ep.get(eid, []))
            )

        arts_by_ep: dict[str, list[dict[str, Any]]] = {}
        for ar in self.conn.execute(
            """SELECT ea.id, ea.episode_id, ea.artifact_sha256, ea.title, ea.caption,
                      ea.share_l2, ea.share_l3, a.media_type, a.size_bytes
               FROM episode_artifacts ea
               JOIN artifacts a ON a.sha256 = ea.artifact_sha256
               ORDER BY ea.created_at ASC"""
        ).fetchall():
            aeid = ar["episode_id"]
            if aeid not in sha_by_ep:
                continue
            arts_by_ep.setdefault(aeid, []).append({
                "id": ar["id"],
                "sha256": ar["artifact_sha256"],
                "media_type": ar["media_type"],
                "size_bytes": ar["size_bytes"],
                "title": ar["title"],
                "caption": ar["caption"],
                "share_l2": bool(ar["share_l2"]),
                "share_l3": bool(ar["share_l3"]),
            })

        out: list[dict[str, Any]] = []
        for r in ep_rows:
            eid = r["id"]
            parent_id = r["parent_episode_id"] if has_parent_col else None
            out.append({
                "id": eid,
                "role_id": r["role_id"],
                "parent_episode_id": parent_id,
                "parent_title": all_titles.get(parent_id, "") if parent_id else "",
                "sub_stories": children_by_parent.get(eid, []),
                "title": r["title"],
                "start_date": r["start_date"],
                "end_date": r["end_date"],
                "period_label": r["period_label"],
                "status": r["status"],
                "summary_l1": r["summary_l1"],
                "context_l1": r["context_l1"],
                "contribution_l1": r["contribution_l1"],
                "decisions": json.loads(r["decisions_json"]),
                "shared_credit_l1": r["shared_credit_l1"],
                "outcome_l1": r["outcome_l1"],
                "limits": json.loads(r["limits_json"]),
                "questions": json.loads(r["questions_json"]),
                "tags": json.loads(r["tags_json"]),
                "capabilities": json.loads(r["capabilities_json"]),
                "source_refs": json.loads(r["source_refs_json"]),
                "review_status": r["review_status"],
                "importance": r["importance"],
                "content_sha256": r["content_sha256"],
                "updated_at": r["updated_at"],
                "tiers": tiers_by_ep.get(eid, {}),
                "claims": claims_by_ep.get(eid, []),
                "artifacts": arts_by_ep.get(eid, []),
            })
        return out

    def upsert_claim(
        self,
        *,
        claim_id: str | None = None,
        statement: str,
        episode_id: str | None = None,
        kind: str = "fact",
        status: str = "candidate",
        actor: str = "",
        action_state: str = "unknown",
        rationale: str = "",
        next_question: str = "",
        evidence_quotes: list[dict[str, str]] | None = None,
        counter_quotes: list[dict[str, str]] | None = None,
        relations: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        if kind not in VALID_CLAIM_KINDS:
            raise ValueError(f"Invalid claim kind: {kind}")
        if status not in VALID_CLAIM_STATUS:
            raise ValueError(f"Invalid claim status: {status}")
        if episode_id and not self.conn.execute("SELECT 1 FROM episodes WHERE id = ?", (episode_id,)).fetchone():
            raise KeyError(f"Unknown episode_id: {episode_id}")
        cid = claim_id or slugify(f"claim-{statement[:48]}", "claim")
        anchors = [self.anchor_quote(q["source_id"], q["quote"]) for q in (evidence_quotes or [])]
        counter_anchors = [self.anchor_quote(q["source_id"], q["quote"]) for q in (counter_quotes or [])]
        ts = now_iso()

        with self.conn:
            self.conn.execute(
                """INSERT INTO claims(
                     id, episode_id, statement, kind, status, actor, action_state,
                     rationale, next_question, anchors_json, counter_anchors_json, updated_at
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     episode_id=excluded.episode_id, statement=excluded.statement,
                     kind=excluded.kind, status=excluded.status, actor=excluded.actor,
                     action_state=excluded.action_state, rationale=excluded.rationale,
                     next_question=excluded.next_question, anchors_json=excluded.anchors_json,
                     counter_anchors_json=excluded.counter_anchors_json, updated_at=excluded.updated_at""",
                (cid, episode_id, statement.strip(), kind, status, actor.strip(), action_state.strip(),
                 rationale.strip(), next_question.strip(),
                 json.dumps(anchors, ensure_ascii=False),
                 json.dumps(counter_anchors, ensure_ascii=False), ts),
            )
            if relations is not None:
                self.conn.execute("DELETE FROM claim_relations WHERE from_claim_id = ?", (cid,))
                for rel in relations:
                    rtype = rel["type"]
                    if rtype not in VALID_RELATIONS:
                        raise ValueError(f"Invalid relation type: {rtype}")
                    self.conn.execute(
                        "INSERT OR IGNORE INTO claim_relations(from_claim_id, to_claim_id, relation_type) VALUES (?,?,?)",
                        (cid, rel["claim_id"], rtype),
                    )
            self._log("upsert_claim", {"claim_id": cid, "kind": kind, "status": status})
        return self.get_claim(cid)

    def get_claim(self, claim_id: str) -> dict[str, Any]:
        r = self.conn.execute("SELECT * FROM claims WHERE id = ?", (claim_id,)).fetchone()
        if not r:
            raise KeyError(f"Unknown claim_id: {claim_id}")
        rels = [
            {"claim_id": x["to_claim_id"], "type": x["relation_type"]}
            for x in self.conn.execute("SELECT to_claim_id, relation_type FROM claim_relations WHERE from_claim_id = ?", (claim_id,))
        ]
        return {
            "id": r["id"],
            "episode_id": r["episode_id"],
            "statement": r["statement"],
            "kind": r["kind"],
            "status": r["status"],
            "actor": r["actor"],
            "action_state": r["action_state"],
            "rationale": r["rationale"],
            "next_question": r["next_question"],
            "anchors": json.loads(r["anchors_json"]),
            "counter_anchors": json.loads(r["counter_anchors_json"]),
            "relations": rels,
            "updated_at": r["updated_at"],
        }

    def list_claims(self, *, episode_id: str | None = None) -> list[dict[str, Any]]:
        if episode_id is not None:
            rows = self.conn.execute("SELECT * FROM claims WHERE episode_id = ? ORDER BY id", (episode_id,)).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM claims ORDER BY id").fetchall()
        if not rows:
            return []
        rels_by_claim: dict[str, list[dict[str, str]]] = {}
        for x in self.conn.execute("SELECT from_claim_id, to_claim_id, relation_type FROM claim_relations").fetchall():
            rels_by_claim.setdefault(x["from_claim_id"], []).append({
                "claim_id": x["to_claim_id"],
                "type": x["relation_type"],
            })
        return [
            {
                "id": r["id"],
                "episode_id": r["episode_id"],
                "statement": r["statement"],
                "kind": r["kind"],
                "status": r["status"],
                "actor": r["actor"],
                "action_state": r["action_state"],
                "rationale": r["rationale"],
                "next_question": r["next_question"],
                "anchors": json.loads(r["anchors_json"]),
                "counter_anchors": json.loads(r["counter_anchors_json"]),
                "relations": rels_by_claim.get(r["id"], []),
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    # ── Layer 2 & 3: Sensitivity Registry, Entity Suggester & Leak Scanner ───

    def add_sensitive_term(
        self,
        term: str,
        *,
        replacement: str = "[redacted]",
        category: str = "other",
        case_sensitive: bool = False,
        notes: str = "",
    ) -> dict[str, Any]:
        term = term.strip()
        if not term:
            raise ValueError("Sensitive term cannot be empty")
        if category not in VALID_SENSITIVITY_CATEGORIES:
            category = "other"
        ts = now_iso()
        with self.conn:
            self.conn.execute(
                """INSERT INTO sensitive_terms(term, replacement, category, case_sensitive, notes, created_at)
                   VALUES (?,?,?,?,?,?)
                   ON CONFLICT(term) DO UPDATE SET
                     replacement=excluded.replacement, category=excluded.category,
                     case_sensitive=excluded.case_sensitive, notes=excluded.notes""",
                (term, replacement.strip() or "[redacted]", category, int(bool(case_sensitive)), notes.strip(), ts),
            )
            self._log("add_sensitive_term", {"category": category})
        self._sensitive_epoch += 1
        self._sensitive_cache = None
        row = self.conn.execute("SELECT * FROM sensitive_terms WHERE term = ?", (term,)).fetchone()
        return dict(row)

    def remove_sensitive_term(self, term_or_id: str | int) -> bool:
        with self.conn:
            if isinstance(term_or_id, int) or str(term_or_id).isdigit():
                cur = self.conn.execute("DELETE FROM sensitive_terms WHERE id = ?", (int(term_or_id),))
            else:
                cur = self.conn.execute("DELETE FROM sensitive_terms WHERE term = ?", (str(term_or_id),))
        self._sensitive_epoch += 1
        self._sensitive_cache = None
        return cur.rowcount > 0

    def list_sensitive_terms(self) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM sensitive_terms ORDER BY length(term) DESC, term ASC").fetchall()
        return [
            {
                "id": r["id"],
                "term": r["term"],
                "replacement": r["replacement"],
                "category": r["category"],
                "case_sensitive": bool(r["case_sensitive"]),
                "notes": r["notes"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def suggest_sensitive_terms(
        self,
        *,
        limit: int = 30,
        _episodes: list[dict[str, Any]] | None = None,
        _sensitive_terms: list[dict[str, Any]] | None = None,
        _person: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Scan L1 episodes for unregistered proper nouns, currency figures, and confidential candidates."""
        existing = {t["term"].lower() for t in (_sensitive_terms if _sensitive_terms is not None else self.list_sensitive_terms())}
        person_name = ((_person if _person is not None else self.get_person()).get("name") or "").strip().lower()
        name_parts = set(person_name.split())

        candidates: Counter[tuple[str, str]] = Counter()
        episodes_seen: dict[str, set[str]] = {}
        lowercase_words: set[str] = set()

        currency_re = re.compile(r"(?:[$£€]\s?\d[\d,]*(?:\.\d+)?(?:\s?[kKmMbB])?)")
        # [ \t]+ rather than \s+: a suggested phrase must not span a line break
        multi_proper_re = re.compile(r"\b([A-Z][a-zA-Z0-9]+(?:[ \t]+[A-Z][a-zA-Z0-9]+){1,2})\b")
        mid_proper_re = re.compile(r"(?<=[a-z,;(\s]\s)([A-Z][a-zA-Z0-9]{2,}(?:-[A-Z][a-zA-Z0-9]+)?)")
        handle_re = re.compile(r"(?:@[a-zA-Z0-9_]{3,}|#[a-z][a-z0-9_-]{2,})")

        episodes = _episodes if _episodes is not None else self.list_episodes()
        for ep in episodes:
            blob = "\n".join([
                ep["title"], ep["summary_l1"], ep["context_l1"], ep["contribution_l1"],
                ep["shared_credit_l1"], ep["outcome_l1"], *ep["decisions"], *ep["limits"],
            ])
            lowercase_words.update(re.findall(r"\b[a-z]{3,}\b", blob))

        for ep in episodes:
            eid = ep["id"]
            text = "\n".join([
                ep["title"], ep["summary_l1"], ep["context_l1"], ep["contribution_l1"],
                ep["shared_credit_l1"], ep["outcome_l1"], *ep["decisions"], *ep["limits"],
            ])
            for m in currency_re.findall(text):
                term = m.strip()
                if term.lower() not in existing:
                    candidates[(term, "metric")] += 1
                    episodes_seen.setdefault(term, set()).add(eid)
            for m in handle_re.findall(text):
                term = m.strip()
                if term.lower() not in existing:
                    candidates[(term, "internal_id")] += 1
                    episodes_seen.setdefault(term, set()).add(eid)
            for m in multi_proper_re.findall(text):
                words = m.split()
                if all(w in COMMON_CAP_WORDS or w.lower() in lowercase_words for w in words):
                    continue
                if m.lower() == person_name or m.lower() in existing:
                    continue
                candidates[(m, "customer")] += 1
                episodes_seen.setdefault(m, set()).add(eid)
            for m in mid_proper_re.findall(text):
                if m in COMMON_CAP_WORDS or m.lower() in lowercase_words or m.lower() in name_parts or m.lower() in existing:
                    continue
                candidates[(m, "customer")] += 1
                episodes_seen.setdefault(m, set()).add(eid)

        default_repl = {
            "metric": "an undisclosed figure",
            "internal_id": "[internal reference]",
            "customer": "a partner organization",
            "person": "a colleague",
        }
        ranked = sorted(
            candidates.items(),
            key=lambda kv: (len(episodes_seen.get(kv[0][0], set())), kv[1], len(kv[0][0])),
            reverse=True,
        )
        out: list[dict[str, Any]] = []
        seen_lower: set[str] = set()
        for (term, cat), count in ranked:
            if term.lower() in seen_lower:
                continue
            seen_lower.add(term.lower())
            eps = sorted(episodes_seen.get(term, set()))
            out.append({
                "term": term,
                "category": cat,
                "suggested_replacement": default_repl.get(cat, "[redacted]"),
                "occurrences": count,
                "episode_count": len(eps),
                "episodes": eps[:6],
            })
            if len(out) >= limit:
                break
        return out

    def _get_compiled_sensitive_terms(
        self,
    ) -> tuple[
        list[dict[str, Any]],
        list[tuple[dict[str, Any], re.Pattern[str], str, bool, bool]],
    ]:
        dv = int(self.conn.execute("PRAGMA data_version").fetchone()[0])
        if self._sensitive_cache and self._sensitive_cache[0] == dv and self._sensitive_cache[1] == self._sensitive_epoch:
            _, _, terms, compiled = self._sensitive_cache
            return terms, compiled

        terms = self.list_sensitive_terms()
        compiled: list[tuple[dict[str, Any], re.Pattern[str], str, bool, bool]] = []
        for item in terms:
            raw_term = item["term"]
            escaped = re.escape(raw_term)
            prefix = r"\b" if re.match(r"^\w", raw_term) else ""
            suffix = r"\b" if re.search(r"\w$", raw_term) else ""
            raw_pat = f"{prefix}{escaped}{suffix}"
            is_cs = bool(item["case_sensitive"])
            flags = 0 if is_cs else re.IGNORECASE
            is_ascii = raw_term.isascii()
            needle = raw_term if is_cs else raw_term.lower()
            compiled.append((item, re.compile(raw_pat, flags), needle, is_cs, is_ascii))
        self._sensitive_cache = (dv, self._sensitive_epoch, terms, compiled)
        return terms, compiled

    def scan_leaks(self, text: str, *, include_heuristics: bool = True) -> list[dict[str, Any]]:
        findings: list[dict[str, Any]] = []
        if not text:
            return findings
        _, compiled = self._get_compiled_sensitive_terms()
        if compiled:
            low = text.lower()
            for item, pat, needle, is_cs, is_ascii in compiled:
                # C-speed literal pre-filter avoids running 180+ regexes when term is absent
                if is_cs:
                    if needle not in text:
                        continue
                elif is_ascii:
                    if needle not in low:
                        continue
                for m in pat.finditer(text):
                    findings.append({
                        "kind": "sensitive_term",
                        "category": item["category"],
                        "matched": m.group(0),
                        "term": item["term"],
                        "suggested_replacement": item["replacement"],
                        "start": m.start(),
                        "end": m.end(),
                    })
        if include_heuristics:
            for name, pat in BUILTIN_LEAK_PATTERNS:
                if name == "email_address" and "@" not in text:
                    continue
                if name == "slack_channel_ref" and "#" not in text:
                    continue
                for m in pat.finditer(text):
                    findings.append({
                        "kind": "heuristic",
                        "category": name,
                        "matched": m.group(0).strip(),
                        "term": name,
                        "suggested_replacement": f"[remove {name}]",
                        "start": m.start(),
                        "end": m.end(),
                    })
        return findings

    def draft_sanitized_projection(self, episode_id: str, tier: str = "L2") -> dict[str, Any]:
        if tier not in SHAREABLE_TIERS:
            raise ValueError("Sanitized drafts are for L2 or L3")
        ep = self.get_episode(episode_id)
        terms = self.list_sensitive_terms()

        def scrub(text: str) -> str:
            out = text
            for item in terms:
                flags = 0 if item["case_sensitive"] else re.IGNORECASE
                escaped = re.escape(item["term"])
                prefix = r"\b" if re.match(r"^\w", item["term"]) else ""
                suffix = r"\b" if re.search(r"\w$", item["term"]) else ""
                out = re.sub(f"{prefix}{escaped}{suffix}", item["replacement"], out, flags=flags)
            return out

        public_links = []
        for sid in ep["source_refs"]:
            try:
                src = self.get_source(sid)
                if src["url"].startswith("https://") and src["sensitivity"] in ("L2", "L3"):
                    public_links.append({"label": src["title"], "url": src["url"]})
            except KeyError:
                pass

        summary = scrub(ep["summary_l1"])
        sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", summary) if s.strip()]
        if tier == "L3" and len(summary) > 260:
            summary = " ".join(sents[:2])
        scan_draft = sents[0] if sents else summary
        scan_words = scan_draft.split()
        if len(scan_words) > 40:
            scan_draft = " ".join(scan_words[:40]).rstrip(",;:-") + "."

        title, outcome = scrub(ep["title"]), scrub(ep["outcome_l1"])
        decisions = [scrub(d) for d in ep["decisions"]] if tier == "L2" else []
        credit = scrub(ep["shared_credit_l1"]) if tier == "L2" else ""
        # Carry over only the limits on a figure this version uses. The rest stay private.
        used = _figures("\n".join([title, scan_draft, summary, outcome, credit, *decisions]))
        limits = " ".join(scrub(limit) for limit in ep["limits"] if used & _figures(limit))
        return {
            "episode_id": episode_id,
            "tier": tier,
            "title": title,
            "scan_line": scan_draft,
            "summary": summary,
            "decisions": decisions,
            "outcome": outcome,
            "shared_credit": credit,
            "limits": limits,
            "public_links": public_links,
            "remaining_leaks": self.scan_leaks(f"{title}\n{scan_draft}\n{summary}\n{outcome}\n{limits}"),
        }

    def set_tier_projection(
        self,
        *,
        episode_id: str,
        tier: str,
        title: str,
        summary: str,
        scan_line: str = "",
        decisions: list[str] | None = None,
        outcome: str = "",
        shared_credit: str = "",
        limits: str = "",
        public_links: list[dict[str, str]] | None = None,
        approved: bool = False,
        allow_leaks: bool = False,
    ) -> dict[str, Any]:
        if tier not in SHAREABLE_TIERS:
            raise ValueError(f"Tier must be L2 or L3, got {tier}")
        self._ensure_tier_projection_columns()
        ep = self.get_episode(episode_id)
        decisions_l = [d.strip() for d in (decisions or []) if d.strip()]
        links_l = public_links or []
        limits = limits.strip()
        if limits.lower().rstrip(".") == NO_LIMITS:
            limits = NO_LIMITS
        combined = "\n".join([title, scan_line, summary, outcome, shared_credit, limits, *decisions_l,
                              *(f"{l.get('label','')} {l.get('url','')}" for l in links_l)])
        leaks = self.scan_leaks(combined)
        if leaks and not allow_leaks:
            matched = sorted({f["matched"] for f in leaks})
            raise ValueError(
                f"Blocked saving {tier} projection for '{episode_id}': detected confidential/sensitive leaks: {matched}"
            )
        ts = now_iso()
        with self.conn:
            self.conn.execute(
                """INSERT INTO tier_projections(
                     episode_id, tier, title, scan_line, summary, decisions_json, outcome,
                     shared_credit, limits, public_links_json, approved, derived_from_sha256, updated_at
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(episode_id, tier) DO UPDATE SET
                     title=excluded.title, scan_line=excluded.scan_line, summary=excluded.summary,
                     decisions_json=excluded.decisions_json, outcome=excluded.outcome,
                     shared_credit=excluded.shared_credit, limits=excluded.limits,
                     public_links_json=excluded.public_links_json,
                     approved=excluded.approved, derived_from_sha256=excluded.derived_from_sha256,
                     updated_at=excluded.updated_at""",
                (episode_id, tier, title.strip(), scan_line.strip(), summary.strip(),
                 json.dumps(decisions_l, ensure_ascii=False), outcome.strip(),
                 shared_credit.strip(), limits, json.dumps(links_l, ensure_ascii=False),
                 int(bool(approved)), ep["content_sha256"], ts),
            )
            self._log("set_tier_projection", {"episode_id": episode_id, "tier": tier, "approved": approved})
        return self._get_episode_tiers(
            episode_id, ep["content_sha256"], self._limited_figures(ep["limits"], ep["claims"])
        )[tier]

    @staticmethod
    def _limited_figures(limits: list[str], claims: list[dict[str, Any]]) -> set[str]:
        """Figures the private record qualifies, disputes or withdraws."""
        held = [c["statement"] for c in claims if c["status"] in LIMITED_CLAIM_STATUSES]
        return _figures("\n".join([*limits, *held]))

    def _tier_view(self, row: sqlite3.Row, current_sha: str, limited: set[str]) -> dict[str, Any]:
        """One saved L2/L3 version. Older read-only vaults may lack the newer columns."""
        keys = set(row.keys())
        scan_line = row["scan_line"] if "scan_line" in keys else ""
        limits = row["limits"] if "limits" in keys else ""
        decisions = json.loads(row["decisions_json"])
        told = "\n".join([row["title"], scan_line, row["summary"], row["outcome"]])
        prose = "\n".join([told, row["shared_credit"], *decisions])
        exported = prose if row["tier"] == "L2" else told  # The public version leaves out decisions and credit.
        return {
            "episode_id": row["episode_id"],
            "tier": row["tier"],
            "title": row["title"],
            "scan_line": scan_line,
            "summary": row["summary"],
            "decisions": decisions,
            "outcome": row["outcome"],
            "shared_credit": row["shared_credit"],
            "limits": limits,
            # Figures used here that the private record qualifies, while no limit has been written.
            "unstated_limits": [] if limits else sorted(_figures(exported) & limited),
            "public_links": json.loads(row["public_links_json"]),
            "approved": bool(row["approved"]),
            "derived_from_sha256": row["derived_from_sha256"],
            "stale": row["derived_from_sha256"] != current_sha,
            "leaks": self.scan_leaks(f"{prose}\n{limits}"),
            "updated_at": row["updated_at"],
        }

    def _get_episode_tiers(self, episode_id: str, current_sha: str, limited: set[str]) -> dict[str, dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM tier_projections WHERE episode_id = ?", (episode_id,)
        ).fetchall()
        return {r["tier"]: self._tier_view(r, current_sha, limited) for r in rows}

    def audit_tier_leaks(
        self,
        tier: str = "L2",
        *,
        _person: dict[str, Any] | None = None,
        _episodes: list[dict[str, Any]] | None = None,
        _roles: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if tier not in SHAREABLE_TIERS:
            raise ValueError("Leak audit applies to L2 or L3")
        person = _person if _person is not None else self.get_person()
        overview_key = "overview_l2" if tier == "L2" else "overview_l3"
        overview_leaks = self.scan_leaks(person.get(overview_key, ""))
        episode_issues = []
        missing_projections = []
        stale_projections = []
        episodes = _episodes if _episodes is not None else self.list_episodes()
        for ep in episodes:
            proj = ep["tiers"].get(tier)
            if not proj:
                missing_projections.append(ep["id"])
                continue
            if proj["stale"]:
                stale_projections.append(ep["id"])
            if proj["leaks"]:
                episode_issues.append({"episode_id": ep["id"], "leaks": proj["leaks"]})
        role_issues = []
        if tier == "L2":
            roles = _roles if _roles is not None else self.list_roles()
            for r in roles:
                blob = "\n".join([r.get("scope_l2") or "", *(r.get("portfolio_stats") or [])]).strip()
                if blob and (r_leaks := self.scan_leaks(blob)):
                    role_issues.append({"role_id": r["id"], "leaks": r_leaks})
        return {
            "tier": tier,
            "clean": not overview_leaks and not episode_issues and not role_issues,
            "overview_leaks": overview_leaks,
            "episode_leaks": episode_issues,
            "role_leaks": role_issues,
            "stale_projections": stale_projections,
            "missing_projections": missing_projections,
        }

    # ── Dynamic Timeline & Status Briefing ───────────────────────────────────

    def get_timeline(
        self,
        *,
        _roles: list[dict[str, Any]] | None = None,
        _episodes: list[dict[str, Any]] | None = None,
        _sources: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        roles_by_id = {r["id"]: r for r in (_roles if _roles is not None else self.list_roles())}

        for r in roles_by_id.values():
            events.append({
                "kind": "role",
                "id": r["id"],
                "sort_date": r["start_date"] or "0000",
                "period": r["period_label"] or r["start_date"] or "Undated",
                "title": f"{r['title']} — {r['organization']}" if r["organization"] else r["title"],
                "summary": r["summary_l1"],
                "current": r["is_current"],
            })

        for ep in (_episodes if _episodes is not None else self.list_episodes()):
            role = roles_by_id.get(ep["role_id"] or "")
            events.append({
                "kind": "episode",
                "id": ep["id"],
                "role_id": ep["role_id"],
                "role_label": f"{role['title']} @ {role['organization']}" if role else "",
                "sort_date": ep["start_date"] or (role["start_date"] if role else "0000"),
                "period": ep["period_label"] or ep["start_date"] or "Undated",
                "status": ep["status"],
                "title": ep["title"],
                "summary": ep["summary_l1"],
                "tags": ep["tags"],
                "tiers_available": sorted(ep["tiers"].keys()),
                "source_count": len(ep["source_refs"]),
                "artifact_count": len(ep["artifacts"]),
            })

        inventory = _sources if _sources is not None else self.source_inventory()
        unlinked = (s for s in inventory if not s["linked"] and not s["reviewed"])
        for s in islice(unlinked, 200):
            events.append({
                "kind": "unlinked_source",
                "id": s["id"],
                "channel": s["channel"],
                "sort_date": s["event_date"] or s["captured_at"][:10],
                "period": s["event_date"] or f"Captured {s['captured_at'][:10]}",
                "title": s["title"],
                "summary": s["preview"],
            })

        events.sort(key=lambda e: (e["sort_date"], e["kind"]), reverse=True)
        return events

    def link_sources_to_episode(self, episode_id: str, source_ids: list[str]) -> dict[str, Any]:
        """Attach one or more L0 vault sources to an existing L1 episode."""
        ep = self.get_episode(episode_id)
        merged = list(dict.fromkeys([*ep["source_refs"], *source_ids]))
        return self.upsert_episode(
            episode_id=ep["id"],
            role_id=ep["role_id"],
            parent_episode_id=ep["parent_episode_id"],
            title=ep["title"],
            summary_l1=ep["summary_l1"],
            start_date=ep["start_date"],
            end_date=ep["end_date"],
            period_label=ep["period_label"],
            status=ep["status"],
            context_l1=ep["context_l1"],
            contribution_l1=ep["contribution_l1"],
            decisions=ep["decisions"],
            shared_credit_l1=ep["shared_credit_l1"],
            outcome_l1=ep["outcome_l1"],
            limits=ep["limits"],
            questions=ep["questions"],
            tags=ep["tags"],
            capabilities=ep["capabilities"],
            source_refs=merged,
            review_status=ep["review_status"],
            importance=ep["importance"],
        )

    def get_knowledge_graph(self, *, _episodes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """Aggregate capabilities, tools, recurring themes, and decision patterns across episodes."""
        episodes = _episodes if _episodes is not None else self.list_episodes()
        cap_map: dict[str, dict[str, Any]] = {}
        tag_map: dict[str, list[dict[str, str]]] = {}
        decisions_index: list[dict[str, Any]] = []

        for ep in episodes:
            for cap in ep.get("capabilities") or []:
                if isinstance(cap, str):
                    cap_obj: dict[str, Any] = {"name": cap}
                elif isinstance(cap, dict):
                    cap_obj = cap
                else:
                    continue
                name = (cap_obj.get("name") or "").strip()
                if not name:
                    continue
                key = name.lower()
                entry = cap_map.setdefault(key, {
                    "name": name,
                    "kind": cap_obj.get("kind", "practice"),
                    "episodes": [],
                    "applications": [],
                })
                entry["episodes"].append({"id": ep["id"], "title": ep["title"], "period": ep["period_label"]})
                if cap_obj.get("application"):
                    entry["applications"].append(cap_obj["application"])
            for tag in ep.get("tags") or []:
                tag_map.setdefault(tag, []).append({"id": ep["id"], "title": ep["title"], "period": ep["period_label"]})
            for d in ep.get("decisions") or []:
                decisions_index.append({
                    "episode_id": ep["id"],
                    "episode_title": ep["title"],
                    "period": ep["period_label"],
                    "decision": d,
                })

        capabilities = sorted(cap_map.values(), key=lambda x: (-len(x["episodes"]), x["name"].lower()))
        themes = [
            {"tag": tag, "count": len(eps), "episodes": eps}
            for tag, eps in sorted(tag_map.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        ]
        return {
            "capabilities": capabilities,
            "themes": themes,
            "decisions": decisions_index,
            "totals": {
                "capabilities": len(capabilities),
                "themes": len(themes),
                "decisions": len(decisions_index),
            },
        }

    def triage_unlinked_sources(self, *, limit: int = 80, cursor: str | None = None) -> dict[str, Any]:
        sources, next_cursor = self.inbox_page(limit, cursor)
        matcher = triage.StoryMatcher(self.list_episodes())
        matches = {s["id"]: match for s in sources if (match := matcher.match(s))}
        return {"method": "lexical_triage", **triage.group_page(sources, matches, next_cursor)}

    def get_status(
        self,
        *,
        _person: dict[str, Any] | None = None,
        _sources: list[dict[str, Any]] | None = None,
        _episodes: list[dict[str, Any]] | None = None,
        _roles: list[dict[str, Any]] | None = None,
        _claims: list[dict[str, Any]] | None = None,
        _sensitive_terms: list[dict[str, Any]] | None = None,
        _l2_audit: dict[str, Any] | None = None,
        _l3_audit: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        person = _person if _person is not None else self.get_person()
        sources = _sources if _sources is not None else list(self.source_inventory(previews=False))
        unlinked = [s for s in sources if not s["linked"] and not s.get("reviewed")]
        episodes = _episodes if _episodes is not None else self.list_episodes()
        roles = _roles if _roles is not None else self.list_roles()
        claims = _claims if _claims is not None else self.list_claims()
        artifact_count = self.conn.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0]
        contradictions = [
            c for c in claims
            if c["status"] in ("disputed", "rejected")
            or any(r["type"] == "contradicts" for r in c["relations"])
        ]
        open_questions = [
            {"episode_id": ep["id"], "question": q}
            for ep in episodes for q in ep["questions"]
        ]
        by_channel: dict[str, int] = {}
        for s in sources:
            by_channel[s["channel"]] = by_channel.get(s["channel"], 0) + 1

        l2_audit = _l2_audit if _l2_audit is not None else self.audit_tier_leaks("L2", _person=person, _episodes=episodes, _roles=roles)
        l3_audit = _l3_audit if _l3_audit is not None else self.audit_tier_leaks("L3", _person=person, _episodes=episodes, _roles=roles)
        sensitive_count = len(_sensitive_terms) if _sensitive_terms is not None else len(self.list_sensitive_terms())

        return {
            "schema": "career-vault/v2",
            "database": str(self.path),
            "person": {
                "name": person["name"],
                "headline": person["headline"],
                "goal": person["goal"],
            },
            "counts": {
                "sources": len(sources),
                "unlinked_sources": len(unlinked),
                "pending_sources": sum(s["needs_review"] for s in sources),
                "roles": len(roles),
                "episodes": len(episodes),
                "artifacts": artifact_count,
                "claims": len(claims),
                "contradictions": len(contradictions),
                "sensitive_terms": sensitive_count,
                "open_questions": len(open_questions),
            },
            "channels": by_channel,
            "unlinked_inbox": [{"id": s["id"], "channel": s["channel"], "title": s["title"], "event_date": s["event_date"]} for s in unlinked[:20]],
            "open_questions": open_questions[:20],
            "granularity": {
                "L2": {
                    "ready": len(episodes) - len(l2_audit["missing_projections"]),
                    "total": len(episodes),
                    "stale": l2_audit["stale_projections"],
                    "leaks": len(l2_audit["episode_leaks"]) + len(l2_audit["overview_leaks"]),
                },
                "L3": {
                    "ready": len(episodes) - len(l3_audit["missing_projections"]),
                    "total": len(episodes),
                    "stale": l3_audit["stale_projections"],
                    "leaks": len(l3_audit["episode_leaks"]) + len(l3_audit["overview_leaks"]),
                },
            },
        }

    # ── Channel & MCP Scan Ledger ────────────────────────────────────────────

    def _ensure_channel_scans_table(self) -> None:
        if self.readonly:
            return
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS channel_scans (
                channel TEXT PRIMARY KEY,
                label TEXT NOT NULL DEFAULT '',
                access_method TEXT NOT NULL DEFAULT 'mcp',
                status TEXT NOT NULL DEFAULT 'declared',
                date_range_covered TEXT NOT NULL DEFAULT '',
                queries_run_json TEXT NOT NULL DEFAULT '[]',
                items_ingested INTEGER NOT NULL DEFAULT 0,
                remaining_notes TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            )"""
        )

    def upsert_channel_scan(
        self, *, channel: str, label: str = "", access_method: str | None = None,
        status: str | None = None, date_range_covered: str = "", queries_run: list[str] | None = None,
        items_ingested: int | None = None, remaining_notes: str | None = None,
        window: str = "", window_state: str = "", resume: str = "",
    ) -> dict[str, Any]:
        """Save a channel and, optionally, one independent page checkpoint atomically."""
        if self.readonly:
            raise PermissionError("Cannot update channel_scans on a read-only vault")
        ch = channel.strip().lower()
        if not ch:
            raise ValueError("channel is required")
        if status is not None and status not in ("declared", "scanning", "scanned", "skipped"):
            raise ValueError("Invalid scan status")
        if access_method is not None and access_method not in ("mcp", "connector", "export", "manual"):
            raise ValueError("Invalid access method")
        if window or window_state or resume:
            if not re.fullmatch(r"(?:19|20)\d{2}|undated", window):
                raise ValueError("window must be a four-digit year or undated")
            if window_state not in ("more", "blocked", "exhausted"):
                raise ValueError("window_state must be more, blocked or exhausted")
            if (window_state != "exhausted") != bool(resume.strip()):
                raise ValueError("Supply resume only for an unfinished or blocked window")
        self._ensure_channel_scans_table()
        with self.conn:
            self.conn.execute(
                "INSERT OR IGNORE INTO channel_scans(channel, label, updated_at) VALUES (?,?,?)",
                (ch, label.strip() or ch.title(), now_iso()),
            )
            prev = self.conn.execute("SELECT * FROM channel_scans WHERE channel=?", (ch,)).fetchone()
            queries = json.loads(prev["queries_run_json"])
            queries.extend(q.strip() for q in (queries_run or []) if q.strip())
            if window:
                self.conn.execute(
                    """INSERT INTO scan_windows(channel, window, state, resume) VALUES (?,?,?,?)
                       ON CONFLICT(channel, window) DO UPDATE SET state=excluded.state, resume=excluded.resume""",
                    (ch, window, window_state, resume.strip()),
                )
            status = status or ("scanning" if window else prev["status"])
            if status == "scanned" and self.conn.execute(
                "SELECT 1 FROM scan_windows WHERE channel=? AND state!='exhausted'", (ch,)
            ).fetchone():
                status = "scanning"
            if items_ingested is None:
                items_ingested = self.conn.execute("SELECT COUNT(*) FROM sources WHERE channel=?", (ch,)).fetchone()[0]
            self.conn.execute(
                """UPDATE channel_scans SET label=?, access_method=?, status=?, date_range_covered=?,
                   queries_run_json=?, items_ingested=?, remaining_notes=?, updated_at=? WHERE channel=?""",
                (label.strip() or prev["label"], access_method or prev["access_method"], status,
                 date_range_covered.strip() or prev["date_range_covered"],
                 json.dumps(list(dict.fromkeys(queries)), ensure_ascii=False), int(items_ingested),
                 prev["remaining_notes"] if remaining_notes is None else remaining_notes.strip(), now_iso(), ch),
            )
            self._log("upsert_channel_scan", {"channel": ch, "status": status, "items_ingested": items_ingested})
        return next(c for c in self.list_channel_scans() if c["channel"] == ch)

    def list_channel_scans(self) -> list[dict[str, Any]]:
        has_tbl = self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='channel_scans'"
        ).fetchone()
        if not has_tbl:
            return []
        counts = {
            r["channel"]: int(r["n"])
            for r in self.conn.execute("SELECT channel, COUNT(*) AS n FROM sources GROUP BY channel")
        }
        windows: dict[str, list[dict[str, str]]] = {}
        if self._has_table("scan_windows"):
            for row in self.conn.execute("SELECT * FROM scan_windows ORDER BY channel, window"):
                windows.setdefault(row["channel"], []).append({
                    "window": row["window"], "state": row["state"], "resume": row["resume"],
                })
        rows = self.conn.execute("SELECT * FROM channel_scans ORDER BY status ASC, channel ASC").fetchall()
        out = []
        for r in rows:
            out.append({
                "channel": r["channel"],
                "label": r["label"] or r["channel"].title(),
                "access_method": r["access_method"],
                "status": r["status"],
                "date_range_covered": r["date_range_covered"],
                "queries_run": json.loads(r["queries_run_json"]),
                "items_ingested": max(int(r["items_ingested"]), counts.get(r["channel"], 0)),
                "remaining_notes": r["remaining_notes"],
                "windows": windows.get(r["channel"], []),
                "updated_at": r["updated_at"],
            })
        return out

    # ── Narratives: themes and timeline chapters across stories ──────────────

    NARRATIVE_KINDS = ("theme", "period", "era", "telling", "signal", "arc")

    def _has_narratives_table(self) -> bool:
        return bool(self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='narratives'"
        ).fetchone())

    def _ensure_narratives_table(self) -> None:
        """Vaults made before narratives existed get the table on first write."""
        if self.readonly:
            return
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS narratives (
                id TEXT PRIMARY KEY,
                kind TEXT NOT NULL DEFAULT 'theme',
                title TEXT NOT NULL,
                audience TEXT NOT NULL DEFAULT '',
                period_label TEXT NOT NULL DEFAULT '',
                start_date TEXT NOT NULL DEFAULT '',
                end_date TEXT NOT NULL DEFAULT '',
                summary_l1 TEXT NOT NULL DEFAULT '',
                points_json TEXT NOT NULL DEFAULT '[]',
                tension_l1 TEXT NOT NULL DEFAULT '',
                approach_l1 TEXT NOT NULL DEFAULT '',
                questions_json TEXT NOT NULL DEFAULT '[]',
                episode_ids_json TEXT NOT NULL DEFAULT '[]',
                source_refs_json TEXT NOT NULL DEFAULT '[]',
                sort_order INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            )"""
        )
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(narratives)")}
        if "audience" not in cols:
            self.conn.execute("ALTER TABLE narratives ADD COLUMN audience TEXT NOT NULL DEFAULT ''")

    def upsert_narrative(
        self,
        *,
        narrative_id: str | None = None,
        kind: str = "theme",
        title: str,
        audience: str = "",
        period_label: str = "",
        start_date: str = "",
        end_date: str = "",
        summary_l1: str = "",
        points: list[str] | None = None,
        tension_l1: str = "",
        approach_l1: str = "",
        questions: list[str] | None = None,
        episode_ids: list[str] | None = None,
        source_refs: list[str] | None = None,
        sort_order: int = 0,
    ) -> dict[str, Any]:
        """Create or update a private narrative that runs across several stories.

        theme   stories grouped by the kind of work
        period  a chapter of the timeline (a quarter, a stint) with what happened in it
        era     a longer stretch (a year or more) that several chapters sit inside
        telling one story, or the whole career when no story is named, told for an
                audience (set `audience`: "Interview", "Brief", "Public profile"...)
        signal  a strength to lead with, and the story that shows it
        arc     the career in one line of thought: a throughline, an intro, a direction
        """
        if self.readonly:
            raise PermissionError("Cannot update narratives on a read-only vault")
        if kind not in self.NARRATIVE_KINDS:
            raise ValueError(f"kind must be one of: {', '.join(self.NARRATIVE_KINDS)}")
        if not title.strip():
            raise ValueError("title is required")
        self._ensure_narratives_table()
        nid = narrative_id or slugify(f"{kind}-{title}", "narrative")
        refs = self._validate_source_refs(source_refs or [])
        eps = list(dict.fromkeys(e.strip() for e in (episode_ids or []) if e.strip()))
        for eid in eps:
            if not self.conn.execute("SELECT 1 FROM episodes WHERE id = ?", (eid,)).fetchone():
                raise KeyError(f"Referenced episode_id does not exist in vault: {eid}")

        def clean(items: list[str] | None) -> list[str]:
            return [str(x).strip() for x in (items or []) if str(x).strip()]

        with self.conn:
            self.conn.execute(
                """INSERT INTO narratives(id, kind, title, audience, period_label, start_date, end_date, summary_l1,
                                          points_json, tension_l1, approach_l1, questions_json,
                                          episode_ids_json, source_refs_json, sort_order, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     kind=excluded.kind, title=excluded.title, audience=excluded.audience, period_label=excluded.period_label,
                     start_date=excluded.start_date, end_date=excluded.end_date,
                     summary_l1=excluded.summary_l1, points_json=excluded.points_json,
                     tension_l1=excluded.tension_l1, approach_l1=excluded.approach_l1,
                     questions_json=excluded.questions_json, episode_ids_json=excluded.episode_ids_json,
                     source_refs_json=excluded.source_refs_json, sort_order=excluded.sort_order,
                     updated_at=excluded.updated_at""",
                (nid, kind, title.strip(), audience.strip(), period_label.strip(), start_date.strip(), end_date.strip(),
                 summary_l1.strip(), json.dumps(clean(points), ensure_ascii=False), tension_l1.strip(),
                 approach_l1.strip(), json.dumps(clean(questions), ensure_ascii=False),
                 json.dumps(eps), json.dumps(refs), int(sort_order), now_iso()),
            )
            self._log("upsert_narrative", {"narrative_id": nid, "kind": kind})
        return next(n for n in self.list_narratives() if n["id"] == nid)

    def list_narratives(self, kind: str | None = None) -> list[dict[str, Any]]:
        if not self._has_narratives_table():
            return []
        known = {r["id"] for r in self.conn.execute("SELECT id FROM episodes")}
        sql = "SELECT * FROM narratives"
        params: list[Any] = []
        if kind:
            sql += " WHERE kind = ?"
            params.append(kind)
        sql += " ORDER BY kind DESC, sort_order ASC, start_date ASC, title ASC"
        return [{
            "id": r["id"],
            "kind": r["kind"],
            "title": r["title"],
            "audience": r["audience"] if "audience" in r.keys() else "",
            "period_label": r["period_label"],
            "start_date": r["start_date"],
            "end_date": r["end_date"],
            "summary_l1": r["summary_l1"],
            "points": json.loads(r["points_json"]),
            "tension_l1": r["tension_l1"],
            "approach_l1": r["approach_l1"],
            "questions": json.loads(r["questions_json"]),
            # A deleted story drops out of the narratives that named it.
            "episode_ids": [e for e in json.loads(r["episode_ids_json"]) if e in known],
            "source_refs": json.loads(r["source_refs_json"]),
            "sort_order": r["sort_order"],
            "updated_at": r["updated_at"],
        } for r in self.conn.execute(sql, params).fetchall()]

    def delete_narrative(self, narrative_id: str) -> bool:
        if not self._has_narratives_table():
            return False
        with self.conn:
            cur = self.conn.execute("DELETE FROM narratives WHERE id = ?", (narrative_id,))
            self._log("delete_narrative", {"narrative_id": narrative_id})
        return cur.rowcount > 0

    # ── Stack rank: every story in one order, strongest first ────────────────

    _TIER_NAMES = {3: "Flagship", 2: "Core", 1: "Proof", 0: "Background"}

    @staticmethod
    def _tier_for_position(index: int, total: int) -> int:
        """Top quarter (at most six) leads, the next third is core, the last few are background."""
        flagship = min(6, max(1, round(total * 0.25)))
        core = round(total * 0.35)
        background = total // 8
        if index < flagship:
            return 3
        if index < flagship + core:
            return 2
        if index >= total - background:
            return 0
        return 1

    def rank_stories(
        self,
        *,
        _episodes: list[dict[str, Any]] | None = None,
        _narratives: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Order every story by how much the vault holds behind it.

        The score is a starting point read off the records: sources, the chapters a
        story runs through, what the story itself states, how many ways it has been
        told, and the skills it shows. A saved order (set_story_rank) overrides it.
        """
        episodes = _episodes if _episodes is not None else self.list_episodes()
        narratives = _narratives if _narratives is not None else self.list_narratives()
        scored = []
        for ep in episodes:
            eid = ep["id"]
            chapters = [n for n in narratives if n["kind"] == "period" and eid in n["episode_ids"]]
            tellings = [n for n in narratives if n["kind"] == "telling" and eid in n["episode_ids"]]
            signals = [n for n in narratives if n["kind"] == "signal" and eid in n["episode_ids"]]
            sources = len(ep["source_refs"])
            decisions = len(ep["decisions"])
            skills = len(ep["capabilities"])
            claims_count = len(ep["claims"])
            parts = {
                "problem_delta": (
                    (8 if ep["context_l1"] else 0)
                    + (8 if ep["contribution_l1"] else 0)
                    + min(12, 6 * decisions)
                    + (7 if ep["outcome_l1"] else 0)
                ),
                "proof": min(15, 5 * claims_count) + min(15, round(4 * math.log2(1 + sources))),
                "reach": min(10, 3 * len(chapters)) + min(10, 5 * len(tellings) + (5 if signals else 0)),
                "craft": min(9, 3 * skills) + (3 if ep["shared_credit_l1"] else 0) + (3 if ep["artifacts"] else 0),
            }

            def n_of(n: int, one: str, many: str | None = None) -> str:
                return f"{n} {one if n == 1 else (many or one + 's')}"

            why = [
                n_of(sources, "source") if sources else "",
                n_of(len(chapters), "chapter") if chapters else "",
                "outcome stated" if ep["outcome_l1"] else "",
                n_of(decisions, "decision") if decisions else "",
                n_of(len(tellings), "telling") if tellings else "",
                n_of(skills, "skill") if skills else "",
            ]
            scored.append({
                "id": eid,
                "title": ep["title"],
                "period_label": ep["period_label"],
                "importance": ep["importance"],
                "parent_episode_id": ep["parent_episode_id"],
                "parent_title": ep["parent_title"],
                "sub_story_count": len(ep["sub_stories"]),
                "score": sum(parts.values()),
                "parts": parts,
                "why": [w for w in why if w],
                "signals": [n["title"] for n in signals],
                "_recent": ep["end_date"] or ep["start_date"],
            })
        scored.sort(key=lambda x: x["_recent"], reverse=True)
        scored.sort(key=lambda x: x["score"], reverse=True)
        for i, item in enumerate(scored):
            item["suggested_rank"] = i + 1

        row = self.conn.execute("SELECT value FROM meta WHERE key = 'story_rank'").fetchone()
        saved = [e for e in (json.loads(row["value"]) if row else []) if any(x["id"] == e for x in scored)]
        if saved:
            by_id = {x["id"]: x for x in scored}
            # Stories added since the order was saved join at the end, strongest first.
            ordered = [by_id[e] for e in saved] + [x for x in scored if x["id"] not in saved]
        else:
            ordered = scored
        for i, item in enumerate(ordered):
            item.pop("_recent")
            item["rank"] = i + 1
            item["tier"] = self._tier_for_position(i, len(ordered))
            item["tier_name"] = self._TIER_NAMES[item["tier"]]
        return {"saved": bool(saved), "stories": ordered}

    def set_story_rank(self, order: list[str] | None = None) -> dict[str, Any]:
        """Save the stack rank and set each story's prominence from its place in it.

        With no order given, the suggested order is saved as it stands. Exports and the
        Home page lead with Flagship stories, so the rank decides what a reader meets first.
        """
        if self.readonly:
            raise PermissionError("Cannot rank stories on a read-only vault")
        current = [x["id"] for x in self.rank_stories()["stories"]]
        wanted = list(dict.fromkeys(e.strip() for e in (order or current) if e.strip()))
        unknown = [e for e in wanted if e not in current]
        if unknown:
            raise KeyError(f"Unknown episode_id in rank order: {unknown[0]}")
        final = wanted + [e for e in current if e not in wanted]
        with self.conn:
            self.conn.execute(
                "INSERT INTO meta(key, value) VALUES ('story_rank', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (json.dumps(final),),
            )
            for i, eid in enumerate(final):
                self.conn.execute("UPDATE episodes SET importance = ? WHERE id = ?", (self._tier_for_position(i, len(final)), eid))
            self._log("set_story_rank", {"count": len(final)})
        return self.rank_stories()

    def clear_story_rank(self) -> dict[str, Any]:
        """Forget the saved order and go back to the suggested one, with prominence to match.

        The order is left unsaved, so it keeps following the evidence as the vault grows.
        """
        if self.readonly:
            raise PermissionError("Cannot rank stories on a read-only vault")
        with self.conn:
            self.conn.execute("DELETE FROM meta WHERE key = 'story_rank'")
            self._log("clear_story_rank", {})
        suggested = self.rank_stories()
        with self.conn:
            for item in suggested["stories"]:
                self.conn.execute("UPDATE episodes SET importance = ? WHERE id = ?", (item["tier"], item["id"]))
        return self.rank_stories()

    # ── Deterministic Deepening & Coverage Audit ("What Did I Miss?") ────────

    _LEGALESE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
        ("selected record establishes", re.compile(r"\b(?:the\s+)?selected\s+record\s+(?:establishes|shows|reflects|indicates)\b", re.I)),
        ("does not constitute verification", re.compile(r"\bdoes\s+not\s+constitute\b", re.I)),
        ("not independently verified", re.compile(r"\bnot\s+independently\s+verified\b", re.I)),
        ("available record reflects", re.compile(r"\b(?:the\s+)?available\s+record\s+(?:reflects|shows|establishes|supports)\b", re.I)),
        ("cannot be verified from", re.compile(r"\bcannot\s+be\s+verified\s+from\b", re.I)),
        ("within the retained evidence", re.compile(r"\bwithin\s+the\s+(?:retained|preserved|selected)\s+(?:evidence|record|sources)\b", re.I)),
        ("does not establish disclaimer", re.compile(r"\b(?:does|do)\s+not\s+establish\b", re.I)),
        ("signed terms disclaimer", re.compile(r"\bsigned\s+terms\s+establish\b", re.I)),
    ]

    # Universal acronyms and terms an outsider understands without explanation.
    _UNIVERSAL_ACRONYMS: frozenset[str] = frozenset({
        "ACV", "AI", "ALL", "AML", "AND", "API", "APIS", "APP", "APR", "ARR", "ATS", "AUD", "AUG",
        "AWS", "B2B", "B2C", "BST", "CAC", "CAD", "CDN", "CEO", "CET", "CFO", "CHF", "CI", "CD",
        "CLI", "COO", "CPU", "CRM", "CSAT", "CSS", "CSV", "CTO", "DAO", "DAU", "DEC", "DEI", "DEV",
        "DNS", "ECS", "EDT", "EKS", "ELT", "EMEA", "END", "ENG", "EOR", "EOY", "EST", "ETL", "EU",
        "EUR", "FAQ", "FEB", "FOR", "GBP", "GCP", "GDPR", "GKE", "GMT", "GPU", "GTM", "H1", "H2",
        "HIPAA", "HR", "HRBP", "HRIS", "HTML", "HTTP", "HTTPS", "IAM", "IC", "ICP", "ID", "III",
        "INC", "IO", "IP", "IPO", "ISO", "IT", "JAN", "JPY", "JS", "JSON", "JUL", "JUN", "JWT",
        "KMS", "KPI", "KPIS", "KYC", "L1", "L2", "L3", "LAB", "LABS", "LLC", "LLM", "LLMS", "LTD",
        "LTV", "MAR", "MAU", "MAY", "MCP", "ML", "MOM", "MRR", "MSA", "MVP", "NDA", "NEW", "NLP",
        "NOT", "NOV", "NPS", "NRR", "NYC", "OCT", "OK", "OKR", "OKRS", "OLAP", "OLTP", "ONE",
        "OPS", "OS", "P0", "P1", "P2", "PCI", "PDF", "PDT", "PII", "PM", "PR", "PRO", "PRS", "PST",
        "Q1", "Q2", "Q3", "Q4", "QA", "QBR", "QOQ", "QPS", "RAG", "RAM", "RD", "RDS", "REST",
        "RFC", "ROI", "RPC", "RPS", "RW", "SAAS", "SDE", "SDK", "SEC", "SEO", "SEP", "SGD", "SLA",
        "SLI", "SLO", "SMB", "SNS", "SOC", "SQL", "SQS", "SRE", "SSD", "SSL", "SSO", "SWE", "TA",
        "THE", "TLS", "TOP", "TS", "TWO", "UI", "UK", "URL", "US", "USA", "USD", "UTC", "UX",
        "VC", "VP", "VPC", "WEB", "XML", "YAML", "YES", "YOY",
    })
    _INSIDER_JARGON_TERMS: list[tuple[str, re.Pattern[str]]] = [
        ("internal DRI shorthand", re.compile(r"\bDRI\b")),
        ("internal BU shorthand", re.compile(r"\bBU\b")),
        ("internal camelCase product/codename", re.compile(r"\b[A-Z][a-z]+[A-Z][A-Za-z0-9]*(?:OS|DB|Bot|Hub|Ops)\b")),
    ]

    # A shareable story leads with what happened. A limit on one of its figures goes in the version's own
    # `limits` field, so it reaches the reader's AI without sitting in the middle of the story.
    _SELF_SABOTAGE_CAVEAT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
        ("unverified adoption disclaimer", re.compile(r"\b(?:adoption\s+(?:remains|is)\s+(?:unverified|not\s+established)|unverified\s+adoption|no\s+demonstrated\s+uptake|unresolved\s+adoption\s+question)\b", re.I)),
        ("no measured impact disclaimer", re.compile(r"\b(?:no\s+measured\s+(?:time\s+saving|productivity|outcome|impact|gain)|not\s+independently\s+measured)\b", re.I)),
        ("self-minimizing prototype framing", re.compile(r"\b(?:only\s+a\s+prototype|merely\s+a\s+prototype|did\s+not\s+find\s+an\s+audience)\b", re.I)),
        ("volunteered skill/experience gap", re.compile(r"\b(?:i\s+(?:have\s+not|haven't)\s+worked\s+on|i\s+(?:do\s+not|don't)\s+actually\s+know)\b", re.I)),
    ]

    # Analyst/agent meta-commentary that leaks when extraction notes are pasted into L1 prose.
    _META_COMMENTARY_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
        ("extraction note prefix", re.compile(r"(?:^|\n)\s*(?:Adds|Expands|Supplies|Provides|Fills\s+in|Substantially\s+deepens|Connects)\s+(?:the\s+|four\s+|three\s+|two\s+|a\s+major\s+|primary\s+|concrete\s+|quantified\s+|hard\s+)", re.I)),
        ("cluster reference", re.compile(r"\b(?:cluster\s*\d+|primary\s+cluster\s+records|existing_episodes\.json)\b", re.I)),
    ]

    # High-risk superlatives that must be fact-checked against the full archive (avoids safe compounds like local-first/read-only).
    _SUPERLATIVE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
        ("first-ever claim", re.compile(r"\b(?:first[\s-]+ever|world['’]?s\s+first|industry[\s-]+first|company['’]?s\s+first)\b", re.I)),
        ("sole-ownership claim", re.compile(r"\b(?:single[\s-]+handedly|solely\s+(?:built|led|ran|owned|created|designed|drove)|the\s+only\s+(?:person|recruiter|engineer|pm|operator|one))\b", re.I)),
        ("unprecedented claim", re.compile(r"\b(?:never\s+before\s+(?:done|built|hired|achieved|attempted)|only\s+one\s+to)\b", re.I)),
    ]

    def _last_round(self) -> str | None:
        row = self.conn.execute(
            """SELECT action FROM activity_log WHERE action IN (
                 'upsert_channel_scan', 'ingest_source', 'review_source', 'upsert_role',
                 'upsert_episode', 'upsert_claim', 'upsert_narrative', 'set_tier_projection'
               ) ORDER BY id DESC LIMIT 1"""
        ).fetchone()
        if not row:
            return None
        return "wider" if row[0] in ("upsert_channel_scan", "ingest_source") else "deeper"

    def next_round(self, *, limit: int = 8, previous_checkpoint: str | None = None) -> dict[str, Any]:
        """Compact private handoff. Never send the full ledger or raw bodies on each pass."""
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        audit = self.audit_gaps(max_examples=limit)
        plan = audit["deepening_loop"]
        # Compare work, not timestamps or the last operation. Retrying the same
        # query or re-reading the plan cannot by itself count as progress.
        ledger = [{k: v for k, v in c.items() if k != "updated_at"} for c in audit["channel_scans"]]
        checkpoint = canonical_hash([audit["summary"], ledger, plan["blocking_gap_ids"],
                                     plan["deeper_sources"], plan["deeper_stories"], plan["tier_targets"],
                                     plan["follow_ups"]])
        stalled = previous_checkpoint == checkpoint and not plan["ready_to_stop"]
        if stalled:
            plan["directive"] = (
                "The pending work is unchanged. Try a different search or another pending item. "
                "If no work can advance, record the blocker and report partial coverage."
            )
        return {
            **plan, "summary": audit["summary"], "checkpoint": checkpoint, "stalled": stalled,
            "skipped_channels": [c["channel"] for c in ledger if c["status"] == "skipped"],
        }

    def audit_gaps(
        self,
        *,
        max_examples: int = 8,
        _person: dict[str, Any] | None = None,
        _roles: list[dict[str, Any]] | None = None,
        _episodes: list[dict[str, Any]] | None = None,
        _sources: list[dict[str, Any]] | None = None,
        _sensitive_terms: list[dict[str, Any]] | None = None,
        _channel_scans: list[dict[str, Any]] | None = None,
        _l2_audit: dict[str, Any] | None = None,
        _l3_audit: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Deterministically audit vault coverage, story depth, voice quality, and sharing gaps.

        Gives both humans and BYO-LLMs an objective 'What else have I missed?' checklist
        so the system drives iterative deepening automatically instead of stopping shallow.
        """
        person = _person if _person is not None else self.get_person()
        roles = _roles if _roles is not None else self.list_roles()
        episodes = _episodes if _episodes is not None else self.list_episodes()
        if max_examples < 0:
            raise ValueError("max_examples must be nonnegative")
        sources = _sources if _sources is not None else list(self.source_inventory())
        sensitive_terms = _sensitive_terms if _sensitive_terms is not None else self.list_sensitive_terms()
        l2_audit = _l2_audit if _l2_audit is not None else self.audit_tier_leaks("L2", _person=person, _episodes=episodes, _roles=roles)
        l3_audit = _l3_audit if _l3_audit is not None else self.audit_tier_leaks("L3", _person=person, _episodes=episodes, _roles=roles)

        # 1. Role, channel and year coverage
        ep_by_role: dict[str, int] = {}
        unassigned_role_eps = 0
        for ep in episodes:
            rid = ep.get("role_id")
            if rid:
                ep_by_role[rid] = ep_by_role.get(rid, 0) + 1
            else:
                unassigned_role_eps += 1

        empty_roles = [
            {"id": r["id"], "title": r["title"], "organization": r["organization"], "period": r["period_label"]}
            for r in roles if ep_by_role.get(r["id"], 0) == 0
        ]

        channel_scans = _channel_scans if _channel_scans is not None else self.list_channel_scans()
        sources_by_year, years, thin_tenure_years = rounds.year_coverage(
            roles, set(ep_by_role), sources, channel_scans
        )
        unscanned_channels, shallow_channel_scans, targets = rounds.channel_gaps(channel_scans, years, len(sources))

        # 2. Evidence still awaiting review
        unlinked_sources = [s for s in sources if not s["linked"] and not s.get("reviewed")]
        substantive_unlinked = sorted(
            (s for s in unlinked_sources if s["chars"] >= 1000), key=lambda s: -s["chars"],
        )
        pending = [s for s in sources if s["needs_review"]]
        period_only = [s for s in pending if s["linked"]]
        period_only_substantive = sorted(
            (s for s in period_only if s["chars"] >= 1000), key=lambda s: -s["chars"],
        )
        attach_count, clusters = triage.summarize_inbox(pending, episodes)

        # 3. Per-episode depth & claim-anchoring audit
        thin_episodes: list[dict[str, Any]] = []
        under_anchored_stories: list[dict[str, Any]] = []
        source_hashes = {s["id"]: s["content_sha256"] for s in sources}
        anchored_counts = {
            ep["id"]: sum(
                claim["status"] not in ("rejected", "withdrawn", "disputed")
                and any(a.get("source_sha256") == source_hashes.get(a["source_id"], "")
                        for a in claim["anchors"])
                for claim in ep["claims"]
            )
            for ep in episodes
        }
        for ep in episodes:
            missing: list[str] = []
            if not ep["decisions"]:
                missing.append("decisions")
            if not ep["outcome_l1"].strip():
                missing.append("outcome")
            if not ep["shared_credit_l1"].strip():
                missing.append("shared_credit")
            if not anchored_counts[ep["id"]]:
                missing.append("anchored_claims")
            if len(ep["summary_l1"].strip()) < 200:
                missing.append("detailed_summary")
            if ep["importance"] >= 2 and len(ep["source_refs"]) < 2:
                missing.append("multi_source_evidence")
            if missing:
                thin_episodes.append({
                    "episode_id": ep["id"],
                    "title": ep["title"],
                    "importance": ep["importance"],
                    "missing": missing,
                })
            if len(ep["source_refs"]) >= 5 and anchored_counts[ep["id"]] < 2:
                under_anchored_stories.append({
                    "episode_id": ep["id"],
                    "title": ep["title"],
                    "importance": ep["importance"],
                    "source_count": len(ep["source_refs"]),
                    "claim_count": anchored_counts[ep["id"]],
                })
        thin_episodes.sort(key=lambda x: (-x["importance"], -len(x["missing"])))
        under_anchored_stories.sort(key=lambda x: (-x["importance"], -x["source_count"]))

        # 4. Channel families present in the archive
        present_channels = {s["channel"] for s in sources}
        channel_groups = {
            "docs_or_resume": bool(present_channels & {"doc", "resume", "gdoc", "gdocs", "note"}),
            "slack_or_chat": bool(present_channels & {"slack", "chat", "teams", "discord"}),
            "notion_or_wiki": bool(present_channels & {"notion", "wiki", "confluence"}),
            "calendar_and_transcripts": bool(present_channels & {
                "calendar", "transcript", "transcripts", "meeting", "voice_note",
                "granola", "gong", "fireflies", "otter", "zoom",
            }),
            "github_or_code": bool(present_channels & {"github", "git", "linear", "jira"}),
            "email_or_slides": bool(present_channels & {"gmail", "email", "slides", "figma"}),
            "linkedin": bool(present_channels & {"linkedin"}),
            "public_writing": bool(present_channels & {"x", "substack", "blog", "youtube"}),
        }
        missing_channels = [k for k, ok in channel_groups.items() if not ok]

        # 5. Narrative hierarchy, legalese voice check & sensitive suggestions
        flagship_count = sum(1 for e in episodes if e["importance"] >= 3)
        hierarchy_issue = None
        if len(episodes) >= 4 and flagship_count == 0:
            hierarchy_issue = "No Flagship stories ranked yet (importance=3). Rank your top 3-6 career-defining arcs."
        elif flagship_count > 6:
            hierarchy_issue = f"{flagship_count} stories marked Flagship. Narrow to 4-6 so your strongest arcs stand out."

        legalese_hits: list[dict[str, Any]] = []
        caveat_leak_hits: list[dict[str, Any]] = []
        unstated_limits: list[dict[str, Any]] = []
        meta_commentary_hits: list[dict[str, Any]] = []
        superlative_hits: list[dict[str, Any]] = []
        bloated_scan_lines: list[dict[str, Any]] = []
        insider_jargon_hits: list[dict[str, Any]] = []
        for ep in episodes:
            l1_blob = f"{ep.get('summary_l1', '')}\n{ep.get('context_l1', '')}\n{ep.get('outcome_l1', '')}"
            meta_labels = [lbl for lbl, pat in self._META_COMMENTARY_PATTERNS if pat.search(l1_blob)]
            if meta_labels:
                meta_commentary_hits.append({
                    "episode_id": ep["id"],
                    "title": ep["title"],
                    "phrases": meta_labels,
                })
            sup_l1 = [lbl for lbl, pat in self._SUPERLATIVE_PATTERNS if pat.search(f"{ep.get('title', '')}\n{l1_blob}")]
            if sup_l1:
                superlative_hits.append({
                    "episode_id": ep["id"],
                    "title": ep["title"],
                    "tier": "L1",
                    "phrases": sup_l1,
                })
            for tier_name in ("L2", "L3"):
                proj = ep["tiers"].get(tier_name)
                if not proj:
                    continue
                if proj["unstated_limits"]:
                    figures = set(proj["unstated_limits"])
                    unstated_limits.append({
                        "episode_id": ep["id"],
                        "title": ep["title"],
                        "tier": tier_name,
                        "figures": proj["unstated_limits"],
                        "private_limits": [x for x in ep["limits"] if figures & _figures(x)],
                        "claim_ids": [c["id"] for c in ep["claims"]
                                      if c["status"] in LIMITED_CLAIM_STATUSES and figures & _figures(c["statement"])],
                    })
                scan_text = (proj.get("scan_line") or "").strip()
                summary_text = (proj.get("summary") or "").strip()
                blob = f"{proj.get('title', '')}\n{scan_text}\n{summary_text}\n{proj.get('outcome', '')}"
                matched_labels = [lbl for lbl, pat in self._LEGALESE_PATTERNS if pat.search(blob)]
                if matched_labels:
                    legalese_hits.append({
                        "episode_id": ep["id"],
                        "title": ep["title"],
                        "tier": tier_name,
                        "phrases": matched_labels,
                    })
                cav_labels = [lbl for lbl, pat in self._SELF_SABOTAGE_CAVEAT_PATTERNS if pat.search(blob)]
                if cav_labels:
                    caveat_leak_hits.append({
                        "episode_id": ep["id"],
                        "title": ep["title"],
                        "tier": tier_name,
                        "phrases": cav_labels,
                    })
                sup_labels = [lbl for lbl, pat in self._SUPERLATIVE_PATTERNS if pat.search(blob)]
                if sup_labels:
                    superlative_hits.append({
                        "episode_id": ep["id"],
                        "title": ep["title"],
                        "tier": tier_name,
                        "phrases": sup_labels,
                    })
                # Zoom-1 scan-line discipline: flag bloated (>48 words), inline bold (**), date-salad (>=3 parenthetical dates), or long summary (>75 words) without a scan_line
                scan_words = len(scan_text.split()) if scan_text else 0
                summary_words = len(summary_text.split()) if summary_text else 0
                paren_dates = re.findall(r"\([^)]*\b(?:19|20)\d{2}\b[^)]*\)", scan_text) if scan_text else []
                if scan_words > 48:
                    bloated_scan_lines.append({
                        "episode_id": ep["id"],
                        "title": ep["title"],
                        "tier": tier_name,
                        "reason": f"scan_line has {scan_words} words (target <=45 words for 10-second scan)",
                    })
                elif "**" in scan_text:
                    bloated_scan_lines.append({
                        "episode_id": ep["id"],
                        "title": ep["title"],
                        "tier": tier_name,
                        "reason": "scan_line contains inline bold markdown (**); keep flat plain text",
                    })
                elif len(paren_dates) >= 3:
                    bloated_scan_lines.append({
                        "episode_id": ep["id"],
                        "title": ep["title"],
                        "tier": tier_name,
                        "reason": f"scan_line packs {len(paren_dates)} parenthetical dates; move dates to chapter headers",
                    })
                elif not scan_text and summary_words > 75:
                    bloated_scan_lines.append({
                        "episode_id": ep["id"],
                        "title": ep["title"],
                        "tier": tier_name,
                        "reason": f"summary has {summary_words} words with no plain-English scan_line",
                    })
                # Zero-context outsider check: flag unexplained internal jargon/acronyms on top-level text
                top_text = f"{proj.get('title', '')}\n{scan_text or summary_text}"
                jargon_found: list[str] = []
                for lbl, pat in self._INSIDER_JARGON_TERMS:
                    if pat.search(top_text):
                        jargon_found.append(lbl)
                for acr in re.findall(r"\b([A-Z]{3,5})\b", top_text):
                    if acr in self._UNIVERSAL_ACRONYMS:
                        continue
                    # Allow acronyms when explained right next to them in parentheses, e.g., "zero-knowledge proof (ZKP)"
                    if re.search(rf"\(\s*{re.escape(acr)}\s*\)", top_text):
                        continue
                    if f"unexplained acronym '{acr}'" not in jargon_found:
                        jargon_found.append(f"unexplained acronym '{acr}'")
                if jargon_found:
                    insider_jargon_hits.append({
                        "episode_id": ep["id"],
                        "title": ep["title"],
                        "tier": tier_name,
                        "terms": jargon_found[:4],
                    })

        overlapping_episodes = list(triage.overlapping_stories(episodes))

        # Detect misplaced sub-story parenting (different role_id OR >18mo outside parent Major Story span)
        def _ym_months(val: str, default_mo: int) -> int | None:
            m = re.match(r"^(19\d{2}|20\d{2})(?:-(\d{2}))?", str(val or "").strip())
            if not m:
                return None
            return int(m.group(1)) * 12 + (int(m.group(2)) if m.group(2) else default_mo)

        ep_by_id = {ep["id"]: ep for ep in episodes}
        misplaced_parenting: list[dict[str, Any]] = []
        for ep in episodes:
            pid = ep.get("parent_episode_id")
            if not pid or pid not in ep_by_id:
                continue
            parent = ep_by_id[pid]
            reasons: list[str] = []
            if ep.get("role_id") and parent.get("role_id") and ep["role_id"] != parent["role_id"]:
                reasons.append(f"different role ({ep['role_id']} vs parent {parent['role_id']})")
            c_start = _ym_months(ep.get("start_date") or "", 1)
            c_end = _ym_months(ep.get("end_date") or ep.get("start_date") or "", 12)
            p_start = _ym_months(parent.get("start_date") or "", 1)
            p_end = _ym_months(parent.get("end_date") or "", 12)
            if c_end is not None and p_start is not None and (p_start - c_end) > 18:
                reasons.append(f"ended {p_start - c_end} months before parent started")
            elif (
                c_start is not None
                and p_end is not None
                and parent.get("status") != "ongoing"
                and (c_start - p_end) > 18
            ):
                reasons.append(f"started {c_start - p_end} months after parent ended")
            if reasons:
                misplaced_parenting.append({
                    "episode_id": ep["id"],
                    "title": ep["title"],
                    "parent_episode_id": pid,
                    "parent_title": parent["title"],
                    "reasons": reasons,
                })

        parented_episodes_count = sum(1 for ep in episodes if ep.get("parent_episode_id"))
        major_stories_count = len(episodes) - parented_episodes_count

        # Portfolio-scale check: multi-year roles with linked stories should carry aggregate stats or L2 scope
        missing_role_portfolio_stats: list[dict[str, Any]] = []
        ep_counts_by_role: Counter[str] = Counter(ep["role_id"] for ep in episodes if ep.get("role_id"))
        for r in roles:
            rid = r["id"]
            if ep_counts_by_role.get(rid, 0) < 1:
                continue
            r_start = _ym_months(r.get("start_date") or "", 1)
            r_end = _ym_months(r.get("end_date") or "", 12) if r.get("end_date") else None
            multi_year = bool(
                (r_start is not None and r_end is not None and (r_end - r_start) >= 12)
                or (r.get("is_current") and ep_counts_by_role.get(rid, 0) >= 2)
            )
            if multi_year and not r.get("portfolio_stats") and not (r.get("scope_l2") or "").strip():
                missing_role_portfolio_stats.append({
                    "role_id": rid,
                    "title": r["title"],
                    "organization": r["organization"],
                    "episode_count": ep_counts_by_role[rid],
                })

        unregistered_sensitive = (
            self.suggest_sensitive_terms(
                limit=8, _episodes=episodes, _sensitive_terms=sensitive_terms, _person=person
            )
            if episodes
            else []
        )

        # 6. Transparent 0-100 Depth Score across 4 pillars (penalizes shallow shortcuts honestly)
        period_only_gap = bool(period_only)
        flat_sprawl = len(episodes) >= 10 and parented_episodes_count == 0

        # Coverage (25): roles present + role coverage + source link ratio - shallow/skew/inbox penalties
        cov = 0
        if sources:
            cov += 6
            linked_ratio = (len(sources) - len(unlinked_sources)) / max(1, len(sources))
            cov += round(min(1.0, linked_ratio / 0.85) * 9)
        if roles:
            cov += 4
            role_cov = (len(roles) - len(empty_roles)) / max(1, len(roles))
            cov += round(role_cov * 6)
        if thin_tenure_years:
            cov -= min(6, 3 * len(thin_tenure_years))
        # Empty declarations affect the work queue, not the score of a new vault.
        scored_scans = sum(bool(c["items_ingested"]) or len(sources) >= 10 for c in shallow_channel_scans)
        cov -= min(5, 3 * scored_scans)
        if period_only_gap:
            cov -= 4
        if len(substantive_unlinked) >= 20:
            cov -= 3
        cov = max(0, min(25, cov))

        # Story Depth (30): episodes exist + average completeness of decisions/outcome/credit/claims/length
        dep = 0
        if episodes:
            per_ep_scores = []
            for ep in episodes:
                pts = 0
                if len(ep["summary_l1"].strip()) >= 200:
                    pts += 25
                if ep["decisions"]:
                    pts += 25
                if ep["outcome_l1"].strip():
                    pts += 20
                if ep["shared_credit_l1"].strip():
                    pts += 15
                if anchored_counts[ep["id"]]:
                    pts += 15
                per_ep_scores.append(pts)
            dep = round((sum(per_ep_scores) / len(per_ep_scores)) * 0.30)
        dep = min(30, dep)

        # Narrative & Voice (20): hierarchy ranked + zero legalese + channel breadth - voice/parenting penalties
        nar = 0
        if episodes and not hierarchy_issue:
            nar += 8
        elif episodes:
            nar += 3
        if not legalese_hits:
            nar += 7
        nar += round((sum(1 for ok in channel_groups.values() if ok) / len(channel_groups)) * 5)
        if caveat_leak_hits or meta_commentary_hits:
            nar -= 2
        if flat_sprawl or misplaced_parenting:
            nar -= 2
        if superlative_hits:
            nar -= 1
        nar = max(0, min(20, nar))

        # Sharing Safety (25): L2/L3 coverage + 0 stale + 0 leaks + sensitive scan done
        shr = 0
        if episodes:
            l2_ratio = (len(episodes) - len(l2_audit["missing_projections"])) / len(episodes)
            l3_ratio = (len(episodes) - len(l3_audit["missing_projections"])) / len(episodes)
            shr += round(((l2_ratio + l3_ratio) / 2.0) * 12)
            if l2_audit["clean"] and l3_audit["clean"]:
                shr += 8
            if not l2_audit["stale_projections"] and not l3_audit["stale_projections"]:
                shr += 3
            if sensitive_terms or not unregistered_sensitive:
                shr += 2
        shr = min(25, shr)
        depth_score = min(100, cov + dep + nar + shr)

        # 7. Prioritized Next Actions (What's Missing?)
        next_actions: list[dict[str, Any]] = []
        if unscanned_channels:
            ch_desc = ", ".join(
                f"{c['label']} ({c['status']}{': ' + c['remaining_notes'] if c['remaining_notes'] else ''})"
                for c in unscanned_channels[:4]
            )
            next_actions.append({
                "id": "unscanned_channels",
                "severity": "high",
                "category": "coverage",
                "title": f"{len(unscanned_channels)} declared work channel(s) not fully scanned yet",
                "detail": f"Finish sweeping via your agent's MCP connectors: {ch_desc}.",
                "target_tab": "vault",
            })
        if shallow_channel_scans:
            sc_desc = ", ".join(f"{c['label']} ({'; '.join(c['reasons'])})" for c in shallow_channel_scans[:3])
            next_actions.append({
                "id": "shallow_channel_scans",
                "severity": "high",
                "category": "coverage",
                "title": f"{len(shallow_channel_scans)} channel(s) marked 'scanned' after a shallow sweep",
                "detail": f"Do not stop after 1-2 searches: {sc_desc}. Run time-sliced queries across active years and the 7 evidence layers before sorting into stories.",
                "target_tab": "vault",
            })
        if not sources:
            next_actions.append({
                "id": "no_sources", "severity": "high", "category": "coverage", "target_tab": "vault",
                "title": "No sources collected", "detail": "Map authorized channels and import the first records.",
            })
        elif not episodes:
            next_actions.append({
                "id": "no_stories", "severity": "high", "category": "depth", "target_tab": "episodes",
                "title": "No stories written", "detail": "Check the records for supported work before drafting.",
            })
        if not roles and sources:
            next_actions.append({
                "id": "add_roles",
                "severity": "high",
                "category": "coverage",
                "title": "Add your career roles to anchor the timeline",
                "detail": "You have saved sources, but 0 roles are recorded yet. Add your roles under Career (More, then New role), or scan LinkedIn.",
                "target_tab": "experience",
            })
        if empty_roles:
            names = ", ".join(f"{r['title']} ({r['organization'] or r['period']})" for r in empty_roles[:3])
            next_actions.append({
                "id": "empty_roles",
                "severity": "high",
                "category": "coverage",
                "title": f"{len(empty_roles)} career role(s) have zero stories yet",
                "detail": f"Unexplored eras: {names}{'...' if len(empty_roles) > 3 else ''}. Mine docs/notes or interview yourself for 1-2 defining arcs per role.",
                "target_tab": "experience",
            })
        if thin_tenure_years:
            yr_desc = ", ".join(f"{t['year']} ({t['sources']} sources)" for t in thin_tenure_years[:4])
            pk = thin_tenure_years[0]
            next_actions.append({
                "id": "thin_tenure_years",
                "severity": "high",
                "category": "coverage",
                "title": f"{len(thin_tenure_years)} active tenure year(s) look under-mined",
                "detail": (
                    f"Sparse years: {yr_desc} vs. peak {pk['peak_year']} ({pk['peak_sources']} sources). "
                    "Time-slice Slack/chat, Notion/Drive, Email, Calendar, and 1:1/review docs for those earlier years so foundational arcs aren't missed."
                ),
                "target_tab": "vault",
            })
        if substantive_unlinked:
            top_titles = "; ".join(s["title"] for s in substantive_unlinked[:3])
            next_actions.append({
                "id": "substantive_unlinked",
                "severity": "high",
                "category": "evidence",
                "title": f"{len(substantive_unlinked)} long unlinked source(s) (>=1k chars) sitting in inbox",
                "detail": f"Unmined material includes: {top_titles}. Run Inbox Triage to attach them or start new stories.",
                "target_tab": "vault",
            })
        if period_only_gap:
            next_actions.append({
                "id": "period_only_sources", "severity": "high", "category": "evidence", "target_tab": "vault",
                "title": f"{len(period_only)} source(s) cited outside stories only",
                "detail": "Read these records for missed work or mark them as background with a reason.",
            })
        if attach_count:
            next_actions.append({
                "id": "attach_candidates", "severity": "medium", "category": "evidence", "target_tab": "vault",
                "title": f"{attach_count} suggested story link(s) need review",
                "detail": "Read the source before linking it. A suggested match is still pending.",
            })
        if clusters:
            next_actions.append({
                "id": "unwritten_clusters", "severity": "medium", "category": "evidence", "target_tab": "vault",
                "title": f"{len(clusters)} unwritten source cluster(s) detected",
                "detail": "Review the pending sources in " + ", ".join(k for k, _ in clusters.most_common(3)),
            })
        if thin_episodes:
            worst = thin_episodes[0]
            next_actions.append({
                "id": "thin_stories",
                "severity": "high" if any(t["importance"] >= 2 for t in thin_episodes) else "medium",
                "category": "depth",
                "title": f"{len(thin_episodes)} story/stories missing key depth fields",
                "detail": f"Top priority: '{worst['title']}' is missing {', '.join(worst['missing'])}.",
                "target_tab": "episodes",
                "episode_id": worst["episode_id"],
            })
        if under_anchored_stories:
            ua = under_anchored_stories[0]
            next_actions.append({
                "id": "under_anchored_stories",
                "severity": "medium",
                "category": "depth",
                "title": f"{len(under_anchored_stories)} rich story/stories have >=5 sources but <2 anchored claims",
                "detail": f"'{ua['title']}' links {ua['source_count']} sources but only {ua['claim_count']} claim(s). Anchor key metrics and decisions verbatim via upsert_claim.",
                "target_tab": "episodes",
                "episode_id": ua["episode_id"],
            })
        if hierarchy_issue:
            next_actions.append({
                "id": "rank_hierarchy",
                "severity": "medium",
                "category": "narrative",
                "title": "Rank your 4-6 Flagship stories",
                "detail": hierarchy_issue,
                "target_tab": "episodes",
            })
        if legalese_hits:
            first_leg = legalese_hits[0]
            next_actions.append({
                "id": "legalese_voice",
                "severity": "medium",
                "category": "narrative",
                "title": f"{len(legalese_hits)} L2/L3 projection(s) read like a legal brief",
                "detail": f"'{first_leg['title']}' ({first_leg['tier']}) uses {', '.join(first_leg['phrases'])}. Rewrite in confident human voice (Stakes -> Decision -> Result).",
                "target_tab": "sharing",
                "episode_id": first_leg["episode_id"],
                "tier": first_leg["tier"],
            })
        if caveat_leak_hits:
            first_cav = caveat_leak_hits[0]
            next_actions.append({
                "id": "caveat_leaks",
                "severity": "medium",
                "category": "narrative",
                "title": f"{len(caveat_leak_hits)} shareable projection(s) volunteer small-scale caveats",
                "detail": f"'{first_cav['title']}' ({first_cav['tier']}) contains {', '.join(first_cav['phrases'])}. Lead the story with what happened. Move a limit that changes how a figure reads into this version's limits field and keep the rest private.",
                "target_tab": "sharing",
                "episode_id": first_cav["episode_id"],
                "tier": first_cav["tier"],
            })
        if unstated_limits:
            first_lim = unstated_limits[0]
            next_actions.append({
                "id": "unstated_limits",
                "severity": "medium",
                "category": "sharing",
                "title": f"{len(unstated_limits)} shareable version(s) with figures the private record limits",
                "detail": f"'{first_lim['title']}' ({first_lim['tier']}) uses {', '.join(first_lim['figures'])}. Say in this version's limits field what the figure covers, or save 'none' after checking that nothing changes how it reads.",
                "target_tab": "sharing",
                "episode_id": first_lim["episode_id"],
                "tier": first_lim["tier"],
            })
        if meta_commentary_hits:
            first_meta = meta_commentary_hits[0]
            next_actions.append({
                "id": "meta_commentary",
                "severity": "medium",
                "category": "narrative",
                "title": f"{len(meta_commentary_hits)} story/stories contain analyst meta-commentary",
                "detail": f"'{first_meta['title']}' includes extraction notes ({', '.join(first_meta['phrases'])}). Rewrite L1 prose in clean, consistent first-person voice.",
                "target_tab": "episodes",
                "episode_id": first_meta["episode_id"],
            })
        if superlative_hits:
            first_sup = superlative_hits[0]
            next_actions.append({
                "id": "unverified_superlatives",
                "severity": "medium",
                "category": "narrative",
                "title": f"{len(superlative_hits)} story/stories contain high-risk superlative claims",
                "detail": f"'{first_sup['title']}' ({first_sup['tier']}) uses {', '.join(first_sup['phrases'])}. Search the full archive for predecessors or counter-examples and narrow any claim that isn't strictly proven.",
                "target_tab": "episodes",
                "episode_id": first_sup["episode_id"],
                "tier": first_sup["tier"],
            })
        if bloated_scan_lines:
            first_bloat = bloated_scan_lines[0]
            next_actions.append({
                "id": "bloated_scan_lines",
                "severity": "medium",
                "category": "narrative",
                "title": f"{len(bloated_scan_lines)} shareable story/stories lack a crisp 10-second scan line",
                "detail": f"'{first_bloat['title']}' ({first_bloat['tier']}): {first_bloat['reason']}. Add a plain-English scan_line (Core point -> why -> proof, <=45 words) via set_tier_projection.",
                "target_tab": "sharing",
                "episode_id": first_bloat["episode_id"],
                "tier": first_bloat["tier"],
            })
        if insider_jargon_hits:
            first_jargon = insider_jargon_hits[0]
            next_actions.append({
                "id": "insider_jargon_leaks",
                "severity": "medium",
                "category": "narrative",
                "title": f"{len(insider_jargon_hits)} shareable story/stories assume insider company context",
                "detail": f"'{first_jargon['title']}' ({first_jargon['tier']}) contains {', '.join(first_jargon['terms'])}. Assume zero company context and translate internal names or acronyms into plain English.",
                "target_tab": "sharing",
                "episode_id": first_jargon["episode_id"],
                "tier": first_jargon["tier"],
            })
        if missing_role_portfolio_stats:
            first_rps = missing_role_portfolio_stats[0]
            next_actions.append({
                "id": "missing_role_portfolio_stats",
                "severity": "low",
                "category": "depth",
                "title": f"{len(missing_role_portfolio_stats)} multi-year role(s) missing portfolio-level stats or L2 scope",
                "detail": f"'{first_rps['title']}' ({first_rps['organization'] or 'role'}) has {first_rps['episode_count']} story/stories but no portfolio_stats or scope_l2. Record aggregate scale from trackers so one example never shrinks a broader remit.",
                "target_tab": "episodes",
            })
        if overlapping_episodes:
            pair = overlapping_episodes[0]
            next_actions.append({
                "id": "overlapping_stories",
                "severity": "low",
                "category": "narrative",
                "title": f"{len(overlapping_episodes)} story pair(s) share ~100% of their sources",
                "detail": f"'{pair['episode_a']}' and '{pair['episode_b']}' share {pair['shared_sources']} sources. Consider nesting the narrower task under its parent Major Story (parent_episode_id) or merging overlapping cards.",
                "target_tab": "episodes",
            })
        if misplaced_parenting:
            mp = misplaced_parenting[0]
            next_actions.append({
                "id": "misplaced_parenting",
                "severity": "medium",
                "category": "narrative",
                "title": f"{len(misplaced_parenting)} sub-story/stories look mis-parented across eras or roles",
                "detail": f"'{mp['title']}' is nested under '{mp['parent_title']}' ({'; '.join(mp['reasons'])}). Re-parent under the actual workstream or promote to standalone.",
                "target_tab": "episodes",
                "episode_id": mp["episode_id"],
            })
        if flat_sprawl:
            next_actions.append({
                "id": "flat_story_sprawl",
                "severity": "medium",
                "category": "narrative",
                "title": "Group supporting workstreams under parent Major Stories",
                "detail": f"All {len(episodes)} stories are flat at top level. Nest specialized tasks and supporting workstreams under their parent Major Story via parent_episode_id so each arc reads cleanly and users can relay between a Major Story and its sub-stories.",
                "target_tab": "episodes",
            })
        if l2_audit["missing_projections"] or l2_audit["stale_projections"] or not l2_audit["clean"]:
            next_actions.append({
                "id": "l2_readiness",
                "severity": "high" if not l2_audit["clean"] else "medium",
                "category": "sharing",
                "title": "Finish & refresh confidential-safe L2 projections",
                "detail": (
                    f"{len(l2_audit['missing_projections'])} missing, "
                    f"{len(l2_audit['stale_projections'])} stale, "
                    f"{len(l2_audit['episode_leaks']) + len(l2_audit['overview_leaks']) + len(l2_audit.get('role_leaks', []))} leak finding(s)."
                ),
                "target_tab": "sharing",
            })
        if l3_audit["stale_projections"] or not l3_audit["clean"]:
            next_actions.append({
                "id": "l3_readiness", "severity": "high", "category": "sharing", "target_tab": "sharing",
                "title": "Review existing public versions",
                "detail": "Resolve stale public summaries and leak findings before sharing.",
            })
        if unregistered_sensitive:
            cand = ", ".join(s["term"] for s in unregistered_sensitive[:4])
            next_actions.append({
                "id": "sensitive_scan",
                "severity": "medium",
                "category": "sharing",
                "title": f"{len(unregistered_sensitive)} potential sensitive term(s) unregistered",
                "detail": f"Review candidates under Share, in Blocked terms: {cand}.",
                "target_tab": "sharing",
            })
        if missing_channels:
            next_actions.append({
                "id": "channel_blindspots",
                "severity": "low",
                "category": "coverage",
                "title": f"{len(missing_channels)} untapped career channel(s)",
                "detail": f"No sources ingested yet from: {', '.join(ch.replace('_', ' ') for ch in missing_channels)}. Adding code, chat, or public writing deepens signal.",
                "target_tab": "vault",
            })

        deepening_loop = rounds.plan_rounds(
            next_actions, last_round=self._last_round(), targets=targets,
            pending=pending, thin_stories=thin_episodes, limit=max_examples,
        )

        deepening_loop.update(rounds.follow_ups(episodes, sources, max_examples))
        deepening_loop["under_anchored_stories"] = under_anchored_stories[:max_examples]
        deepening_loop["sparse_years"] = [t["year"] for t in thin_tenure_years[:max_examples]]
        deepening_loop["tier_targets"] = {
            tier: (report["stale_projections"] + [e["episode_id"] for e in report["episode_leaks"]]
                   + (report["missing_projections"] if tier == "L2" else []))[:max_examples]
            for tier, report in (("L2", l2_audit), ("L3", l3_audit))
        }

        # 8. Five-stage guided journey status
        l2_ready_count = len(episodes) - len(l2_audit["missing_projections"])
        l3_ready_count = len(episodes) - len(l3_audit["missing_projections"])
        s1_status = "done" if deepening_loop["current_phase"] != "collect" else ("in_progress" if (sources or channel_scans) else "pending")
        s2_status = "done" if (roles and len(episodes) >= 3) else ("in_progress" if (roles or episodes) else "pending")
        s3_status = "done" if (episodes and depth_score >= 85 and not empty_roles and not unscanned_channels and not shallow_channel_scans and not thin_tenure_years and not misplaced_parenting) else ("in_progress" if episodes else "pending")
        s4_status = "done" if (episodes and l2_ready_count == len(episodes) and l2_audit["clean"] and not legalese_hits and not hierarchy_issue and not superlative_hits) else ("in_progress" if (l2_ready_count > 0 or sensitive_terms) else "pending")
        s5_status = "done" if (s4_status == "done" and l3_ready_count > 0 and l3_audit["clean"]) else ("in_progress" if (l2_ready_count > 0 and l2_audit["clean"]) else "pending")

        def _pl(n: int, singular: str, plural: str | None = None) -> str:
            return f"{n} {singular if n == 1 else (plural or singular + 's')}"

        stages = [
            {
                "stage": 1,
                "id": "scan_channels",
                "short_title": "Scan Channels",
                "title": "Pull raw work from your channels into Sources",
                "status": s1_status,
                "metric": f"{_pl(len(sources), 'source')} · {_pl(len(present_channels), 'active channel')}",
                "summary": "Use your own AI assistant and MCP connectors (Slack, Notion, Calendar, meeting transcripts, Google Docs, GitHub, email) to pull authorized history into local career.sqlite.",
                "why": "If your assistant only reads your resume, it misses most of your real work. Logging each channel tracks which tools and years have been checked.",
                "cta": "Open Sources",
                "target_tab": "vault",
            },
            {
                "stage": 2,
                "id": "build_l1",
                "short_title": "Roles & Stories",
                "title": "Group into roles and private stories",
                "status": s2_status,
                "metric": f"{_pl(len(roles), 'role')} · {_pl(len(episodes), 'private story', 'private stories')}",
                "summary": "Organize raw items under your actual roles and write private L1 stories with concrete decisions, who helped, honest outcomes, screenshots, and verbatim source quotes.",
                "why": "L1 is never exported directly, so you can keep real names, exact figures, and unfinished prototypes without censoring your own notes.",
                "cta": "Open Career",
                "target_tab": "experience",
            },
            {
                "stage": 3,
                "id": "deepen_gaps",
                "short_title": "Check Gaps",
                "title": "Find skipped channels, roles, and long docs",
                "status": s3_status,
                "metric": f"Depth {depth_score}/100 · {_pl(len(next_actions), 'open gap')}",
                "summary": "Run the local gap check between rounds to see which declared channels are half-scanned, which years are sparse, and which long docs haven't become stories yet.",
                "why": "Each batch updates the queue of searches and sources that still need review.",
                "cta": "Open Gap Check",
                "target_tab": "studio",
            },
            {
                "stage": 4,
                "id": "polish_tiers",
                "short_title": "Make it shareable",
                "title": "Block sensitive terms and write the shareable versions",
                "status": s4_status,
                "metric": f"{_pl(flagship_count, 'Flagship')} · {l2_ready_count}/{len(episodes)} confidential-safe",
                "summary": "Register client names, internal numbers, and coworker names to block, mark your top stories as Flagship, and write clean L2 (confidential-safe) and L3 (public) versions.",
                "why": "A local Python check rejects any export that still contains a blocked term, email, API key, Slack #channel, or unapproved image.",
                "cta": "Open Share",
                "target_tab": "sharing",
            },
            {
                "stage": 5,
                "id": "share_ready",
                "short_title": "Export & Hand Off",
                "title": "Export for humans or someone else's AI",
                "status": s5_status,
                "metric": f"Confidential-safe {'clean' if l2_audit['clean'] else 'needs review'} · public {l3_ready_count}/{len(episodes)} ready",
                "summary": "Download a succinct brief for a human reader, or an exhaustive leak-checked AI Context Pack (Markdown/JSON) to drop straight into someone else's AI—or run a read-only L2 MCP server.",
                "why": "Humans skim 1–2 pages; another person's AI can read every leak-checked story, decision, and role in full and answer detailed questions accurately.",
                "cta": "Export Brief or AI Pack",
                "target_tab": "sharing",
            },
        ]

        return {
            "depth_score": depth_score,
            "breakdown": {"coverage": cov, "depth": dep, "narrative": nar, "sharing": shr},
            "deepening_loop": deepening_loop,
            "stages": stages,
            "summary": {
                "roles_total": len(roles),
                "empty_roles_count": len(empty_roles),
                "thin_tenure_years_count": len(thin_tenure_years),
                "shallow_channel_scans_count": len(shallow_channel_scans),
                "episodes_total": len(episodes),
                "major_stories_count": major_stories_count,
                "parented_episodes_count": parented_episodes_count,
                "misplaced_parenting_count": len(misplaced_parenting),
                "unassigned_role_episodes": unassigned_role_eps,
                "flagship_count": flagship_count,
                "thin_episodes_count": len(thin_episodes),
                "under_anchored_stories_count": len(under_anchored_stories),
                "sources_total": len(sources),
                "unlinked_sources_count": len(unlinked_sources),
                "substantive_unlinked_count": len(substantive_unlinked),
                "reviewed_sources_count": sum(bool(s.get("reviewed")) for s in sources),
                "period_only_count": len(period_only),
                "period_only_substantive_count": len(period_only_substantive),
                "unwritten_clusters_count": len(clusters),
                "attach_candidates_count": attach_count,
                "legalese_hits_count": len(legalese_hits),
                "caveat_leak_hits_count": len(caveat_leak_hits),
                "unstated_limits_count": len(unstated_limits),
                "meta_commentary_hits_count": len(meta_commentary_hits),
                "superlative_hits_count": len(superlative_hits),
                "bloated_scan_lines_count": len(bloated_scan_lines),
                "insider_jargon_hits_count": len(insider_jargon_hits),
                "missing_role_portfolio_stats_count": len(missing_role_portfolio_stats),
                "overlapping_episodes_count": len(overlapping_episodes),
                "unregistered_sensitive_count": len(unregistered_sensitive),
                "unscanned_channels_count": len(unscanned_channels),
            },
            "channel_scans": channel_scans,
            "unscanned_channels": unscanned_channels,
            "shallow_channel_scans": shallow_channel_scans[:max_examples],
            "role_gaps": empty_roles[:max_examples],
            "thin_tenure_years": thin_tenure_years[:max_examples],
            "sources_by_year": {str(y): c for y, c in sorted(sources_by_year.items())},
            "substantive_unlinked": [
                {"source_id": s["id"], "title": s["title"], "channel": s["channel"], "event_date": s["event_date"], "chars": s["chars"]}
                for s in substantive_unlinked[:max_examples]
            ],
            "period_only_substantive": [
                {"source_id": s["id"], "title": s["title"], "channel": s["channel"], "event_date": s["event_date"], "chars": s["chars"]}
                for s in period_only_substantive[:max_examples]
            ],
            "thin_episodes": thin_episodes[:max_examples],
            "under_anchored_stories": under_anchored_stories[:max_examples],
            "channel_coverage": channel_groups,
            "missing_channels": missing_channels,
            "hierarchy_issue": hierarchy_issue,
            "legalese_hits": legalese_hits[:max_examples],
            "caveat_leak_hits": caveat_leak_hits[:max_examples],
            "unstated_limits": unstated_limits[:max_examples],
            "meta_commentary_hits": meta_commentary_hits[:max_examples],
            "superlative_hits": superlative_hits[:max_examples],
            "bloated_scan_lines": bloated_scan_lines[:max_examples],
            "insider_jargon_hits": insider_jargon_hits[:max_examples],
            "missing_role_portfolio_stats": missing_role_portfolio_stats[:max_examples],
            "overlapping_episodes": overlapping_episodes[:max_examples],
            "misplaced_parenting": misplaced_parenting[:max_examples],
            "next_actions": next_actions,
            **rounds.prompts(deepening_loop, next_actions),
        }

    # ── Tiered Export Snapshot Assembly ──────────────────────────────────────

    def build_tier_snapshot(
        self,
        tier: str = "L1",
        *,
        episode_ids: list[str] | None = None,
        approved_only: bool = False,
        strict_leaks: bool = True,
        embed_artifacts: bool = False,
    ) -> dict[str, Any]:
        if tier not in EXPORTABLE_TIERS:
            raise ValueError(f"Exportable tier must be one of {EXPORTABLE_TIERS}")
        person = self.get_person()
        episodes = self.list_episodes()
        if episode_ids:
            wanted = set(episode_ids)
            episodes = [e for e in episodes if e["id"] in wanted]

        if tier == "L1":
            roles = self.list_roles()
            roles_by_id = {r["id"]: r for r in roles}
            return {
                "schema": "career-snapshot/v2",
                "tier": "L1",
                "privacy_notice": "PRIVATE FULL SYNTHESIS (L1). Contains confidential internal details.",
                "generated_at": now_iso(),
                "person": person,
                "roles": roles,
                "episodes": [{**e, **_employer(roles_by_id.get(e["role_id"]))} for e in episodes],
                "claims": self.list_claims(),
                "sensitive_terms_count": len(self.list_sensitive_terms()),
                "timeline": self.get_timeline(_roles=roles, _episodes=episodes),
            }

        overview = person["overview_l2"] if tier == "L2" else person["overview_l3"]
        overview_leaks = self.scan_leaks(overview)
        if strict_leaks and overview_leaks:
            matched = sorted({f["matched"] for f in overview_leaks})
            raise ValueError(f"Blocked {tier} export: person overview contains sensitive terms: {matched}")

        share_key = "share_l2" if tier == "L2" else "share_l3"
        all_roles = self.list_roles()
        roles_by_id = {r["id"]: r for r in all_roles if not self.scan_leaks(f"{r['title']}\n{r['organization']}")}
        exported_episodes = []
        skipped_episodes = []
        for ep in episodes:
            proj = ep["tiers"].get(tier)
            if not proj:
                skipped_episodes.append({"id": ep["id"], "reason": f"no_{tier}_projection"})
                continue
            if approved_only and not proj["approved"]:
                skipped_episodes.append({"id": ep["id"], "reason": "not_approved"})
                continue
            if strict_leaks and proj["leaks"]:
                matched = sorted({f["matched"] for f in proj["leaks"]})
                raise ValueError(
                    f"Blocked {tier} export: episode '{ep['id']}' contains sensitive leaks: {matched}"
                )

            shared_artifacts = []
            for art in ep.get("artifacts", []):
                if not art.get(share_key):
                    continue
                item = {
                    "id": art["id"],
                    "title": art["title"],
                    "caption": art["caption"],
                    "media_type": art["media_type"],
                    "sha256": art["sha256"],
                }
                if embed_artifacts:
                    mt, raw_bytes = self.get_artifact_bytes(art["sha256"])
                    item["data_url"] = f"data:{mt};base64,{base64.b64encode(raw_bytes).decode('ascii')}"
                shared_artifacts.append(item)

            safe_period = ep["period_label"]
            if safe_period and self.scan_leaks(safe_period):
                safe_period = self._format_period(ep["start_date"], ep["end_date"], ep["status"] == "ongoing")
                if self.scan_leaks(safe_period):
                    safe_period = ""

            entry: dict[str, Any] = {
                "id": ep["id"],
                "parent_episode_id": ep.get("parent_episode_id"),
                **_employer(roles_by_id.get(ep["role_id"])),
                "period": safe_period,
                "status": ep["status"],
                "importance": ep["importance"],
                "title": proj["title"],
                "scan_line": proj.get("scan_line", ""),
                "summary": proj["summary"],
                "outcome": proj["outcome"],
                "public_links": proj["public_links"],
                "artifacts": shared_artifacts,
                "tags": [t for t in ep["tags"] if "confidential" not in t and not self.scan_leaks(t)],
                "stale": proj["stale"],
            }
            if tier == "L2":
                entry["decisions"] = proj["decisions"]
                entry["shared_credit"] = proj["shared_credit"]
            if proj["limits"] and proj["limits"] != NO_LIMITS:
                entry["limits"] = proj["limits"]
            if proj["unstated_limits"]:
                entry["limits_note"] = (
                    f"Not written yet for {', '.join(proj['unstated_limits'])}. Use the story's own wording, "
                    "without claiming sole credit or adding a cause."
                )
            exported_episodes.append(entry)

        roles_safe = []
        for r in all_roles:
            scope_val = (r.get("scope_l2") or "").strip() if tier == "L2" else ""
            stats_val = [s for s in (r.get("portfolio_stats") or []) if str(s).strip()] if tier == "L2" else []
            if strict_leaks:
                for label, txt in [("scope_l2", scope_val), *[("portfolio_stats", s) for s in stats_val]]:
                    if txt and (r_leaks := self.scan_leaks(txt)):
                        matched = sorted({f["matched"] for f in r_leaks})
                        raise ValueError(
                            f"Blocked {tier} export: role '{r['id']}' {label} contains sensitive terms: {matched}"
                        )
            else:
                if scope_val and self.scan_leaks(scope_val):
                    scope_val = ""
                stats_val = [s for s in stats_val if not self.scan_leaks(s)]
            role_item: dict[str, Any] = {
                "id": r["id"],
                "title": r["title"],
                "organization": r["organization"],
                "period": r["period_label"],
                "is_current": r["is_current"],
            }
            if scope_val:
                role_item["scope"] = scope_val
            if stats_val:
                role_item["portfolio_stats"] = stats_val
            roles_safe.append(role_item)

        return {
            "schema": "career-snapshot/v2",
            "tier": tier,
            "privacy_notice": (
                "CONFIDENTIAL-SAFE OVERVIEW (L2). Raw sources, sensitive terms, and internal IDs excluded."
                if tier == "L2"
                else "PUBLIC SUMMARY (L3). Explicitly projected public facts and links only."
            ),
            "generated_at": now_iso(),
            "person": {
                "name": person["name"],
                "headline": person["headline"],
                "overview": overview,
            },
            "roles": roles_safe,
            "episodes": exported_episodes,
            "omitted_count": len(skipped_episodes),
            "leak_checked": True,
        }

    # ── Backups & Fictional Sample Vault ────────────────────────────────────

    def export_backup_bytes(self) -> bytes:
        """Create a consistent point-in-time SQLite backup snapshot (safe during WAL writes)."""
        with tempfile.TemporaryDirectory() as tmp:
            dest_path = Path(tmp) / "career-backup.sqlite"
            dst = sqlite3.connect(str(dest_path))
            try:
                self.conn.backup(dst)
                dst.commit()
            finally:
                dst.close()
            return dest_path.read_bytes()

    def seed_demo_vault(self, *, force: bool = False) -> dict[str, Any]:
        """Populate an empty vault with a 100% fictional cross-functional sample career vault."""
        # Ensure schema exists before checking counts (supports fresh DBs & --demo)
        if not self.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='person'").fetchone():
            self.init()
        counts = self.get_status()["counts"]
        if not force and (counts["sources"] > 0 or counts["episodes"] > 0 or counts["roles"] > 0):
            raise ValueError("Vault already contains data. Launch with --demo or use an empty vault to load the sample.")
        # Someone can start the interview in a brand-new vault without adding a document.
        if (self.conn.execute("SELECT 1 FROM work_reflections WHERE answer != '{}' OR draft != '{}' LIMIT 1").fetchone()
                or self.conn.execute("SELECT 1 FROM work_readings LIMIT 1").fetchone()):
            raise ValueError("This vault has a private work review. Use --demo for a separate sample vault.")

        self.init(
            name="Maya Lin (Sample Vault)",
            headline="Product & Operations Lead · Payments, Risk Systems & Cross-Functional Delivery",
            goal="Explore how a populated local Career Context vault organizes roles, stories, L2/L3 sharing, and raw sources.",
        )
        self.update_person(
            overview_l1=(
                "Product and operations lead who pairs hands-on analytical prototyping with cross-functional delivery. "
                "Led enterprise checkout risk modernization at Northstar Pay (including the AcmeBank rollout), rebuilt hiring "
                "and onboarding cadences across 40+ hires, and ran design-to-engineering launch programs at Harbor Health."
            ),
            overview_l2=(
                "Product and operations lead combining hands-on prototyping with high-stakes cross-functional execution. "
                "Modernized enterprise checkout risk workflows across European banking deployments, rebuilt structured hiring "
                "and onboarding systems for 40+ hires, and led regulated product launches from discovery through rollout."
            ),
            overview_l3=(
                "Product & Operations Lead focused on turning ambiguous operational bottlenecks into clear, measurable systems "
                "across fintech and health-tech teams."
            ),
        )

        # Roles
        r1 = self.upsert_role(
            role_id="role-northstar",
            title="Staff Product & Operations Lead",
            organization="Northstar Pay",
            start_date="2023-03",
            is_current=True,
            summary_l1="Own checkout risk operations, enterprise launch readiness, and cross-functional planning across Product, Risk Eng, and Solutions.",
            scope_l2="Owned checkout risk operations and enterprise launch readiness across Product, Risk Engineering, and Solutions.",
            portfolio_stats=["38% drop in European false declines", "42 hires onboarded with 44% faster hiring decisions"],
        )
        r2 = self.upsert_role(
            role_id="role-harbor",
            title="Senior Product Operations Manager",
            organization="Harbor Health",
            start_date="2020-06",
            end_date="2023-02",
            summary_l1="Built launch readiness playbooks, clinician onboarding ops, and quarterly planning workflows during Series B-to-C scale.",
            scope_l2="Built launch readiness playbooks and clinician onboarding operations through Series B-to-C growth.",
            portfolio_stats=["Cut quarterly planning churn across 4 product lines"],
        )

        # Sources (mix of Slack, Notion, Transcript, Calendar, Slides, Doc — including 2 unlinked inbox docs)
        s1 = self.ingest_source(
            title="#risk-checkout — AcmeBank false-decline spike & shadow evaluator rollout",
            channel="slack",
            event_date="2024-09-18",
            author="Maya Lin, Devon Park",
            raw_text=(
                "Maya Lin: AcmeBank ($14.2M ARR prospect) hit 11.4% false declines under our legacy >4 retries/10m per BIN rule.\n"
                "Devon Park: If we ship a shadow-mode evaluator first, we can replay live EU traffic for 6 weeks without gating shoppers.\n"
                "Maya Lin: Agreed—let's pair on the shadow dashboard and review weekly false-decline rates with Risk Eng before cutting over.\n"
                "Result after 6 weeks: EU cohort false declines dropped 38% with zero fraud-loss regression."
            ),
            sensitivity="L0",
        )
        s2 = self.ingest_source(
            title="Weekly Risk & Launch Readiness Review (Transcript)",
            channel="transcript",
            event_date="2024-10-04",
            author="Maya Lin",
            raw_text=(
                "Meeting notes from Risk & Launch Readiness Review:\n"
                "- Decided against a blanket retry limit override for AcmeBank; standardized the shadow evaluator for all Tier-1 merchants.\n"
                "- Devon Park owned the streaming replay pipeline; Maya Lin owned merchant impact scoring, stakeholder sign-off, and rollout playbook.\n"
                "- Cut rollout risk by requiring a 14-day shadow comparison before any rule moves to enforcement."
            ),
            sensitivity="L0",
        )
        s3 = self.ingest_source(
            title="Q1–Q3 Structured Hiring & Onboarding Playbook",
            channel="notion",
            event_date="2024-04-12",
            author="Maya Lin",
            raw_text=(
                "Rebuilt intake rubrics, work-sample scorecards, and 30-60-90 onboarding checklists across Product, Ops, and Solutions.\n"
                "Partnered with Elena Ortiz (Recruiting Lead) and 6 hiring managers.\n"
                "Outcome: cut time-to-decision from 34 days to 19 days across 42 hires while improving 90-day manager ramp ratings from 3.6 to 4.5/5."
            ),
            sensitivity="L0",
        )
        s4 = self.ingest_source(
            title="Harbor Health Clinic Rollout Deck & Postmortem",
            channel="slides",
            event_date="2022-11-08",
            author="Maya Lin",
            raw_text=(
                "Slide 4 — Bottleneck: Clinic onboarding stalled at 6 weeks because EHR mapping and staff training ran sequentially.\n"
                "Slide 7 — Change: Split onboarding into parallel readiness tracks with an automated pre-flight checklist.\n"
                "Slide 11 — Result: Cut median clinic launch time from 42 days to 16 days across 28 clinics; co-led with Clinical Ops."
            ),
            sensitivity="L0",
        )
        # 2 Unlinked inbox sources so Inbox Triage & Vault linking work right away
        self.ingest_source(
            title="Q4 Executive Planning Forum (Calendar Series)",
            channel="calendar",
            event_date="2025-01-15",
            author="Maya Lin",
            raw_text=(
                "Recurring bi-weekly forum: Q4/Q1 Enterprise Readiness & Risk Roadmap.\n"
                "Facilitated agenda across VP Product, Risk Engineering, and Enterprise Solutions. "
                "Tracked launch blockers for European banking deployments and quarterly hiring capacity."
            ),
            sensitivity="L0",
        )
        self.ingest_source(
            title="Prototype note — Automated Postmortem Digest Script",
            channel="doc",
            event_date="2025-02-02",
            author="Maya Lin",
            raw_text=(
                "Built a lightweight Python script over a weekend to summarize weekly incident notes into a 1-page digest for leadership. "
                "Adopted by 3 adjacent ops teams; shelved the Slack bot version after IT tightened webhook rules."
            ),
            sensitivity="L0",
        )

        # Registered blocked terms
        self.add_sensitive_term("AcmeBank", replacement="a Tier-1 European bank", category="customer")
        self.add_sensitive_term("$14.2M ARR", replacement="an eight-figure enterprise deal", category="metric")
        self.add_sensitive_term(">4 retries/10m per BIN", replacement="legacy velocity thresholds", category="proprietary")
        self.add_sensitive_term("Devon Park", replacement="Risk Engineering", category="person")

        # Tracked channel scans
        self.upsert_channel_scan(channel="slack", label="Slack", access_method="mcp", status="scanned", date_range_covered="2024–2025")
        self.upsert_channel_scan(channel="notion", label="Notion", access_method="mcp", status="scanned", date_range_covered="2023–2025")
        self.upsert_channel_scan(channel="transcript", label="Meeting Transcripts", access_method="mcp", status="scanning", date_range_covered="2024", remaining_notes="Add Q1 2025 reviews")
        self.upsert_channel_scan(channel="calendar", label="Google Calendar", access_method="mcp", status="declared")

        # Episodes (Flagship + Core + Proof Point)
        ep1 = self.upsert_episode(
            episode_id="ep-shadow-risk",
            role_id=r1["id"],
            title="Shadow-mode checkout risk evaluator for AcmeBank",
            start_date="2024-08",
            end_date="2024-11",
            status="shipped",
            importance=3,
            summary_l1=(
                "When AcmeBank ($14.2M ARR prospect) hit 11.4% false declines under our >4 retries/10m per BIN rule, "
                "I partnered with Devon Park in Risk Engineering to replace blind rule launches with a shadow-mode evaluator "
                "that replayed live traffic before enforcement."
            ),
            decisions=[
                "Refused a one-off merchant override and built a reusable 14-day shadow evaluation gate for all enterprise launches.",
                "Paired quantitative false-decline replay metrics with weekly merchant sign-off reviews.",
            ],
            shared_credit_l1="Co-built with Devon Park (Risk Engineering built the streaming replay pipeline; I led impact modeling, merchant readiness, and rollout governance).",
            outcome_l1="Cut European cohort false declines by 38% over 6 weeks with zero fraud-loss regression and unblocked the enterprise launch.",
            tags=["risk-systems", "enterprise-delivery", "experimentation"],
            capabilities=["Cross-Functional Launch", "Risk Operations", "Experiment Design"],
            source_refs=[s1["id"], s2["id"]],
        )
        ep2 = self.upsert_episode(
            episode_id="ep-hiring-ops",
            role_id=r1["id"],
            title="Structured hiring & 90-day onboarding system",
            start_date="2024-01",
            end_date="2024-07",
            status="shipped",
            importance=3,
            summary_l1=(
                "Inconsistent interview loops were stretching hiring past 5 weeks across Product and Ops. "
                "I redesigned role intake rubrics, work-sample scorecards, and 30-60-90 onboarding checklists alongside our Recruiting Lead."
            ),
            decisions=[
                "Replaced open-ended culture chats with anchored work-sample scorecards tied to first-90-day deliverables.",
                "Made intake calibration mandatory before opening any requisition.",
            ],
            shared_credit_l1="Partnered with Recruiting Lead Elena Ortiz and 6 hiring managers.",
            outcome_l1="Cut median time-to-decision from 34 to 19 days across 42 hires and lifted 90-day manager ramp scores from 3.6 to 4.5/5.",
            tags=["hiring", "operations", "org-design"],
            capabilities=["Hiring Operations", "Operating Cadences"],
            source_refs=[s3["id"]],
        )
        ep3 = self.upsert_episode(
            episode_id="ep-clinic-rollout",
            role_id=r2["id"],
            title="Parallelized multi-clinic launch playbook",
            start_date="2022-05",
            end_date="2022-11",
            status="shipped",
            importance=2,
            summary_l1=(
                "Clinic launches at Harbor Health were taking 6 weeks because EHR integration and staff training ran sequentially. "
                "I restructured rollout into parallel readiness tracks with an automated pre-flight checklist."
            ),
            decisions=[
                "Decoupled technical EHR mapping from clinician workflow training via a shared readiness gate.",
            ],
            shared_credit_l1="Co-led with Clinical Operations and Solutions Engineering.",
            outcome_l1="Reduced median clinic launch time from 42 days to 16 days across 28 clinics.",
            questions=["Who ran the checklist after the launch team stepped away?"],
            tags=["onboarding", "playbooks", "health-tech"],
            capabilities=["Program Delivery", "Process Redesign"],
            source_refs=[s4["id"]],
        )

        # Anchored claim
        self.upsert_claim(
            episode_id=ep1["id"],
            statement="EU cohort false declines dropped 38% over 6 weeks with zero fraud-loss regression.",
            kind="fact",
            status="supported",
            evidence_quotes=[{"source_id": s1["id"], "quote": "EU cohort false declines dropped 38% with zero fraud-loss regression."}],
        )

        # Pre-polished L2 & L3 tiers for ep1 and ep2 (leaving ep3 ready to demonstrate polishing!)
        self.set_tier_projection(
            episode_id=ep1["id"],
            tier="L2",
            title="Shadow-mode checkout risk evaluator for enterprise banking",
            scan_line="Replaced blind checkout rule launches with a shadow-mode evaluator so teams could test live European traffic safely—cutting false declines 38% with zero fraud regression.",
            summary=(
                "When elevated false declines threatened an eight-figure enterprise deal with a Tier-1 European bank, "
                "I replaced blind rule launches under legacy velocity thresholds with a reusable shadow-mode evaluator "
                "co-built with Risk Engineering—cutting European cohort false declines by 38% over six weeks with zero fraud regression."
            ),
            decisions=ep1["decisions"],
            outcome="Cut European cohort false declines by 38% over 6 weeks with zero fraud-loss regression.",
            shared_credit="Co-built with Risk Engineering (pipeline engineering) while I led impact modeling, merchant readiness, and launch governance.",
            approved=True,
        )
        self.set_tier_projection(
            episode_id=ep1["id"],
            tier="L3",
            title="Enterprise checkout risk modernization",
            scan_line="Co-built a shadow-mode risk evaluator to validate checkout rules on live traffic before rollout, cutting false declines by 38%.",
            summary="Built a shadow-mode risk evaluator with Risk Engineering so teams could validate checkout rules on live traffic before enforcement—cutting false declines 38% across a European rollout.",
            approved=True,
        )
        self.set_tier_projection(
            episode_id=ep2["id"],
            tier="L2",
            title="Structured hiring & 90-day onboarding system across 40+ hires",
            scan_line="Replaced ad-hoc interviews with calibrated rubrics and 90-day ramp plans across 42 hires, cutting hiring time from 34 to 19 days and lifting ramp scores to 4.5/5.",
            summary=(
                "To fix 5-week hiring bottlenecks across Product and Operations, I partnered with Recruiting and 6 hiring managers "
                "to replace ad-hoc loops with calibrated intake rubrics, work-sample scorecards, and 30-60-90 ramp plans—cutting "
                "time-to-decision from 34 to 19 days across 42 hires and lifting 90-day ramp scores from 3.6 to 4.5/5."
            ),
            decisions=ep2["decisions"],
            outcome="Cut time-to-decision from 34 to 19 days across 42 hires; 90-day ramp scores rose from 3.6 to 4.5/5.",
            shared_credit="Partnered with Recruiting Leadership and 6 hiring managers.",
            approved=True,
        )
        self.set_tier_projection(
            episode_id=ep2["id"],
            tier="L3",
            title="Structured hiring & onboarding at scale",
            scan_line="Redesigned interview scorecards and 90-day onboarding across 42 hires, cutting hiring time by 44% while raising ramp scores.",
            summary="Redesigned interview scorecards and 90-day onboarding across 42 hires, cutting time-to-decision by 44% while raising new-hire ramp scores.",
            approved=True,
        )
        # Narratives: the same stories read by kind of work, and by stretch of time
        self.upsert_narrative(
            narrative_id="theme-launches",
            kind="theme",
            title="Launches & rollouts",
            summary_l1="Getting something risky into production without betting the launch on it: prove it in parallel first, then widen.",
            episode_ids=[ep1["id"], ep3["id"]],
            sort_order=0,
        )
        self.upsert_narrative(
            narrative_id="theme-hiring-cadence",
            kind="theme",
            title="Hiring & operating cadence",
            summary_l1="Replacing judgment calls made from memory with a shared rubric and a rhythm the whole team can run.",
            episode_ids=[ep2["id"]],
            sort_order=1,
        )
        self.upsert_narrative(
            narrative_id="period-2022-h2",
            kind="period",
            title="Run clinic launches in parallel",
            period_label="May–Nov 2022",
            start_date="2022-05",
            end_date="2022-11",
            summary_l1="Launches queued behind each other because integration and training ran one after the other.",
            points=[
                "Split EHR mapping and clinician training into parallel readiness tracks.",
                "Added a pre-flight checklist both tracks had to pass before a go-live date was set.",
            ],
            episode_ids=[ep3["id"]],
            source_refs=[s4["id"]],
            sort_order=0,
        )
        self.upsert_narrative(
            narrative_id="period-2024-h1",
            kind="period",
            title="Make hiring decisions comparable",
            period_label="Jan–Jul 2024",
            start_date="2024-01",
            end_date="2024-07",
            summary_l1="Loops differed by manager, so candidates were hard to compare and decisions dragged.",
            points=[
                "Made intake calibration a condition of opening a requisition.",
                "Tied work-sample scorecards to what the hire would deliver in the first 90 days.",
            ],
            tension_l1="Managers wanted to keep their own interview style; the rubric had to earn its place.",
            episode_ids=[ep2["id"]],
            source_refs=[s3["id"]],
            sort_order=1,
        )
        self.upsert_narrative(
            narrative_id="period-2024-h2",
            kind="period",
            title="Prove the risk rule before enforcing it",
            period_label="Aug–Nov 2024",
            start_date="2024-08",
            end_date="2024-11",
            summary_l1="An enterprise launch was blocked by false declines from a rule nobody could test safely.",
            points=[
                "Turned down a one-off merchant override in favour of a reusable shadow gate.",
                "Reviewed replay results with the merchant every week until sign-off.",
            ],
            approach_l1="Replay live traffic against the new rule for 14 days, then enforce.",
            questions=["Which later launches used the gate without the original team?"],
            episode_ids=[ep1["id"]],
            source_refs=[s1["id"], s2["id"]],
            sort_order=2,
        )

        self.upsert_narrative(
            narrative_id="era-2024",
            kind="era",
            title="Make launches and hiring repeatable",
            period_label="2024",
            start_date="2024-01",
            end_date="2024-12",
            points=["Two different problems, one habit: write the gate down before the next case arrives."],
        )
        self.upsert_narrative(
            narrative_id="telling-interview-shadow-risk",
            kind="telling",
            audience="Interview",
            title="I would not ship a rule I could not test",
            summary_l1="Judgment under commercial pressure, and building for the next launch as well as this one.",
            points=[
                "Situation: an enterprise deal was stuck behind false declines from one retry rule.",
                "Decision: no one-off override. Replay live traffic against the new rule for 14 days first.",
                "What happened: false declines fell 38% over six weeks with no rise in fraud loss.",
                "Shared work: Risk Engineering built the replay pipeline.",
            ],
            episode_ids=[ep1["id"]],
        )
        self.upsert_narrative(
            narrative_id="signal-launch-judgment",
            kind="signal",
            title="Launch judgment",
            summary_l1="Slows a risky launch down just enough to prove it, then makes the proof reusable.",
            episode_ids=[ep1["id"]],
        )
        self.upsert_narrative(
            narrative_id="arc-throughline",
            kind="arc",
            audience="Intro",
            title="Operations that other people can run",
            summary_l1="I look for the step everyone is doing from memory and turn it into something the team can run without me.",
        )

        from .reflection import propose_pattern, work_profile
        revisions = {i["topic"]: i["revision"] for i in work_profile(self)["items"]}
        propose_pattern(
            self, topic="pattern", revision=revisions["pattern"],
            observation="You helped two teams decide what to measure. Hiring managers scored work samples against the first 90 days of the job. In risk, you agreed to review false declines each week before switching on a new rule.",
            boundary="The clinic rollout took a different approach. You and Clinical Ops ran training and data mapping together to avoid waiting for one to finish.",
            question="Did you enjoy designing the test more, or getting people to agree on what would count as a good result?",
            episode_ids=[ep2["id"], ep1["id"]], source_refs=[s3["id"], s2["id"], s1["id"]], counter_refs=[s4["id"]],
            comparison={
                "scope": "comparison",
                "alternative": "A hiring panel and a risk team both need checks. The job itself may explain the similarity.",
                "search": "Compared the onboarding playbook with the risk discussion and an earlier clinic rollout.",
                "cases": [
                    {"event": "intake", "kind": "support", "setting": "Hiring",
                     "summary": "With the recruiting lead and six managers, you cut decision time from 34 to 19 days across 42 hires. Managers’ 90-day ratings rose from 3.6 to 4.5 out of 5.",
                     "action": {"source_id": s3["id"], "quote": "Rebuilt intake rubrics, work-sample scorecards, and 30-60-90 onboarding checklists"},
                     "later": {"source_id": s3["id"], "quote": "cut time-to-decision from 34 days to 19 days across 42 hires while improving 90-day manager ramp ratings from 3.6 to 4.5/5", "kind": "record"}},
                    {"event": "rule", "kind": "support", "setting": "Risk",
                     "summary": "Engineering built the replay system. You led scoring and sign-off. In six weeks, false declines fell 38% in the European group with no rise in fraud loss.",
                     "action": {"source_id": s2["id"], "quote": "owned merchant impact scoring, stakeholder sign-off, and rollout playbook"},
                     "later": {"source_id": s1["id"], "quote": "Result after 6 weeks: EU cohort false declines dropped 38% with zero fraud-loss regression.", "kind": "record"}},
                    {"event": "rollout", "kind": "challenge", "setting": "Clinics",
                     "summary": "The median launch took 16 days across 28 clinics, down from 42.",
                     "action": {"source_id": s4["id"], "quote": "Split onboarding into parallel readiness tracks"},
                     "later": {"source_id": s4["id"], "quote": "from 42 days to 16 days across 28 clinics", "kind": "record"}},
                ],
            },
        )
        propose_pattern(
            self, topic="decisions", revision=revisions["decisions"],
            observation="When a customer hit a high false-decline rate, you backed a test before changing the rule. After six weeks, false declines in the European group were down 38%.",
            boundary="An engineer suggested the replay. You proposed reviewing the rates together before switching over.",
            question="What would have persuaded you to make an exception for just this customer?",
            episode_ids=[ep1["id"]], source_refs=[s2["id"]], counter_refs=[s1["id"]],
        )
        return {"loaded": True, "counts": self.get_status()["counts"]}

    # ── Helpers ──────────────────────────────────────────────────────────────

    def _validate_source_refs(self, refs: list[str]) -> list[str]:
        unique = list(dict.fromkeys(r.strip() for r in refs if r.strip()))
        for start in range(0, len(unique), 500):
            batch = unique[start:start + 500]
            marks = ",".join("?" for _ in batch)
            found = {row[0] for row in self.conn.execute(f"SELECT id FROM sources WHERE id IN ({marks})", batch)}
            for sid in batch:
                if sid not in found:
                    raise KeyError(f"Referenced source_id does not exist in vault: {sid}")
        return unique

    @staticmethod
    def _format_period(start: str, end: str, current: bool) -> str:
        if start and current:
            return f"{start}–Present"
        if start and end:
            return f"{start}–{end}"
        return start or end or ""

    def _log(self, action: str, detail: dict[str, Any]) -> None:
        self.conn.execute(
            "INSERT INTO activity_log(timestamp, action, detail_json) VALUES (?,?,?)",
            (now_iso(), action, json.dumps(detail, ensure_ascii=False)),
        )
