"""Shared inbox pagination, lexical matching and story overlap detection."""
from __future__ import annotations

import base64
import json
import re
from collections import Counter, defaultdict
from typing import Any, Iterable

Record = dict[str, Any]
_STOP = frozenset("this that with from into their about after before have been were they them when what which work team".split())
_WORD = re.compile(r"[a-z0-9]{4,}")


def page_cursor(source: Record) -> str:
    """Encode the complete sort key. It survives linking or deleting the last item."""
    key = (source["event_date"], source["captured_at"], source["id"])
    return base64.urlsafe_b64encode(json.dumps(key).encode()).decode()


def decode_cursor(cursor: str) -> list[str]:
    try:
        key = json.loads(base64.b64decode(cursor, altchars=b"-_", validate=True))
        if isinstance(key, list) and len(key) == 3 and all(isinstance(s, str) for s in key):
            return key
    except (ValueError, TypeError):
        pass
    raise ValueError("Invalid inbox cursor")


def _tokens(text: str) -> set[str]:
    return set(_WORD.findall(text.lower())) - _STOP


class StoryMatcher:
    """Count only stories sharing tokens with the source. Ties follow vault order."""

    def __init__(self, episodes: list[Record]):
        self.episodes = episodes
        self.postings: dict[str, list[int]] = defaultdict(list)
        for i, ep in enumerate(episodes):
            text = f"{ep['title']} {ep['summary_l1']} {' '.join(ep['tags'])}"
            for token in _tokens(text):
                self.postings[token].append(i)

    def match(self, source: Record) -> Record | None:
        if not self.postings:
            return None
        tokens = _tokens(f"{source['title']} {source['preview']}")
        counts = Counter(i for token in tokens for i in self.postings.get(token, ()))
        score = max(counts.values(), default=0)
        if score < 4:
            return None
        best = self.episodes[min(i for i, n in counts.items() if n == score)]
        return {
            "suggested_episode_id": best["id"], "suggested_episode_title": best["title"],
            "score": score, "method": "lexical_overlap",
        }


def cluster_key(source: Record) -> str:
    return f"{source['channel']} · {(source['event_date'] or 'undated')[:7]}"


def summarize_inbox(sources: Iterable[Record], episodes: list[Record]) -> tuple[int, Counter[str]]:
    """Full counts without materialising every candidate or cluster member."""
    matcher = StoryMatcher(episodes)
    matches = 0
    clusters: Counter[str] = Counter()
    for source in sources:
        if matcher.match(source):
            matches += 1
        else:
            clusters[cluster_key(source)] += 1
    return matches, clusters


def group_page(sources: list[Record], matches: dict[str, Record], next_cursor: str | None,
               *, score_key: str = "score") -> Record:
    """Every item on the page appears exactly once, including large same-month groups."""
    candidates = []
    clusters: dict[str, list[Record]] = defaultdict(list)
    for source in sources:
        item = {"source_id": source["id"], "channel": source["channel"],
                "title": source["title"], "event_date": source["event_date"]}
        match = matches.get(source["id"], {})
        if "suggested_episode_id" in match:
            candidates.append({**item, **match})
        else:
            clusters[cluster_key(source)].append({**item, **match, "preview": source["preview"][:140]})
    return {
        "pending_examined": len(sources),
        "unlinked_examined": sum(not s["linked"] for s in sources),
        "has_more": next_cursor is not None,
        "next_cursor": next_cursor,
        "attach_candidates": sorted(candidates, key=lambda x: -x[score_key]),
        "potential_new_clusters": [
            {"cluster": key, "count": len(items), "sources": items}
            for key, items in sorted(clusters.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        ],
    }


def overlapping_stories(episodes: list[Record]) -> Iterable[Record]:
    """Find near-subsets via shared references, preserving the original pair order."""
    refs = [set(ep["source_refs"]) for ep in episodes]
    postings: dict[str, list[int]] = defaultdict(list)
    for i, ids in enumerate(refs):
        if len(ids) >= 2:
            for sid in ids:
                postings[sid].append(i)
    for i, a in enumerate(episodes):
        if len(refs[i]) < 2:
            continue
        counts = Counter(j for sid in refs[i] for j in postings[sid] if j > i)
        for j in sorted(counts):
            b = episodes[j]
            if a.get("parent_episode_id") == b["id"] or b.get("parent_episode_id") == a["id"]:
                continue
            if counts[j] >= 2 and counts[j] >= 0.95 * min(len(refs[i]), len(refs[j])):
                yield {"episode_a": a["id"], "episode_b": b["id"], "shared_sources": counts[j]}
