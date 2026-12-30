"""Private comparison checks. The reader supplies the interpretation and event boundaries.

Keep search results, counted events and corroborating passages separate. No scoring,
automatic trait assignment, or claim that text has been read because it was returned.
"""
from __future__ import annotations

from collections import Counter, defaultdict, deque
from datetime import date
import json
import re
from urllib.parse import parse_qs, urlsplit

from .db import CareerVault, _fts_query, canonical_hash


def _label(value, name: str, limit: int) -> str:
    if not isinstance(value, str) or not 0 < len(value.strip()) <= limit:
        raise ValueError(f"{name} needs 1 to {limit} characters")
    return value.strip()


def _fields(row, keys, label):
    if not isinstance(row, dict) or row.keys() - keys:
        raise ValueError(f"Check the fields for {label}")


def _key(value: str) -> str:
    return " ".join(value.casefold().split())


def _month(source) -> str:
    raw = source["event_date"][:7]
    try:
        date.fromisoformat(raw + "-01")
    except ValueError:
        return ""
    return raw


def _origin_url(url: str) -> str:
    # Replies and presentation links often differ only by a deep link.
    try:
        parts = urlsplit(url)
        slack = re.fullmatch(r"/archives/([^/]+)/p(\d+)/?", parts.path)
        doc = re.match(r"/(?:document|presentation|spreadsheets)/(?:u/\d+/)?d/([^/]+)", parts.path)
        change = re.fullmatch(r"/([^/]+)/([^/]+)/(?:pull|issues)/(\d+)(?:/.*)?", parts.path)
        if slack and (parts.hostname or "").endswith(".slack.com"):
            root = parse_qs(parts.query).get("thread_ts", [slack[2]])[0]
            return f"{parts.hostname}/{slack[1]}/{root.replace('.', '')}"
        if doc and parts.hostname == "docs.google.com":
            return "docs.google.com/" + doc[1]
        if change and parts.hostname == "github.com":
            return f"github.com/{change[1]}/{change[2]}/{change[3]}".casefold()
    except ValueError:
        pass
    return url


def _origin(row) -> set[tuple[str, str]]:
    """Conservative collision checks. Human review is still needed for cross-posts."""
    keys = {("text", row["content_sha256"])}
    meta = row["metadata"] if isinstance(row["metadata"], dict) else {}
    event = meta.get("event_id")
    if isinstance(event, str) and event.strip():
        keys.add(("event", _key(event)))
    if row["url"].strip():
        keys.add(("url", _origin_url(row["url"].strip())))
    elif meta.get("v1_kind") == "source_excerpt":
        # A v1 excerpt's locator names the platform. The original links are
        # separate lines in the excerpt. Never treat a whole platform as one event.
        for url in re.findall(r"(?m)^[ \t]*(https?://\S+)[ \t]*\r?$", row["raw_text"]):
            keys.add(("url", _origin_url(url)))
    elif row["locator"].strip():
        locator = row["locator"].strip()
        if locator.startswith(("http://", "https://")):
            keys.add(("url", _origin_url(locator)))
        else:
            keys.add(("locator", row["channel"] + "/" + locator))
    return keys


def provenance(row) -> str:
    """A changed attribution, date or event link can invalidate an unchanged quotation."""
    return canonical_hash([row[k] for k in ("channel", "author", "event_date", "url", "locator", "metadata_json")])


def _passage(vault: CareerVault, ref, allowed, *, later: bool) -> tuple[dict, set, str]:
    _fields(ref, {"source_id", "quote", "kind"} if later else {"source_id", "quote"}, "passage")
    sid = _label(ref.get("source_id"), "Source ID", 1024)
    if sid not in allowed:
        raise ValueError("Cite each passage in the corresponding source_refs or counter_refs")
    quote = _label(ref.get("quote"), "Exact passage", 600)
    # Require enough surrounding text to locate the passage unambiguously.
    try:
        source = vault.get_source(sid)
    except KeyError as exc:
        raise ValueError("A cited source is missing. Check the ID before saving.") from exc
    body = source["raw_text"]
    start = body.find(quote)
    if start == -1 or body.find(quote, start + 1) != -1:
        raise ValueError("Use a unique, exact passage from the cited source")
    span = {"source_id": sid, "start": start, "end": start + len(quote),
            "content_sha256": source["content_sha256"]}
    if later:
        if ref.get("kind") not in ("response", "record", "self"):
            raise ValueError("Label the later evidence as response, record or self")
        span["kind"] = ref["kind"]
    return span, _origin(source), _month(source)


def compare(vault: CareerVault, comparison, refs: list[str], counters: list[str]) -> dict:
    """Validate before saving. One source can document several stages of ONE event."""
    _fields(comparison, {"scope", "alternative", "search", "cases"}, "comparison")
    scope = comparison.get("scope")
    if scope not in ("example", "comparison", "pattern"):
        raise ValueError("Choose example, comparison or pattern")
    rows = comparison.get("cases")
    if scope == "example":
        if not isinstance(rows, list) or len(rows) != 1:
            raise ValueError("An example describes one event, whatever its size.")
    elif not isinstance(rows, list) or not 2 <= len(rows) <= 12:
        raise ValueError("Compare 2 to 12 separate events. Keep one event as an example.")
    seen, cases = set(), []
    for row in rows:
        _fields(row, {"event", "setting", "summary", "kind", "action", "later", "groups", "extent"}, "case")
        case = {k: _label(row.get(k), k, n) for k, n in (("event", 200), ("setting", 80), ("summary", 400))}
        groups = row.get("groups", [])
        if not isinstance(groups, list) or len(groups) > 6:
            raise ValueError("Use up to six shared context keys per case")
        if groups:
            case["groups"] = sorted({_key(_label(g, "Shared context", 80)) for g in groups})
        if row.get("kind") not in ("support", "challenge"):
            raise ValueError("Label the case as support or challenge")
        case["kind"] = row["kind"]
        allowed = refs if case["kind"] == "support" else counters
        action, keys, month = _passage(vault, row.get("action"), allowed, later=False)
        keys.add(("event", _key(case["event"])))
        case.update(action=action, month=month)
        if row.get("later") is not None:
            later, links, _ = _passage(vault, row["later"], allowed, later=True)
            if (_key(row["action"]["quote"]) == _key(row["later"]["quote"]) or
                    (action["content_sha256"] == later["content_sha256"] and
                     max(action["start"], later["start"]) < min(action["end"], later["end"]))):
                raise ValueError("Use a separate passage for what happened next")
            keys.update(links)
            case["later"] = later
        # The same passage can establish result and scale. It still belongs to one event.
        if "extent" in row:
            extent = row["extent"]
            _fields(extent, {"source_id", "quote", "text", "basis"}, "extent")
            if extent.get("basis") not in ("documented", "estimate"):
                raise ValueError("Label the extent as documented or estimate")
            span, links, _ = _passage(vault, {k: extent.get(k) for k in ("source_id", "quote")},
                                       allowed, later=False)
            case["extent"] = {**span, "text": _label(extent.get("text"), "Extent", 200), "basis": extent["basis"]}
            keys.update(links)
        if seen & keys:
            raise ValueError("These cases share an event, source text or origin. Group related records in one case.")
        seen.update(keys)
        cases.append(case)
    result = {"scope": scope, "cases": cases,
              "alternative": _label(comparison.get("alternative"), "Alternative explanation", 600),
              "search": _label(comparison.get("search"), "Where you looked for contrary evidence", 900)}
    checks = assess(result)
    if not checks["support"]:
        raise ValueError("Include a supporting case or leave the question open")
    if scope == "pattern" and not checks["survives_removal"]:
        raise ValueError("Keep this as a comparison. Removing any supporting event and all its shared groups together must leave "
                         "two settings and at least one documented result or response from someone else.")
    return result


def assess(comparison: dict | None) -> dict:
    """The maximum scope justified by the supplied structure, never a truth rating."""
    if not comparison:
        return {"scope": "example", "survives_removal": False}
    cases = comparison["cases"]
    support = [r for r in cases if r["kind"] == "support"]

    def reach(rows):
        return {"settings": len({_key(r["setting"]) for r in rows}),
                "followed_through": sum(r.get("later", {}).get("kind") in ("response", "record") for r in rows)}

    def enough(counts):
        return counts["settings"] >= 2 and counts["followed_through"] >= 1

    # We cannot infer the reviewer from the source author. Often the author
    # wrote up several people's feedback. The reader groups known dependencies.
    groups = Counter(g for row in cases for g in row.get("groups", []))
    shared = {}
    for key, count in groups.items():
        if count < 2:
            continue
        rest = [r for r in support if key not in r.get("groups", [])]
        included = len(support) - len(rest)
        shared[key] = {"support": included, "challenges": count - included, "remaining": reach(rest)}
    # Try every possible strongest example. Dropping the reviewer and project
    # separately can leave two halves of a single success looking independent.
    combined = {}
    survives = bool(support)
    for i, case in enumerate(support):
        keys = set(case.get("groups", []))
        rest = [r for j, r in enumerate(support) if j != i and keys.isdisjoint(r.get("groups", []))]
        remaining = reach(rest)
        if not enough(remaining):
            survives = False
        if sum(shared.get(k, {}).get("support", 0) > 1 for k in keys) > 1:
            combined[case["event"]] = {"removed": len(support) - len(rest), "remaining": remaining}
    scope = comparison["scope"]
    if scope == "pattern" and not survives:
        scope = "comparison"  # Reassess older drafts without rewriting saved answers.
    result = {"scope": scope, "support": len(support), "challenges": len(cases) - len(support),
              **reach(support), "months": sorted({c["month"] for c in support if c["month"]}),
              "survives_removal": survives}
    if shared:
        result["shared_groups"] = shared
    if combined:
        result["combined_removal"] = combined
    return result


def _linked_sources(vault: CareerVault, profile_ids: set[str], events: set[str]) -> set[str]:
    """Find direct citations and copies, even when a keyword search misses the cited original."""
    linked = profile_ids.copy()
    for (raw,) in vault.conn.execute("SELECT source_refs_json FROM episodes"):
        linked.update(json.loads(raw))
    if not linked and not events:
        return set()
    # An earlier reviewer can have named the event before a second account
    # arrived with that event_id. The first source needn't carry metadata.
    used = {("event", _key(name)) for name in events}
    candidates = {}
    for row in vault.conn.execute(
            "SELECT id,channel,content_sha256,url,locator,metadata_json,raw_text FROM sources"):
        keys = _origin({**row, "metadata": json.loads(row["metadata_json"])})
        if row["id"] in linked:
            used.update(keys)
        else:
            candidates[row["id"]] = keys
    linked.update(sid for sid, keys in candidates.items() if keys & used)
    return linked


def leads(vault: CareerVault, item: dict, *, query: str = "", offset: int = 0, limit: int = 12,
          unlinked: bool = False) -> dict:
    """Interleave years and channels. Titles are leads, never confirmation.

    The corpus includes background, linked and undated records. FTS may return
    many chunks per source. Page source IDs exactly once in a stable vault.
    """
    if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
        raise ValueError("Use a limit of 1 to 100 and a nonnegative offset")
    if not isinstance(query, str) or len(query) > 500:
        raise ValueError("Use up to 500 characters of search terms")
    if type(unlinked) is not bool:
        raise ValueError("Use true or false for unlinked")
    query = query.strip()
    draft = item["draft"]
    cited = set(draft.get("source_refs", [])) | set(draft.get("counter_refs", []))
    other_topics, other_events = defaultdict(list), defaultdict(list)
    cases = draft.get("comparison", {}).get("cases", [])
    groups_here = {name for case in cases for name in case.get("groups", [])}
    # Related decisions can have different sources and event names. Report
    # dependencies to the reviewer without discarding a genuinely new outcome.
    groups_elsewhere: dict[str, dict[str, list[str]]] = {}
    if vault._has_table("work_reflections"):
        for key, raw in vault.conn.execute("SELECT topic, draft FROM work_reflections WHERE topic != ? ORDER BY topic",
                                           (item["topic"],)):
            other = json.loads(raw)
            for sid in other.get("source_refs", []) + other.get("counter_refs", []):
                other_topics[sid].append(key)
            for case in other.get("comparison", {}).get("cases", []):
                other_events[_key(case["event"])].append(key)
                for name in case.get("groups", []):
                    if name in groups_here:
                        groups_elsewhere.setdefault(name, {}).setdefault(key, []).append(case["event"])
    events = [r["event"] for r in cases]
    linked = (_linked_sources(vault, cited.union(other_topics), set(events).union(other_events))
              if unlinked else set())
    skipped = 0
    sql = "SELECT id, channel, event_date, substr(title,1,160) AS title, content_sha256 FROM sources"
    if query:
        sql += (" WHERE id IN (SELECT sc.source_id FROM chunks_fts JOIN source_chunks sc"
                " ON sc.id=chunks_fts.rowid WHERE chunks_fts MATCH ?)")
    rows = vault.conn.execute(sql + " ORDER BY event_date, id", (_fts_query(query),) if query else ())
    groups, used = defaultdict(list), Counter()
    cited_hashes = {r[0] for r in vault.conn.execute(
        "SELECT content_sha256 FROM sources WHERE id IN (" + ",".join("?" for _ in cited) + ")",
        tuple(cited))} if cited else set()
    for row in rows:
        key = (row["event_date"][:4] if re.fullmatch(r"\d{4}", row["event_date"][:4]) else "undated",
               row["channel"])
        if row["id"] in cited:
            used[key] += 1
        elif row["id"] in linked:
            skipped += 1
        else:
            groups[key].append(row)
    counts = [{"year": y, "channel": c, "cited": used[y, c], "uncited": len(groups[y, c])}
              for y, c in sorted(groups.keys() | used.keys())]
    # Rotate through years, then channels within each year. Vary the first channel
    # so neither a busy feed nor a year with many feeds can fill the first page.
    # A repeatable draw by ID avoids always picking January or selecting only
    # familiar words. Different topics get different first reads within a bucket.
    years, picked = defaultdict(list), Counter()
    for key, group in groups.items():
        if group:
            groups[key] = deque(sorted(group, key=lambda row: canonical_hash([item["topic"], row["id"]])))
            years[key[0]].append(key)
    # Start at both ends of the career, even when it spans more than a page.
    # Include undated notes. Vary the intervening years by topic, never by page size.
    order = deque()
    for represented in (False, True):
        period = {y for y in years if all(used[k] for k in years[y]) == represented}
        dated = sorted(period - {"undated"})
        if dated:
            order.extend(dict.fromkeys([dated[0], dated[-1]]))
        if "undated" in period:
            order.append("undated")
        order.extend(sorted(dated[1:-1], key=lambda y: canonical_hash([item["topic"], y])))
    for year in order:
        keys = sorted(years[year], key=lambda k: (bool(used[k]), picked[k[1]],
                                                canonical_hash([item["topic"], *k])))
        years[year] = deque(keys)
        picked[keys[0][1]] += 1
    total = sum(map(len, groups.values()))
    page, position = [], 0
    while order and len(page) < limit:
        year = order.popleft()
        key = years[year].popleft()
        row = groups[key].popleft()
        if groups[key]:
            years[year].append(key)
        if years[year]:
            order.append(year)
        if position >= offset:
            page.append({k: row[k] for k in ("id", "channel", "event_date", "title")} |
                        {"same_text_as_citation": row["content_sha256"] in cited_hashes,
                         "used_in": other_topics.get(row["id"], [])})
        position += 1
    return {"topic": item["topic"], "revision": item["revision"], "checks": item["checks"],
            "changed_refs": item["changed_refs"], "query": query, "by_year_channel": counts,
            "shared_citations": {sid: other_topics[sid] for sid in sorted(cited) if sid in other_topics},
            "shared_events": {e: other_events[_key(e)] for e in events if _key(e) in other_events},
            "groups_in_other_topics": groups_elsewhere,
            **({"unlinked": True, "excluded_elsewhere": skipped} if unlinked else {}),
            "cited": sum(used.values()), "uncited": total, "leads": page,
            "next_offset": position if position < total else None}
