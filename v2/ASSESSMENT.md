# Career Context AI: architecture and benchmark report

Reproducible automated evaluation covering:
1. Official answerable retrieval holdout (`tests/fixtures/realistic-career-history.json` + `tests/fixtures/retrieval-holdout.json`)
2. Large-archive scaling & cached semantic latency benchmark (synthetic & multi-hundred-source stress testing)
3. 11-vector adversarial confidentiality & leak-blocking security suite
4. Data-integrity, deterministic gap-audit (`audit_gaps`), browser BYO-API, and live Chromium QA

Run anytime via:
```sh
python -m unittest v2/test_v2.py -v
python -m v2.assess
```
(Or `.\.venv-semantic\Scripts\python.exe -m v2.assess` when local `.semantic-model` ONNX weights are installed.)

---

## Scorecard Summary

| Dimension | Result | Evidence |
|---|---|---|
| **1. Retrieval Quality (Holdout)** | **PASS** | FTS5: **~1 ms**, Recall@5 `0.508`, Recall@10 `0.606`. Optional local hybrid (`float16` ONNX + RRF): Recall@10 **`0.765`**, MRR **`0.636`**. |
| **2. Large-Archive Scaling & Speed** | **PASS** | Stress-tested on a ~1,500-source (`47 MB`), 50-story, 180+ sensitive-term vault: `GET /api/state` **~160 ms**, `GET /api/gaps` **~125 ms**, FTS5 search **~17–23 ms**, `L2 agent_json` export **~155 ms**, warm read-only `L2` MCP **< 1 ms** (with auto-invalidating `PRAGMA data_version` caches). |
| **3. Confidentiality & Leak Security** | **11 / 11 PASS** | Deterministically blocks registered sensitive terms (exact + case variants), currency metrics, proprietary rules, emails, `sk-` API keys, `ghp_` tokens, Slack `#channels`, unapproved screenshots, L1-title leaks through `agent_json` themes, and raw-source reads on L2/L3 MCP. |
| **4. 5-Phase Iterative Deepening Tracker** | **PASS** | `audit_gaps()` runs a deterministic 5-phase tracker (`collect → synthesize → structure → polish → ready`) scoring Coverage (`25`), Story Depth (`30`), Narrative & Voice (`20`), and Sharing Safety (`25`), generating live `wider_prompt` and `deeper_prompt` rounds while catching shallow 1-query MCP scans (`shallow_channel_scans`), sparse active tenure years (`thin_tenure_years`), chapter-buried docs (`period_only_sources`), under-anchored stories, flat story sprawl, mis-parented sub-stories, unverified superlatives, caveat leaks, meta-commentary, and courtroom legalese. |
| **5. Data Integrity & Browser BYO-API** | **7 / 7 PASS** | External-content FTS5 syncs on insert & delete; Python verbatim quote-to-offset anchoring verified exact; CSRF blocks unauthenticated POST (`403`); proxy rejects non-localhost `http://` (`400`); OpenAI / Anthropic / Gemini adapters default to frontier models; UI JS passes `node --check`; full unit test suite green. |
| **6. Static Share & Website Compression** | **PASS — >200× Smaller** | Leak-checked L2/L3 HTML, Markdown, Resume, `agent_pack`, and nested `major_stories` `agent_json` exports strip raw L0 sources and JavaScript, compressing multi-MB vaults into clean tens-of-KB briefs and structured website/agent feeds. |
| **7. Cross-Discipline Writing Calibration** | **8 / 8 PASS** | Automated benchmark across Staff Engineer, PM, Account Executive, and Recruiter vaults verifying `insider_jargon_leaks` (zero-context outsider rule), `bloated_scan_lines` (≤45-word 10-second scan target), expanded courtroom legalese blocking, `missing_role_portfolio_stats` + `role_leaks` blocking, Problem × Delta ranking over paperwork volume, and leak-free Three-Zoom HTML (`<details>`) + Resume exports. |
| **8. Instruction Size** | **~2,500 words** | `SKILL.md` (~2,500 words) + modular `references/story-calibration/SKILL.md` (~2,480 words) cover iterative Go Wider / Go Deeper rounds, 7 evidence layers, zero-context outsider rules, portfolio-scale anchoring, 7 cross-discipline problem archetypes, Three-Zoom scannability, the résumé brief, and superlative fact-checking. |

---

## Core Architectural Principles

1. **Collect First, Synthesize Second:** Raw material enters `L0` with zero upfront episode requirement and becomes searchable immediately via SQLite FTS5.
2. **Stateful Iterative Deepening (5–10 Rounds):** Building real career context takes multiple rounds of going wider and deeper. The vault computes concrete gaps (`audit-gaps`, MCP `career_audit_gaps`, Studio **Go wider** / **Go deeper** prompts) so every round targets what is still untouched instead of repeating prior queries.
3. **Strict Tier Separation (`L0`–`L3`):** Full candor stays private in `L0`/`L1`; `L2` and `L3` are derived, staleness-tracked projections guarded by deterministic leak checks.
4. **Honest Storytelling Without Legalese:** Boundaries live in `claims` and `limits`, a limit on a shared figure travels in that version's own `limits`, and shareable stories follow a natural human arc (`Stakes → Tension → Decision → Proof`) ranked into `Flagship` / `Core` / `Proof Point` / `Background`.
