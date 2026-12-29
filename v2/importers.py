"""Multi-channel local importers for Career Context AI v2 (zero external dependencies).

Supports:
- folder / file: Markdown, TXT, HTML (cleaned), JSON, CSV (resumes, notes, Google Docs exports)
- github: local git repo history (`git log`) OR GitHub PR/Issue/RFC JSON exports
- slack: standard Slack workspace export folder (channels.json + <channel>/*.json, threaded)
- notion: Notion Markdown/CSV export folder (strips 32-char Notion UUID filename suffixes)
- linkedin: LinkedIn data export folder/CSVs (Profile.csv, Positions.csv, Shares.csv, Articles)
- x: X/Twitter data archive (tweets.js or tweets.json)
- substack: Substack RSS/Atom XML feed OR exported HTML/CSV posts
- direct: single pasted text / voice-note / live-connector capture passed by the user's LLM
"""
from __future__ import annotations

import base64
import csv
import email.utils
import html
import io
import json
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
import zlib
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterator

from .db import CareerVault, slugify
from .reflection import import_reading

TEXT_EXTENSIONS = {".md", ".markdown", ".txt", ".rst", ".org", ".html", ".htm", ".json", ".csv", ".docx", ".pdf"}
NOTION_ID_SUFFIX = re.compile(r"\s+[0-9a-f]{32}$", re.IGNORECASE)


def _decode_pdf_literal(raw: bytes) -> str:
    """Unescape a PDF literal string (...) into clean Unicode text."""
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        ch = raw[i]
        if ch == 92 and i + 1 < n:  # backslash
            nxt = raw[i + 1]
            escapes = {ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("b"): 8, ord("f"): 12, 40: 40, 41: 41, 92: 92}
            if nxt in escapes:
                out.append(escapes[nxt])
                i += 2
            elif nxt in (10, 13):  # line continuation
                i += 2
                if nxt == 13 and i < n and raw[i] == 10:
                    i += 1
            elif 48 <= nxt <= 55:  # octal \ddd
                oct_digits = bytes([nxt])
                i += 2
                for _ in range(2):
                    if i < n and 48 <= raw[i] <= 55:
                        oct_digits += bytes([raw[i]])
                        i += 1
                    else:
                        break
                out.append(int(oct_digits, 8) & 0xFF)
            else:
                out.append(nxt)
                i += 2
        else:
            out.append(ch)
            i += 1
    b = bytes(out)
    if b.startswith(b"\xfe\xff"):
        return b[2:].decode("utf-16-be", errors="ignore")
    if b.startswith(b"\xff\xfe"):
        return b[2:].decode("utf-16-le", errors="ignore")
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("latin-1", errors="ignore")


def _extract_pdf_text_stdlib(data: bytes) -> str:
    """Pure-stdlib fallback PDF text extractor for uncompressed & FlateDecode text streams."""
    chunks: list[bytes] = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        stream = m.group(1)
        for candidate in (stream,):
            try:
                chunks.append(zlib.decompress(candidate))
            except Exception:
                try:
                    chunks.append(zlib.decompress(candidate, -zlib.MAX_WBITS))
                except Exception:
                    if b"BT" in candidate and b"ET" in candidate:
                        chunks.append(candidate)
    if not chunks and b"BT" in data:
        chunks.append(data)

    lines: list[str] = []
    for content in chunks:
        for block in re.findall(rb"BT\b(.*?)\bET", content, re.S):
            parts: list[str] = []
            # Match TJ arrays [(...) -120 (...)] TJ or single literal (...) Tj / ' / "
            for tok in re.finditer(
                rb"\[((?:\\.|[^\]])*?)\]\s*TJ|\(((?:\\.|[^\)])*?)\)\s*(?:Tj|'|\"|\s*Tj)",
                block,
                re.S,
            ):
                if tok.group(1) is not None:
                    arr_parts = [_decode_pdf_literal(lit) for lit in re.findall(rb"\(((?:\\.|[^\)])*?)\)", tok.group(1), re.S)]
                    piece = "".join(arr_parts)
                else:
                    piece = _decode_pdf_literal(tok.group(2) or b"")
                piece = piece.replace("\x00", "")
                if piece:
                    parts.append(piece)
            joined = " ".join(p.strip() for p in parts if p.strip())
            if joined:
                lines.append(joined)
    text = "\n".join(lines)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text


def extract_pdf_bytes(data: bytes) -> str:
    """Extract readable text from a PDF using optional PDF libraries, pdftotext, or pure Python stdlib."""
    if not data.lstrip().startswith(b"%PDF"):
        raise ValueError("Invalid PDF file header.")

    # 1. Optional installed Python PDF readers (pypdf / PyPDF2 / PyMuPDF)
    for mod_name in ("pypdf", "PyPDF2"):
        try:
            mod = __import__(mod_name)
            reader = mod.PdfReader(io.BytesIO(data))
            txt = "\n\n".join((page.extract_text() or "").strip() for page in reader.pages).strip()
            if len(txt) >= 20:
                return txt
        except Exception:
            pass
    try:
        fitz = __import__("fitz")
        doc = fitz.open(stream=data, filetype="pdf")
        txt = "\n\n".join(page.get_text("text").strip() for page in doc).strip()
        if len(txt) >= 20:
            return txt
    except Exception:
        pass

    # 2. Optional system `pdftotext` (poppler) if available on PATH
    if shutil.which("pdftotext"):
        try:
            with tempfile.TemporaryDirectory() as tmp:
                in_pdf = Path(tmp) / "in.pdf"
                in_pdf.write_bytes(data)
                proc = subprocess.run(
                    ["pdftotext", "-layout", str(in_pdf), "-"],
                    capture_output=True, text=True, timeout=20, check=False,
                )
                if proc.returncode == 0 and len(proc.stdout.strip()) >= 20:
                    return proc.stdout.strip()
        except Exception:
            pass

    # 3. Pure Python stdlib FlateDecode + BT/ET text operator fallback
    txt = _extract_pdf_text_stdlib(data)
    if len(txt) >= 20:
        return txt

    raise ValueError(
        "Could not extract selectable text from this PDF (it may be a scanned image or use custom font encoding). "
        "Tip: install `pip install pypdf`, export as .docx/.txt, or paste the text into Quick Note."
    )


def extract_docx_bytes(data: bytes) -> str:
    """Extract clean paragraph text from a .docx archive using pure Python stdlib."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError("Invalid .docx file: missing word/document.xml")
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    paragraphs: list[str] = []
    for p in root.iter():
        if p.tag.endswith("}p") or p.tag == "p":
            runs = [t.text for t in p.iter() if (t.tag.endswith("}t") or t.tag == "t") and t.text]
            line = "".join(runs).strip()
            if line:
                paragraphs.append(line)
    return "\n\n".join(paragraphs)


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip = False
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "noscript"):
            self._skip = True
        elif tag in ("p", "div", "br", "li", "h1", "h2", "h3", "h4", "tr"):
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "noscript"):
            self._skip = False

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._parts.append(data)

    def text(self) -> str:
        raw = html.unescape("".join(self._parts))
        return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", raw)).strip()


def strip_html(raw_html: str) -> str:
    parser = _HTMLTextExtractor()
    parser.feed(raw_html)
    return parser.text()


def _iso_date(raw: str) -> str:
    raw = (raw or "").strip()
    if not raw:
        return ""
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", raw)
    if m:
        return m.group(1)
    # RFC-2822 (RSS pubDate / Twitter created_at)
    for parser in (
        lambda s: email.utils.parsedate_to_datetime(s),
        lambda s: datetime.strptime(s, "%a %b %d %H:%M:%S %z %Y"),
        lambda s: datetime.strptime(s, "%b %Y"),
        lambda s: datetime.strptime(s, "%Y/%m/%d"),
    ):
        try:
            dt = parser(raw)
            return dt.strftime("%Y-%m-%d")
        except Exception:
            pass
    # Unix timestamp string (Slack ts: "1726675200.000100")
    if re.match(r"^\d{10}(\.\d+)?$", raw):
        dt = datetime.fromtimestamp(float(raw), tz=timezone.utc)
        return dt.strftime("%Y-%m-%d")
    return raw[:10] if re.match(r"^\d{4}", raw) else ""


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


# ── 1. Generic Folder / File (Resumes, Docs, Google Docs exports, Notes) ────

def import_folder(
    vault: CareerVault,
    target: str | Path,
    *,
    channel: str = "doc",
    sensitivity: str = "L0",
    scope: str = "",
) -> dict[str, Any]:
    root = Path(target).expanduser().resolve()
    files = [root] if root.is_file() else sorted(
        p for p in root.rglob("*")
        if p.is_file() and p.suffix.lower() in TEXT_EXTENSIONS
        and not any(part.startswith(".") for part in p.relative_to(root).parts)
    )
    ingested: list[dict[str, Any]] = []
    for path in files:
        if path.suffix.lower() == ".docx":
            raw = extract_docx_bytes(path.read_bytes())
        elif path.suffix.lower() == ".pdf":
            raw = extract_pdf_bytes(path.read_bytes())
        else:
            raw = _read_text(path)
            if path.suffix.lower() in (".html", ".htm"):
                raw = strip_html(raw)
        if not raw.strip():
            continue
        title = path.stem.replace("_", " ").replace("-", " ").strip()
        rel = str(path.relative_to(root)) if root.is_dir() else path.name
        res = vault.ingest_source(
            title=title,
            raw_text=raw,
            channel=channel,
            locator=rel,
            scope=scope or f"Imported local file ({rel})",
            sensitivity=sensitivity,
            metadata={"filename": path.name, "extension": path.suffix.lower()},
        )
        ingested.append(res)
    return {"importer": "folder", "channel": channel, "count": len(ingested), "items": ingested}


# ── 2. GitHub (PR/Issue JSON export OR local git repo history) ──────────────

def _git_history(path: Path, author_filter: str, limit: int | None) -> Iterator[list[str]]:
    """Stream commit metadata and multiline messages without reading source code."""
    cmd = ["git", "-C", str(path), "log", "--format=%H%x1f%an%x1f%ad%x1f%s%x1f%b%x00", "--date=short"]
    if limit is not None:
        if limit < 0:
            raise ValueError("max_commits must be nonnegative")
        cmd.append(f"--max-count={limit + 1}")  # one lookahead to disclose truncation
    if author_filter:
        cmd.append(f"--author={author_filter}")
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, encoding="utf-8", errors="replace") as proc:
        assert proc.stdout is not None
        record = []
        for line in proc.stdout:
            record.append(line)
            if line.endswith("\x00\n"):
                yield "".join(record)[:-2].split("\x1f", 4)
                record.clear()
        if proc.wait():
            raise subprocess.CalledProcessError(proc.returncode, cmd)


def import_github(
    vault: CareerVault,
    target: str | Path,
    *,
    author_filter: str = "",
    max_commits: int | None = None,
    sensitivity: str = "L1",
) -> dict[str, Any]:
    path = Path(target).expanduser().resolve()
    ingested: list[dict[str, Any]] = []

    if path.is_file() and path.suffix.lower() == ".json":
        payload = json.loads(_read_text(path))
        records = payload if isinstance(payload, list) else payload.get("items", payload.get("pull_requests", [payload]))
        for rec in records:
            if not isinstance(rec, dict):
                continue
            title = rec.get("title") or f"GitHub #{rec.get('number', 'item')}"
            body = rec.get("body") or ""
            comments = rec.get("comments") or []
            if isinstance(comments, list):
                comment_lines = [
                    f"- {c.get('author', c.get('user', {}).get('login', 'reviewer'))}: {c.get('body', '')}"
                    for c in comments if isinstance(c, dict) and c.get("body")
                ]
                if comment_lines:
                    body = f"{body}\n\nDiscussion:\n" + "\n".join(comment_lines)
            author = rec.get("author") or (rec.get("user") or {}).get("login", "")
            if isinstance(author, dict):
                author = author.get("login", "")
            if author_filter and author_filter.lower() not in str(author).lower():
                continue
            event_date = _iso_date(rec.get("merged_at") or rec.get("created_at") or rec.get("date") or "")
            url = rec.get("html_url") or rec.get("url") or ""
            state = rec.get("state", "")
            prefix = f"[PR/Issue #{rec.get('number', '')} | state={state} | author={author}]\n"
            res = vault.ingest_source(
                title=title,
                raw_text=(prefix + body).strip(),
                channel="github",
                author=str(author),
                event_date=event_date,
                url=url,
                locator=f"github:{path.name}#{rec.get('number', '')}",
                scope="GitHub PR/Issue JSON export",
                sensitivity=sensitivity,
                metadata={"number": rec.get("number"), "state": state, "repo": rec.get("repo", "")},
            )
            ingested.append(res)
        return {"importer": "github_json", "count": len(ingested), "items": ingested}

    if (path / ".git").exists():
        has_more = False
        for sha, author, date, subj, body in _git_history(path, author_filter, max_commits):
            if max_commits is not None and len(ingested) >= max_commits:
                has_more = True
                continue
            body = body.strip()
            raw = f"Commit {sha[:10]} ({date}) by {author}\n{subj}\n\n{body}".strip()
            res = vault.ingest_source(
                title=f"[{path.name}] {subj[:80]}",
                raw_text=raw,
                channel="github",
                author=author,
                event_date=date,
                locator=f"git:{path.name}@{sha[:10]}",
                scope=f"Local git commit in {path.name}",
                sensitivity=sensitivity,
                metadata={"repo": path.name, "sha": sha},
            )
            ingested.append(res)
        return {"importer": "github_git_log", "count": len(ingested), "items": ingested, "has_more": has_more}

    raise ValueError(f"Expected a GitHub JSON export file or local git repo at {path}")


# ── 3. Slack Export (Standard Workspace Export Folder or Single Channel JSON) ─

_SLACK_NOISE_SUBTYPES = frozenset({
    "channel_join", "channel_leave", "channel_purpose", "channel_topic",
    "channel_name", "channel_archive", "channel_unarchive", "bot_add", "bot_remove",
})


def _quarter_label(date_str: str) -> str:
    m = re.match(r"^(\d{4})-(\d{2})", date_str or "")
    if not m:
        return "undated"
    yr, mo = int(m.group(1)), int(m.group(2))
    q = ((mo - 1) // 3) + 1
    return f"{yr}-Q{q}"


def import_slack(
    vault: CareerVault,
    target: str | Path,
    *,
    sensitivity: str = "L0",
    author_filter: str = "",
    group_by: str = "auto",
    max_digest_chars: int = 75_000,
) -> dict[str, Any]:
    """Import a Slack workspace export folder or single channel JSON.

    group_by:
      - 'thread': 1 source per thread/message (best for small exports)
      - 'quarter': 1 compact digest source per (channel, YYYY-Q#), keeping author_filter
        messages + thread/neighbor context so 30k+ message archives stay fast and searchable
      - 'auto' (default): uses 'quarter' when total messages > 400, else 'thread'
    """
    if group_by not in ("auto", "thread", "quarter"):
        raise ValueError("group_by must be one of: auto, thread, quarter")

    path = Path(target).expanduser().resolve()
    users: dict[str, str] = {}
    if path.is_dir() and (path / "users.json").is_file():
        for u in json.loads(_read_text(path / "users.json")):
            if isinstance(u, dict) and u.get("id"):
                profile = u.get("profile") or {}
                users[u["id"]] = profile.get("real_name") or u.get("name") or u["id"]

    json_files: list[tuple[str, Path]] = []
    if path.is_file():
        json_files.append((path.stem, path))
    else:
        for child in sorted(path.iterdir()):
            if child.is_dir():
                for jf in sorted(child.glob("*.json")):
                    json_files.append((child.name, jf))

    # Replies may be in a different daily file from their parent. Group before filtering.
    by_channel: dict[str, list[dict[str, Any]]] = {}
    total_messages = 0
    for channel_name, jf in json_files:
        messages = json.loads(_read_text(jf))
        if not isinstance(messages, list):
            continue
        clean_msgs = [
            m for m in messages
            if isinstance(m, dict)
            and (m.get("text") or "").strip()
            and m.get("subtype") not in _SLACK_NOISE_SUBTYPES
        ]
        if clean_msgs:
            by_channel.setdefault(channel_name, []).extend(clean_msgs)
            total_messages += len(clean_msgs)

    mode = ("quarter" if total_messages > 400 else "thread") if group_by == "auto" else group_by
    af_low = author_filter.strip().lower()

    def _resolve_author(m: dict[str, Any]) -> str:
        uid = m.get("user") or m.get("username") or "unknown"
        return users.get(uid, uid)

    def _matches_author(m: dict[str, Any]) -> bool:
        if not af_low:
            return True
        uid = str(m.get("user") or m.get("username") or "").lower()
        name = _resolve_author(m).lower()
        return af_low in name or af_low == uid

    ingested: list[dict[str, Any]] = []
    if mode == "thread":
        for channel_name, messages in sorted(by_channel.items()):
            threads: dict[str, list[dict[str, Any]]] = {}
            for idx, msg in enumerate(messages):
                key = msg.get("thread_ts") or msg.get("ts") or f"undated-{idx}"
                threads.setdefault(key, []).append(msg)

            for thread_ts, msgs in threads.items():
                msgs.sort(key=lambda m: float(m.get("ts", 0)))
                if af_low and not any(_matches_author(m) for m in msgs):
                    continue
                lines = []
                authors = []
                for m in msgs:
                    name = _resolve_author(m)
                    if name not in authors:
                        authors.append(name)
                    lines.append(f"{name}: {m.get('text', '').strip()}")
                event_date = _iso_date(thread_ts)
                first_line = msgs[0].get("text", "")[:72].replace("\n", " ")
                res = vault.ingest_source(
                    title=f"#{channel_name} ({event_date}): {first_line}",
                    raw_text="\n".join(lines),
                    channel="slack",
                    author=", ".join(authors[:5]),
                    event_date=event_date,
                    locator=f"slack:#{channel_name}/{thread_ts}",
                    scope=f"Slack export thread from #{channel_name}",
                    sensitivity=sensitivity,
                    metadata={"slack_channel": channel_name, "message_count": len(msgs), "group_by": "thread"},
                )
                ingested.append(res)
        return {"importer": "slack", "group_by": mode, "count": len(ingested), "items": ingested}

    # Quarter-digest mode: merge channel messages chronologically, keep user + thread/neighbor context
    for channel_name, msgs in sorted(by_channel.items()):
        msgs.sort(key=lambda m: float(m.get("ts", 0)))
        if af_low:
            authored_threads = {
                m.get("thread_ts") or m.get("ts")
                for m in msgs
                if _matches_author(m) and (m.get("thread_ts") or m.get("ts"))
            }
            keep_idx: set[int] = set()
            for idx, m in enumerate(msgs):
                tkey = m.get("thread_ts") or m.get("ts")
                if _matches_author(m) or tkey in authored_threads:
                    keep_idx.add(idx)
                    if idx > 0:
                        keep_idx.add(idx - 1)
                    if idx + 1 < len(msgs):
                        keep_idx.add(idx + 1)
            selected = [msgs[i] for i in sorted(keep_idx)]
        else:
            selected = msgs

        by_quarter: dict[str, list[dict[str, Any]]] = {}
        for m in selected:
            d = _iso_date(str(m.get("ts") or ""))
            by_quarter.setdefault(_quarter_label(d), []).append(m)

        for qlabel, qmsgs in sorted(by_quarter.items()):
            # Chunk safely under max_digest_chars without splitting individual messages
            parts: list[list[tuple[str, str, str]]] = []
            cur_part: list[tuple[str, str, str]] = []
            cur_chars = 0
            for m in qmsgs:
                d = _iso_date(str(m.get("ts") or ""))
                author = _resolve_author(m)
                body = re.sub(r"\n{3,}", "\n\n", (m.get("text") or "").strip())
                line = f"[{d or 'undated'}] {author}: {body}"
                if cur_part and cur_chars + len(line) + 1 > max_digest_chars:
                    parts.append(cur_part)
                    cur_part = []
                    cur_chars = 0
                cur_part.append((d, author, line))
                cur_chars += len(line) + 1
            if cur_part:
                parts.append(cur_part)

            for part_idx, part in enumerate(parts, start=1):
                raw_digest = "\n".join(line for _, _, line in part)
                authors = list(dict.fromkeys(a for _, a, _ in part))
                dates = [d for d, _, _ in part if d]
                event_date = dates[0] if dates else ""
                suffix = f" (Part {part_idx}/{len(parts)})" if len(parts) > 1 else ""
                res = vault.ingest_source(
                    title=f"#{channel_name} ({qlabel}) — Slack digest ({len(part)} msgs){suffix}",
                    raw_text=raw_digest,
                    channel="slack",
                    author=", ".join(authors[:6]),
                    event_date=event_date,
                    locator=f"slack:#{channel_name}/{qlabel}#p{part_idx}",
                    scope=f"Slack quarterly digest from #{channel_name} ({qlabel})",
                    sensitivity=sensitivity,
                    metadata={
                        "slack_channel": channel_name,
                        "quarter": qlabel,
                        "message_count": len(part),
                        "author_filter": author_filter,
                        "group_by": "quarter",
                    },
                )
                ingested.append(res)

    return {"importer": "slack", "group_by": mode, "count": len(ingested), "items": ingested}


# ── 4. Notion Export Folder (Strips 32-char UUID Suffixes) ──────────────────

def import_notion(
    vault: CareerVault,
    target: str | Path,
    *,
    sensitivity: str = "L0",
    skip_all_views: bool = True,
) -> dict[str, Any]:
    root = Path(target).expanduser().resolve()
    files = [root] if root.is_file() else sorted(
        p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in (".md", ".csv", ".html")
    )
    ingested: list[dict[str, Any]] = []
    for path in files:
        # Notion database exports emit duplicate `*_all.csv` / `*_all.md` views alongside the primary table
        if skip_all_views and root.is_dir() and path.stem.lower().endswith("_all"):
            continue
        raw = _read_text(path)
        if path.suffix.lower() == ".html":
            raw = strip_html(raw)
        if not raw.strip():
            continue
        clean_title = NOTION_ID_SUFFIX.sub("", path.stem).strip() or path.stem
        # Try to extract a date from Notion frontmatter/header lines like "Date: 2024-08-12"
        m = re.search(r"^(?:Date|Created|Updated):\s*(.+)$", raw[:600], re.IGNORECASE | re.MULTILINE)
        event_date = _iso_date(m.group(1)) if m else ""
        rel = str(path.relative_to(root)) if root.is_dir() else path.name
        res = vault.ingest_source(
            title=clean_title,
            raw_text=raw,
            channel="notion",
            event_date=event_date,
            locator=f"notion:{rel}",
            scope=f"Notion export ({rel})",
            sensitivity=sensitivity,
        )
        ingested.append(res)
    return {"importer": "notion", "count": len(ingested), "items": ingested}


# ── 5. LinkedIn Data Export (Positions.csv, Shares.csv, Profile.csv) ────────

def import_linkedin(
    vault: CareerVault,
    target: str | Path,
    *,
    auto_create_roles: bool = True,
    sensitivity: str = "L3",
) -> dict[str, Any]:
    root = Path(target).expanduser().resolve()
    ingested: list[dict[str, Any]] = []
    roles_created = 0

    def read_csv(p: Path) -> list[dict[str, str]]:
        with p.open("r", encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    files = [root] if root.is_file() else sorted(root.rglob("*.csv"))
    for p in files:
        low = p.name.lower()
        rows = read_csv(p)
        if "position" in low:
            for idx, r in enumerate(rows):
                company = r.get("Company Name") or r.get("Company") or ""
                title = r.get("Title") or ""
                desc = r.get("Description") or ""
                started = _iso_date(r.get("Started On") or "")
                finished = _iso_date(r.get("Finished On") or "")
                raw = f"Role: {title} at {company}\nDates: {started or '?'} to {finished or 'Present'}\n\n{desc}".strip()
                res = vault.ingest_source(
                    title=f"LinkedIn Role: {title} @ {company}",
                    raw_text=raw,
                    channel="linkedin",
                    event_date=started,
                    locator=f"linkedin:{p.name}#{idx + 1}",
                    scope="LinkedIn Positions export",
                    sensitivity=sensitivity,
                )
                ingested.append(res)
                if auto_create_roles and title:
                    vault.upsert_role(
                        title=title,
                        organization=company,
                        start_date=started,
                        end_date=finished,
                        is_current=not bool(finished),
                        summary_l1=desc,
                        source_refs=[res["id"]],
                    )
                    roles_created += 1
        elif "share" in low or "post" in low:
            for idx, r in enumerate(rows):
                commentary = (r.get("ShareCommentary") or r.get("Commentary") or r.get("Text") or "").strip()
                if not commentary:
                    continue
                date = _iso_date(r.get("Date") or "")
                url = r.get("ShareLink") or r.get("Url") or ""
                res = vault.ingest_source(
                    title=f"LinkedIn post ({date}): {commentary[:64]}",
                    raw_text=commentary,
                    channel="linkedin",
                    event_date=date,
                    url=url,
                    locator=f"linkedin:{p.name}#{idx + 1}",
                    scope="LinkedIn public post export",
                    sensitivity="L3",
                )
                ingested.append(res)
        elif "profile" in low and rows:
            r = rows[0]
            name = f"{r.get('First Name', '')} {r.get('Last Name', '')}".strip()
            headline = r.get("Headline") or ""
            summary = r.get("Summary") or ""
            raw = f"Name: {name}\nHeadline: {headline}\n\n{summary}".strip()
            if raw:
                res = vault.ingest_source(
                    title=f"LinkedIn Profile: {name or 'Self'}",
                    raw_text=raw,
                    channel="linkedin",
                    locator=f"linkedin:{p.name}",
                    scope="LinkedIn Profile export",
                    sensitivity="L3",
                )
                ingested.append(res)
    return {"importer": "linkedin", "count": len(ingested), "roles_created": roles_created, "items": ingested}


# ── 6. X / Twitter Archive (tweets.js or tweets.json) ───────────────────────

def import_x(
    vault: CareerVault,
    target: str | Path,
    *,
    min_chars: int = 40,
    exclude_retweets: bool = True,
    handle: str = "",
) -> dict[str, Any]:
    path = Path(target).expanduser().resolve()
    raw = _read_text(path).strip()
    # Standard X archive starts with `window.YTD.tweets.part0 = [...]`
    if "=" in raw[:80] and not raw.startswith("[") and not raw.startswith("{"):
        raw = raw.split("=", 1)[1].strip().rstrip(";")
    data = json.loads(raw)
    if not isinstance(data, list):
        data = [data]

    ingested: list[dict[str, Any]] = []
    for entry in data:
        tw = entry.get("tweet", entry) if isinstance(entry, dict) else {}
        text = (tw.get("full_text") or tw.get("text") or "").strip()
        if not text or len(text) < min_chars:
            continue
        if exclude_retweets and text.startswith("RT @"):
            continue
        tid = str(tw.get("id_str") or tw.get("id") or "")
        date = _iso_date(tw.get("created_at") or "")
        url = f"https://x.com/{handle}/status/{tid}" if (handle and tid) else ""
        res = vault.ingest_source(
            title=f"X post ({date}): {text[:64].replace(chr(10), ' ')}",
            raw_text=text,
            channel="x",
            author=handle,
            event_date=date,
            url=url,
            locator=f"x:{tid or path.name}",
            scope="Public X/Twitter archive post",
            sensitivity="L3",
            metadata={"tweet_id": tid, "favorites": tw.get("favorite_count"), "retweets": tw.get("retweet_count")},
        )
        ingested.append(res)
    return {"importer": "x", "count": len(ingested), "items": ingested}


# ── 7. Substack (RSS/Atom XML feed OR exported HTML posts) ──────────────────

def import_substack(
    vault: CareerVault,
    target: str | Path,
    *,
    author: str = "",
) -> dict[str, Any]:
    path = Path(target).expanduser().resolve()
    ingested: list[dict[str, Any]] = []

    if path.is_file() and path.suffix.lower() in (".xml", ".rss"):
        root = ET.fromstring(_read_text(path))
        items = root.findall(".//item")
        for item in items:
            title = (item.findtext("title") or "Substack essay").strip()
            link = (item.findtext("link") or "").strip()
            date = _iso_date(item.findtext("pubDate") or "")
            # Prefer content:encoded over description
            content_el = item.find("{http://purl.org/rss/1.0/modules/content/}encoded")
            body_html = content_el.text if (content_el is not None and content_el.text) else (item.findtext("description") or "")
            body = strip_html(body_html)
            if not body:
                continue
            res = vault.ingest_source(
                title=title,
                raw_text=body,
                channel="substack",
                author=author,
                event_date=date,
                url=link,
                locator=f"substack:{path.name}",
                scope="Public Substack RSS essay",
                sensitivity="L3",
            )
            ingested.append(res)
        return {"importer": "substack_rss", "count": len(ingested), "items": ingested}

    # Substack export folder of HTML posts
    return import_folder(vault, path, channel="substack", sensitivity="L3", scope="Public Substack export")


# ── 8. Legacy Career Context v1 Migrator (HTML or JSON packet -> v2 Vault) ──

def _infer_v1_channel(src: dict[str, Any]) -> str:
    # Prefer provenance to words in the description. An email can discuss a
    # Slack thread, a résumé or a commit without becoming one of those sources.
    locator = (src.get("locator") or "").strip().lower()
    label = (src.get("label") or "").strip().lower()
    if (re.match(r"^(?:gmail\b|https?://mail\.google\.com/)", locator)
            or str(src.get("id", "")).lower().startswith("gmail-")):
        return "gmail"
    if re.match(r"^(?:external |work )?e-?mail\s*[·:]", label):
        return "email"
    hay = " ".join([
        str(src.get("id", "")),
        str(src.get("label", "")),
        str(src.get("locator", "")),
        str(src.get("scope", "")),
    ]).lower()
    if "slack" in hay:
        return "slack"
    if "notion" in hay:
        return "notion"
    if "github" in hay or "git:" in hay or "commit" in hay or "pr " in hay or "pull request" in hay:
        return "github"
    if "linkedin" in hay:
        return "linkedin"
    if "twitter" in hay or "x.com" in hay or "tweet" in hay:
        return "x"
    if "substack" in hay:
        return "substack"
    if "google drive" in hay or "gdoc" in hay or "transcript" in hay:
        return "gdocs"
    if "resume" in hay or "cv" in hay:
        return "resume"
    if src.get("kind") == "person_account":
        return "voice_note"
    return "doc"


_MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
_PERIOD_TOKEN = re.compile(
    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b|\b((?:19|20)\d{2})\b|\bq([1-4])\b|\b(present|ongoing|now)\b",
    re.I,
)


def parse_period(label: str) -> tuple[str, str]:
    """Read a loose period label into (start, end) as YYYY-MM.

    "July 2022–2026" -> ("2022-07", "2026-12"); "2024 Q1" -> ("2024-01", "2024-03");
    "April–May 2023" -> ("2023-04", "2023-05"); "2013–present" -> ("2013-01", "").
    Text after a "·" or ";" is a note about the record, not part of the period.
    """
    core = re.split(r"[·;]", label or "", maxsplit=1)[0]
    points: list[tuple[int, int | None, int | None]] = []  # (year, first month, last month)
    pending: list[int] = []
    open_ended = False
    last_year: int | None = None
    for m in _PERIOD_TOKEN.finditer(core):
        month, year, quarter, present = m.groups()
        if present:
            open_ended = True
        elif month:
            pending.append(_MONTHS[month.lower()])
        elif year:
            last_year = int(year)
            if pending:
                points.extend((last_year, mo, mo) for mo in pending)
                pending = []
            else:
                points.append((last_year, None, None))
        elif quarter and last_year is not None:
            q = int(quarter)
            # "2024 Q1": the bare year just recorded becomes that quarter.
            if points and points[-1] == (last_year, None, None):
                points.pop()
            points.append((last_year, q * 3 - 2, q * 3))
    if not points:
        return "", ""
    start = min((y, lo or 1) for y, lo, _hi in points)
    end = max((y, hi or 12) for y, _lo, hi in points)
    return f"{start[0]:04d}-{start[1]:02d}", "" if open_ended else f"{end[0]:04d}-{end[1]:02d}"


_V1_PLATFORM_CHANNELS = {
    "gmail": "gmail", "email": "email",
    "slack": "slack", "notion": "notion", "github": "github", "local git": "github",
    "linkedin": "linkedin", "x/twitter": "x", "twitter": "x", "x": "x", "substack": "substack",
    "google drive": "gdocs", "google docs": "gdocs",
}
_V1_SCAN_STATUS = {"read": "scanned", "partial": "scanning", "not_started": "declared"}
_V1_SCAN_ACCESS = {"export": "export", "connector": "connector", "supplied": "manual", "unavailable": "manual"}
_SCAN_RANK = {"declared": 0, "scanning": 1, "scanned": 2}


def _v1_reading(html_text: str, packet: dict[str, Any]) -> dict[str, Any]:
    """Use the optional private reading only when it belongs to this edition."""
    match = re.search(r'<script\b[^>]*\bid="career-reading-data"[^>]*>(.*?)</script>', html_text, re.S)
    if not match:
        return {}
    try:
        reading = json.loads(match.group(1))
    except json.JSONDecodeError:
        return {}
    briefs = (packet.get("presentation") or {}).get("briefs") or {}
    digest = briefs.get("contextSha256")
    if (not isinstance(reading, dict) or reading.get("schema") != "career-reading/v1"
            or reading.get("audience") != "private" or not isinstance(reading.get("stories"), list)
            or not digest
            or reading.get("contextSha256") != digest):
        return {}
    return reading


def _v1_story_text(account: dict[str, Any], story: dict[str, Any], brief: str) -> dict[str, str]:
    """Choose display text independently of the account's evidence and credit."""
    def text(key: str) -> str:
        value = story.get(key)
        return value.strip() if isinstance(value, str) else ""

    return {
        "title": text("title") or account.get("title") or account["id"],
        "summary_l1": text("lead") or brief or account.get("summary", ""),
        "outcome_l1": text("editorialOutcome") or account.get("outcome", ""),
    }


def import_v1(vault: CareerVault, target: str | Path) -> dict[str, Any]:
    """Migrate a Career Context v1 HTML or JSON packet (including embedded screenshots) into v2 SQLite."""
    path = Path(target).expanduser().resolve()
    raw = _read_text(path)
    embedded_imgs: dict[str, tuple[str, bytes]] = {}
    reading: dict[str, Any] = {}
    if path.suffix.lower() in (".html", ".htm"):
        m = re.search(r'<script[^>]+id="career-context-data"[^>]*>(.*?)</script>', raw, re.S)
        if not m:
            raise ValueError(f"No <script id='career-context-data'> block found in {path}")
        pkt = json.loads(m.group(1))
        reading = _v1_reading(raw, pkt)
        # Extract embedded <img id="..." src="data:image/...;base64,...">
        for tag_m in re.finditer(r'<img\b[^>]*>', raw):
            tag = tag_m.group(0)
            id_m = re.search(r'\bid="([^"]+)"', tag)
            src_m = re.search(r'\bsrc="data:(image/[a-zA-Z0-9.+-]+);base64,([^"]+)"', tag)
            if id_m and src_m:
                try:
                    embedded_imgs[id_m.group(1)] = (src_m.group(1).lower(), base64.b64decode(src_m.group(2)))
                except Exception:
                    pass
    else:
        pkt = json.loads(raw)

    presentation = pkt.get("presentation") or {}
    briefs = {
        sid: [line.strip() for line in lines if isinstance(line, str) and line.strip()]
        for sid, lines in ((presentation.get("briefs") or {}).get("accounts") or {}).items()
        if isinstance(lines, list)
    }
    accounts = {a["id"]: a for a in pkt.get("accounts", [])}
    stories = {
        s["accountId"]: s for s in reading.get("stories") or []
        if isinstance(s, dict) and isinstance(s.get("accountId"), str) and s["accountId"] in accounts
    }
    person = pkt.get("person") or {}
    overview = reading.get("overview")
    if not isinstance(overview, str) or not overview.strip():
        overview = person.get("overview", "")
    pp = pkt.get("publicProfile") or {}
    vault.init(
        name=person.get("name", ""),
        headline=pp.get("headline", ""),
        goal="Migrated from career-context/v1",
    )
    vault.update_person(
        name=person.get("name", ""),
        headline=pp.get("headline", ""),
        overview_l1=overview,
        overview_l3=pp.get("overview", "") if pp.get("shareOverview") else "",
        background=person.get("background", []),
    )

    sources_imported = 0
    for s in pkt.get("sources", []):
        content = (s.get("content") or "").strip()
        if not content:
            continue
        ch = _infer_v1_channel(s)
        locator = s.get("locator") or ""
        url = locator if locator.startswith("https://") else ""
        sens = "L3" if (url and ch in ("github", "linkedin", "x", "substack")) else "L0"
        vault.ingest_source(
            source_id=s["id"],
            title=s.get("label") or s["id"],
            raw_text=content,
            channel=ch,
            event_date=_iso_date(s.get("date") or ""),
            url=url,
            locator=locator,
            scope=s.get("scope") or f"Migrated from v1 ({s.get('kind', 'source')})",
            sensitivity=sens,
            metadata={"v1_kind": s.get("kind", "")},
        )
        sources_imported += 1

    known_sources = {r["id"] for r in vault.conn.execute("SELECT id FROM sources")}

    roles_imported = 0
    account_to_role: dict[str, str] = {}
    for r in presentation.get("experienceRoles") or []:
        start_d, end_d = parse_period(r.get("period", ""))
        vault.upsert_role(
            role_id=r["id"],
            title=r.get("title", ""),
            organization=r.get("organization", ""),
            period_label=r.get("period", ""),
            start_date=start_d,
            end_date="" if r.get("current") else end_d,
            is_current=bool(r.get("current")),
            source_refs=[sid for sid in r.get("sourceRefs", []) if sid],
        )
        for aid in r.get("accountIds", []):
            account_to_role[aid] = r["id"]
        roles_imported += 1

    # A packet with no experienceRoles often still lists jobs on its timeline as
    # "Title · Organization" over a dated stint. Those entries are roles, not chapters.
    timeline_entries = pkt.get("timeline") or []
    role_entry_ids: set[str] = set()
    if not roles_imported:
        linked_roles: dict[str, set[str]] = {}
        for t in timeline_entries:
            title, sep, org = (t.get("title") or "").partition(" · ")
            period = t.get("period") or ""
            start_d, end_d = parse_period(period)
            if not sep or not start_d or re.search(r"\bq[1-4]\b", period, re.I):
                continue
            vault.upsert_role(
                role_id=t["id"],
                title=title.strip(),
                organization=org.strip(),
                start_date=start_d,
                end_date=end_d,
                period_label=period,
                is_current=not end_d,
                summary_l1=t.get("focus", ""),
                source_refs=[sid for sid in t.get("sourceRefs", []) if sid in known_sources],
            )
            role_entry_ids.add(t["id"])
            for aid in t.get("accountIds") or []:
                linked_roles.setdefault(aid, set()).add(t["id"])
            roles_imported += 1
        # A background story can cover several jobs. Never assign it arbitrarily.
        account_to_role = {aid: next(iter(ids)) for aid, ids in linked_roles.items() if len(ids) == 1}

    episodes_imported = 0
    artifacts_imported = 0
    existing = {row["id"]: row for row in vault.conn.execute(
        "SELECT id, importance, role_id, parent_episode_id FROM episodes"
    )}
    originals = {}
    alternate_briefs = {}
    for sid, a in accounts.items():
        period = a.get("period", "")
        start_d, end_d = parse_period(period)
        brief = "\n\n".join(briefs.get(sid, []))
        display = _v1_story_text(a, stories.get(sid, {}), brief)
        original = _v1_story_text(a, {}, "")
        if display != original:
            originals[sid] = original
        if brief and brief != display["summary_l1"]:
            alternate_briefs[sid] = briefs[sid]
        previous = existing.get(sid)
        vault.upsert_episode(
            episode_id=sid,
            role_id=(previous["role_id"] if previous else None) or account_to_role.get(sid),
            parent_episode_id=previous["parent_episode_id"] if previous else None,
            importance=previous["importance"] if previous else 0,
            **display,
            period_label=period,
            start_date=start_d,
            end_date=end_d,
            status="ongoing" if "ongoing" in period.lower() or "present" in period.lower() else "shipped",
            context_l1="\n\n".join(x for x in [f"Aim: {a['aim']}" if a.get("aim") else "", a.get("context", "")] if x),
            contribution_l1=a.get("contribution", ""),
            decisions=a.get("decisions", []),
            shared_credit_l1=a.get("sharedCredit", ""),
            limits=a.get("limits", []),
            questions=a.get("questions", []),
            tags=a.get("tags", []),
            capabilities=a.get("capabilities", []),
            source_refs=a.get("sourceRefs", []),
        )
        episodes_imported += 1
        for art in a.get("artifacts") or []:
            emb_id = art.get("embeddedId") or ""
            if emb_id in embedded_imgs:
                mt, data = embedded_imgs[emb_id]
                vault.add_artifact(
                    episode_id=a["id"],
                    data=data,
                    media_type=mt,
                    title=art.get("title", ""),
                    caption=art.get("caption", ""),
                    artifact_link_id=art.get("id") or None,
                    share_l2=False,
                    share_l3=False,
                )
                artifacts_imported += 1

    claims_imported = 0
    for c in (pkt.get("memory") or {}).get("claims", []):
        ev = [{"source_id": e["sourceId"], "quote": e["quote"]} for e in c.get("evidence", []) if e.get("sourceId") and e.get("quote")]
        cev = [{"source_id": e["sourceId"], "quote": e["quote"]} for e in c.get("counterEvidence", []) if e.get("sourceId") and e.get("quote")]
        try:
            vault.upsert_claim(
                claim_id=c["id"],
                episode_id=(c.get("accountIds") or [None])[0],
                statement=c.get("statement", ""),
                kind=c.get("kind", "fact"),
                status=c.get("status", "candidate"),
                rationale=c.get("rationale", ""),
                next_question=c.get("nextQuestion", ""),
                evidence_quotes=ev,
                counter_quotes=cev,
            )
            claims_imported += 1
        except Exception:
            pass

    known_episodes = {r["id"] for r in vault.conn.execute("SELECT id FROM episodes")}

    readings_imported = import_reading(vault, reading, known_sources & {
        s["id"] for s in pkt.get("sources", []) if (s.get("content") or "").strip()
    }, set(accounts))

    # Work groups become themes: the same stories, read by the kind of work.
    themes_imported = 0
    groups = (presentation.get("workGroups") or {}).get("groups") or []
    for i, g in enumerate(groups):
        eps = [e for e in g.get("accountIds", []) if e in known_episodes]
        if not (g.get("title") and eps):
            continue
        vault.upsert_narrative(
            narrative_id=slugify(f"theme-{g['title']}", "theme"),
            kind="theme",
            title=g["title"],
            summary_l1=g.get("summary", ""),
            episode_ids=eps,
            sort_order=i,
        )
        themes_imported += 1

    # Timeline entries become chapters: what happened in each stretch, and its sources.
    chapters_imported = 0
    for i, t in enumerate(timeline_entries):
        if t.get("id") in role_entry_ids or not t.get("title"):
            continue
        start_d, end_d = parse_period(t.get("period") or "")
        vault.upsert_narrative(
            narrative_id=f"period-{t['id']}",
            kind="period",
            title=t["title"],
            period_label=t.get("period", ""),
            start_date=start_d,
            end_date=end_d,
            summary_l1=t.get("focus", ""),
            points=t.get("actions", []),
            tension_l1=t.get("tension", ""),
            approach_l1=t.get("approach", ""),
            questions=t.get("questions", []),
            episode_ids=[e for e in t.get("accountIds", []) if e in known_episodes],
            source_refs=[sid for sid in t.get("sourceRefs", []) if sid in known_sources],
            sort_order=i,
        )
        chapters_imported += 1

    interview = pkt.get("interview") or {}
    public = pkt.get("publicProfile") or {}
    extras = {"eras": 0, "tellings": 0, "signals": 0, "arcs": 0}

    def add(group: str, **fields: Any) -> None:
        vault.upsert_narrative(**fields)
        extras[group] += 1

    # Year readings become eras. A reading whose title is only its own dates says nothing; skip it.
    for i, (year, reading) in enumerate(sorted((presentation.get("timelineReading") or {}).get("years", {}).items())):
        title = (reading.get("title") or "").strip()
        if not title or not re.sub(_PERIOD_TOKEN, "", title).strip(" –-,·"):
            continue
        add("eras", narrative_id=f"era-{year}", kind="era", title=title, period_label=str(year),
            start_date=f"{year}-01", end_date=f"{year}-12", points=reading.get("bullets", []), sort_order=i)

    # Every other way a story has already been told: the interview answer and the short brief.
    asked: dict[str, list[dict[str, Any]]] = {}
    for q in interview.get("questions") or []:
        asked.setdefault(q.get("storyId", ""), []).append(q)
    gap = interview.get("priorityGap") or {}
    for i, st in enumerate(interview.get("stories") or []):
        sid = st.get("id", "")
        if sid not in known_episodes:
            continue
        points = [f"{c.get('title', '').strip()}: {c.get('text', '').strip()}" for c in st.get("chapters") or [] if c.get("text")]
        points += [f"{t.get('when', '').strip()}: {t.get('text', '').strip()}" for t in st.get("timeline") or [] if t.get("text")]
        points += [f"Asked “{q['question']}”: {q['answer']}" for q in asked.get(sid, []) if q.get("question") and q.get("answer")]
        questions = [q["question"] for q in asked.get(sid, []) if q.get("question")]
        if gap.get("storyId") == sid and gap.get("question"):
            questions.append(" ".join(x for x in [gap["question"], gap.get("why", "")] if x))
        add("tellings", narrative_id=f"telling-interview-{sid}", kind="telling", audience="Interview",
            title=st.get("takeaway") or sid, summary_l1=st.get("tests", ""), points=points,
            approach_l1=st.get("practice", ""), questions=questions, episode_ids=[sid], sort_order=i)
    # Preserve longer notes without counting the same lead twice as evidence.
    if person.get("overview") and overview != person["overview"]:
        add("arcs", narrative_id="arc-original-overview", kind="arc", title="Original overview",
            summary_l1=person["overview"])
    for i, (sid, original) in enumerate(originals.items()):
        add("tellings", narrative_id=f"telling-account-{sid}", kind="telling", audience="Original account",
            title=original["title"], summary_l1=original["summary_l1"],
            points=[original["outcome_l1"]], episode_ids=[sid], sort_order=i)
    for i, (sid, lines) in enumerate(alternate_briefs.items()):
        add("tellings", narrative_id=f"telling-brief-{sid}", kind="telling", audience="Brief",
            title=accounts[sid].get("title") or sid, points=lines, episode_ids=[sid], sort_order=i)
    # Public-profile wording names no story, so it is kept as a telling of the career as a whole.
    for i, ex in enumerate(public.get("examples") or []):
        if ex.get("title"):
            add("tellings", narrative_id=slugify(f"telling-public-{ex['title']}", "telling"), kind="telling",
                audience="Public profile", title=ex["title"], summary_l1=ex.get("summary", ""),
                points=[ex["detail"]] if ex.get("detail") else [], sort_order=100 + i)
    for i, t in enumerate(public.get("timeline") or []):
        if t.get("title"):
            start_d, end_d = parse_period(t.get("period") or "")
            add("tellings", narrative_id=slugify(f"telling-public-{t.get('period', i)}-{t['title']}", "telling"), kind="telling",
                audience="Public profile", title=t["title"], period_label=t.get("period", ""),
                start_date=start_d, end_date=end_d, summary_l1=t.get("summary", ""), sort_order=200 + i)

    # What to lead with, and the story that shows it.
    for i, sig in enumerate(interview.get("signals") or []):
        if sig.get("title"):
            add("signals", narrative_id=slugify(f"signal-{sig['title']}", "signal"), kind="signal", title=sig["title"],
                summary_l1=sig.get("summary", ""), points=[sig["reason"]] if sig.get("reason") else [],
                episode_ids=[sig["storyId"]] if sig.get("storyId") in known_episodes else [], sort_order=i)

    # The career as one line of thought: the throughline, each prepared intro, the stated direction.
    if interview.get("throughline") or interview.get("opening"):
        add("arcs", narrative_id="arc-throughline", kind="arc", audience="Interview",
            title=interview.get("headline") or "Throughline", summary_l1=interview.get("throughline", ""),
            points=interview.get("opening", []), sort_order=0)
    for i, opt in enumerate(interview.get("introOptions") or []):
        if opt.get("title") and opt.get("text"):
            add("arcs", narrative_id=slugify(f"arc-intro-{opt['title']}", "arc"), kind="arc", audience="Intro",
                title=opt["title"], summary_l1=opt["text"], sort_order=1 + i)
    if public.get("direction") or public.get("northStar"):
        add("arcs", narrative_id="arc-direction", kind="arc", audience="Public profile", title="Direction",
            summary_l1=public.get("direction", ""), points=[public["northStar"]] if public.get("northStar") else [], sort_order=50)

    # The collection ledger says how far each channel was actually read.
    channels: dict[str, dict[str, Any]] = {}
    for c in pkt.get("collection") or []:
        platform = (c.get("platform") or "").strip()
        key = next((ch for name, ch in _V1_PLATFORM_CHANNELS.items()
                    if re.search(rf"\b{re.escape(name)}\b", platform, re.I)), "")
        if not key:
            key = slugify(platform, "channel")
        status = _V1_SCAN_STATUS.get(c.get("status", ""), "declared")
        entry = channels.setdefault(key, {
            "label": platform, "status": status,
            "access": _V1_SCAN_ACCESS.get(c.get("access", ""), "manual"), "scope": [], "next": [],
        })
        # One channel read two ways keeps the less complete status: part of it is still unread.
        if _SCAN_RANK[status] < _SCAN_RANK[entry["status"]]:
            entry["status"] = status
        if c.get("scope"):
            entry["scope"].append(c["scope"])
        if c.get("nextStep"):
            entry["next"].append(c["nextStep"])
    for key, entry in channels.items():
        vault.upsert_channel_scan(
            channel=key,
            label=entry["label"],
            access_method=entry["access"],
            status=entry["status"],
            date_range_covered=" ".join(entry["scope"]),
            remaining_notes=" ".join(entry["next"]),
        )

    if stories and not existing:
        vault.set_story_rank(list(stories))
    vault.compact()
    return {
        "importer": "v1",
        "source_file": str(path),
        "sources_imported": sources_imported,
        "roles_imported": roles_imported,
        "episodes_imported": episodes_imported,
        "artifacts_imported": artifacts_imported,
        "claims_imported": claims_imported,
        "themes_imported": themes_imported,
        "chapters_imported": chapters_imported,
        "eras_imported": extras["eras"],
        "tellings_imported": extras["tellings"],
        "signals_imported": extras["signals"],
        "arcs_imported": extras["arcs"],
        "channels_imported": len(channels),
        "work_readings_imported": readings_imported,
    }


# ── 9. Smart Single-File Browser Upload Auto-Router ─────────────────────────

def import_uploaded_file(
    vault: CareerVault,
    filename: str,
    raw_bytes: bytes,
    *,
    channel_hint: str = "auto",
    sensitivity: str = "L0",
) -> dict[str, Any]:
    """Auto-detect and ingest any file uploaded from the browser Studio UI."""
    safe_name = Path(filename).name or "upload.txt"
    ext = Path(safe_name).suffix.lower()
    low = safe_name.lower()

    if ext == ".docx":
        text = extract_docx_bytes(raw_bytes)
        ch = "resume" if ("resume" in low or "cv" in low) else (channel_hint if channel_hint != "auto" else "doc")
        item = vault.ingest_source(
            title=Path(safe_name).stem.replace("_", " ").replace("-", " ").strip(),
            raw_text=text,
            channel=ch,
            locator=f"upload:{safe_name}",
            scope=f"Browser uploaded DOCX ({safe_name})",
            sensitivity=sensitivity,
        )
        return {"importer": "docx_upload", "count": 1, "items": [item]}

    if ext == ".pdf":
        text = extract_pdf_bytes(raw_bytes)
        ch = (
            "linkedin" if "linkedin" in low
            else ("resume" if ("resume" in low or "cv" in low or "profile" in low) else (channel_hint if channel_hint != "auto" else "doc"))
        )
        item = vault.ingest_source(
            title=Path(safe_name).stem.replace("_", " ").replace("-", " ").strip(),
            raw_text=text,
            channel=ch,
            locator=f"upload:{safe_name}",
            scope=f"Browser uploaded PDF ({safe_name})",
            sensitivity=sensitivity,
        )
        return {"importer": "pdf_upload", "count": 1, "items": [item]}

    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / safe_name
        p.write_bytes(raw_bytes)
        text_preview = raw_bytes[:4096].decode("utf-8", errors="replace")

        # Auto-detect v1 CAREER-CONTEXT.html or career-context/v1 JSON
        # A rendered career page can have megabytes of content before its packet.
        v1_html = ext in (".html", ".htm") and re.search(
            rb'<script\b[^>]*\bid="career-context-data"', raw_bytes
        )
        if channel_hint == "v1" or v1_html or '"career-context/v1"' in text_preview:
            return import_v1(vault, p)
        if channel_hint == "x" or "window.YTD.tweets" in text_preview or low in ("tweets.js", "tweets.json"):
            return import_x(vault, p)
        if channel_hint == "substack" or ext in (".xml", ".rss") or "<rss" in text_preview:
            return import_substack(vault, p)
        if channel_hint == "linkedin" or (ext == ".csv" and any(k in low for k in ("position", "share", "profile"))):
            return import_linkedin(vault, p)
        if channel_hint == "github" or (ext == ".json" and ('"pull_requests"' in text_preview or '"html_url"' in text_preview)):
            return import_github(vault, p)
        if channel_hint == "slack" or (ext == ".json" and '"thread_ts"' in text_preview):
            return import_slack(vault, p)
        if channel_hint == "notion" or NOTION_ID_SUFFIX.search(Path(safe_name).stem):
            return import_notion(vault, p, sensitivity=sensitivity)

        ch = channel_hint if channel_hint != "auto" else ("resume" if ("resume" in low or "cv" in low) else "doc")
        return import_folder(vault, p, channel=ch, sensitivity=sensitivity, scope=f"Browser upload ({safe_name})")


