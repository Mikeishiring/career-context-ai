# Contributing to Career Context AI

Thanks for helping. The project is small on purpose: Python 3.11 or newer, the standard library, and one HTML file for the Studio.

## Run it

```sh
python -m v2.launch --demo --open   # the Studio on a fictional sample vault
python -m unittest discover -s v2 -t . -v # the test suite
python -m v2.assess                 # the offline assessment
```

Open the address the launcher prints. Opening `v2/ui.html` as a file shows the page without any data.

For a résumé policy change, compare the current drafts, offline instructions and
future study recipe with local checkouts before publishing. No network or personal
records are needed.

```sh
python tools/check_resume_policy.py /path/to/talent-intelligence /path/to/ai-style/hiring-arena
```

## Where things live

- `v2/db.py` holds the vault, tiers, gap check and leak checks.
- `v2/rounds.py` plans searches and story follow-ups. Keep unfinished questions visible even on well-supported stories.
- `v2/reflection.py` keeps draft observations, the person's answers and imported readings separate. Only the local Studio takes answers. Never feed them into shared views, exports, ranking or scores.
- `v2/work_evidence.py` finds uncited records and checks the passages and event groups behind a private reading. Keep the interpretation with the reader.
- `v2/server.py` and `v2/ui.html`: the local server and the Studio it serves.
- `v2/views.js` and `v2/views.css`: the Career and Stories pages. The server sets them inside `ui.html`; other apps import them, so nothing in them may depend on the Studio. An app copies both files as they are, and sets its own look through the custom properties at the top of `views.css`. `views.js` opens with how to use them.
- `v2/mcp_server.py`: the dual-mode MCP server (private L1 read/write + read-only L2/L3 for external websites and agents).
- `v2/importers.py`, `v2/exporters.py`: getting material in (including automatic channel-quarter Slack digesting), and briefs, context packs, and nested `major_stories` JSON out.
- `pyproject.toml`: zero-dependency Python packaging (`career-studio` and `career-context` commands).
- `SKILL.md`: the instructions an assistant follows.
- `docs/index.html`: the playable experiment on GitHub Pages.

## The Studio

- Five places: Home, Career, Stories, Share and Sources. Add to one of them before adding a sixth.
- The Studio shows what the assistant built over MCP and hands over the next prompt to run. Give a page one main action and put occasional ones under More. Its first screen should say what the page is for within two seconds: one idea at a time, labelled, with room around it. Show the complete text, credit and limits. Give longer tasks a direct link and a way back. Reserve menus for actions.
- Labels use plain words (Private, Confidential-safe, Public). The tier codes `L0` to `L3` appear only where the tiers are explained and in technical output.
- Surfaces are flat and lists are ruled rows. The frame is neutral: ink marks the primary action, the current item and focus. Colour means a source channel or a state that needs a look, and nothing else; the channel or state is always named beside it.
- A chosen row looks the same in every list (a rounded ground, heavier type). Links are underlined and buttons are not.
- Every view has an address (`#/story/…`, `#/share/L2/resume`). Navigate with `go(path(…))` so back, reload and bookmarks keep working.
- Check a change at 1440, 768, 375 and 320 pixels wide, in light and dark, and on both a sample vault (`--demo`) and a new empty one.

To check the private review, open `python -m v2.launch --demo --review --open`. Follow a draft to its story and source, go back, disagree and refresh. Check that the summary respects the answer. Try a different answer in two tabs. The second save should preserve both versions for comparison. Under **Home → Open questions**, edit a story and check that the count, list and story agree. Use a fresh temporary vault for the empty state.

## Privacy rules

- Use fictional examples everywhere: code, tests, issues, screenshots and pull requests. Never attach a real vault, source export, credential or private link.
- Exported `L2` and `L3` pages must stay free of JavaScript and pass the leak checks.
- Commits must use a GitHub noreply address for the author, the committer and any trailer. Check a range before pushing:

```sh
python tools/check_git_privacy.py origin/main..HEAD
```

## Pull requests

Keep each one to a single purpose, say what you checked, and say what you did not.
