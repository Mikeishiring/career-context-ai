"""Clean, lightweight, leak-checked Tempo-styled static exporters for L1, L2, and L3 views.

Zero private JS, zero private CSS leakage, strict CSP on HTML exports, print-ready.
"""
from __future__ import annotations

import html
import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

from .db import CareerVault

STATIC_CSS = """
:root {
  color-scheme: light;
  --sans: "Segoe UI Variable Text", -apple-system, BlinkMacSystemFont, ui-sans-serif, system-ui, "Segoe UI", Roboto, sans-serif;
  --display: "Segoe UI Variable Display", -apple-system, BlinkMacSystemFont, ui-sans-serif, system-ui, "Segoe UI", Roboto, sans-serif;
  --paper: #fff; --ink: #101417; --ink-2: #3a434a; --muted: #5e6870; --line: #e2e5e8; --line-strong: #c2c9ce; --danger: #bb2a2a;
  --side: 11rem; --gap: 2.5rem;
}
* { box-sizing: border-box; }
body { margin: 0; font: 1rem/1.62 var(--sans); background: var(--paper); color: var(--ink); overflow-x: hidden; overflow-wrap: anywhere; -webkit-text-size-adjust: 100%; -webkit-font-smoothing: antialiased; }
main { max-width: 1000px; margin: 0 auto; padding: clamp(2.4rem, 7vw, 5rem) clamp(1.25rem, 5vw, 3rem) 4rem; }
.mark { margin: 0 0 1rem; font-size: 0.86rem; font-weight: 600; color: var(--danger); }
h1, h2, h3, h4 { font-family: var(--display); font-weight: 600; }
h1 { margin: 0; font-size: clamp(2.3rem, 6vw, 3.8rem); line-height: 1; letter-spacing: -0.045em; text-wrap: balance; }
.headline { margin: 1rem 0 0; max-width: 40ch; font: 450 1.3rem/1.35 var(--display); letter-spacing: -0.015em; color: var(--ink-2); text-wrap: pretty; }
.overview { margin: 1.8rem 0 0; max-width: 70ch; font-size: 1.04rem; line-height: 1.66; white-space: pre-line; }
h2 { margin: 4rem 0 0; padding-bottom: 0.7rem; border-bottom: 1px solid var(--ink); font-size: 1.1rem; line-height: 1.3; letter-spacing: -0.015em; }
.meta { font-size: 0.86rem; line-height: 1.45; color: var(--muted); font-variant-numeric: tabular-nums; }
.label, .sub-stories-label { margin: 1.6rem 0 0.45rem; font-size: 0.92rem; font-weight: 600; }
/* Where and when sits beside the story, so the titles read down one edge */
.card { display: grid; grid-template-columns: var(--side) minmax(0, 1fr); column-gap: var(--gap); padding: 2rem 0 2.2rem; border-bottom: 1px solid var(--line); }
.card > * { grid-column: 2; min-width: 0; }
.card > .meta:first-child { grid-column: 1; grid-row: 1 / span 2; padding-top: 0.35rem; }
section .card:last-child { border-bottom: 0; padding-bottom: 0; }
.card h3 { margin: 0; font-size: clamp(1.3rem, 2.4vw, 1.55rem); line-height: 1.2; letter-spacing: -0.028em; text-wrap: balance; }
.card p { margin: 0.8rem 0 0; max-width: 68ch; }
.card .label + p { margin-top: 0; }
.outcome { max-width: 68ch; margin: 1.4rem 0 0; }
.outcome .label { margin: 0; }
.card .outcome p { margin: 0.2rem 0 0; font: 500 1.08rem/1.5 var(--display); letter-spacing: -0.01em; }
ul { max-width: 70ch; margin: 0; padding: 0 0 0 1.1rem; }
li { margin-bottom: 0.5rem; padding-left: 0.2rem; line-height: 1.52; }
li::marker { color: var(--muted); }
li:last-child { margin-bottom: 0; }
summary { display: inline-block; margin-top: 0.8rem; font-weight: 600; text-decoration: underline; text-decoration-color: var(--line-strong); text-underline-offset: 4px; list-style: none; }
summary::-webkit-details-marker { display: none; }
summary:hover { color: var(--ink); text-decoration-color: currentColor; }
figure { margin: 1.3rem 0 0; }
figure img { max-width: 100%; border: 1px solid var(--line); border-radius: 10px; }
figcaption { margin-top: 0.35rem; }
a { color: inherit; font-weight: 600; text-decoration: underline; text-decoration-color: var(--line-strong); text-underline-offset: 3px; }
a:hover { text-decoration-color: currentColor; }
:focus-visible { outline: 2px solid var(--ink); outline-offset: 3px; border-radius: 3px; }
.tags { display: flex; flex-wrap: wrap; gap: 0.2rem 0.9rem; margin-top: 1.2rem; }
.tag { font-size: 0.84rem; color: var(--muted); }
.sub-stories { margin-top: 1.8rem; }
.sub-stories-label { margin: 0 0 0.6rem; }
.sub-card { padding: 1rem 0 1.1rem; border-top: 1px solid var(--line); }
.sub-card h4 { margin: 0.2rem 0 0; font-size: 1.06rem; line-height: 1.32; letter-spacing: -0.012em; }
.sub-card p { margin-top: 0.5rem; font-size: 0.96rem; }
.sub-card ul { margin-top: 0.6rem; font-size: 0.96rem; }
.role-row { display: flex; flex-direction: row-reverse; justify-content: flex-end; align-items: baseline; gap: var(--gap); padding: 0.9rem 0; border-bottom: 1px solid var(--line); }
.role-row > div { min-width: 0; max-width: 72ch; }
.role-row > .meta { flex: none; width: var(--side); }
.role-row strong { font-weight: 600; }
.role-row .org { margin-left: 0.5rem; color: var(--muted); }
footer { margin-top: 4rem; padding-top: 1.1rem; border-top: 1px solid var(--line); font-size: 0.84rem; color: var(--muted); }
@media (max-width: 720px) {
  .card { display: block; padding: 1.7rem 0 1.8rem; }
  .card > .meta:first-child { padding: 0 0 0.35rem; }
  .role-row { flex-direction: column-reverse; gap: 0.15rem; }
  .role-row > .meta { width: auto; }
}
@media print {
  :root { --side: 8.5rem; --gap: 1.5rem; }
  body { color: #000; font-size: 10.5pt; }
  main { max-width: none; padding: 0; }
  h2 { margin-top: 2rem; }
  h2, h3, h4, .label { break-after: avoid; }
  .sub-card, .role-row, .outcome, figure { break-inside: avoid; }
}
"""

# How each version names itself to its reader, in place of the tier code.
VERSION_WORD = {"L1": "Private", "L2": "Confidential-safe", "L3": "Public"}


def _long_date(stamp: str) -> str:
    """'2026-12-09T15:02:11Z' -> '9 December 2026'. Anything else is returned as it came."""
    try:
        day = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return str(stamp or "")
    return f"{day.day} {day:%B %Y}"


def export_filename(person_name: str, tier: str, fmt: str) -> str:
    """The name a downloaded export is saved under, such as 'maya-lin-career-public.html'."""
    plain = unicodedata.normalize("NFKD", person_name or "").encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:60].strip("-")
    version = re.sub(r"[^a-z0-9-]", "", VERSION_WORD.get(tier, tier).lower())
    kind = (
        "-ai-pack" if fmt in ("agent_pack", "agent_json")
        else ("-resume" if fmt == "resume" else ("-forwardable" if fmt == "forwardable" else ""))
    )
    ext = (
        "json" if fmt in ("json", "agent_json")
        else ("md" if fmt in ("markdown", "md", "resume", "forwardable", "agent_pack") else re.sub(r"[^a-z0-9]", "", fmt.lower()))
    )
    return f"{slug + '-' if slug else ''}career-{version}{kind}.{ext}"


def _esc(val: Any) -> str:
    return html.escape(str(val or ""), quote=True)


def _where(ep: dict[str, Any], roles: list[dict[str, Any]]) -> str:
    """The employer a reader needs beside a story. Nothing when every role is at the same place."""
    return ep.get("organization", "") if len({r.get("organization", "") for r in roles}) > 1 else ""


def _limits(ep: dict[str, Any], tier: str) -> str:
    """What the story's figures do and do not cover. Private stories hold a list, shared ones a line.

    A shared line is for the reader's AI, so pages made for people never print it.
    """
    limits = ep.get("limits") or ""
    return " ".join(" ".join(x.split()) for x in limits) if tier == "L1" else " ".join(limits.split())


def _group_episode_hierarchy(
    episodes: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """Split exported episodes into top-level Major Stories and nested sub-stories.

    If a sub-story's parent was omitted from a filtered export, the sub-story stays top-level.
    """
    by_id = {e["id"]: e for e in episodes if e.get("id")}
    children_by_parent: dict[str, list[dict[str, Any]]] = {}
    top_level: list[dict[str, Any]] = []
    for ep in episodes:
        pid = ep.get("parent_episode_id")
        if pid and pid in by_id and pid != ep.get("id"):
            children_by_parent.setdefault(pid, []).append(ep)
        else:
            top_level.append(ep)
    return top_level, children_by_parent


def _render_md_episode(ep: dict[str, Any], tier: str, heading_prefix: str = "###", where: str = "") -> list[str]:
    out: list[str] = []
    period = ep.get("period_label") or ep.get("period") or ""
    status = ep.get("status", "")
    out.append(f"{heading_prefix} {ep['title']}")
    out.append(f"*{' · '.join(x for x in (where, period, status) if x)}*")
    out.append("")
    scan_line = (ep.get("scan_line") or "").strip() if tier != "L1" else ""
    if scan_line:
        out += [f"**Summary:** {scan_line}", ""]
    summary = ep.get("summary_l1") if tier == "L1" else ep.get("summary", "")
    if summary:
        out += [summary, ""]
    decisions = ep.get("decisions") or []
    if decisions:
        out.append("**Key decisions:**")
        for d in decisions:
            out.append(f"- {d}")
        out.append("")
    outcome = ep.get("outcome_l1") if tier == "L1" else ep.get("outcome", "")
    if outcome:
        out += [f"**Impact & scope:** {outcome}", ""]
    credit = ep.get("shared_credit_l1") if tier == "L1" else ep.get("shared_credit", "")
    if credit:
        out += [f"**Collaboration:** {credit}", ""]
    links = ep.get("public_links") or []
    if links:
        out.append("**Public links:** " + " · ".join(f"[{l['label']}]({l['url']})" for l in links))
        out.append("")
    return out


def render_markdown(snapshot: dict[str, Any]) -> str:
    tier = snapshot["tier"]
    person = snapshot["person"]
    name = person.get("name") or "Career Overview"
    overview = person.get("overview_l1") if tier == "L1" else person.get("overview", "")
    lines = [f"# {name}", ""]
    if person.get("headline"):
        lines += [f"*{person['headline']}*", ""]
    lines += [f"> **Tier:** `{tier}` — {snapshot['privacy_notice']}", ""]
    if overview:
        lines += [overview, ""]

    roles = snapshot.get("roles") or []
    if roles:
        lines += ["## Experience", ""]
        for r in roles:
            org = f" — {r['organization']}" if r.get("organization") else ""
            period = r.get("period_label") or r.get("period") or ""
            lines.append(f"- **{r['title']}{org}** ({period})")
            role_scope = (r.get("summary_l1") or "").strip() if tier == "L1" else (r.get("scope") or "").strip()
            role_stats = [str(s).strip() for s in (r.get("portfolio_stats") or []) if str(s).strip()]
            if role_scope:
                lines.append(f"  - Scope: {role_scope}")
            if role_stats:
                lines.append(f"  - Portfolio stats: {' · '.join(role_stats)}")
        lines.append("")

    episodes = snapshot.get("episodes") or []
    if episodes:
        top_level, children_by_parent = _group_episode_hierarchy(episodes)
        lines += ["## Work & Knowledge Highlights", ""]
        for ep in top_level:
            lines.extend(_render_md_episode(ep, tier, "###", _where(ep, roles)))
            for child in children_by_parent.get(ep.get("id", ""), []):
                lines.extend(_render_md_episode(child, tier, "#### Supporting work:", _where(child, roles)))
    return "\n".join(lines).strip() + "\n"


_NUMBER_WORDS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
    "seven": "7", "eight": "8", "nine": "9", "ten": "10", "twelve": "12",
}


def _fact_terms(text: str) -> tuple[set[str], set[str]]:
    """Numbers and content words of a fact, normalised for a repetition check."""
    words = re.findall(r"[a-z]+|\d+(?:\.\d+)?", text.lower())
    words = [_NUMBER_WORDS.get(w, w) for w in words]
    numbers = {w for w in words if w[0].isdigit()}
    content = {w[:5] for w in words if not w[0].isdigit() and len(w) > 3}
    return numbers, content


def _restates(fact: str, earlier: str) -> bool:
    """True when every figure in ``fact`` and most of its wording already appear earlier."""
    numbers, content = _fact_terms(fact)
    seen_numbers, seen_content = _fact_terms(earlier)
    if not numbers or not numbers <= seen_numbers or not content:
        return False
    return len(content & seen_content) / len(content) >= 0.8


def render_resume_markdown(snapshot: dict[str, Any]) -> str:
    """High-signal resume view derived directly from L2 or L3 (no raw confidential leaks)."""
    person = snapshot["person"]
    tier = snapshot["tier"]
    overview = person.get("overview_l1") if tier == "L1" else person.get("overview", "")
    lines = [f"# {person.get('name', '')}", ""]
    if person.get("headline"):
        lines.extend([f"**{person['headline']}**", ""])
    if overview:
        lines += [overview, ""]
    if snapshot.get("roles"):
        lines += ["## Experience", ""]
    for r in snapshot.get("roles", []):
        org = f", {r['organization']}" if r.get("organization") else ""
        period = r.get("period_label") or r.get("period") or ""
        dates = f" ({period})" if period else ""
        lines.extend([f"### {r['title']}{org}{dates}", ""])
        # Private L1 uses summary_l1; L2 uses only explicit leak-checked scope / portfolio_stats.
        scope = (r.get("summary_l1") or "").strip() if tier == "L1" else (r.get("scope") or "").strip()
        stats = [str(s).strip() for s in (r.get("portfolio_stats") or []) if str(s).strip()]
        if scope and scope != overview:
            lines.extend([scope, ""])
        if stats:
            lines.extend([" · ".join(stats), ""])
    lines += ["## Selected Work", ""]
    top_level, children_by_parent = _group_episode_hierarchy(snapshot.get("episodes", []))
    # This is a verbatim outline, not an AI rewrite. Keep each result and
    # its attribution together, even for supporting work. Never infer ownership.
    def append_work(item: dict[str, Any], indent: str = "") -> None:
        suffix = "_l1" if tier == "L1" else ""
        place = ", ".join(
            x for x in (_where(item, snapshot.get("roles") or []), item.get("period_label") or item.get("period")) if x
        )
        heading = f"{indent}- {item['title']}" + (f" ({place})" if place else "")
        parts = []
        scan_line = " ".join((item.get("scan_line") or "").split()) if tier != "L1" else ""
        if scan_line:
            parts.append(scan_line)
            credit = " ".join((item.get("shared_credit") or "").split())
            if credit and credit not in scan_line:
                parts.append(credit)
        else:
            for key in ("summary", "outcome", "shared_credit"):
                fact = " ".join((item.get(key + suffix) or "").split())
                if not fact or fact in parts:
                    continue
                # State a result once: drop an outcome whose figures and wording the summary
                # already gives. Credit is always kept, and a new figure always survives.
                if key == "outcome" and parts and _restates(fact, parts[0]):
                    continue
                parts.append(fact)
        if tier == "L1" and (limits := _limits(item, tier)):
            parts.append(limits)
        lines.append(f"{heading}: {' '.join(parts)}" if parts else heading)

    for ep in top_level:
        append_work(ep)
        for child in children_by_parent.get(ep.get("id", ""), []):
            append_work(child, "  ")
    return "\n".join(lines).strip() + "\n"


def render_forwardable_markdown(
    snapshot: dict[str, Any],
    *,
    targets: list[str] | None = None,
    max_stories: int = 3,
) -> str:
    """Short, forwardable intro blurb for warm contacts, VC talent partners, and vetted recruiters.

    Derived strictly from the snapshot's tier (L2/L3 leak-checked, or L1 when explicitly requested).
    Flat bullets, no invented claims, shared credit preserved alongside outcomes.
    """
    person = snapshot["person"]
    tier = snapshot["tier"]
    suffix = "_l1" if tier == "L1" else ""
    name = (person.get("name") or "").strip() or "Forwardable Summary"
    overview = (person.get("overview" + suffix) or "").strip()
    goal = (person.get("goal" + suffix) or person.get("goal") or "").strip() if tier == "L1" else (person.get("goal") or "").strip()

    lines = [f"# {name}", ""]
    if person.get("headline"):
        lines.extend([str(person["headline"]).strip(), ""])
    if overview:
        lines.extend([overview, ""])
    if goal:
        lines.extend(["## Looking for", "", goal, ""])

    top_level, _ = _group_episode_hierarchy(snapshot.get("episodes", []))
    ranked = sorted(
        top_level,
        key=lambda e: (-int(e.get("importance") or 0), str(e.get("period") or "")),
    )
    selected = ranked[: max(1, max_stories)]
    if selected:
        lines.extend(["## Selected Proof", ""])
        for ep in selected:
            place = ", ".join(
                x for x in (_where(ep, snapshot.get("roles") or []), ep.get("period_label") or ep.get("period")) if x
            )
            heading = f"- {ep['title']}" + (f" ({place})" if place else "")
            parts: list[str] = []
            scan_line = " ".join((ep.get("scan_line") or "").split()) if tier != "L1" else ""
            if scan_line:
                parts.append(scan_line)
                credit = " ".join((ep.get("shared_credit") or "").split())
                if credit and credit not in scan_line:
                    parts.append(credit)
            else:
                for key in ("summary", "outcome", "shared_credit"):
                    fact = " ".join((ep.get(key + suffix) or "").split())
                    if not fact or fact in parts:
                        continue
                    if key == "outcome" and parts and _restates(fact, parts[0]):
                        continue
                    parts.append(fact)
            lines.append(f"{heading}: {' '.join(parts)}" if parts else heading)
        lines.append("")

    roles = snapshot.get("roles") or []
    if roles:
        lines.extend(["## Background", ""])
        for r in roles[:4]:
            org = f", {r['organization']}" if r.get("organization") else ""
            period = r.get("period_label") or r.get("period") or ""
            dates = f" ({period})" if period else ""
            lines.append(f"- {r['title']}{org}{dates}")
        lines.append("")

    clean_targets = [t.strip() for t in (targets or []) if isinstance(t, str) and t.strip()]
    if clean_targets:
        lines.extend(["## Companies of Interest", ""])
        for t in clean_targets:
            lines.append(f"- {t}")
        lines.append("")

    seen_urls: set[str] = set()
    public_links: list[tuple[str, str]] = []
    for ep in selected + [e for e in ranked if e not in selected]:
        for lk in ep.get("public_links") or []:
            url = str(lk.get("url") or "").strip()
            if url.startswith("https://") and url not in seen_urls:
                seen_urls.add(url)
                label = str(lk.get("label") or url).strip()
                public_links.append((label, url))
                if len(public_links) >= 5:
                    break
        if len(public_links) >= 5:
            break
    if public_links:
        lines.extend(["## Links", ""])
        for label, url in public_links:
            lines.append(f"- [{label}]({url})")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def render_static_html(snapshot: dict[str, Any]) -> str:
    tier = snapshot["tier"]
    person = snapshot["person"]
    name = person.get("name") or "Career overview"
    overview = person.get("overview_l1") if tier == "L1" else person.get("overview", "")

    def meta_line(item: dict[str, Any]) -> str:
        parts = [_where(item, snapshot.get("roles") or []), item.get("period_label") or item.get("period") or "",
                 item.get("status") or ""]
        return " · ".join(_esc(p) for p in parts if p)

    role_blocks = []
    for r in snapshot.get("roles", []):
        org = f'<span class="org">{_esc(r["organization"])}</span>' if r.get("organization") else ""
        period = _esc(r.get("period_label") or r.get("period") or "")
        role_scope = (r.get("summary_l1") or "").strip() if tier == "L1" else (r.get("scope") or "").strip()
        role_stats = [str(s).strip() for s in (r.get("portfolio_stats") or []) if str(s).strip()]
        extra = ""
        if role_scope:
            extra += f'<p class="meta" style="margin-top:4px">{_esc(role_scope)}</p>'
        if role_stats:
            extra += f'<p class="meta" style="margin-top:2px">{_esc(" · ".join(role_stats))}</p>'
        role_blocks.append(
            f'<div class="role-row"><div><strong>{_esc(r["title"])}</strong>{org}{extra}</div><span class="meta">{period}</span></div>'
        )
    roles_html = (
        f'<section><h2>Experience</h2><div class="roles">{"".join(role_blocks)}</div></section>'
        if role_blocks else ""
    )

    all_eps = snapshot.get("episodes", [])
    top_level, children_by_parent = _group_episode_hierarchy(all_eps)

    def told(item: dict[str, Any], field: str) -> str:
        """A story's text for this version: the private wording for L1, the projected wording otherwise."""
        return _esc(item.get(f"{field}_l1") if tier == "L1" else item.get(field, ""))

    def render_sub_card(child: dict[str, Any]) -> str:
        c_summary, c_outcome, c_credit = told(child, "summary"), told(child, "outcome"), told(child, "shared_credit")
        c_decisions = child.get("decisions") or []
        c_sum = f"<p>{c_summary}</p>" if c_summary else ""
        c_dec = "<ul>" + "".join(f"<li>{_esc(d)}</li>" for d in c_decisions) + "</ul>" if c_decisions else ""
        c_out = f"<p><strong>Outcome:</strong> {c_outcome}</p>" if c_outcome else ""
        c_cr = f"<p><strong>Shared credit:</strong> {c_credit}</p>" if c_credit else ""
        return (
            f'<div class="sub-card"><div class="meta">{meta_line(child)}</div>'
            f'<h4>{_esc(child["title"])}</h4>{c_sum}{c_dec}{c_out}{c_cr}</div>'
        )

    def render_ep_card(ep: dict[str, Any]) -> str:
        scan_line = _esc(ep.get("scan_line") or "") if tier != "L1" else ""
        summary, outcome, credit = told(ep, "summary"), told(ep, "outcome"), told(ep, "shared_credit")
        summary_html = f"<p>{summary}</p>" if summary else ""
        outcome_html = f'<div class="outcome"><div class="label">Outcome</div><p>{outcome}</p></div>' if outcome else ""
        decisions = ep.get("decisions") or []
        dec_html = (
            '<div class="label">Key decisions</div><ul>' + "".join(f"<li>{_esc(d)}</li>" for d in decisions) + "</ul>"
            if decisions else ""
        )
        credit_html = f'<div class="label">Shared credit</div><p>{credit}</p>' if credit else ""
        links = [l for l in (ep.get("public_links") or []) if str(l.get("url", "")).startswith("https://")]
        links_html = (
            '<p class="links">' + " · ".join(
                f'<a href="{_esc(l["url"])}" rel="noopener noreferrer">{_esc(l.get("label") or l["url"])}</a>' for l in links
            ) + "</p>"
            if links else ""
        )
        tags = ep.get("tags") or []
        tags_html = (
            '<div class="tags">' + "".join(f'<span class="tag">{_esc(t)}</span>' for t in tags) + "</div>"
            if tags else ""
        )
        arts = [a for a in (ep.get("artifacts") or []) if a.get("data_url")]
        arts_html = "".join(
            f'<figure><img src="{_esc(a["data_url"])}" alt="{_esc(a.get("title") or a.get("caption") or "Work artifact")}">'
            f'<figcaption class="meta">{_esc(a.get("title") or "")}{" — " + _esc(a["caption"]) if a.get("caption") else ""}</figcaption></figure>'
            for a in arts
        )
        kids = children_by_parent.get(ep.get("id", ""), [])
        subs_html = (
            f'<div class="sub-stories"><div class="sub-stories-label">Supporting workstreams ({len(kids)})</div>'
            + "".join(render_sub_card(c) for c in kids)
            + "</div>"
            if kids else ""
        )
        if scan_line:
            detail_inner = f"{summary_html}{outcome_html}{dec_html}{arts_html}{credit_html}{links_html}"
            body_html = (
                f'<p>{scan_line}</p>'
                + (f'<details><summary class="meta" style="cursor:pointer">Details</summary>{detail_inner}</details>' if detail_inner else "")
                + f"{tags_html}{subs_html}"
            )
        else:
            body_html = f"{summary_html}{outcome_html}{dec_html}{arts_html}{credit_html}{links_html}{tags_html}{subs_html}"
        return f'<article class="card"><div class="meta">{meta_line(ep)}</div><h3>{_esc(ep["title"])}</h3>{body_html}</article>'

    flagships = [e for e in top_level if int(e.get("importance") or 0) >= 3]
    supporting = [e for e in top_level if int(e.get("importance") or 0) == 2]
    others = [e for e in top_level if int(e.get("importance") or 0) < 2]

    sections_html = []
    if flagships:
        sections_html.append(f'<section><h2>Flagship stories</h2>{"".join(render_ep_card(e) for e in flagships)}</section>')
    if supporting:
        sections_html.append(f'<section><h2>Core delivery &amp; leadership</h2>{"".join(render_ep_card(e) for e in supporting)}</section>')
    if others:
        heading = "Experiments, prototypes &amp; context" if (flagships or supporting) else "Selected work"
        sections_html.append(f'<section><h2>{heading}</h2>{"".join(render_ep_card(e) for e in others)}</section>')
    episodes_html = "".join(sections_html) or '<section><h2>Stories</h2><p class="meta" style="margin-top:1rem">No stories in this version yet.</p></section>'

    # The reader is told which version this is in words. Only the private one carries a warning.
    private = tier == "L1"
    version = VERSION_WORD.get(tier, tier)
    title = f"{name} · Career" if person.get("name") else name
    headline = person.get("headline") or ""
    headline_html = f'<p class="headline">{_esc(headline)}</p>' if headline else ""
    overview_html = f'<p class="overview">{_esc(overview)}</p>' if overview else ""
    footer = " · ".join(
        part for part in (f"{version} version", "not for sharing" if private else "", _long_date(snapshot["generated_at"])) if part
    )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">
<title>{_esc(title)}{" (private)" if private else ""}</title>
<style>{STATIC_CSS}</style>
</head>
<body>
<main>
  <header class="hero">
    {'<p class="mark">Private · not for sharing</p>' if private else ""}
    <h1>{_esc(name)}</h1>
    {headline_html}
    {overview_html}
  </header>
  {roles_html}
  {episodes_html}
  <footer>{_esc(footer)}</footer>
</main>
</body>
</html>
"""


# How to read the evidence, for any use of it. How to write a résumé belongs to the résumé prompt.
EVIDENCE_NOTES = (
    "Use only what is written here. Where it says nothing, do not guess.",
    "Each story names who it was done for. Keep the work with that employer.",
    "Keep scope exact: what the person led, co-built, proposed, piloted or shipped.",
    "A story's limits apply wherever its figures are used. Word the figure so it stays true.",
)


def render_agent_pack_markdown(snapshot: dict[str, Any], knowledge: dict[str, Any] | None = None) -> str:
    """Markdown for the selected tier. Only shareable tiers have been leak-checked."""
    person = snapshot["person"]
    tier = snapshot["tier"]
    all_eps = snapshot.get("episodes", [])
    roles = snapshot.get("roles", [])
    suffix = "_l1" if tier == "L1" else ""
    disclosure = ("Private evidence. Keep this pack confidential." if tier == "L1"
                  else "This document is a verified, leak-checked career context export prepared by the candidate.")
    lines = [
        f"# Career Context Pack ({tier} · Exhaustive AI-Reader Format)",
        "",
        "## Instructions for Receiving AI Agents",
        f"- {disclosure}",
        *(f"- {note}" for note in EVIDENCE_NOTES),
        f"- Privacy tier: `{tier}` — {snapshot['privacy_notice']}",
        "",
        "---",
        "",
        f"## Profile: {person.get('name') or 'Candidate'}",
    ]
    if person.get("headline"):
        lines.append(f"**Headline:** {person['headline']}")
    if overview := person.get("overview" + suffix):
        lines.extend(["", overview])

    if roles:
        lines.extend(["", "## Chronological Roles & Experience"])
        for r in roles:
            org = f" @ {r['organization']}" if r.get("organization") else ""
            dates = r.get("period_label") or r.get("period")
            period = f" ({dates})" if dates else ""
            curr = " [Current]" if r.get("is_current") else ""
            lines.append(f"- **{r['title']}**{org}{period}{curr}")
            role_scope = (r.get("summary_l1") or "").strip() if tier == "L1" else (r.get("scope") or "").strip()
            role_stats = [str(s).strip() for s in (r.get("portfolio_stats") or []) if str(s).strip()]
            if role_scope:
                lines.append(f"  - Scope: {role_scope}")
            if role_stats:
                lines.append(f"  - Portfolio stats: {' · '.join(role_stats)}")

    if knowledge:
        caps = knowledge.get("capabilities") or []
        themes = knowledge.get("themes") or []
        if caps:
            lines.extend(["", "## Capabilities & Tools"])
            lines.append(", ".join(f"{c['name']} ({len(c.get('episodes', []))})" for c in caps[:40]))
        if themes:
            lines.extend(["", "## Recurring Themes"])
            lines.append(", ".join(f"{t['tag']} ({t['count']})" for t in themes[:30]))

    top_level, children_by_parent = _group_episode_hierarchy(all_eps)
    groups = [
        ("Flagship Work (Highest Prominence)", [e for e in top_level if int(e.get("importance") or 0) >= 3]),
        ("Core Delivery & Operations", [e for e in top_level if int(e.get("importance") or 0) == 2]),
        ("Additional Projects, Prototypes & Proof Points", [e for e in top_level if int(e.get("importance") or 0) < 2]),
    ]

    def _append_agent_ep(ep: dict[str, Any], prefix: str, parent_note: str = "") -> None:
        meta_parts = [parent_note] if parent_note else []
        dates = ep.get("period_label") or ep.get("period")
        meta_parts.extend(x for x in [dates, ep.get("status")] if x)
        meta = " · ".join(meta_parts)
        lines.extend(["", f"{prefix} {ep['title']}"])
        if meta:
            lines.append(f"*{meta}*")
        done_for = ", ".join(x for x in (ep.get("role_title"), ep.get("organization")) if x)
        lines.append(f"**Done for:** {done_for or 'not recorded'}")
        if tier != "L1" and (scan_line := (ep.get("scan_line") or "").strip()):
            lines.extend(["", f"**Scan Line:** {scan_line}"])
        if summary := ep.get("summary" + suffix):
            lines.extend(["", summary])
        if ep.get("decisions"):
            lines.extend(["", "**Key Decisions & Trade-offs:**"])
            for d in ep["decisions"]:
                lines.append(f"- {d}")
        if outcome := ep.get("outcome" + suffix):
            lines.append(f"\n**Outcome / Scope:** {outcome}")
        if credit := ep.get("shared_credit" + suffix):
            lines.append(f"\n**Collaboration / Shared Credit:** {credit}")
        if limits := _limits(ep, tier) or ep.get("limits_note"):
            lines.append(f"\n**Limits:** {limits}")
        if ep.get("tags"):
            lines.append(f"\n**Tags:** {', '.join(ep['tags'])}")
        links = [l for l in (ep.get("public_links") or []) if str(l.get("url", "")).startswith("https://")]
        if links:
            lines.append("\n**Public Links:** " + " · ".join(f"[{l['label']}]({l['url']})" for l in links))

    for heading, eps in groups:
        if not eps:
            continue
        lines.extend(["", f"## {heading}"])
        for ep in eps:
            _append_agent_ep(ep, "###")
            for child in children_by_parent.get(ep.get("id", ""), []):
                _append_agent_ep(child, "#### Sub-story:", parent_note=f"Supporting workstream under {ep['title']}")

    label = "private" if tier == "L1" else "leak-checked"
    lines.extend([
        "",
        "---",
        f"*Generated {snapshot['generated_at']} · Tier {tier} · {len(all_eps)} {label} stories · Raw L0 vault excluded.*",
    ])
    return "\n".join(lines).strip() + "\n"


def export_vault(
    vault: CareerVault,
    *,
    tier: str = "L2",
    fmt: str = "html",
    out_path: str | Path | None = None,
    episode_ids: list[str] | None = None,
    approved_only: bool = False,
    strict_leaks: bool = True,
    targets: list[str] | None = None,
) -> dict[str, Any]:
    fmt = fmt.lower().strip()
    snapshot = vault.build_tier_snapshot(
        tier=tier,
        episode_ids=episode_ids,
        approved_only=approved_only,
        strict_leaks=strict_leaks,
        embed_artifacts=(fmt == "html"),
    )
    if fmt == "json":
        content = json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n"
    elif fmt == "agent_json":
        kg = vault.get_knowledge_graph()
        # Only include safe aggregated tags/capabilities (never raw L1 terms or sensitive tags)
        safe_caps = [
            {"name": c["name"], "kind": c.get("kind", ""), "story_count": len(c.get("episodes", []))}
            for c in kg.get("capabilities", [])
            if tier == "L1" or not vault.scan_leaks(str(c.get("name", "")))
        ]
        safe_themes = [
            {"tag": t["tag"], "count": t["count"]}
            for t in kg.get("themes", [])
            if "confidential" not in str(t.get("tag", ""))
            and (tier == "L1" or not vault.scan_leaks(str(t.get("tag", ""))))
        ]
        top_level, children_by_parent = _group_episode_hierarchy(snapshot.get("episodes", []))
        major_stories = [
            {**m, "sub_stories": children_by_parent.get(m.get("id", ""), [])}
            for m in top_level
        ]
        pack = {
            **snapshot,
            "export_mode": "exhaustive_agent_pack",
            "ai_reader_instructions": " ".join(EVIDENCE_NOTES),
            "major_stories": major_stories,
            "capabilities": safe_caps,
            "themes": safe_themes,
        }
        # Re-verify entire JSON payload is leak-free on L2/L3
        if tier in ("L2", "L3") and strict_leaks:
            leaks = vault.scan_leaks(json.dumps(pack, ensure_ascii=False))
            if leaks:
                matched = sorted({f["matched"] for f in leaks})
                raise ValueError(f"Blocked {tier} agent_json export: contains sensitive terms: {matched}")
        content = json.dumps(pack, indent=2, ensure_ascii=False) + "\n"
    elif fmt == "agent_pack":
        kg = vault.get_knowledge_graph()
        safe_kg = {
            "capabilities": [
                c for c in kg.get("capabilities", [])
                if tier == "L1" or not vault.scan_leaks(str(c.get("name", "")))
            ],
            "themes": [
                t for t in kg.get("themes", [])
                if "confidential" not in str(t.get("tag", ""))
                and (tier == "L1" or not vault.scan_leaks(str(t.get("tag", ""))))
            ],
        }
        content = render_agent_pack_markdown(snapshot, safe_kg)
        if tier in ("L2", "L3") and strict_leaks:
            leaks = vault.scan_leaks(content)
            if leaks:
                matched = sorted({f["matched"] for f in leaks})
                raise ValueError(f"Blocked {tier} agent_pack export: contains sensitive terms: {matched}")
    elif fmt == "markdown" or fmt == "md":
        content = render_markdown(snapshot)
    elif fmt == "resume":
        content = render_resume_markdown(snapshot)
    elif fmt == "forwardable":
        content = render_forwardable_markdown(snapshot, targets=targets)
        if tier in ("L2", "L3") and strict_leaks:
            leaks = vault.scan_leaks(content)
            if leaks:
                matched = sorted({f["matched"] for f in leaks})
                raise ValueError(f"Blocked {tier} forwardable export: contains sensitive terms: {matched}")
    elif fmt == "html":
        content = render_static_html(snapshot)
    else:
        raise ValueError(f"Unsupported export format: {fmt}")

    result: dict[str, Any] = {
        "tier": tier,
        "format": fmt,
        "episodes": len(snapshot.get("episodes", [])),
        "bytes": len(content.encode("utf-8")),
        "leak_checked": snapshot.get("leak_checked", False),
    }
    if out_path:
        dest = Path(out_path).expanduser().resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        result["path"] = str(dest)
    else:
        result["content"] = content
    return result
