# Career Context AI

[![Checks](https://github.com/Mikeishiring/career-context-ai/actions/workflows/check.yml/badge.svg)](https://github.com/Mikeishiring/career-context-ai/actions/workflows/check.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-1d5c48)
![Zero Dependencies](https://img.shields.io/badge/dependencies-stdlib%20only-1d5c48)
![License: MIT](https://img.shields.io/badge/license-MIT-5c635d)

> **[Try the 30-second playable experiment](https://mikeishiring.github.io/career-context-ai/)**: see how real work records and a local `L2` privacy shutter beat a 1-page resume.

**Build a local SQLite career vault with your own AI—then export a clean brief for humans, an exhaustive leak-checked Context Pack for someone else's AI, or structured Major Stories for your website.**

Zero dependencies beyond **Python 3.11+**. No hosted backend, no account, no API key required.

---

## Quick Start (30 seconds)

### 1. Preview on sample data first
```sh
git clone https://github.com/Mikeishiring/career-context-ai.git
cd career-context-ai
python -m v2.launch --demo --open
```
Opens the Studio in your browser on a fictional vault (Maya Lin). Touches nothing real.

### 2. Create your vault and connect your AI assistant
```sh
python -m v2.career setup
python -m v2.launch --open
```
`setup` initializes your private vault at `~/.career-context/career.sqlite` (outside this repo) and prints ready-to-paste setup commands for **Claude Code**, **Codex**, **Claude Desktop**, and **Cursor**—with `PYTHONPATH` configured automatically so MCP works from any working directory.

Want `setup` to register the MCP server automatically (backing up your existing config to `.bak` first)?
```sh
python -m v2.career setup --install claude-desktop
# or:
python -m v2.career setup --install cursor
```
*(No MCP? Just open the Studio and upload PDFs, `.docx`, LinkedIn exports, Slack exports, or paste notes—or use the **Copy a chat prompt (no MCP)** button.)*

*(Optional editable install for short commands: `pip install -e .` gives you `career-studio` and `career-context`.)*

---

## How It Actually Works: Go Wider, Go Deeper (5–10 Rounds)

Real career context does **not** come out of a single prompt. Every first pass has recency bias and surface summaries—**pushing wider and deeper across 5–10 short rounds is part of the process.**

This vault acts as your stateful compass between rounds so you never repeat yourself:

1. **Go Wider rounds (collect into `L0`):** Point a **frontier reasoning model** (not a mini/flash tier) at [`SKILL.md`](SKILL.md) alongside your existing MCP connectors (**Slack, Notion, Google Calendar, Meeting Transcripts, Google Docs, GitHub, Linear/Jira, Gmail, LinkedIn, X, Substack**) or local exports. Sweep earlier tenure years and all **7 overlooked evidence layers** (dedicated project channels, 1:1s/reviews, commercial/budget records, exec memos, meeting transcripts, local repos, aggregate operational trackers). Large Slack exports (`> 400` messages) automatically digest into clean channel-quarter summaries (`#channel (YYYY-Q#)`).
2. **Go Deeper rounds (synthesize & structure in `L1`):** Read unlinked and chapter-buried docs, anchor key metrics with verbatim source quotes, nest supporting workstreams (e.g., budget closeout, companion tools, follow-up tracks) under their parent **Major Story** (`parent_episode_id`), and fact-check any superlatives (`"first"`, `"only"`, `"sole"`) against the full archive.
3. **Track what's still thin between rounds:** On Studio **Home**, click **Go wider** or **Go deeper** to copy a live prompt generated straight from `career_audit_gaps`—targeting whichever declared channels are half-scanned, which tenure years are sparse, which long docs are still unlinked, and which stories need stronger proof or leak-safe `L2`/`L3` copy.
4. **Share cleanly (`L2` / `L3`):** Export a succinct zero-JS HTML brief for humans, download a leak-checked `agent_pack` / `agent_json` (with nested `major_stories`) for websites or someone else's AI, or expose live read-only `L2` MCP (~1 ms warm queries).

---

## Inside the Local Studio

Runs at **`http://127.0.0.1:8765/`** directly over your local SQLite file (always open the URL the launcher prints rather than opening `v2/ui.html` directly):

- **Home:** the next round to run (**Go wider** or **Go deeper**, one click to copy), the five rounds, a flow figure tracing every source channel into the stories it became and on to what can be shared, and the open gaps with the depth score.
- **Career:** what the vault understands about the career as a whole: your profile, a time map of roles, eras, chapters, every major story with its sub-stories and the source stream beneath them, then the roles, eras, themes and skills the work has been grouped into. Each one opens its stories.
- **Stories:** the ranked list of major stories and their sub-stories beside the story you are reading, with its Private / Confidential-safe / Public versions as tabs, direct parent and sub-story links, sources, verified quotes and the stack rank.
- **Share:** a live preview of the page a reader gets, for each of the three versions, with one-click download. Under **More**: the résumé, **AI Context Packs**, nested `major_stories` JSON, the read-only `L2` MCP config and prompts to hand to an AI. Blocked terms and their safe replacements sit below the preview, and a version that still contains one is held back with a link to each place it appears.
- **Sources:** instant SQLite FTS5 search (~20 ms across 1,500+ sources), unlinked inbox triage, drag-and-drop file uploads (`.pdf`, `.docx`, `.md`, exports), and the work-channel ledger.

The Studio is the visual record of what your AI builds over MCP: it shows the state of the vault and hands you the next prompt to run, and the drafting itself happens in the AI tool you already use.

---

## Confidentiality Tiers (`L0`–`L3`) + Reader Depth

Confidentiality (**what is safe to share**) and depth (**human skim vs. AI reader**) are separate choices:

| Tier | What lives here | Exported? |
|---|---|---|
| **L0 — Raw Vault** | Verbatim Slack threads, Notion pages, Calendar events, meeting transcripts, Google Docs, GitHub PRs, and emails indexed locally in SQLite. | **Never** |
| **L1 — Private Working Copy** *(default)* | Candid roles, stories, real client/coworker names, exact internal figures, shelved prototypes, screenshots, and verbatim quotes. | Private backup only |
| **L2 — Confidential-Safe** | Concrete problems, decisions, trade-offs, shared credit, and outcomes—with sensitive names and internal numbers generalized and leak-checked. | **Hard leak-checked** |
| **L3 — Public (Open Web)** | Short public summaries and links you are comfortable posting openly. | **Hard leak-checked** |

When exporting **`L2`** or **`L3`**, pick the format for your reader:
- **For Humans (Succinct):** `L2 Visual Brief (HTML)`, `L3 Public Page (HTML)`, or `1-Page Resume (MD)`.
- **For Someone Else's AI or Your Website (Exhaustive, Leak-Checked):** **`L2 AI Context Pack (Markdown or JSON)`**—including a nested **`major_stories` → `sub_stories`** tree, capabilities, and themes—or expose live via the read-only **`L2` MCP server** (`career_overview`, `career_list_episodes`, `career_get_episode`, `career_search`).

---

## Security & Privacy (Plain English)

- **Self-hosted & Bring Your Own AI:** Everything runs locally on your machine. Nothing connects to our servers, anyone else's vault, or anyone else's API key. You use your own assistant (Claude, ChatGPT/Codex, Cursor, Gemini, Antigravity, or local Ollama) and your own workspace tools.
- **Local storage vs. LLM inference:** Your SQLite file (`career.sqlite`) stays on your disk (`.gitignore` blocks `*.sqlite*`, `private/`, `sources/`, `.env`). Whatever your assistant reads from Slack, Notion, or Docs is still sent to your chosen LLM provider during the session—so **use a provider and plan with model training disabled / zero-data-retention**, and only scan channels you are authorized to read.
- **Hard local leak blocking on `L2` and `L3`:** Before any `L2` or `L3` projection is saved, exported, or served over read-only MCP, local Python checks reject registered sensitive terms, emails, `sk-`/`ghp_` tokens, Slack `#channels`, and unapproved screenshots.
- **Zero-JavaScript static exports:** Exported HTML files ship with `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; img-src data:;` and contain zero JavaScript.

---

## CLI Exports, Large Slack Imports & MCP

```sh
# Import a multi-year Slack export as clean channel-quarter digests
python -m v2.career ingest ~/.career-context/career.sqlite --channel slack --path ./slack-export --author "Your Name" --group-by auto

# Succinct human brief (zero-JS static HTML)
python -m v2.career export ~/.career-context/career.sqlite --tier L2 --format html --out career-l2.html

# Exhaustive leak-checked AI Context Pack (Markdown or nested major_stories JSON for websites/agents)
python -m v2.career export ~/.career-context/career.sqlite --tier L2 --format agent_pack --out career-l2-ai-pack.md
python -m v2.career export ~/.career-context/career.sqlite --tier L2 --format agent_json --out career-l2-pack.json

# Private read/write MCP server (for your own assistant)
python -m v2.career mcp ~/.career-context/career.sqlite --tier L1 --rw

# Read-only leak-checked MCP server (for an external website or hiring manager's agent)
python -m v2.career mcp ~/.career-context/career.sqlite --tier L2
```

---

## A Presentation Template to Make Your Own

[Open the career-page starter](https://mikeishiring.github.io/career-context-ai/career-template.html) or download [`docs/career-template.html`](docs/career-template.html). It carries forward the story, timeline, source and version-comparison patterns developed in this project, with fictional examples and direct navigation instead of click-to-expand sections.

Give your assistant the [customisation prompt](docs/TEMPLATE.md) and ask it to improve the design in your own style. The starter is optional, works offline as one file and stays separate from the live Studio. It does not connect to your vault.

---

## What Is in This Repository

| Path | What it is |
|---|---|
| `v2/` | The product: local SQLite vault (`db.py`), Studio (one self-contained `ui.html`, served by `server.py`), launcher, dual-mode MCP server, importers, exporters, assessment, and unit tests. |
| `SKILL.md` | Concise instructions for your AI assistant covering iterative Go Wider / Go Deeper rounds, Major Story grouping, Five Rules framing, and `career_audit_gaps`. |
| `pyproject.toml` | Zero-dependency Python package configuration (`career-studio` and `career-context` entrypoints). |
| `docs/career-template.html` and `docs/TEMPLATE.md` | Standalone fictional career-page starter and customization prompt. |
| `docs/index.html` | The playable experiment, published with GitHub Pages. |
| `tools/` | Checks that keep commit identities private before a push. |
| `tests/fixtures/` | Fictional data used by `python -m v2.assess`. |

Everything in the repository is fictional sample data. Your own vault lives outside it.

---

## Verify Locally

```sh
python -m unittest v2/test_v2.py -v
python -m v2.assess
```
