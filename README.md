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
*(No MCP? Just open the Studio and upload PDFs, `.docx`, LinkedIn exports, Slack exports, or paste notes—or use the **chat prompt (no MCP)** on Home.)*

*(Optional editable install for short commands: `pip install -e .` gives you `career-studio` and `career-context`.)*

---

## Go Wider and Go Deeper in one session

On **Home**, copy the suggested prompt into the assistant connected to your private vault. The prompt asks it to keep working across batches. The local vault tracks progress. Your assistant runs the authorized searches and decides what the evidence supports.

1. **Go Wider** resumes unfinished searches and checks earlier years. Save each connector page against a channel and year. Keep a short resume note when there are more pages or a blocker. Mark a window exhausted only after checking the applicable evidence layers and reaching the end, even for searches that found nothing.
2. **Go Deeper** reads short notes, long documents and material cited only outside stories. Verify suggestions before linking them. Keep genuine background material searchable with a review reason. A changed document needs a fresh review.
3. **Continue** with `career_next_round` after each batch. It returns pending counts, specific source and story IDs, open searches and saved resume points. Check `follow_ups` for unresolved questions even on strong stories. Use the dated source to look for what happened after the decision. Select **Open questions** on Home to see them all. Each question links to the story, where you can update its outcome and remaining questions. `career_audit_gaps` checks the full inventory. Its examples and the triage page size never limit the coverage check.

If a session ends, use the same prompt to resume. A blocked search stays open. Passing the checks describes the recorded scope. It cannot establish what an unavailable connector, excluded channel or undocumented role might contain.

### Inspect progress from the command line

```sh
python -m v2.career next-round DB
python -m v2.career channels set DB --channel slack --window 2023 --window-state more --query "launch 2023" --resume "Read page 2 and follow replies"
python -m v2.career triage DB --limit 20
python -m v2.career triage DB --limit 20 --cursor CURSOR
python -m v2.career read-source DB SOURCE_ID --max-chars 8000
python -m v2.career audit-gaps DB
```

Replace `DB` with your vault path and `CURSOR` with the preceding page's `next_cursor`. Use `--offset` with `next_offset` for longer records. To pause mid-document, save the returned offset with `review-source DB SOURCE_ID HASH --next-offset OFFSET`. To detect a repeated batch, pass the last checkpoint to `next-round DB --previous-checkpoint CHECKPOINT`. The private assistant follows [the collection instructions](SKILL.md). The read-only sharing tools cannot access these checkpoints or source bodies.

---

## Inside the Local Studio

Runs at **`http://127.0.0.1:8765/`** directly over your local SQLite file (always open the URL the launcher prints rather than opening `v2/ui.html` directly):

- **Home:** how many stories you have, how many can be shared, and the depth score in its four parts; point at a part to see what it counts and what would add to it. Then the **Go wider** and **Go deeper** prompts, each with the gaps it would close, and a figure tracing the source channels into the stories they became. **Copy setup** connects an assistant, with the Claude Code command, MCP JSON and a chat prompt beside it.
- **Career:** what the vault understands about the career as a whole: your profile, then a timeline with your sources by channel in colour and your roles or major stories on the same years beneath it. Below that, what each year was about, and the themes that run through the stories. Each one opens its stories. Skills are listed on each story and theme.
- **Stories:** the ranked list of major stories and their sub-stories, the story you are reading with its Private / Confidential-safe / Public versions as tabs, and the evidence beside it: which channels it rests on, and the quotes behind its claims. A quote can still need a check. A quote opens the document it came from at the exact words.
- **Share:** pick a version and a format (web page, résumé, forwardable summary, **AI context pack** or nested `major_stories` JSON) and see exactly what the reader gets, then copy or download it. The prompts to hand to an AI, the read-only `L2` MCP config and the blocked terms sit in the same panel. A version that still contains a blocked term is held back with a link to each place it appears.
- **Sources:** every document by month and channel, each opening beside the list, search as you type over titles and full text (SQLite FTS5), inbox triage for unlinked material, file uploads (`.pdf`, `.docx`, `.md`, exports) dropped anywhere on the page, and the work-channel ledger.

Press **Ctrl K** (**⌘K** on a Mac) or **/** anywhere to find a story, role, theme, skill, source or command. Every story, version, theme and source has its own address, so back, reload and bookmarks work.

### How I work

Open **Career → How I work** or run `python -m v2.launch --review --open`. Add `--demo` for a fictional example. For a shortcut to an existing collection, use `python -m v2.launch "PATH/TO/career.sqlite" --existing --review --open`. This stops if the vault is missing or the file is a different kind of database. Check the printed path. Bookmarking a temporary port can open a different session later.

Start with a question like *Who follows up with whom?* Answer in your own words or copy the review prompt to an assistant connected to your private vault. The prompt contains instructions only. Studio does not contact a model or start a scan.

The [private review](SKILL.md#private-work-review) asks how work starts, how you handle disagreement, how you work and communicate with others, who follows up, what survives a handoff, what feedback you get and where your approach costs time. Compare examples before describing a pattern. Each draft links to evidence, gives a reason to question the reading and asks for your view. You can correct it, disagree, skip a question or remove an answer.

**At a glance** uses your wording first. A changed draft or source needs another look. Earlier private notes stay separate. The review stays out of shared versions, exports and scores. A trusted private assistant can read it and a database backup includes it.

Select a passage to read the action, the response or the scale of the work in context. One large project can be an example in its own right. For a pattern, the assistant removes the strongest case and then every case that shares its project, reviewer or other dependency. The same conclusion should hold across more than one setting. You decide what fits.

The private tools are `career_work_profile`, `career_work_evidence` and `career_propose_pattern`. For local files, run `python -m v2.career work-profile DB`, then `python -m v2.career work-evidence DB --topic handoff` to find uncited sources across dates and channels. Add `--unlinked` to start outside every story and work question. This also skips recognised copies of cited originals. Send the [draft fields](references/story-calibration/SKILL.md#working-patterns) as JSON on standard input to `python -m v2.career propose-pattern DB`. Only you submit answers in Studio.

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
- **For Humans (Succinct):** `L2 Visual Brief (HTML)`, `L3 Public Page (HTML)`, `1-Page Resume (MD)`, or `Forwardable Summary (MD)` (for warm intros, VC talent partners, and recruiters).
- **For Someone Else's AI or Your Website (Exhaustive, Leak-Checked):** **`L2 AI Context Pack (Markdown or JSON)`**—including a nested **`major_stories` → `sub_stories`** tree, capabilities, and themes—or expose live via the read-only **`L2` MCP server** (`career_overview`, `career_list_episodes`, `career_get_episode`, `career_search`).

---

## Security & Privacy (Plain English)

- **Self-hosted & Bring Your Own AI:** Everything runs locally on your machine. Nothing connects to our servers, anyone else's vault, or anyone else's API key. You use your own assistant (Claude, ChatGPT/Codex, Cursor, Gemini, Antigravity, or local Ollama) and your own workspace tools.
- **Local storage vs. LLM inference:** Your SQLite file (`career.sqlite`) stays on your disk (`.gitignore` blocks `*.sqlite*`, `private/`, `sources/`, `.env`). Whatever your assistant reads from Slack, Notion, or Docs is still sent to your chosen LLM provider during the session—so **use a provider and plan with model training disabled / zero-data-retention**, and only scan channels you are authorized to read.
- **Hard local leak blocking on `L2` and `L3`:** Before any `L2` or `L3` projection is saved, exported, or served over read-only MCP, local Python checks reject registered sensitive terms, emails, `sk-`/`ghp_` tokens, Slack `#channels`, and unapproved screenshots.
- **Zero-JavaScript static exports:** Exported HTML files ship with `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; img-src data:;` and contain zero JavaScript.

---

## CLI Exports, Large Slack Imports & MCP

For a v1 migration, use a fresh v2 database and your private HTML archive. Studio can also import that page through **Sources**. When the embedded private reading matches the packet's edition, the first import keeps its overview, story order, titles, leads and outcomes. The longer accounts remain available under **Other tellings**. Matched private working notes appear in **How I work → Earlier notes**. A JSON packet can supply the briefs but lacks the HTML reading. An older SQLite archive of HTML revisions must stay separate from the Studio database. Review any unassigned stories and missing evidence links before sharing.

```sh
# Import the selected evidence and stories in a v1 archive
python -m v2.career ingest ~/.career-context/migrated.sqlite --channel v1 --path ./CAREER-CONTEXT.html

# Import a multi-year Slack export as clean channel-quarter digests
python -m v2.career ingest ~/.career-context/career.sqlite --channel slack --path ./slack-export --author "Your Name" --group-by auto

# Succinct human brief (zero-JS static HTML) or forwardable intro blurb (Markdown)
python -m v2.career export ~/.career-context/career.sqlite --tier L2 --format html --out career-l2.html
python -m v2.career export ~/.career-context/career.sqlite --tier L2 --format forwardable --target "Company A" --out forwardable.md

# Exhaustive leak-checked AI Context Pack (Markdown or nested major_stories JSON for websites/agents)
python -m v2.career export ~/.career-context/career.sqlite --tier L2 --format agent_pack --out career-l2-ai-pack.md
python -m v2.career export ~/.career-context/career.sqlite --tier L2 --format agent_json --out career-l2-pack.json

# Private read/write MCP server (for your own assistant)
python -m v2.career mcp ~/.career-context/career.sqlite --tier L1 --rw

# Read-only leak-checked MCP server (for an external website or hiring manager's agent)
python -m v2.career mcp ~/.career-context/career.sqlite --tier L2
```

Studio’s résumé prompt and the MCP prompt named `career_resume` send the same short brief. The AI context packs carry the evidence and how to read it, so the brief is not repeated. Pass the optional `job` argument to tailor a draft. The prompt alone contains no vault data. Supply the selected evidence at the appropriate privacy tier. The brief leaves the writing to the model and sets four limits: facts come from the notes, work stays with its employer, team and pilot results are described that way, and a figure with a limit is worded so it stays true.

The Markdown résumé export formats the selected evidence directly. It keeps results and shared credit together without embedding AI instructions. Use the writing prompt when you want an assistant to tailor the wording.

---

## A Presentation Template to Make Your Own

[Open the career-page starter](https://mikeishiring.github.io/career-context-ai/career-template.html) or download [`docs/career-template.html`](docs/career-template.html). It carries forward the story, timeline, source and version-comparison patterns developed in this project, with fictional examples and direct navigation instead of click-to-expand sections.

Give your assistant the [customisation prompt](docs/TEMPLATE.md) and ask it to improve the design in your own style. The starter is optional, works offline as one file and stays separate from the live Studio. It does not connect to your vault.

---

## What Is in This Repository

| Path | What it is |
|---|---|
| `v2/` | The product: local SQLite vault (`db.py`), Studio (`ui.html`, with the Career and Stories pages in `views.js` and `views.css`, served as one page by `server.py`), launcher, dual-mode MCP server, importers, exporters, assessment, and unit tests. |
| `SKILL.md` | Concise instructions for your AI assistant covering iterative Go Wider / Go Deeper rounds, Major Story grouping, the résumé brief, and `career_audit_gaps`. |
| `pyproject.toml` | Zero-dependency Python package configuration (`career-studio` and `career-context` entrypoints). |
| `docs/career-template.html` and `docs/TEMPLATE.md` | Standalone fictional career-page starter and customization prompt. |
| `docs/index.html` | The playable experiment, published with GitHub Pages. |
| `tools/` | Checks that keep commit identities private before a push. |
| `tests/fixtures/` | Fictional data used by `python -m v2.assess`. |

Everything in the repository is fictional sample data. Your own vault lives outside it.

---

## Verify Locally

```sh
python -m unittest discover -s v2 -t . -v
python -m v2.assess
```
