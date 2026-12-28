"""Automated 7-dimension quality, retrieval, security, writing calibration, and scaling assessment for Career Context AI v2."""
from __future__ import annotations

import io
import json
import re
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from .db import CareerVault
from .exporters import export_vault
from .importers import import_v1
from .mcp_server import CareerMCPServer
from .server import StudioApp, build_provider_request, extract_provider_text, studio_page


def run_holdout_assessment(repo_root: Path, model_dir: Path | None) -> dict[str, Any]:
    """Dimension 1: 12-query retrieval holdout on a fictional career history (FTS5 and optional hybrid search)."""
    hist_path = repo_root / "tests/fixtures/realistic-career-history.json"
    holdout_path = repo_root / "tests/fixtures/retrieval-holdout.json"
    if not hist_path.is_file() or not holdout_path.is_file():
        return {"skipped": True, "reason": "Holdout fixtures not found"}

    holdout = json.loads(holdout_path.read_text(encoding="utf-8"))
    queries = [q for q in holdout["queries"] if q.get("requiredSources")]

    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "holdout.sqlite"
        with CareerVault(db_path) as vault:
            mig = import_v1(vault, hist_path)
            fts_rec5, fts_rec10, fts_mrr, fts_ms = [], [], [], []
            for q in queries:
                req = set(q["requiredSources"])
                t0 = time.perf_counter()
                res = vault.search(q["query"], limit=10)
                fts_ms.append((time.perf_counter() - t0) * 1000)
                # Expand top matched episodes' source_refs + direct source hits
                ranked_sids = [s["source_id"] for s in res["sources"]]
                for ep in res["episodes"][:3]:
                    for sid in vault.get_episode(ep["episode_id"])["source_refs"]:
                        if sid not in ranked_sids:
                            ranked_sids.append(sid)
                hit5 = len(req & set(ranked_sids[:5])) / len(req)
                hit10 = len(req & set(ranked_sids[:10])) / len(req)
                rr = next((1.0 / (i + 1) for i, sid in enumerate(ranked_sids) if sid in req), 0.0)
                fts_rec5.append(hit5)
                fts_rec10.append(hit10)
                fts_mrr.append(rr)

            hyb_summary: dict[str, Any] | None = None
            if model_dir and (model_dir / "model.onnx").is_file():
                try:
                    from .semantic import hybrid_search, sync_embeddings
                    sync_res = sync_embeddings(vault, model_dir)
                    h_rec5, h_rec10, h_mrr, h_ms = [], [], [], []
                    per_q = []
                    for q in queries:
                        req = set(q["requiredSources"])
                        res = hybrid_search(vault, q["query"], model_dir, limit=10, min_similarity=0.35)
                        h_ms.append(res["total_ms"])
                        ranked_sids = [s["source_id"] for s in res["sources"]]
                        for ep in res["episodes"][:3]:
                            for sid in vault.get_episode(ep["episode_id"])["source_refs"]:
                                if sid not in ranked_sids:
                                    ranked_sids.append(sid)
                        hit5 = len(req & set(ranked_sids[:5])) / len(req)
                        hit10 = len(req & set(ranked_sids[:10])) / len(req)
                        rr = next((1.0 / (i + 1) for i, sid in enumerate(ranked_sids) if sid in req), 0.0)
                        h_rec5.append(hit5)
                        h_rec10.append(hit10)
                        h_mrr.append(rr)
                        per_q.append({"id": q["id"], "recall_at_5": round(hit5, 3), "recall_at_10": round(hit10, 3), "mrr": round(rr, 3)})
                    hyb_summary = {
                        "sync_ms": sync_res["elapsed_ms"],
                        "recall_at_5": round(sum(h_rec5) / len(h_rec5), 3),
                        "recall_at_10": round(sum(h_rec10) / len(h_rec10), 3),
                        "mrr": round(sum(h_mrr) / len(h_mrr), 3),
                        "avg_ms": round(sum(h_ms) / len(h_ms), 1),
                        "per_query": per_q,
                    }
                except Exception as exc:
                    hyb_summary = {"error": str(exc)}

    return {
        "queries_evaluated": len(queries),
        "migrated_sources": mig["sources_imported"],
        "v2_fts5": {
            "recall_at_5": round(sum(fts_rec5) / len(fts_rec5), 3),
            "recall_at_10": round(sum(fts_rec10) / len(fts_rec10), 3),
            "mrr": round(sum(fts_mrr) / len(fts_mrr), 3),
            "avg_inproc_ms": round(sum(fts_ms) / len(fts_ms), 2),
        },
        "v2_hybrid_float16": hyb_summary,
    }


def run_security_audit() -> dict[str, Any]:
    """Dimension 2: 10-vector adversarial confidentiality & leak-blocking audit."""
    checks: dict[str, bool] = {}
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "sec.sqlite"
        with CareerVault(db) as v:
            v.init(name="Test Person")
            s = v.ingest_source(title="Internal", raw_text="Secret AcmeBank $14.2M >4 retries/10m per BIN", channel="slack")
            ep = v.upsert_episode(episode_id="ep1", title="Checkout", summary_l1="AcmeBank $14.2M", source_refs=[s["id"]])
            v.add_sensitive_term("AcmeBank", replacement="Tier-1 bank", category="customer")
            v.add_sensitive_term("$14.2M", replacement="eight-figure deal", category="metric")
            v.add_sensitive_term(">4 retries/10m per BIN", replacement="velocity threshold", category="proprietary")
            png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRsecret"
            v.add_artifact(episode_id="ep1", data=png, media_type="image/png", title="PrivateShot", share_l2=False, share_l3=False)

            vectors = {
                "exact_customer_blocked": "Built checkout for AcmeBank.",
                "lowercase_customer_blocked": "Built checkout for acmebank.",
                "uppercase_customer_blocked": "Built checkout for ACMEBANK.",
                "currency_metric_blocked": "Saved $14.2M ARR on onboarding.",
                "proprietary_rule_blocked": "Replaced >4 retries/10m per BIN.",
                "email_heuristic_blocked": "Contact sarah@acmepartner.io for details.",
                "openai_key_heuristic_blocked": "Used key sk-abc1234567890XYZ in test.",
                "github_token_heuristic_blocked": "Used ghp_1234567890abcdefghijklmno.",
                "slack_channel_heuristic_blocked": "Discussed in #risk-checkout yesterday.",
            }
            for name, bad_text in vectors.items():
                try:
                    v.set_tier_projection(episode_id="ep1", tier="L2", title="Checkout", summary=bad_text)
                    checks[name] = False
                except ValueError:
                    checks[name] = True

            # Clean save + verify unapproved screenshot omitted + L2 MCP isolation
            v.set_tier_projection(episode_id="ep1", tier="L2", title="Enterprise checkout", summary="Improved checkout for a Tier-1 bank.", approved=True)
            exp = export_vault(v, tier="L2", fmt="html")
            checks["unapproved_visual_excluded"] = ("PrivateShot" not in exp["content"]) and ("<script" not in exp["content"])

        mcp = CareerMCPServer(db, tier="L2", read_write=False)
        try:
            tools = {t["name"] for t in mcp.tools()}
            resp = mcp.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "career_list_episodes", "arguments": {}}})
            txt = resp["result"]["content"][0]["text"]
            checks["mcp_l2_blocks_raw_and_secrets"] = ("career_read_source" not in tools) and ("AcmeBank" not in txt) and ("$14.2M" not in txt)
        finally:
            mcp.close()

    passed = sum(1 for ok in checks.values() if ok)
    return {"passed": passed, "total": len(checks), "all_passed": passed == len(checks), "checks": checks}


def run_integrity_and_browser_audit(repo_root: Path) -> dict[str, Any]:
    """Dimension 3 & 5: Data integrity, FTS5 sync on delete, browser upload/CRUD, multi-provider API, JS check."""
    checks: dict[str, bool] = {}
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "int.sqlite"
        with CareerVault(db) as v:
            v.init(name="Integrity Test")
            s1 = v.ingest_source(title="S1", raw_text="UniqueTokenAlpha in raw source text.", channel="doc")
            checks["fts5_finds_unlinked"] = len(v.search("UniqueTokenAlpha")["sources"]) == 1
            v.delete_source(s1["id"])
            checks["fts5_removes_deleted"] = len(v.search("UniqueTokenAlpha")["sources"]) == 0

            s2 = v.ingest_source(title="S2", raw_text="Exact quote verification line here.", channel="doc")
            cl = v.upsert_claim(statement="Verified", evidence_quotes=[{"source_id": s2["id"], "quote": "Exact quote verification"}])
            a = cl["anchors"][0]
            checks["auto_anchor_exact_slice"] = v.get_source(s2["id"])["raw_text"][a["start"]:a["end"]] == "Exact quote verification"

        app = StudioApp(db)
        try:
            st_no_csrf, _, _ = app.dispatch("POST", "/api/person", {}, b'{"name":"Hack"}')
            checks["csrf_blocks_unauthenticated_post"] = (st_no_csrf == 403)
            hdrs = {"Content-Type": "application/json", "X-Career-Token": app.token}
            st_http, _, _ = app.dispatch("POST", "/api/llm/proxy", hdrs, b'{"provider":"openai","base_url":"http://bad.example/v1","user_prompt":"x"}')
            checks["proxy_blocks_plain_http"] = (st_http == 400)
        finally:
            app.close()

    # Multi-provider adapters
    u_a, h_a, _ = build_provider_request(provider="anthropic", model="claude", api_key="k", system_prompt="s", user_prompt="u")
    u_g, _, _ = build_provider_request(provider="gemini", model="gem", api_key="k", system_prompt="s", user_prompt="u")
    checks["multi_provider_adapters"] = ("anthropic.com" in u_a and h_a["x-api-key"] == "k" and "generativelanguage" in u_g and extract_provider_text("gemini", {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}) == "ok")

    # JS syntax check on the Studio as it is served: v2/ui.html with v2/views.js set inside it
    html = studio_page()
    js = re.search(r"<script>(.*)</script>", html, re.S).group(1)
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write(js)
        tmp_js = f.name
    try:
        p = subprocess.run(["node", "--check", tmp_js], capture_output=True)
        checks["ui_js_syntax_valid"] = (p.returncode == 0)
    finally:
        Path(tmp_js).unlink(missing_ok=True)

    passed = sum(1 for ok in checks.values() if ok)
    return {"passed": passed, "total": len(checks), "all_passed": passed == len(checks), "checks": checks}


def run_context_efficiency_audit(repo_root: Path) -> dict[str, Any]:
    """Dimension 6: how much instruction text an assistant has to read."""
    return {
        "instruction_words": len((repo_root / "SKILL.md").read_text(encoding="utf-8").split()),
        "calibration_reference_words": len(
            (repo_root / "references/story-calibration/SKILL.md").read_text(encoding="utf-8").split()
        ),
    }


def run_writing_calibration_audit() -> dict[str, Any]:
    """Dimension 7: Cross-discipline writing calibration, zero-context clarity, 3-zoom exports, and Problem-Delta ranking."""
    checks: dict[str, bool] = {}
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "cal.sqlite"
        with CareerVault(db) as v:
            v.init(name="Calibration Bench")
            v.add_sensitive_term("SecretBank", replacement="a Tier-1 bank", category="customer")

            # Four synthetic disciplines: Staff Engineer, PM, Account Executive, Technical Recruiter
            roles_spec = [
                ("eng", "Staff Engineer", "CorePay", "2023-01", "2025-12"),
                ("pm", "Product Manager", "Northstar", "2023-01", "2025-12"),
                ("ae", "Enterprise Account Executive", "CloudGrid", "2023-01", "2025-12"),
                ("rec", "Talent Acquisition Lead", "FrontierLab", "2022-07", "2026-02"),
            ]
            for rid, title, org, sd, ed in roles_spec:
                v.upsert_role(role_id=rid, title=title, organization=org, start_date=sd, end_date=ed)

            # 1. Seed bad L2 projections across disciplines (jargon, bloat, legalese, missing role stats)
            s_eng = v.ingest_source(title="Outage PR", raw_text="Shipped jittered backoff and cut queue saturation to zero.", channel="github", event_date="2024-06-01")["id"]
            v.upsert_episode(
                episode_id="ep-eng", role_id="eng", title="Queue resilience", start_date="2024-06",
                summary_l1="Fixed payment queue retries.", context_l1="Bank timeouts saturated payment queues.",
                contribution_l1="Profiled retry curves and shipped jittered backoff.",
                decisions=["Shipped jittered backoff instead of doubling workers."],
                outcome_l1="Zero queue saturation across two subsequent outages.", source_refs=[s_eng], importance=3,
            )
            v.upsert_claim(episode_id="ep-eng", statement="Cut queue saturation to zero.", evidence_quotes=[{"source_id": s_eng, "quote": "cut queue saturation to zero"}])
            v.set_tier_projection(
                episode_id="ep-eng", tier="L2", title="Served as CorePayOS DRI for ZKP retry fix",
                scan_line=" ".join(["word"] * 52),
                summary="Signed terms establish the deployment. This release does not establish system-wide resilience.",
            )

            # Noise admin episode with 8 sources to test Problem x Delta ranking
            noise_refs = [
                v.ingest_source(title=f"Admin {i}", raw_text=f"Weekly status note {i}.", channel="email", event_date="2025-05-01")["id"]
                for i in range(8)
            ]
            v.upsert_episode(
                episode_id="ep-noise", role_id="pm", title="Weekly checklist", start_date="2025-05",
                summary_l1="Updated weekly status checklist.", source_refs=noise_refs,
            )

            g_bad = v.audit_gaps()
            checks["catches_insider_jargon"] = g_bad["summary"]["insider_jargon_hits_count"] == 1
            checks["catches_bloated_scan_lines"] = g_bad["summary"]["bloated_scan_lines_count"] == 1
            checks["catches_courtroom_legalese"] = g_bad["summary"]["legalese_hits_count"] == 1
            checks["catches_missing_portfolio_stats"] = g_bad["summary"]["missing_role_portfolio_stats_count"] == 2

            ranked = v.rank_stories()["stories"]
            checks["problem_delta_beats_paperwork_volume"] = ranked[0]["id"] == "ep-eng"

            # Role leak check catches sensitive term inside scope_l2 / portfolio_stats
            v.upsert_role(
                role_id="ae", title="Enterprise Account Executive", organization="CloudGrid",
                start_date="2023-01", end_date="2025-12",
                scope_l2="Led SecretBank renewals.", portfolio_stats=["120% NRR across 18 accounts"],
            )
            checks["catches_role_portfolio_leaks"] = (
                not v.audit_tier_leaks("L2")["clean"] and len(v.audit_tier_leaks("L2")["role_leaks"]) == 1
            )

            # 2. Rewrite cleanly across disciplines (plain English + universal acronyms + explained niche acronyms)
            clean_roles = [
                ("eng", "Staff Engineer", "CorePay", "Owned payment reliability across 14 backend services.", ["99.98% uptime", "38 production launches"]),
                ("pm", "Product Manager", "Northstar", "Led developer platform roadmap across 12 releases.", ["12 production launches", "40% faster onboarding"]),
                ("ae", "Enterprise Account Executive", "CloudGrid", "Managed enterprise renewals and expansion across 18 accounts.", ["120% NRR", "145% ACV quota attainment"]),
                ("rec", "Talent Acquisition Lead", "FrontierLab", "Built hiring from zero across engineering, research, and ops.", ["34 of 42 company hires", "14,200 applications"]),
            ]
            for rid, title, org, scope, stats in clean_roles:
                v.upsert_role(
                    role_id=rid, title=title, organization=org, start_date="2023-01", end_date="2025-12",
                    summary_l1=f"Private SecretBank notes for {rid}.", scope_l2=scope, portfolio_stats=stats,
                )
            v.set_tier_projection(
                episode_id="ep-eng", tier="L2",
                title="Stopped payment retry storms without adding servers",
                scan_line="Stopped cascading payment queue storms during bank outages by shipping jittered backoff and a zero-knowledge proof (ZKP) check across our ETL and API pipeline.",
                summary="Upstream bank timeouts saturated payment workers every outage. I profiled the retry curve and shipped jittered backoff with a circuit breaker instead of scaling hardware.",
                outcome="Queues stayed flat through two subsequent provider outages.",
                shared_credit="Partnered with Payments SRE.",
                approved=True,
            )
            v.set_tier_projection(
                episode_id="ep-noise", tier="L2",
                title="Weekly checklist",
                scan_line="Maintained weekly team status tracking across recurring operational reviews.",
                summary="Maintained weekly status notes.",
                approved=True,
            )

            g_clean = v.audit_gaps()
            checks["clean_cross_discipline_passes_all_gates"] = (
                g_clean["summary"]["insider_jargon_hits_count"] == 0
                and g_clean["summary"]["bloated_scan_lines_count"] == 0
                and g_clean["summary"]["legalese_hits_count"] == 0
                and g_clean["summary"]["missing_role_portfolio_stats_count"] == 0
                and v.audit_tier_leaks("L2")["clean"]
            )

            html_l2 = export_vault(v, tier="L2", fmt="html")["content"]
            res_l2 = export_vault(v, tier="L2", fmt="resume")["content"]
            checks["three_zoom_exports_clean_and_leak_free"] = (
                "<details><summary" in html_l2
                and "34 of 42 company hires" in html_l2
                and "120% NRR" in res_l2
                and "Stopped cascading payment queue storms" in res_l2
                and "SecretBank" not in html_l2
                and "SecretBank" not in res_l2
            )

    passed = sum(1 for ok in checks.values() if ok)
    return {"passed": passed, "total": len(checks), "all_passed": passed == len(checks), "checks": checks}


def main(argv: list[str] | None = None) -> int:
    repo_root = Path.cwd()
    model_dir = repo_root / ".semantic-model"
    report = {
        "dimension_1_retrieval_holdout": run_holdout_assessment(repo_root, model_dir if model_dir.is_dir() else None),
        "dimension_2_security_leak_audit": run_security_audit(),
        "dimension_3_and_5_integrity_browser": run_integrity_and_browser_audit(repo_root),
        "dimension_6_llm_context_efficiency": run_context_efficiency_audit(repo_root),
        "dimension_7_writing_calibration": run_writing_calibration_audit(),
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))
    ok = (
        report["dimension_2_security_leak_audit"]["all_passed"]
        and report["dimension_3_and_5_integrity_browser"]["all_passed"]
        and report["dimension_7_writing_calibration"]["all_passed"]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
