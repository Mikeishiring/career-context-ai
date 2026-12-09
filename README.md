# Career Context AI

[![Checks](https://github.com/Mikeishiring/career-context-ai/actions/workflows/check.yml/badge.svg)](https://github.com/Mikeishiring/career-context-ai/actions/workflows/check.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-1d5c48)
![Zero Dependencies](https://img.shields.io/badge/dependencies-stdlib%20only-1d5c48)
![License: MIT](https://img.shields.io/badge/license-MIT-5c635d)

> **[Try the 30-second playable experiment](https://mikeishiring.github.io/career-context-ai/)**: see how real work records and a local L2 privacy shutter beat a 1-page resume.

**Build your own local career database with your own AI—then export a clean brief for humans, an exhaustive leak-checked Context Pack for someone else's AI, or structured Major Stories for your website.**

A standard resume squeezes years of decisions, projects, and trade-offs into twenty bullets. Career Context AI gives you a fast, zero-dependency local SQLite vault, a dual-mode MCP server, a 5-phase anti-shortcut deepening loop, and a clean browser Studio so you can organize your own career history on your own machine—without connecting to our servers or paying for a hosted service.

---

## A presentation template to make your own

[Open the career-page starter](https://mikeishiring.github.io/career-context-ai/career-template.html) or download [`docs/career-template.html`](docs/career-template.html). It carries forward the story, timeline, source and version-comparison patterns developed in this project, with fictional examples and direct navigation instead of click-to-expand sections.

Give your assistant the [customisation prompt](docs/TEMPLATE.md) and ask it to improve the design in your own style. The starter is optional, works offline as one file and stays separate from the live Studio. It does not connect to your vault.

---

## Security & Privacy (Plain English)

- **Self-hosted & Bring Your Own AI:** Everything runs locally on your machine. Nothing connects to our servers, anyone else's career vault, or anyone else's API key. You use your own AI assistant (Claude, ChatGPT/Codex, Cursor, Gemini, Antigravity, or local Ollama) and your own workspace tools.
- **Local storage vs. LLM inference:** Your SQLite file (`career.sqlite`) stays strictly on your disk (`.gitignore` blocks `*.sqlite*`, `private/`, `sources/`, `.env`). However, whatever your assistant reads from Slack, Notion, or Docs is sent to your chosen LLM provider during the session—so **use an LLM provider and plan you trust with model training disabled / zero-data-retention**, and only scan channels you are authorized to read.
- **Hard local leak blocking on `L2` and `L3`:** Before any `L2` or `L3` projection is saved, exported, or served over read-only MCP, local Python checks block any registered sensitive term (client names, internal revenue/metrics, coworker names, proprietary rules), emails, `sk-`/`ghp_` tokens, Slack `#channels`, and unapproved screenshots.
- **Zero-JavaScript static exports:** Exported HTML files ship with `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; img-src data:;` and contain zero JavaScript.

---

## Confidentiality Tiers (`L0`–`L3`) + Reader Depth (Succinct vs. Exhaustive)

Confidentiality (**what is safe to share**) and depth (**human skim vs. AI reader**) are separate choices:

| Tier | What lives here | Exported? |
|---|---|---|
| **L0 — Raw Vault** | Verbatim Slack threads, Notion pages, Calendar events, meeting transcripts, Google Docs, GitHub PRs, and emails indexed locally in SQLite. | **Never** |
| **L1 — Private Working Copy** *(default)* | Your candid roles, stories, real client/coworker names, exact internal figures, shelved prototypes, screenshots, and verbatim quotes. | Private backup only |
| **L2 — Confidential-Safe** | Real problems, decisions, trade-offs, shared credit, and outcomes—with sensitive names and internal numbers generalized and leak-checked. | **Hard leak-checked** |
| **L3 — Public (Open Web)** | Short public summaries and links you are comfortable posting openly. | **Hard leak-checked** |

When exporting **`L2`** or **`L3`**, choose the format for who is reading it:
- **For Humans (Succinct):** `L2 Visual Brief (HTML)`, `L3 Public Page (HTML)`, or `1-Page Resume (MD)`.
- **For Someone Else's AI or Your Website (Exhaustive, Leak-Checked):** **`L2 AI Context Pack (Markdown or JSON)`**—including a nested **`major_stories` → `sub_stories`** tree, capabilities, and themes—built to feed personal portfolio sites, hiring tools, or a recruiter's AI directly, or expose live via the read-only **`L2` MCP server** (`career_overview`, `career_list_episodes`, `career_get_episode`, `career_search`).

---

## The 5-Phase Deepening Autopilot

Instead of repeatedly asking your AI *"what else did I miss?"* five or six times, `audit-gaps` (`career_audit_gaps`) drives a deterministic 5-phase controller (`1: collect` → `2: synthesize` → `3: structure` → `4: polish` → `5: ready`) that keeps `ready_to_stop: false` until blocking gaps clear:

1. **Collect Exhaustively First (`L0`):** Connect a **frontier reasoning model** (not a mini/flash tier) with your MCP servers (**Slack, Notion, Google Calendar, Meeting Transcripts, Google Docs, GitHub, Linear/Jira, Gmail, LinkedIn, X, Substack**) or offline exports. Large Slack exports (`> 400` messages) automatically digest into clean channel-quarter summaries (`#channel (YYYY-Q#)`). `audit-gaps` catches shallow 1-query `"scanned"` channels (`shallow_channel_scans`) and sparse earlier years (`thin_tenure_years`).
2. **Synthesize Grounded Stories (`L1`):** Turn unlinked and chapter-buried sources into private first-person stories with decisions, shared credit, outcomes, skills, and verbatim quote-anchored claims (`under_anchored_stories`).
3. **Structure Large Major Stories:** Group specialized supporting workstreams (e.g., budget closeout, companion tools, follow-up tracks) under their parent **Major Story** (`parent_episode_id`), catching flat sprawl (`flat_story_sprawl`) and era/role mismatches (`misplaced_parenting`).
4. **Fact-Check & Block Sensitive Terms (`L2` / `L3`):** Flag unverified superlatives (`unverified_superlatives`), legalese, and volunteered small-scale caveats; register client names, internal figures, and coworker names to block; write clean human `L2` and `L3` projections.
5. **Export & Connect:** Export a zero-JS HTML brief for humans, download a leak-checked `agent_pack` / `agent_json` (with nested `major_stories`) for websites or external AIs, or serve live over read-only `L2` MCP (~1 ms warm queries).

---

## Quick Start

You need **Python 3.11 or newer** and nothing else: no packages to install, no account, no API key.

### 1. Look around with sample data
```powershell
git clone https://github.com/Mikeishiring/career-context-ai.git
cd career-context-ai
python -m v2.launch --demo --open
```
This opens the Studio in your browser on a fictional sample vault. Nothing is saved to your own vault.

*(Optional editable install for short CLI commands: `pip install -e .` gives you `career-studio --demo --open` and `career-context ...`.)*

### 2. Start your own vault
```powershell
python -m v2.launch --open
```
The first run creates `career.sqlite` in a `.career-context` folder in your home directory, outside any git repository, and opens the Studio. Pass a path instead (for example `python -m v2.launch private/career.sqlite --open`) if you want the file somewhere else; `private/` is gitignored here.

Open the address the launcher prints rather than the `v2/ui.html` file itself: the page reads your vault through that local server.

### 3. Let your own AI fill it
In the Studio, **Sources → Work channels → Copy MCP JSON** gives you a ready-made MCP entry for your assistant, with the right paths for your machine. Or start the private read/write MCP server yourself:
```powershell
python -m v2.career mcp private/career.sqlite --tier L1 --rw
```
Give a **frontier reasoning model** [`SKILL.md`](SKILL.md) alongside your existing Slack / Notion / Calendar / Transcripts / Docs / GitHub MCP servers:
> *"Follow `SKILL.md` using a frontier reasoning model. Ask which work channels I have scrapable access to, log each with `career_log_channel_scan`, collect across every active tenure year and all 7 evidence layers FIRST, and loop `career_audit_gaps` until `deepening_loop.ready_to_stop` is true."*

### 4. Review, edit and export in the Studio
Opens **`http://127.0.0.1:8765/`** directly over your local SQLite file:
- **Home:** interactive 3D glass cube showing your channels and privacy tiers; your vault's live counts; flagship stories; and the depth score.
- **Career:** stories grouped into **Major Stories → Sub-stories** (or by rank, theme, year, skill, or role), with direct parent/sub-story relay links and Private / Confidential-safe / Public tabs alongside verified quotes.
- **Sources:** everything collected across channels with instant SQLite FTS5 search (~20 ms across 1,500+ sources), unlinked inbox triage, drag-and-drop uploads (`.pdf`, `.docx`, `.md`, exports), and the work-channel ledger.
- **Share:** exports for humans (`HTML` brief, resume) or for websites and external AIs (**AI Context Packs**, nested `major_stories` JSON, read-only `L2` MCP command), plus blocked terms and safe replacements.
- **Ask your vault:** an optional bring-your-own-key helper in the header defaulting to frontier models (`gpt-5`, `claude-opus-4-6`, `gemini-2.5-pro`; keys stay in tab `sessionStorage`, never written to disk).

### 5. CLI exports, large Slack imports, and read-only MCP
```powershell
# Import a multi-year Slack export as clean channel-quarter digests
python -m v2.career ingest private/career.sqlite --channel slack --path ./slack-export --author "Your Name" --group-by auto

# Succinct human brief (zero-JS static HTML)
python -m v2.career export private/career.sqlite --tier L2 --format html --out career-l2.html

# Exhaustive leak-checked AI Context Pack (Markdown or nested major_stories JSON for websites/agents)
python -m v2.career export private/career.sqlite --tier L2 --format agent_pack --out career-l2-ai-pack.md
python -m v2.career export private/career.sqlite --tier L2 --format agent_json --out career-l2-pack.json

# Read-only leak-checked MCP server for an external website or agent
python -m v2.career mcp private/career.sqlite --tier L2
```

---

## What is in this repository

| Path | What it is |
|---|---|
| `v2/` | The product: the local SQLite vault (`db.py`), the Studio (`ui.html` and `static/`, served by `server.py`), launcher, dual-mode MCP server, importers, exporters, assessment, and unit tests. |
| `SKILL.md` | The autopilot instructions you give your own AI assistant so it scrapes deeply, groups Major Stories, and runs `career_audit_gaps` until ready. |
| `pyproject.toml` | Zero-dependency Python package configuration (`career-studio` and `career-context` entrypoints). |
| `docs/career-template.html` and `docs/TEMPLATE.md` | A standalone fictional career-page starter and a prompt for adapting it in your own style. |
| `docs/index.html` | The playable experiment, published with GitHub Pages. |
| `tools/` | Checks that keep commit identities private before a push. |
| `tests/fixtures/` | Fictional data used by `python -m v2.assess`. |

Everything in the repository is fictional sample data. Your own vault lives outside it.

---

## Verify Locally

```powershell
python -m unittest v2/test_v2.py -v
python -m v2.assess
```
