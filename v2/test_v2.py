"""Comprehensive automated test suite for Career Context AI v2."""
from __future__ import annotations

import base64
import io
import json
import sqlite3
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from v2 import career
from v2.db import CareerVault
from v2.exporters import export_filename, export_vault
from v2.importers import (
    import_uploaded_file,
    import_v1,
    parse_period,
    import_folder,
    import_github,
    import_linkedin,
    import_notion,
    import_slack,
    import_substack,
    import_x,
)
from v2.mcp_server import CareerMCPServer, build_mcp_config, install_mcp_client_config
from v2.server import StudioApp, build_provider_request, extract_provider_text


class TestCareerVaultV2(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "career.sqlite"
        self.vault = CareerVault(self.db_path)
        self.vault.init(
            name="Maya Lin",
            headline="Staff Product Engineer — Payments & Distributed Systems",
            goal="Private career knowledge base with L0-L3 tiered sharing",
        )

    def tearDown(self) -> None:
        self.vault.close()
        self.tmp.cleanup()

    def test_collect_first_unreferenced_sources_and_fts5_search(self) -> None:
        # Principle #1: collect raw material BEFORE creating any role or episode!
        r1 = self.vault.ingest_source(
            title="ClearLedger Offer Letter",
            raw_text="Title: Staff Product Engineer. Start Date: 2023-07-01. Base + Equity.",
            channel="doc",
            event_date="2023-06-15",
            sensitivity="L0",
        )
        r2 = self.vault.ingest_source(
            title="Webhook Queue Essay",
            raw_text="Noisy neighbor endpoints starved our shared webhook queue until we added per-tenant circuit breakers.",
            channel="substack",
            event_date="2024-03-14",
            url="https://mayalin.substack.com/p/webhooks",
            sensitivity="L3",
        )
        # Deduplication on identical raw text
        r2_dup = self.vault.ingest_source(
            title="Duplicate Essay",
            raw_text="Noisy neighbor endpoints starved our shared webhook queue until we added per-tenant circuit breakers.",
            channel="substack",
        )
        self.assertTrue(r2_dup["deduplicated"])
        self.assertEqual(r2_dup["id"], r2["id"])

        status = self.vault.get_status()
        self.assertEqual(status["counts"]["sources"], 2)
        self.assertEqual(status["counts"]["unlinked_sources"], 2)

        hits = self.vault.search("circuit breakers")
        self.assertEqual(len(hits["sources"]), 1)
        self.assertEqual(hits["sources"][0]["source_id"], r2["id"])

        # Dynamic timeline includes unlinked dated sources automatically
        timeline = self.vault.get_timeline()
        self.assertEqual(len(timeline), 2)
        self.assertEqual(timeline[0]["id"], r2["id"])  # 2024-03-14 before 2023-06-15
        self.assertEqual(timeline[1]["id"], r1["id"])

    def test_all_channel_importers(self) -> None:
        # 1. Folder (resume + Google Docs HTML export)
        docs_dir = self.root / "docs"
        docs_dir.mkdir()
        (docs_dir / "resume_2025.md").write_text("ClearLedger Staff Engineer. Reduced fraud by 60%.", encoding="utf-8")
        (docs_dir / "gdoc_design.html").write_text("<html><body><h1>Design</h1><p>Shadow evaluator notes</p></body></html>", encoding="utf-8")
        res_folder = import_folder(self.vault, docs_dir, channel="doc")
        self.assertEqual(res_folder["count"], 2)

        # 2. GitHub PR JSON + local git repo
        gh_json = self.root / "prs.json"
        gh_json.write_text(json.dumps([
            {
                "number": 418,
                "title": "RFC #418: Multi-currency ledger v2",
                "body": "Partitioned Postgres double-entry FX sub-ledger prototype hitting 10k TPS.",
                "state": "closed",
                "user": {"login": "mayalin"},
                "created_at": "2025-04-02T10:00:00Z",
                "comments": [{"author": "priya-vp", "body": "Shelving for H2 to prioritize US instant payouts."}],
            }
        ]), encoding="utf-8")
        res_gh = import_github(self.vault, gh_json)
        self.assertEqual(res_gh["count"], 1)

        repo_dir = self.root / "sample-repo"
        repo_dir.mkdir()
        subprocess.run(["git", "init"], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["git", "config", "user.name", "Maya Lin"], cwd=repo_dir, check=True)
        subprocess.run(["git", "config", "user.email", "maya@example.com"], cwd=repo_dir, check=True)
        (repo_dir / "worker.go").write_text("package main\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=repo_dir, check=True)
        subprocess.run(["git", "commit", "-m", "Add per-tenant circuit breaker to webhook worker"], cwd=repo_dir, check=True, stdout=subprocess.DEVNULL)
        res_git = import_github(self.vault, repo_dir, author_filter="Maya")
        self.assertEqual(res_git["count"], 1)

        # 3. Slack export
        slack_dir = self.root / "slack"
        (slack_dir / "risk-checkout").mkdir(parents=True)
        (slack_dir / "users.json").write_text(json.dumps([
            {"id": "U1", "profile": {"real_name": "Maya Lin"}},
            {"id": "U2", "profile": {"real_name": "Devon Risk"}},
        ]), encoding="utf-8")
        (slack_dir / "risk-checkout" / "2024-09-18.json").write_text(json.dumps([
            {"ts": "1726675200.000100", "thread_ts": "1726675200.000100", "user": "U1",
             "text": "AcmeBank ($14.2M ARR) hit 11.4% false declines on BIN retry >4/10m. Shadow evaluator dropped it 38%."},
            {"ts": "1726675500.000200", "thread_ts": "1726675200.000100", "user": "U2",
             "text": "Also note Risk Ops shipped 3DS v2 in week 4."},
        ]), encoding="utf-8")
        res_slack = import_slack(self.vault, slack_dir)
        self.assertEqual(res_slack["count"], 1)

        # 4. Notion export (strips 32-char UUID suffix)
        notion_dir = self.root / "notion"
        notion_dir.mkdir()
        (notion_dir / "Q3 Checkout Reliability 0123456789abcdef0123456789abcdef.md").write_text(
            "Date: 2024-08-01\nNotes on shadow traffic replay architecture.", encoding="utf-8"
        )
        res_notion = import_notion(self.vault, notion_dir)
        self.assertEqual(res_notion["count"], 1)
        self.assertEqual(res_notion["items"][0]["title"], "Q3 Checkout Reliability")

        # 5. LinkedIn export (Positions + Shares)
        li_dir = self.root / "linkedin"
        li_dir.mkdir()
        (li_dir / "Positions.csv").write_text(
            "Company Name,Title,Description,Started On,Finished On\n"
            "ClearLedger,Staff Product Engineer,Payments and risk infrastructure,Jul 2023,\n"
            "RelayGrid,Founding Engineer,Webhook delivery infrastructure,Jan 2020,Jun 2023\n",
            encoding="utf-8",
        )
        (li_dir / "Shares.csv").write_text(
            "Date,ShareLink,ShareCommentary\n"
            "2025-01-10,https://linkedin.com/posts/1,Why shadow-mode rollouts save enterprise deals.\n",
            encoding="utf-8",
        )
        res_li = import_linkedin(self.vault, li_dir)
        self.assertEqual(res_li["count"], 3)
        self.assertEqual(res_li["roles_created"], 2)

        # 6. X / Twitter archive (tweets.js)
        tweets_js = self.root / "tweets.js"
        tweets_js.write_text(
            'window.YTD.tweets.part0 = [{"tweet": {"id_str": "189234567890", '
            '"created_at": "Thu Feb 20 14:22:00 +0000 2025", '
            '"full_text": "In 2022 I managed 6 engineers at RelayGrid for 8 months before intentionally returning to Staff IC."}}, '
            '{"tweet": {"id_str": "2", "created_at": "Thu Feb 20 14:25:00 +0000 2025", "full_text": "RT @other: skip me please because this is a long retweet"}}];',
            encoding="utf-8",
        )
        res_x = import_x(self.vault, tweets_js, handle="mayalin_dev")
        self.assertEqual(res_x["count"], 1)

        # 7. Substack RSS XML
        rss = self.root / "substack.xml"
        rss.write_text(
            """<?xml version="1.0" encoding="UTF-8"?>
            <rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
              <channel><item>
                <title>Why Your Webhook Queue Fails at 2am</title>
                <link>https://mayalin.substack.com/p/why-your-webhook-queue-fails</link>
                <pubDate>Thu, 14 Mar 2024 12:00:00 GMT</pubDate>
                <content:encoded><![CDATA[<p>Splitting dead-letter lanes by tenant tier saved our on-call rotation.</p>]]></content:encoded>
              </item></channel>
            </rss>""",
            encoding="utf-8",
        )
        res_sub = import_substack(self.vault, rss, author="Maya Lin")
        self.assertEqual(res_sub["count"], 1)

        # Verify all 7 channels are indexed and instantly searchable in FTS5
        self.assertGreaterEqual(self.vault.get_status()["counts"]["sources"], 10)
        self.assertEqual(len(self.vault.search("AcmeBank")["sources"]), 1)
        self.assertEqual(len(self.vault.search("dead-letter lanes")["sources"]), 1)

    def test_auto_anchoring_granularity_tiers_staleness_and_leak_blocking(self) -> None:
        s_slack = self.vault.ingest_source(
            title="Internal #risk-checkout Slack",
            raw_text=(
                "AcmeBank ($14.2M ARR prospect) hit 11.4% false declines from our >4 retries/10m per BIN rule. "
                "I prototyped the shadow-mode rule evaluator with Devon. EU cohort false declines dropped 38%."
            ),
            channel="slack",
            event_date="2024-09-18",
            sensitivity="L0",
        )
        role = self.vault.upsert_role(
            role_id="clearledger",
            title="Staff Product Engineer",
            organization="ClearLedger",
            start_date="2023-07",
            is_current=True,
            source_refs=[s_slack["id"]],
        )
        ep = self.vault.upsert_episode(
            episode_id="shadow-eval",
            role_id=role["id"],
            title="Shadow-mode risk rule evaluator for AcmeBank checkout",
            start_date="2024-07",
            end_date="2024-10",
            status="pilot",
            summary_l1=(
                "AcmeBank ($14.2M ARR) suffered 11.4% false declines under our >4 retries/10m per BIN velocity check. "
                "I prototyped a shadow-mode evaluator with Devon, reducing EU cohort false declines by 38%."
            ),
            decisions=["Ran new rule logic in shadow mode on live traffic before gating checkout."],
            shared_credit_l1="Paired with Devon (Risk Eng) on fallback queue.",
            outcome_l1="EU cohort false declines dropped 38% over 6 weeks for AcmeBank.",
            source_refs=[s_slack["id"]],
        )

        # Automatic quote anchoring computes exact start, end, and sha256 without LLM math!
        claim = self.vault.upsert_claim(
            claim_id="c-false-declines",
            episode_id=ep["id"],
            statement="EU cohort false declines dropped 38%.",
            kind="fact",
            status="qualified",
            actor="Maya Lin",
            action_state="completed",
            evidence_quotes=[{"source_id": s_slack["id"], "quote": "EU cohort false declines dropped 38%."}],
        )
        self.assertEqual(len(claim["anchors"]), 1)
        anchor = claim["anchors"][0]
        raw = self.vault.get_source(s_slack["id"])["raw_text"]
        self.assertEqual(raw[anchor["start"]:anchor["end"]], "EU cohort false declines dropped 38%.")

        # Register confidential terms
        self.vault.add_sensitive_term("AcmeBank", replacement="a Tier-1 European bank", category="customer")
        self.vault.add_sensitive_term("$14.2M", replacement="an eight-figure enterprise deal", category="metric")
        self.vault.add_sensitive_term(">4 retries/10m per BIN", replacement="legacy velocity thresholds", category="proprietary")
        self.vault.add_sensitive_term("Devon", replacement="a Risk Engineering partner", category="person")

        # Attempting to save L2 with confidential leak MUST BE BLOCKED!
        with self.assertRaises(ValueError) as ctx:
            self.vault.set_tier_projection(
                episode_id=ep["id"],
                tier="L2",
                title="Shadow evaluator for AcmeBank",
                summary="Unblocked AcmeBank ($14.2M) checkout with shadow evaluator.",
            )
        self.assertIn("AcmeBank", str(ctx.exception))

        # Auto-sanitize draft produces a clean starting point
        draft = self.vault.draft_sanitized_projection(ep["id"], "L2")
        self.assertEqual(draft["remaining_leaks"], [])
        self.assertNotIn("AcmeBank", draft["summary"])
        self.assertIn("Tier-1 European bank", draft["summary"])

        # Saving clean L2 succeeds
        proj = self.vault.set_tier_projection(
            episode_id=ep["id"],
            tier="L2",
            title=draft["title"],
            summary=draft["summary"],
            decisions=draft["decisions"],
            outcome=draft["outcome"],
            shared_credit=draft["shared_credit"],
            approved=True,
        )
        self.assertFalse(proj["stale"])
        self.assertEqual(proj["leaks"], [])

        # Exhaustive AI Context Pack exports (Markdown & JSON) include reader instructions, full decisions & block leaks
        pack_md = export_vault(self.vault, tier="L2", fmt="agent_pack")
        self.assertTrue(pack_md["leak_checked"])
        self.assertIn("Instructions for Receiving AI Agents", pack_md["content"])
        self.assertIn("Key Decisions & Trade-offs", pack_md["content"])
        self.assertNotIn("AcmeBank", pack_md["content"])
        self.assertNotIn("$14.2M", pack_md["content"])

        pack_json = export_vault(self.vault, tier="L2", fmt="agent_json")
        parsed_pack = json.loads(pack_json["content"])
        self.assertEqual(parsed_pack["export_mode"], "exhaustive_agent_pack")
        self.assertIn("ai_reader_instructions", parsed_pack)
        self.assertNotIn("AcmeBank", pack_json["content"])

        # Updating L1 automatically marks L2 as STALE without deleting it!
        self.vault.upsert_episode(
            episode_id=ep["id"],
            role_id=role["id"],
            title=ep["title"],
            summary_l1=ep["summary_l1"] + " Later rolled out to 3 more EU enterprise accounts.",
            decisions=ep["decisions"],
            shared_credit_l1=ep["shared_credit_l1"],
            outcome_l1=ep["outcome_l1"],
            source_refs=[s_slack["id"]],
        )
        ep_after = self.vault.get_episode(ep["id"])
        self.assertTrue(ep_after["tiers"]["L2"]["stale"])

        # Static HTML export for L2 is tiny, CSP-protected, and contains ZERO confidential terms
        out_html = self.root / "l2.html"
        exp = export_vault(self.vault, tier="L2", fmt="html", out_path=out_html)
        html_text = out_html.read_text(encoding="utf-8")
        self.assertTrue(exp["leak_checked"])
        self.assertLess(exp["bytes"], 10_000)
        self.assertNotIn("AcmeBank", html_text)
        self.assertNotIn("$14.2M", html_text)
        self.assertNotIn("<script", html_text)

    def test_mcp_server_shareable_and_private_modes(self) -> None:
        s = self.vault.ingest_source(
            title="Secret Doc",
            raw_text="Project Titan with AcmeBank earned $14.2M ARR.",
            channel="doc",
        )
        self.vault.add_sensitive_term("AcmeBank", replacement="enterprise bank", category="customer")
        self.vault.add_sensitive_term("Project Titan", replacement="checkout modernization", category="proprietary")
        self.vault.upsert_episode(
            episode_id="titan",
            title="Project Titan for AcmeBank",
            summary_l1="Built Project Titan for AcmeBank ($14.2M ARR).",
            source_refs=[s["id"]],
        )
        self.vault.set_tier_projection(
            episode_id="titan",
            tier="L2",
            title="Enterprise checkout modernization",
            summary="Designed shadow-mode checkout modernization for an enterprise bank.",
            approved=True,
        )

        # Read-only L2 MCP server cannot read raw sources or leak AcmeBank
        mcp_l2 = CareerMCPServer(self.db_path, tier="L2", read_write=False)
        try:
            tools = [t["name"] for t in mcp_l2.tools()]
            self.assertNotIn("career_read_source", tools)
            resp = mcp_l2.handle_request({
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "career_list_episodes", "arguments": {}},
            })
            payload_text = resp["result"]["content"][0]["text"]
            self.assertIn("Enterprise checkout modernization", payload_text)
            self.assertNotIn("AcmeBank", payload_text)
            self.assertNotIn("Project Titan", payload_text)
        finally:
            mcp_l2.close()

        # Private L1 RW MCP server can ingest & upsert atomically
        mcp_l1 = CareerMCPServer(self.db_path, tier="L1", read_write=True)
        try:
            resp = mcp_l1.handle_request({
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "career_ingest_source", "arguments": {
                    "title": "Voice memo", "raw_text": "I prefer Staff IC over management.", "channel": "voice_note"
                }},
            })
            self.assertIn("structuredContent", resp["result"])
            self.assertEqual(resp["result"]["structuredContent"]["channel"], "voice_note")
        finally:
            mcp_l1.close()

    def test_localhost_studio_server_csrf_and_live_persistence(self) -> None:
        app = StudioApp(self.db_path)
        try:
            # GET UI injects ephemeral CSRF token
            status, _, body = app.dispatch("GET", "/")
            self.assertEqual(status, 200)
            self.assertIn(app.token, body.decode("utf-8"))

            # POST without CSRF token must fail with 403
            status, _, _ = app.dispatch(
                "POST", "/api/sources", {"Content-Type": "application/json"},
                json.dumps({"title": "X", "raw_text": "Hello"}).encode(),
            )
            self.assertEqual(status, 403)

            # POST with valid CSRF token persists directly to SQLite!
            status, _, body = app.dispatch(
                "POST", "/api/sources",
                {"Content-Type": "application/json", "X-Career-Token": app.token},
                json.dumps({"title": "Live Studio Note", "raw_text": "Persisted straight to SQLite!", "channel": "voice_note"}).encode(),
            )
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["channel"], "voice_note")

            # The Studio is one self-contained page; the server hands out no other files.
            for path in ("/static/app.js", "/static/../server.py", "/ui.html", "/server.py"):
                status, _, _ = app.dispatch("GET", path)
                self.assertEqual(status, 404, path)

            # Live state reflects immediate persistence without any HTML download
            status, _, body = app.dispatch("GET", "/api/state")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["status"]["counts"]["sources"], 1)

            # Live leak-checked L2 export endpoint returns clean HTML
            status, hdrs, body = app.dispatch("GET", "/api/export?tier=L2&format=html")
            self.assertEqual(status, 200)
            self.assertIn("text/html", hdrs["Content-Type"])
            self.assertNotIn("<script", body.decode("utf-8"))

            # Sensitive entity suggester endpoint works
            status, _, body = app.dispatch("GET", "/api/sensitive/suggest?limit=10")
            self.assertEqual(status, 200)
            self.assertIn("suggestions", json.loads(body))
        finally:
            app.close()

    def test_deduplicated_artifacts_and_sensitive_entity_suggester(self) -> None:
        s = self.vault.ingest_source(
            title="Checkout note",
            raw_text="Unblocked AcmeBank ($14.2M ARR) with shadow evaluation.",
            channel="slack",
        )
        ep = self.vault.upsert_episode(
            episode_id="ep-art",
            title="Checkout overhaul for AcmeBank",
            summary_l1="Resolved false declines for AcmeBank ($14.2M ARR) alongside Devon Park.",
            source_refs=[s["id"]],
        )
        # Sensitive term suggester catches AcmeBank, $14.2M, and Devon Park automatically
        sug = self.vault.suggest_sensitive_terms(limit=20)
        terms = [x["term"] for x in sug]
        self.assertIn("AcmeBank", terms)
        self.assertIn("$14.2M", terms)

        # Deduplicated binary artifact storage (same bytes stored once)
        png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRfake"
        a1 = self.vault.add_artifact(episode_id=ep["id"], data=png_bytes, media_type="image/png", title="UI Shot", share_l2=False, share_l3=False)
        a2 = self.vault.add_artifact(episode_id=ep["id"], data=png_bytes, media_type="image/png", title="UI Shot Dup", artifact_link_id="art-2", share_l2=True, share_l3=False)
        self.assertEqual(a1["sha256"], a2["sha256"])
        self.assertEqual(self.vault.conn.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0], 1)

        # Clean L2 export embeds ONLY share_l2=True artifact
        self.vault.set_tier_projection(episode_id=ep["id"], tier="L2", title="Enterprise Checkout", summary="Resolved false declines safely.", approved=True)
        out = export_vault(self.vault, tier="L2", fmt="html")
        self.assertIn("data:image/png;base64,", out["content"])
        self.assertIn("UI Shot Dup", out["content"])
        self.assertNotIn("UI Shot<", out["content"])

        # Studio serves artifact bytes over /api/artifact/<sha256>
        app = StudioApp(self.db_path)
        try:
            st, hdrs, raw = app.dispatch("GET", f"/api/artifact/{a1['sha256']}")
            self.assertEqual(st, 200)
            self.assertEqual(hdrs["Content-Type"], "image/png")
            self.assertEqual(raw, png_bytes)
        finally:
            app.close()

    def test_browser_docx_upload_triage_knowledge_graph_and_multi_provider_api(self) -> None:
        # 1. Build a minimal valid .docx in memory (pure stdlib)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(
                "word/document.xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body><w:p><w:r><w:t>Built multi-tenant webhook circuit breaker in Go.</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>Eliminated noisy-neighbor outages across customer tiers.</w:t></w:r></w:p>'
                '</w:body></w:document>',
            )
        docx_b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        app = StudioApp(self.db_path)
        try:
            hdrs = {"Content-Type": "application/json", "X-Career-Token": app.token}
            st, _, body = app.dispatch("POST", "/api/ingest/upload", hdrs, json.dumps({
                "filename": "maya_resume.docx", "content_base64": docx_b64, "channel_hint": "auto",
            }).encode())
            self.assertEqual(st, 200)
            up = json.loads(body)
            self.assertEqual(up["importer"], "docx_upload")
            src_id = up["items"][0]["id"]
            self.assertEqual(up["items"][0]["channel"], "resume")

            # Create episode with capability & tags (not yet linked to docx source)
            self.vault.upsert_episode(
                episode_id="webhooks",
                title="Multi-tenant webhook circuit breaker in Go",
                summary_l1="Built multi-tenant webhook circuit breaker eliminating noisy-neighbor outages across customer tiers.",
                decisions=["Capped per-destination concurrency."],
                tags=["distributed-systems", "go"],
                capabilities=[{"name": "Go", "kind": "tool", "application": "Webhook worker rewrite"}],
            )

            # Triage matches unlinked docx to 'webhooks' episode
            st, _, body = app.dispatch("GET", "/api/inbox/triage")
            self.assertEqual(st, 200)
            triage = json.loads(body)
            self.assertEqual(triage["attach_candidates"][0]["source_id"], src_id)
            self.assertEqual(triage["attach_candidates"][0]["suggested_episode_id"], "webhooks")

            # 1-click link attaches source to episode
            st, _, body = app.dispatch("POST", "/api/episodes/link", hdrs, json.dumps({
                "episode_id": "webhooks", "source_ids": [src_id],
            }).encode())
            self.assertEqual(st, 200)
            self.assertIn(src_id, json.loads(body)["source_refs"])

            # Knowledge graph aggregates capabilities, themes, and decisions
            st, _, body = app.dispatch("GET", "/api/knowledge")
            self.assertEqual(st, 200)
            kg = json.loads(body)
            self.assertEqual(kg["totals"]["capabilities"], 1)
            self.assertEqual(kg["capabilities"][0]["name"], "Go")
            self.assertEqual(kg["totals"]["decisions"], 1)

            # Proxy rejects insecure non-localhost HTTP URLs
            st, _, body = app.dispatch(
                "POST", "/api/llm/proxy", {**hdrs, "X-LLM-Key": "test"},
                json.dumps({"provider": "openai", "base_url": "http://evil.example.com/v1", "user_prompt": "hi"}).encode(),
            )
            self.assertEqual(st, 400)
            self.assertIn("https://", json.loads(body)["error"])

            # Anchored claim via browser API
            st, _, body = app.dispatch("POST", "/api/claims", hdrs, json.dumps({
                "statement": "Eliminated noisy-neighbor outages",
                "episode_id": "webhooks",
                "kind": "fact",
                "status": "supported",
                "evidence_quotes": [{"source_id": src_id, "quote": "Eliminated noisy-neighbor outages"}],
            }).encode())
            self.assertEqual(st, 200)
            self.assertEqual(len(json.loads(body)["anchors"]), 1)

            # Batch sanitize L2 + inline static preview
            st, _, body = app.dispatch("POST", "/api/tier/batch-sanitize", hdrs, json.dumps({"tier": "L2"}).encode())
            self.assertEqual(st, 200)
            self.assertIn("webhooks", json.loads(body)["saved"])

            st, resp_hdrs, html_bytes = app.dispatch("GET", "/api/export?tier=L2&format=html&inline=true")
            self.assertEqual(st, 200)
            self.assertNotIn("Content-Disposition", resp_hdrs)
            self.assertIn("Multi-tenant webhook", html_bytes.decode("utf-8"))
        finally:
            app.close()

        # 2. Verify multi-provider payload building & response parsing
        u1, h1, p1 = build_provider_request(provider="anthropic", model="claude-3-5-sonnet", api_key="k", system_prompt="sys", user_prompt="hi")
        self.assertIn("anthropic.com", u1)
        self.assertEqual(h1["x-api-key"], "k")
        self.assertEqual(extract_provider_text("anthropic", {"content": [{"type": "text", "text": "hello"}]}), "hello")

        u2, _, p2 = build_provider_request(provider="gemini", model="gemini-2.5-flash", api_key="gkey", system_prompt="sys", user_prompt="hi")
        self.assertIn("gemini-2.5-flash:generateContent?key=gkey", u2)
        self.assertEqual(extract_provider_text("gemini", {"candidates": [{"content": {"parts": [{"text": "gem"}]}}]}), "gem")

        u3, h3, _ = build_provider_request(provider="openai", model="gpt-4o-mini", api_key="okey", system_prompt="sys", user_prompt="hi")
        self.assertEqual(h3["Authorization"], "Bearer okey")
        self.assertEqual(extract_provider_text("openai", {"choices": [{"message": {"content": "oa"}}]}), "oa")

    def test_deterministic_gap_audit_and_self_deepening_signals(self) -> None:
        # 1. Declare 2 MCP work channels (1 unscanned!) + 2 roles (1 empty!), 1 long unlinked doc, and 1 thin episode with legalese in L2
        self.vault.upsert_channel_scan(
            channel="slack", label="Slack", access_method="mcp", status="scanning",
            date_range_covered="2025-2026", queries_run=["from:@me"], remaining_notes="Still need 2023-2024 threads",
        )
        self.vault.upsert_channel_scan(
            channel="notion", label="Notion", access_method="mcp", status="declared",
        )
        r1 = self.vault.upsert_role(role_id="r-curr", title="Staff Engineer", organization="ClearLedger", start_date="2023-07", is_current=True)
        self.vault.upsert_role(role_id="r-prev", title="Senior Engineer", organization="RelayGrid", start_date="2020-01", end_date="2023-06")
        self.vault.ingest_source(
            title="Long Unlinked Postmortem",
            raw_text=("Detailed production postmortem covering queue partitioning, tail latency, and incident recovery. " * 18),
            channel="doc",
            event_date="2024-11-02",
        )
        ep = self.vault.upsert_episode(
            episode_id="ep-thin",
            role_id=r1["id"],
            title="Short thin story",
            summary_l1="Built a thing.",
            importance=2,
        )
        self.vault.set_tier_projection(
            episode_id=ep["id"],
            tier="L2",
            title="Short thin story",
            summary="The selected record establishes that a system was built, though this does not constitute verification.",
            approved=True,
        )

        gaps = self.vault.audit_gaps()
        self.assertEqual(len(gaps["stages"]), 5)
        self.assertIn("calendar_and_transcripts", gaps["channel_coverage"])
        self.assertEqual(gaps["summary"]["unscanned_channels_count"], 2)
        self.assertEqual(gaps["next_actions"][0]["id"], "unscanned_channels")
        self.assertEqual(gaps["summary"]["empty_roles_count"], 1)
        self.assertEqual(gaps["role_gaps"][0]["id"], "r-prev")
        self.assertEqual(gaps["summary"]["substantive_unlinked_count"], 1)
        self.assertEqual(gaps["summary"]["thin_episodes_count"], 1)
        self.assertIn("decisions", gaps["thin_episodes"][0]["missing"])
        self.assertIn("outcome", gaps["thin_episodes"][0]["missing"])
        self.assertEqual(gaps["summary"]["legalese_hits_count"], 1)
        self.assertIn("selected record establishes", gaps["legalese_hits"][0]["phrases"])
        self.assertTrue(gaps["deepening_prompt"])
        initial_score = gaps["depth_score"]

        # 2. Verify Studio /api/gaps + /api/channels and MCP career_audit_gaps + career_log_channel_scan
        app = StudioApp(self.db_path)
        try:
            st, _, body = app.dispatch("GET", "/api/gaps")
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(body)["depth_score"], initial_score)
            st, _, body = app.dispatch(
                "POST", "/api/channels", {"Content-Type": "application/json", "X-Career-Token": app.token},
                json.dumps({"channel": "github", "label": "GitHub", "access_method": "mcp", "status": "scanned"}).encode(),
            )
            self.assertEqual(st, 200)
            self.assertEqual(json.loads(body)["status"], "scanned")
        finally:
            app.close()

        mcp_l1 = CareerMCPServer(self.db_path, tier="L1", read_write=True)
        try:
            resp = mcp_l1.handle_request({
                "jsonrpc": "2.0", "id": 9, "method": "tools/call",
                "params": {"name": "career_audit_gaps", "arguments": {}},
            })
            self.assertEqual(resp["result"]["structuredContent"]["depth_score"], initial_score)
            resp_ch = mcp_l1.handle_request({
                "jsonrpc": "2.0", "id": 10, "method": "tools/call",
                "params": {"name": "career_list_channels", "arguments": {}},
            })
            self.assertEqual(len(resp_ch["result"]["structuredContent"]["channels"]), 3)
        finally:
            mcp_l1.close()

        # 3. Closing legalese + enriching the thin story increases the objective depth score
        self.vault.upsert_episode(
            episode_id=ep["id"],
            role_id=r1["id"],
            title="Multi-tenant webhook isolation",
            summary_l1="When noisy-neighbor bursts stalled checkout webhooks across enterprise tenants, I redesigned worker scheduling with per-tenant circuit breakers and dead-letter lanes, cutting p99 delay by 68%.",
            decisions=["Capped per-tenant concurrency before scaling fleet size."],
            shared_credit_l1="Paired with SRE on alert routing.",
            outcome_l1="Cut p99 webhook delay 68% and eliminated noisy-neighbor pages.",
            importance=3,
        )
        self.vault.set_tier_projection(
            episode_id=ep["id"],
            tier="L2",
            title="Multi-tenant webhook isolation",
            summary="Redesigned webhook scheduling with per-tenant circuit breakers alongside SRE, cutting p99 delay 68% and eliminating noisy-neighbor outages.",
            approved=True,
        )
        gaps_after = self.vault.audit_gaps()
        self.assertEqual(gaps_after["summary"]["legalese_hits_count"], 0)
        self.assertGreater(gaps_after["depth_score"], initial_score)

    def test_v1_html_recovers_private_reading_after_long_rendered_page(self) -> None:
        packet = {
            "schema": "career-context/v1",
            "person": {"name": "Sam", "overview": "Original overview"},
            "sources": [
                {"id": "mail", "label": "Email · Slack rollout", "content": "Approved.",
                 "locator": "Gmail message 123", "scope": "Check Slack and GitHub."},
                {"id": "reply", "label": "Email · résumé follow-up", "content": "Reply."},
                {"id": "note", "label": "Slack · email policy", "content": "Policy."},
            ],
            "collection": [{"platform": "Gmail + Slack", "status": "partial", "nextStep": "Check replies."}],
            "accounts": [
                {"id": "policy", "title": "Policy", "sourceRefs": ["note"]},
                {"id": "launch", "title": "Launch", "summary": "Long account.", "outcome": "Original result.",
                 "sharedCredit": "A teammate shipped it.", "sourceRefs": ["mail", "reply"]},
            ],
            "presentation": {"briefs": {"contextSha256": "a" * 64, "accounts": {"launch": ["Brief."]}}},
        }
        reading = {
            "schema": "career-reading/v1", "audience": "private", "contextSha256": "a" * 64,
            "overview": "Edited overview", "stories": [
                {"accountId": "launch", "title": "Launching the rollout", "lead": "Edited lead.",
                 "editorialOutcome": "Edited result."},
                {"accountId": "missing", "title": "Removed story"},
                {"accountId": "policy", "lead": "New policy."},
            ],
        }
        raw = (f'<!doctype html>{"rendered page " * 500}'
               f'<script id="career-context-data">{json.dumps(packet)}</script>'
               f'<script id="career-reading-data">{json.dumps(reading)}</script>').encode()
        v = self.vault
        result = import_uploaded_file(v, "career.html", raw)
        self.assertEqual(result["episodes_imported"], 2)
        self.assertEqual(v.get_person()["overview_l1"], "Edited overview")
        self.assertEqual(v.list_narratives("arc")[0]["summary_l1"], "Original overview")
        self.assertEqual([row["id"] for row in v.rank_stories()["stories"]], ["launch", "policy"])
        launch = v.get_episode("launch")
        self.assertEqual((launch["title"], launch["summary_l1"], launch["outcome_l1"]),
                         ("Launching the rollout", "Edited lead.", "Edited result."))
        self.assertEqual(launch["shared_credit_l1"], "A teammate shipped it.")
        self.assertEqual(launch["source_refs"], ["mail", "reply"])
        self.assertFalse(launch["tiers"])
        other = {n["id"]: n for n in v.list_narratives("telling")}
        self.assertEqual(other["telling-account-launch"]["summary_l1"], "Long account.")
        self.assertEqual(other["telling-account-launch"]["points"], ["Original result."])
        self.assertEqual(other["telling-brief-launch"]["points"], ["Brief."])
        self.assertEqual({s["id"]: s["channel"] for s in v.list_sources()},
                         {"mail": "gmail", "reply": "email", "note": "slack"})
        self.assertEqual(v.list_channel_scans()[0]["remaining_notes"], "Check replies.")
        self.assertEqual(v.list_channel_scans()[0]["channel"], "gmail")
        v.set_story_rank(["policy", "launch"])
        before = [(s["id"], s["importance"]) for s in v.rank_stories()["stories"]]
        import_uploaded_file(v, "career.html", raw)
        self.assertEqual([(s["id"], s["importance"]) for s in v.rank_stories()["stories"]], before)

    def test_v1_stale_reading_falls_back_to_packet_without_guessing_roles(self) -> None:
        packet = {
            "schema": "career-context/v1", "person": {"overview": "Current."},
            "accounts": [{"id": "first", "title": "One", "summary": "Notes."},
                         {"id": "both", "title": "Two", "summary": "More notes."}],
            "presentation": {"briefs": {"contextSha256": "a" * 64, "accounts": {"first": ["Current brief."]}}},
            "timeline": [
                {"id": "role-a", "title": "Analyst · First", "period": "2021", "accountIds": ["first", "both"]},
                {"id": "role-b", "title": "Manager · Second", "period": "2022", "accountIds": ["both"]},
            ],
        }
        stale = {"schema": "career-reading/v1", "audience": "private", "contextSha256": "b" * 64,
                 "overview": "Stale.", "stories": [{"accountId": "first", "lead": "Outdated."}]}
        raw = (f'<script id="career-context-data">{json.dumps(packet)}</script>'
               f'<script id="career-reading-data">{json.dumps(stale)}</script>').encode()
        import_uploaded_file(self.vault, "archive.html", raw)
        self.assertEqual(self.vault.get_person()["overview_l1"], "Current.")
        self.assertFalse(self.vault.rank_stories()["saved"])
        self.assertEqual(self.vault.get_episode("first")["summary_l1"], "Current brief.")
        self.assertEqual(self.vault.get_episode("first")["role_id"], "role-a")
        self.assertFalse(self.vault.get_episode("both")["role_id"])
        self.assertEqual(self.vault.get_episode("both")["summary_l1"], "More notes.")

    def test_narratives_period_parsing_and_v1_packet_carryover(self) -> None:
        # Loose period labels read into month ranges; a note after "·" or ";" is ignored.
        self.assertEqual(parse_period("July 2022–2026 · archive"), ("2022-07", "2026-12"))
        self.assertEqual(parse_period("2024 Q1"), ("2024-01", "2024-03"))
        self.assertEqual(parse_period("February–March and November 2024"), ("2024-02", "2024-11"))
        self.assertEqual(parse_period("January 2026; template undated"), ("2026-01", "2026-01"))
        self.assertEqual(parse_period("2013–present"), ("2013-01", ""))
        self.assertEqual(parse_period("Undated"), ("", ""))

        # A v1 packet: its timeline, work groups and collection ledger must survive the import.
        packet = {
            "schema": "career-context/v1",
            "person": {"name": "Sam Rivera", "overview": "Operations lead.", "background": []},
            "collection": [
                {"platform": "Slack", "access": "export", "status": "partial", "scope": "2023 only", "nextStep": "Read 2024."},
                {"platform": "Notion", "access": "export", "status": "read", "scope": "All guides", "nextStep": ""},
                {"platform": "X/Twitter", "access": "unavailable", "status": "not_started", "scope": "", "nextStep": "Connect."},
            ],
            "sources": [
                {"id": "slack-1", "label": "Slack thread on intake", "kind": "source_excerpt", "content": "Intake thread text.", "date": "2023-02-10"},
                {"id": "notion-1", "label": "Notion role guide", "kind": "source_excerpt", "content": "Role guide text.", "date": "2023-05-02"},
                {"id": "note-1", "label": "Quarter note", "kind": "archive_summary", "content": "What happened in the quarter.", "date": "2023-03-30"},
                {"id": "job-1", "label": "Work history", "kind": "source_excerpt", "content": "Analyst at Dune Labs.", "date": "2026-01-05"},
            ],
            "accounts": [
                {"id": "intake", "title": "Give every search a clear start", "period": "January–March 2023", "summary": "Built intake.", "sourceRefs": ["slack-1"]},
                {"id": "guide", "title": "Write the role guide", "period": "May 2023 · one document", "summary": "Wrote the guide.", "sourceRefs": ["notion-1"]},
            ],
            "presentation": {"workGroups": {"groups": [
                {"title": "Process", "kind": "work", "accountIds": ["intake", "guide", "missing-account"]},
            ]}},
            "timeline": [
                {"id": "prior-dune", "period": "Jan 2019–Dec 2022", "title": "Analyst · Dune Labs", "focus": "Reporting.", "actions": [], "sourceRefs": ["job-1"], "accountIds": []},
                {"id": "2023-Q1", "period": "2023 Q1", "title": "Build the front door", "focus": "Make starts repeatable.",
                 "actions": ["Wrote the intake form."], "tension": "Speed against rigour.", "approach": "Pilot on one team.",
                 "questions": ["Did it stick?"], "sourceRefs": ["note-1", "slack-1", "gone"], "accountIds": ["intake"]},
            ],
        }
        pkt_path = self.root / "context.json"
        pkt_path.write_text(json.dumps(packet), encoding="utf-8")
        with CareerVault(self.root / "migrated.sqlite") as v:
            res = import_v1(v, pkt_path)
            self.assertEqual((res["roles_imported"], res["themes_imported"], res["chapters_imported"], res["channels_imported"]), (1, 1, 1, 3))

            # The job on the timeline became a role; the quarter became a chapter.
            role = v.list_roles()[0]
            self.assertEqual((role["title"], role["organization"], role["start_date"], role["end_date"]), ("Analyst", "Dune Labs", "2019-01", "2022-12"))
            chapter = v.list_narratives("period")[0]
            self.assertEqual((chapter["start_date"], chapter["end_date"]), ("2023-01", "2023-03"))
            self.assertEqual(chapter["points"], ["Wrote the intake form."])
            self.assertEqual(chapter["source_refs"], ["note-1", "slack-1"])  # the unknown ref is dropped
            theme = v.list_narratives("theme")[0]
            self.assertEqual(theme["episode_ids"], ["intake", "guide"])

            # Stories take their months from the label, and a source cited only by a chapter counts as organised.
            self.assertEqual(v.get_episode("guide")["start_date"], "2023-05")
            self.assertEqual(v.get_status()["counts"]["unlinked_sources"], 0)

            # How far each channel was really read comes across.
            scans = {c["channel"]: c for c in v.list_channel_scans()}
            self.assertEqual((scans["slack"]["status"], scans["notion"]["status"], scans["x"]["status"]), ("scanning", "scanned", "declared"))
            self.assertEqual(scans["slack"]["remaining_notes"], "Read 2024.")

            # A deleted story drops out of its narratives; bad references are refused.
            v.delete_episode("guide")
            self.assertEqual(v.list_narratives("theme")[0]["episode_ids"], ["intake"])
            with self.assertRaises(KeyError):
                v.upsert_narrative(title="Broken", episode_ids=["nope"])
            with self.assertRaises(ValueError):
                v.upsert_narrative(title="Broken", kind="saga")
            self.assertTrue(v.delete_narrative(theme["id"]))

        # Every kind of narrative is accepted, with who it is for.
        ep_a = self.vault.upsert_episode(episode_id="rank-a", title="Thin story", summary_l1="Short.")
        src = self.vault.ingest_source(title="Launch notes", raw_text="Notes on the launch.", channel="doc")
        ep_b = self.vault.upsert_episode(
            episode_id="rank-b", title="Backed story", summary_l1="Backed by a source.", decisions=["Chose the gate."],
            outcome_l1="Shipped.", capabilities=["Launch planning"], source_refs=[src["id"]],
        )
        told = self.vault.upsert_narrative(kind="telling", audience="Interview", title="How I tell it", episode_ids=[ep_b["id"]])
        self.assertEqual((told["kind"], told["audience"]), ("telling", "Interview"))
        for kind in ("era", "signal", "arc"):
            self.assertEqual(self.vault.upsert_narrative(kind=kind, title=f"A {kind}", episode_ids=[ep_b["id"]])["kind"], kind)

        # Stack rank: the story with more behind it leads, and each part of the score is reported.
        rk = self.vault.rank_stories()
        self.assertFalse(rk["saved"])
        self.assertEqual([x["id"] for x in rk["stories"]], ["rank-b", "rank-a"])
        top = rk["stories"][0]
        self.assertEqual(top["score"], sum(top["parts"].values()))
        self.assertEqual(top["signals"], ["A signal"])
        self.assertIn("1 source", top["why"])
        self.assertEqual(self.vault.get_episode("rank-b")["importance"], 0)  # nothing is written until the order is saved

        # Saving an order overrides the suggestion and sets prominence from each story's place.
        rk = self.vault.set_story_rank(["rank-a"])
        self.assertTrue(rk["saved"])
        self.assertEqual([(x["id"], x["rank"], x["suggested_rank"]) for x in rk["stories"]], [("rank-a", 1, 2), ("rank-b", 2, 1)])
        self.assertEqual(self.vault.get_episode("rank-a")["importance"], 3)
        with self.assertRaises(KeyError):
            self.vault.set_story_rank(["nope"])
        # A story added later joins the saved order at the end; resetting returns to the suggestion.
        self.vault.upsert_episode(episode_id="rank-c", title="Late story", summary_l1="Added afterwards.")
        self.assertEqual([x["id"] for x in self.vault.rank_stories()["stories"]], ["rank-a", "rank-b", "rank-c"])
        self.assertFalse(self.vault.clear_story_rank()["saved"])
        self.assertEqual(self.vault.rank_stories()["stories"][0]["id"], "rank-b")

        # A longer vault splits into tiers by place: a leading quarter, a core third, a short tail.
        tiers = [CareerVault._tier_for_position(i, 19) for i in range(19)]
        self.assertEqual((tiers.count(3), tiers.count(2), tiers.count(1), tiers.count(0)), (5, 7, 5, 2))

        # The Studio API exposes narratives and the ranking.
        app = StudioApp(self.db_path)
        try:
            hdrs = {"Content-Type": "application/json", "X-Career-Token": app.token}
            st, _, body = app.dispatch("POST", "/api/narratives", hdrs, json.dumps({"title": "Delivery", "kind": "theme"}).encode())
            self.assertEqual(st, 200)
            nid = json.loads(body)["id"]
            _, _, state_body = app.dispatch("GET", "/api/state")
            self.assertIn(nid, [n["id"] for n in json.loads(state_body)["narratives"]])
            st, _, body = app.dispatch("POST", "/api/narratives/delete", hdrs, json.dumps({"id": nid}).encode())
            self.assertTrue(json.loads(body)["deleted"])
            st, _, body = app.dispatch("POST", "/api/rank", hdrs, json.dumps({"order": ["rank-c", "rank-b"]}).encode())
            self.assertEqual(st, 200)
            self.assertEqual([x["id"] for x in json.loads(body)["stories"]], ["rank-c", "rank-b", "rank-a"])
            _, _, state_body = app.dispatch("GET", "/api/state")
            self.assertTrue(json.loads(state_body)["ranking"]["saved"])
            st, _, body = app.dispatch("POST", "/api/rank/reset", hdrs, b"{}")
            self.assertFalse(json.loads(body)["saved"])
        finally:
            app.close()

    def test_pdf_upload_demo_vault_backup_mcp_config_and_deletes(self) -> None:
        import base64
        import zlib
        from v2.career import build_mcp_config

        app = StudioApp(self.db_path)
        try:
            hdrs = {"Content-Type": "application/json", "X-Career-Token": app.token}

            # 1. Empty vault can load fictional sample vault via /api/demo/load
            st, _, body = app.dispatch("POST", "/api/demo/load", hdrs, b"{}")
            self.assertEqual(st, 200)
            demo = json.loads(body)
            self.assertTrue(demo["loaded"])
            self.assertGreaterEqual(demo["counts"]["episodes"], 3)
            self.assertGreaterEqual(demo["counts"]["sources"], 5)

            # Verify full /api/state hydrates cleanly after loading sample vault
            st_state, _, state_body = app.dispatch("GET", "/api/state")
            self.assertEqual(st_state, 200)
            state_data = json.loads(state_body)
            self.assertEqual(state_data["person"]["name"], "Maya Lin (Sample Vault)")
            self.assertGreaterEqual(len(state_data["knowledge"]["capabilities"]), 4)

            # Second /api/demo/load refuses cleanly so real user data is never overwritten
            st2, _, body2 = app.dispatch("POST", "/api/demo/load", hdrs, b"{}")
            self.assertEqual(st2, 400)
            self.assertIn("already contains data", json.loads(body2)["error"])

            # 2. Pure-stdlib PDF upload works (FlateDecode text stream)
            stream = zlib.compress(b"BT /F1 12 Tf (Maya Lin - Staff Product Lead Resume 2026) Tj [(Led checkout ) -50 (modernization)] TJ ET")
            fake_pdf = b"%PDF-1.4\n1 0 obj\n<< /Length " + str(len(stream)).encode() + b" /Filter /FlateDecode >>\nstream\n" + stream + b"\nendstream\nendobj\n%%EOF"
            st, _, body = app.dispatch(
                "POST", "/api/ingest/upload", hdrs,
                json.dumps({
                    "filename": "Maya_Lin_Resume.pdf",
                    "content_base64": base64.b64encode(fake_pdf).decode("ascii"),
                }).encode(),
            )
            self.assertEqual(st, 200)
            up = json.loads(body)
            self.assertEqual(up["importer"], "pdf_upload")
            pdf_src_id = up["items"][0]["id"]
            self.assertEqual(up["items"][0]["channel"], "resume")

            # Verify extracted PDF text is stored & searchable
            st, _, src_body = app.dispatch("GET", f"/api/source/{pdf_src_id}")
            self.assertEqual(st, 200)
            self.assertIn("Staff Product Lead Resume 2026", json.loads(src_body)["raw_text"])

            # 3. Online SQLite backup endpoint returns a valid SQLite 3 database snapshot
            st, b_hdrs, snap = app.dispatch("GET", "/api/backup")
            self.assertEqual(st, 200)
            self.assertTrue(snap.startswith(b"SQLite format 3\x00"))
            self.assertIn("career-vault-backup-", b_hdrs["Content-Disposition"])

            # 4. OS-aware /api/mcp-config and build_mcp_config() return both L1 & L2 servers
            st, _, mcp_body = app.dispatch("GET", "/api/mcp-config")
            self.assertEqual(st, 200)
            mcp_cfg = json.loads(mcp_body)
            self.assertIn("career-context-private", mcp_cfg["private_mcp"]["mcpServers"])
            self.assertIn("career-context-shareable", mcp_cfg["share_mcp"]["mcpServers"])
            self.assertEqual(
                Path(mcp_cfg["db_path"]).resolve(),
                Path(build_mcp_config(self.db_path)["db_path"]).resolve(),
            )

            # 5. Calm embeddings sync when optional .semantic-model is absent
            app.model_dir = None
            st, _, emb_body = app.dispatch("POST", "/api/embeddings/sync", hdrs, b"{}")
            self.assertEqual(st, 200)
            self.assertFalse(json.loads(emb_body)["available"])

            # 6. Safety rail deletes/unlinks work cleanly (source delete + episode delete)
            st, _, del_src = app.dispatch("POST", "/api/sources/delete", hdrs, json.dumps({"id": pdf_src_id}).encode())
            self.assertEqual(st, 200)
            self.assertTrue(json.loads(del_src)["deleted"])

            st, _, del_ep = app.dispatch("POST", "/api/episodes/delete", hdrs, json.dumps({"id": "ep-clinic-rollout"}).encode())
            self.assertEqual(st, 200)
            self.assertTrue(json.loads(del_ep)["deleted"])
        finally:
            app.close()

    def test_calibration_gap_detectors_and_five_rules_handoff(self) -> None:
        """Verify audit_gaps catches period-only buried sources, caveat leaks, meta-commentary, and overlapping stories."""
        with CareerVault(self.db_path) as vault:
            vault.init(name="Calibration Test User", headline="Builder")
            vault.upsert_role(role_id="r1", title="Lead", organization="Acme", start_date="2024-01", is_current=True)

            # Ingest 6 substantive sources: 2 linked to overlapping episodes, 4 buried ONLY in a period chapter
            s_ids = []
            for i in range(6):
                s = vault.ingest_source(
                    title=f"Substantive project doc {i}",
                    raw_text=f"Detailed work record {i} covering architecture decisions, trade-offs, and shipped outcomes. " * 20,
                    channel="notion",
                    event_date=f"2025-0{i+1}-10",
                )
                s_ids.append(s["id"])

            # Attach all 6 to a period chapter (so unlinked_sources == 0!)
            vault.upsert_narrative(
                narrative_id="period-2025-q1",
                kind="period",
                title="2025 Q1",
                start_date="2025-01",
                end_date="2025-03",
                source_refs=s_ids,
            )

            # Two overlapping stories sharing 100% of s_ids[:2], plus meta-commentary in L1 and caveat leak in L2
            vault.upsert_episode(
                episode_id="ep-main",
                role_id="r1",
                title="Shipped analytics workflow",
                summary_l1="I built an internal workflow for reviewing weekly pipeline health across teams. " * 4,
                context_l1="Adds four missing pieces from Cluster 1 records to show how the workflow started.",
                decisions=["Scoped to weekly reviews first"],
                shared_credit_l1="Partnered with Finance on metrics.",
                outcome_l1="Cut reporting prep time in half.",
                source_refs=s_ids[:2],
                importance=3,
            )
            vault.upsert_episode(
                episode_id="ep-dup",
                role_id="r1",
                title="Duplicate subset story",
                summary_l1="I built an internal workflow subset using the exact same sources. " * 4,
                decisions=["Same scope"],
                shared_credit_l1="Partnered with Finance.",
                outcome_l1="Same result.",
                source_refs=s_ids[:2],
                importance=1,
            )
            vault.set_tier_projection(
                episode_id="ep-main",
                tier="L2",
                title="Shipped analytics workflow",
                summary="I built a tool for weekly reviews; adoption remains unverified and no measured time saving was audited.",
                outcome="Delivered a working pilot.",
                shared_credit="Partnered with Finance.",
                approved=True,
            )

            # Add one more period-only source (5 total >= 5 and >= 20% of 7 sources)
            s_extra = vault.ingest_source(
                title="Fifth period-only doc",
                raw_text="Another long unmined strategy document detailing customer outcomes and experiments. " * 20,
                channel="slack",
                event_date="2025-04-12",
            )
            vault.upsert_narrative(
                narrative_id="period-2025-q2",
                kind="period",
                title="2025 Q2",
                start_date="2025-04",
                end_date="2025-06",
                source_refs=[s_extra["id"]],
            )

            audit = vault.audit_gaps()
            self.assertEqual(audit["summary"]["unlinked_sources_count"], 0)
            self.assertEqual(audit["summary"]["period_only_substantive_count"], 5)
            self.assertEqual(audit["summary"]["caveat_leak_hits_count"], 1)
            self.assertEqual(audit["summary"]["meta_commentary_hits_count"], 1)
            self.assertEqual(audit["summary"]["overlapping_episodes_count"], 1)

            action_ids = {a["id"] for a in audit["next_actions"]}
            self.assertIn("period_only_sources", action_ids)
            self.assertIn("caveat_leaks", action_ids)
            self.assertIn("meta_commentary", action_ids)
            self.assertIn("overlapping_stories", action_ids)

        ui_html = Path(__file__).with_name("ui.html").read_text(encoding="utf-8")
        self.assertIn("5-minute verification question", ui_html)

    def test_story_parenting_migration_relay_and_exports(self) -> None:
        # 1. Verify automatic migration adds parent_episode_id to an older SQLite DB lacking the column
        legacy_db = self.root / "legacy_parent.sqlite"
        with CareerVault(legacy_db) as v:
            v.init(name="Casey Morgan", headline="Operations Lead")
        conn = sqlite3.connect(str(legacy_db))
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.executescript("""
            CREATE TABLE episodes_old AS SELECT
                id, role_id, title, start_date, end_date, period_label, status,
                summary_l1, context_l1, contribution_l1, decisions_json, shared_credit_l1,
                outcome_l1, limits_json, questions_json, tags_json, capabilities_json,
                source_refs_json, review_status, importance, content_sha256, updated_at
            FROM episodes;
            DROP TABLE episodes;
            CREATE TABLE episodes (
                id TEXT PRIMARY KEY,
                role_id TEXT REFERENCES roles(id) ON DELETE SET NULL,
                title TEXT NOT NULL,
                start_date TEXT NOT NULL DEFAULT '',
                end_date TEXT NOT NULL DEFAULT '',
                period_label TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'shipped',
                summary_l1 TEXT NOT NULL,
                context_l1 TEXT NOT NULL DEFAULT '',
                contribution_l1 TEXT NOT NULL DEFAULT '',
                decisions_json TEXT NOT NULL DEFAULT '[]',
                shared_credit_l1 TEXT NOT NULL DEFAULT '',
                outcome_l1 TEXT NOT NULL DEFAULT '',
                limits_json TEXT NOT NULL DEFAULT '[]',
                questions_json TEXT NOT NULL DEFAULT '[]',
                tags_json TEXT NOT NULL DEFAULT '[]',
                capabilities_json TEXT NOT NULL DEFAULT '[]',
                source_refs_json TEXT NOT NULL DEFAULT '[]',
                review_status TEXT NOT NULL DEFAULT 'draft',
                importance INTEGER NOT NULL DEFAULT 0,
                content_sha256 TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            DROP TABLE episodes_old;
        """)
        conn.commit()
        conn.close()

        # Re-opening in RW mode auto-migrates parent_episode_id cleanly
        with CareerVault(legacy_db) as v:
            cols = {r["name"] for r in v.conn.execute("PRAGMA table_info(episodes)")}
            self.assertIn("parent_episode_id", cols)

            r1 = v.upsert_role(role_id="r-ops", title="Head of Ops", organization="Northwind", start_date="2024-01", is_current=True)
            s1 = v.ingest_source(title="Summit Runbook", raw_text="Led annual summit cohort and demo day with 15 teams.", channel="notion", event_date="2025-05-10")
            s2 = v.ingest_source(title="Budget Reconciliation Sheet", raw_text="Audited $400k summit budget and caught $18k in duplicate invoices.", channel="doc", event_date="2025-06-02")

            major = v.upsert_episode(
                episode_id="summit-lead",
                role_id=r1["id"],
                title="Lead Annual Builder Summit (SecretClient)",
                start_date="2025-05",
                end_date="2025-06",
                period_label="May–June 2025 · SecretClient onsite",
                summary_l1="I led the annual builder summit on-site for SecretClient, built alongside participants, and ran post-event follow-ups across 15 teams. " * 3,
                decisions=["Structured demo day into two focused tracks"],
                shared_credit_l1="Co-hosted with two programme partners.",
                outcome_l1="Delivered full cohort demo day and 15 team follow-up calls.",
                tags=["summit", "secretclient"],
                source_refs=[s1["id"], s2["id"]],
                importance=3,
            )
            sub = v.upsert_episode(
                episode_id="summit-finance",
                role_id=r1["id"],
                parent_episode_id=major["id"],
                title="Operational finance: reconcile summit budget and awards",
                summary_l1="I built a reconciliation tracker and audited the full summit budget and awards pool, catching duplicate vendor payouts before close. " * 3,
                decisions=["Cross-checked every vendor invoice against approval ledger"],
                shared_credit_l1="Reconciled final journal entries with Finance.",
                outcome_l1="Caught $18k in duplicate invoices and closed books cleanly.",
                source_refs=[s1["id"], s2["id"]],
                importance=2,
            )

            # Parent/child fields populated and direct parent-child source sharing is NOT flagged as overlapping_stories
            major_refreshed = v.get_episode(major["id"])
            self.assertIsNone(major_refreshed["parent_episode_id"])
            self.assertEqual([c["id"] for c in major_refreshed["sub_stories"]], [sub["id"]])
            self.assertEqual(sub["parent_episode_id"], major["id"])
            self.assertEqual(sub["parent_title"], major["title"])

            # link/unlink preserves parent_episode_id
            s3 = v.ingest_source(title="Invoice Note", raw_text="Verified final wire batch.", channel="slack", event_date="2025-06-05")
            sub_linked = v.link_sources_to_episode(sub["id"], [s3["id"]])
            self.assertEqual(sub_linked["parent_episode_id"], major["id"])
            sub_unlinked = v.unlink_source_from_episode(sub["id"], s3["id"])
            self.assertEqual(sub_unlinked["parent_episode_id"], major["id"])

            # Self-parenting and cycles must be rejected
            with self.assertRaises(ValueError):
                v.upsert_episode(episode_id=major["id"], title=major["title"], summary_l1=major["summary_l1"], parent_episode_id=major["id"])
            with self.assertRaises(ValueError):
                v.upsert_episode(episode_id=major["id"], title=major["title"], summary_l1=major["summary_l1"], parent_episode_id=sub["id"])

            # L2 projections preserve parent_episode_id without leaking L1 parent titles and nest cleanly in exports
            v.add_sensitive_term("SecretClient", replacement="a flagship partner", category="client")
            v.set_tier_projection(
                episode_id=major["id"], tier="L2",
                title="Led Annual Builder Summit",
                summary="Led on-site builder summit cohort, demo day, and 15 post-event follow-up calls.",
                outcome="Delivered cohort demo day and post-event follow-ups.",
                shared_credit="Co-hosted with two programme partners.",
                approved=True,
            )
            v.set_tier_projection(
                episode_id=sub["id"], tier="L2",
                title="Reconciled Summit Budget & Awards",
                summary="Built a reconciliation tracker and audited a six-figure summit budget, catching $18k in duplicate invoices.",
                outcome="Closed programme books with zero unresolved discrepancies.",
                shared_credit="Reconciled final entries with Finance.",
                approved=True,
            )

            snap = v.build_tier_snapshot(tier="L2")
            by_id = {e["id"]: e for e in snap["episodes"]}
            self.assertEqual(by_id[sub["id"]]["parent_episode_id"], major["id"])

            html_out = export_vault(v, tier="L2", fmt="html")["content"]
            self.assertIn("Supporting workstreams (1)", html_out)
            self.assertIn("Reconciled Summit Budget &amp; Awards", html_out)

            pack_out = export_vault(v, tier="L2", fmt="agent_pack")["content"]
            self.assertIn("#### Sub-story: Reconciled Summit Budget & Awards", pack_out)
            self.assertIn("Supporting workstream under Led Annual Builder Summit", pack_out)
            self.assertNotIn("SecretClient", pack_out)

            md_out = export_vault(v, tier="L2", fmt="markdown")["content"]
            self.assertIn("#### Supporting work: Reconciled Summit Budget & Awards", md_out)

            # Direct parent-child source sharing is permitted without overlap warning
            audit = v.audit_gaps()
            self.assertEqual(audit["summary"]["overlapping_episodes_count"], 0)
            self.assertEqual(audit["summary"]["parented_episodes_count"], 1)
            self.assertEqual(audit["summary"]["major_stories_count"], 1)

        # 2. Verify flat_story_sprawl fires on >=10 flat episodes and clears once parented
        sprawl_db = self.root / "sprawl.sqlite"
        with CareerVault(sprawl_db) as v:
            v.init(name="Jordan Lee")
            for i in range(10):
                v.upsert_episode(
                    episode_id=f"ep-{i}",
                    title=f"Story {i}",
                    summary_l1=f"I led workstream {i} end to end with clear deliverables and verified outcomes. " * 4,
                )
            audit_flat = v.audit_gaps()
            self.assertIn("flat_story_sprawl", {a["id"] for a in audit_flat["next_actions"]})
            v.upsert_episode(
                episode_id="ep-1",
                parent_episode_id="ep-0",
                title="Story 1",
                summary_l1="I led supporting task 1 under Story 0 with clear deliverables. " * 4,
            )
            audit_nested = v.audit_gaps()
            self.assertNotIn("flat_story_sprawl", {a["id"] for a in audit_nested["next_actions"]})

        # 3. Verify Studio /api/episodes persists parent_episode_id & UI ships Major grouping + relay controls
        app = StudioApp(legacy_db)
        try:
            st, _, body = app.dispatch(
                "POST", "/api/episodes",
                {"Content-Type": "application/json", "X-Career-Token": app.token},
                json.dumps({
                    "episode_id": "summit-os",
                    "parent_episode_id": "summit-lead",
                    "title": "Summit OS companion app",
                    "summary_l1": "I scoped the companion web app for summit participants and handed off the spec.",
                }).encode(),
            )
            self.assertEqual(st, 200)
            saved = json.loads(body)
            self.assertEqual(saved["parent_episode_id"], "summit-lead")
            self.assertEqual(saved["parent_title"], "Lead Annual Builder Summit (SecretClient)")
        finally:
            app.close()

        ui_html = Path(__file__).with_name("ui.html").read_text(encoding="utf-8")
        self.assertIn('data-group="major"', ui_html)
        self.assertIn('id="ep-parent"', ui_html)
        self.assertIn("Supporting sub-stories &amp; tasks", ui_html)
        self.assertIn("relay-parent-btn", ui_html)

    def test_sensitive_regex_cache_and_mcp_snapshot_invalidation(self) -> None:
        # 1. Compiled sensitive-term cache invalidates on same-connection add/remove and cross-connection writes
        self.vault.add_sensitive_term("Project Nebula", replacement="a payment initiative", category="proprietary")
        self.assertEqual(len(self.vault.scan_leaks("Shipped Project Nebula last quarter.")), 1)
        self.assertEqual(self.vault.scan_leaks("Shipped clean payment initiative last quarter."), [])

        # Add a second term on same connection -> immediate detection
        t2 = self.vault.add_sensitive_term("CobaltBank", replacement="a Tier-1 bank", category="customer")
        self.assertEqual(len(self.vault.scan_leaks("Rolled out to CobaltBank.")), 1)

        # Remove on same connection -> immediately cleared
        self.vault.remove_sensitive_term(t2["id"])
        self.assertEqual(self.vault.scan_leaks("Rolled out to CobaltBank."), [])

        # External connection write -> PRAGMA data_version invalidates cache automatically
        with CareerVault(self.db_path) as other:
            other.add_sensitive_term("OrionPay", replacement="a card processor", category="customer")
        self.assertEqual(len(self.vault.scan_leaks("Integrated with OrionPay.")), 1)

        # 2. Read-only L2 MCP server caches its snapshot and refreshes on external DB update
        s = self.vault.ingest_source(title="Note", raw_text="Built latency profiler for checkout.", channel="doc")
        ep = self.vault.upsert_episode(
            episode_id="profiler",
            title="Checkout latency profiler",
            summary_l1="I built a latency profiler that cut checkout p99 by 30%.",
            source_refs=[s["id"]],
        )
        self.vault.set_tier_projection(
            episode_id=ep["id"], tier="L2",
            title="Checkout latency profiler v1",
            summary="Built a checkout latency profiler reducing p99 latency by 30%.",
            approved=True,
        )
        mcp_l2 = CareerMCPServer(self.db_path, tier="L2", read_write=False)
        try:
            first = mcp_l2.call_tool("career_list_episodes", {})
            self.assertEqual(first["episodes"][0]["title"], "Checkout latency profiler v1")
            snap_ref = mcp_l2._snapshot_cache[1]
            # Second call hits cached snapshot object
            second = mcp_l2.call_tool("career_list_episodes", {})
            self.assertIs(mcp_l2._snapshot_cache[1], snap_ref)
            self.assertEqual(second["episodes"][0]["title"], "Checkout latency profiler v1")

            # External write updates L2 title -> PRAGMA data_version invalidates MCP cache automatically
            self.vault.set_tier_projection(
                episode_id=ep["id"], tier="L2",
                title="Checkout latency profiler v2",
                summary="Built a checkout latency profiler reducing p99 latency by 42%.",
                approved=True,
            )
            third = mcp_l2.call_tool("career_list_episodes", {})
            self.assertEqual(third["episodes"][0]["title"], "Checkout latency profiler v2")
        finally:
            mcp_l2.close()

    def test_thin_tenure_years_detector_catches_skew_and_clears(self) -> None:
        role = self.vault.upsert_role(
            role_id="role-multiyear",
            title="Senior Systems Lead",
            organization="Northstar",
            start_date="2022-01",
            end_date="2024-12",
        )
        # Heavily skewed archive: 36 sources in 2024, only 2 in 2022 and 3 in 2023
        sids = []
        for i in range(36):
            s = self.vault.ingest_source(
                title=f"2024 update {i}",
                raw_text=f"Detailed engineering rollout note #{i} for 2024 Q{(i % 4) + 1}.",
                channel="slack",
                event_date=f"2024-{(i % 12) + 1:02d}-10",
            )
            sids.append(s["id"])
        for yr, count in ((2022, 2), (2023, 3)):
            for i in range(count):
                s = self.vault.ingest_source(
                    title=f"{yr} note {i}",
                    raw_text=f"Early note #{i} from {yr}.",
                    channel="notion",
                    event_date=f"{yr}-0{(i % 8) + 1}-15",
                )
                sids.append(s["id"])
        self.vault.upsert_episode(
            episode_id="ep-multiyear",
            role_id=role["id"],
            title="Multi-year platform evolution",
            start_date="2022-01",
            end_date="2024-12",
            summary_l1="I led multi-year platform work across 2022-2024 with measurable reliability gains. " * 3,
            decisions=["Standardized deployment readiness gates."],
            outcome_l1="Cut rollback rate by 60%.",
            shared_credit_l1="Partnered with Core Infra.",
            source_refs=sids,
        )

        gaps = self.vault.audit_gaps()
        flagged_years = [t["year"] for t in gaps["thin_tenure_years"]]
        self.assertEqual(flagged_years, [2022, 2023])
        self.assertEqual(gaps["summary"]["thin_tenure_years_count"], 2)
        self.assertIn("thin_tenure_years", {a["id"] for a in gaps["next_actions"]})

        # Backfill 2022 and 2023 -> thin_tenure_years clears cleanly
        for yr in (2022, 2023):
            for i in range(12):
                self.vault.ingest_source(
                    title=f"{yr} backfilled archive {i}",
                    raw_text=f"Backfilled primary record #{i} from {yr} covering early architecture work.",
                    channel="slack",
                    event_date=f"{yr}-{(i % 12) + 1:02d}-20",
                )
        gaps_after = self.vault.audit_gaps()
        self.assertEqual(gaps_after["thin_tenure_years"], [])
        self.assertEqual(gaps_after["summary"]["thin_tenure_years_count"], 0)
        self.assertNotIn("thin_tenure_years", {a["id"] for a in gaps_after["next_actions"]})

    def test_slack_quarter_digest_and_notion_all_view_skip(self) -> None:
        slack_dir = self.root / "slack_big"
        (slack_dir / "eng-launches").mkdir(parents=True)
        (slack_dir / "users.json").write_text(json.dumps([
            {"id": "U1", "profile": {"real_name": "Maya Lin"}},
            {"id": "U2", "profile": {"real_name": "Alex Rivera"}},
            {"id": "U3", "profile": {"real_name": "Samira Patel"}},
        ]), encoding="utf-8")
        # Mix of Q1 & Q2 messages, join noise, unrelated bystander chatter, and authored threads
        msgs = [
            {"ts": "1705276800.000100", "user": "U2", "subtype": "channel_join", "text": "Alex joined the channel"},
            {"ts": "1705363200.000100", "user": "U3", "text": "Unrelated lunch poll far away from Maya's messages."},
            {"ts": "1705449600.000100", "user": "U2", "text": "Context right before Maya's Q1 launch message."},
            {"ts": "1705449700.000100", "thread_ts": "1705449700.000100", "user": "U1",
             "text": "Shipped the Q1 shadow evaluator with zero checkout downtime."},
            {"ts": "1705449900.000200", "thread_ts": "1705449700.000100", "user": "U3",
             "text": "Thread reply confirming false declines dropped 38%."},
            {"ts": "1713139200.000100", "user": "U1",
             "text": "Q2 follow-up: standardized 14-day shadow gate for all Tier-1 merchants."},
            {"ts": "1713139300.000100", "user": "U2", "text": "Neighbor reply right after Maya's Q2 post."},
        ]
        (slack_dir / "eng-launches" / "2024-01.json").write_text(json.dumps(msgs), encoding="utf-8")

        res = import_slack(self.vault, slack_dir, author_filter="Maya Lin", group_by="quarter")
        self.assertEqual(res["group_by"], "quarter")
        self.assertEqual(res["count"], 2)  # 2024-Q1 and 2024-Q2 digests
        q1_src = self.vault.get_source(res["items"][0]["id"])
        self.assertIn("2024-Q1", q1_src["title"])
        self.assertIn("Shipped the Q1 shadow evaluator", q1_src["raw_text"])
        self.assertIn("Thread reply confirming false declines dropped 38%", q1_src["raw_text"])
        self.assertIn("Context right before Maya's Q1 launch message", q1_src["raw_text"])
        self.assertNotIn("Alex joined the channel", q1_src["raw_text"])
        self.assertNotIn("Unrelated lunch poll", q1_src["raw_text"])

        # Notion importer skips duplicate *_all.csv database views while keeping primary pages
        notion_dir = self.root / "notion_dup"
        notion_dir.mkdir()
        (notion_dir / "Hiring Tracker 0123456789abcdef0123456789abcdef.csv").write_text(
            "Role,Status\nStaff Eng,Filled\n", encoding="utf-8"
        )
        (notion_dir / "Hiring Tracker 0123456789abcdef0123456789abcdef_all.csv").write_text(
            "Role,Status\nStaff Eng,Filled\n", encoding="utf-8"
        )
        res_n = import_notion(self.vault, notion_dir)
        self.assertEqual(res_n["count"], 1)
        self.assertEqual(res_n["items"][0]["title"], "Hiring Tracker")

    def test_anti_shortcut_deepening_loop_and_website_handoff(self) -> None:
        # 1. Default BYO-LLM models use frontier reasoning tiers (never mini/flash)
        _, _, p_oa = build_provider_request(provider="openai", model="", api_key="k", system_prompt="s", user_prompt="u")
        _, _, p_an = build_provider_request(provider="anthropic", model="", api_key="k", system_prompt="s", user_prompt="u")
        u_gm, _, _ = build_provider_request(provider="gemini", model="", api_key="k", system_prompt="s", user_prompt="u")
        self.assertNotIn("mini", p_oa["model"].lower())
        self.assertIn("opus", p_an["model"].lower())
        self.assertIn("pro", u_gm.lower())

        # 2. Catch lazy 1-query "scanned" channel, under-anchored story, misplaced parenting, and unverified superlatives
        r_curr = self.vault.upsert_role(role_id="r-curr", title="Ops Lead", organization="Northstar", start_date="2023-01", is_current=True)
        # Historical role with no digital archive should stay in optional_followup_ids once active roles have stories
        self.vault.upsert_role(role_id="r-old", title="Field Tech", organization="OldCo", start_date="2015-01", end_date="2017-12")

        sids = []
        for i in range(5):
            s = self.vault.ingest_source(
                title=f"Ops doc {i}",
                raw_text=f"Detailed rollout record {i}: shipped shadow gate and cut rollout delays by {20 + i}%.",
                channel="slack",
                event_date=f"2025-0{i + 1}-15",
            )
            sids.append(s["id"])

        # Lazy agent marks Slack 'scanned' with only 1 query!
        self.vault.upsert_channel_scan(
            channel="slack", label="Slack", access_method="mcp", status="scanned",
            date_range_covered="2025", queries_run=["my work"], items_ingested=5,
        )

        # Major story from 2023 (5 sources, only 1 claim -> under_anchored!) + sub-story from 2025 (misplaced >18mo!)
        self.vault.upsert_episode(
            episode_id="ep-major",
            role_id=r_curr["id"],
            title="Foundations programme",
            start_date="2023-01",
            end_date="2023-06",
            status="shipped",
            importance=3,
            summary_l1="I built our local-first foundations programme and single-handedly shipped the first-ever internal rubric across engineering teams. " * 2,
            decisions=["Standardized weekly launch gates."],
            shared_credit_l1="Partnered with Engineering leads.",
            outcome_l1="Cut launch delays by 24% across 5 teams.",
            capabilities=["Operating Cadences", "Risk Systems"],
            source_refs=sids,
        )
        self.vault.upsert_episode(
            episode_id="ep-child",
            role_id=r_curr["id"],
            parent_episode_id="ep-major",
            title="2025 governance task",
            start_date="2025-05",
            end_date="2025-06",
            status="shipped",
            importance=1,
            summary_l1="I ran a read-only access audit and cleaned up exposed workspace pages with requirements-first rules. " * 3,
            decisions=["Required explicit external tags."],
            shared_credit_l1="Partnered with Security.",
            outcome_l1="Removed all unintended public links.",
            capabilities=["Security Hygiene"],
            source_refs=[sids[0]],
        )
        self.vault.upsert_claim(
            claim_id="c-1",
            episode_id="ep-major",
            statement="Cut rollout delays by 20%.",
            evidence_quotes=[{"source_id": sids[0], "quote": "cut rollout delays by 20%"}],
        )
        self.vault.upsert_claim(
            claim_id="c-child",
            episode_id="ep-child",
            statement="Cut rollout delays by 20%.",
            evidence_quotes=[{"source_id": sids[0], "quote": "cut rollout delays by 20%"}],
        )

        g1 = self.vault.audit_gaps()
        self.assertFalse(g1["deepening_loop"]["ready_to_stop"])
        self.assertEqual(g1["deepening_loop"]["current_phase"], "collect")
        self.assertEqual(g1["summary"]["shallow_channel_scans_count"], 1)
        self.assertEqual(g1["summary"]["under_anchored_stories_count"], 1)
        self.assertEqual(g1["summary"]["misplaced_parenting_count"], 1)
        self.assertEqual(g1["summary"]["superlative_hits_count"], 1)
        # Safe compounds ('local-first', 'read-only', 'requirements-first') in ep-child must NOT trigger superlative hit
        self.assertEqual([h["episode_id"] for h in g1["superlative_hits"]], ["ep-major"])
        self.assertIn("empty_roles", g1["deepening_loop"]["optional_followup_ids"])
        self.assertNotIn("empty_roles", g1["deepening_loop"]["blocking_gap_ids"])
        score_shallow = g1["depth_score"]

        # Close all 4 phases -> ready_to_stop flips True and score rises!
        self.vault.upsert_channel_scan(
            channel="slack", label="Slack", access_method="mcp", status="scanned",
            date_range_covered="2023-2025", queries_run=["from:@me 2023", "from:@me 2024", "from:@me 2025"], items_ingested=5,
        )
        self.vault.upsert_claim(
            claim_id="c-2",
            episode_id="ep-major",
            statement="Cut rollout delays by 21% in wave 2.",
            evidence_quotes=[{"source_id": sids[1], "quote": "cut rollout delays by 21%"}],
        )
        # Fix date span & remove unverified superlatives, plus test MCP private upsert with capabilities
        mcp_rw = CareerMCPServer(self.db_path, tier="L1", read_write=True)
        try:
            res_ep = mcp_rw.call_tool("career_upsert_episode", {
                "episode_id": "ep-major",
                "role_id": r_curr["id"],
                "title": "Foundations programme",
                "start_date": "2023-01",
                "end_date": "2025-06",
                "period_label": "2023–2025",
                "status": "shipped",
                "importance": 3,
                "summary_l1": "I built our local-first foundations programme and led the rollout of internal launch rubrics across engineering teams. " * 2,
                "decisions": ["Standardized weekly launch gates."],
                "shared_credit_l1": "Partnered with Engineering leads.",
                "outcome_l1": "Cut launch delays by 24% across 5 teams.",
                "capabilities": ["Operating Cadences", "Risk Systems"],
                "source_refs": sids,
            })
            self.assertEqual(res_ep["capabilities"], ["Operating Cadences", "Risk Systems"])
            self.assertEqual(res_ep["importance"], 3)
        finally:
            mcp_rw.close()

        for eid, title, summ in [
            ("ep-major", "Foundations programme", "Built local-first launch rubrics across engineering teams, cutting launch delays by 24%."),
            ("ep-child", "Workspace governance task", "Ran a read-only access audit with Security and eliminated unintended public workspace links."),
        ]:
            for tier in ("L2", "L3"):
                self.vault.set_tier_projection(episode_id=eid, tier=tier, title=title, summary=summ, approved=True)

        g2 = self.vault.audit_gaps()
        self.assertTrue(g2["deepening_loop"]["ready_to_stop"])
        self.assertEqual(g2["deepening_loop"]["current_phase"], "ready")
        self.assertEqual(g2["deepening_loop"]["blocking_gaps_count"], 0)
        self.assertGreater(g2["depth_score"], score_shallow)

        # 3. Website & external AI handoff: agent_json + read-only L2 MCP return nested major_stories tree without leaking L1 titles via themes
        self.vault.add_sensitive_term("SecretVendorX", replacement="an external vendor", category="customer")
        ep_m = self.vault.get_episode("ep-major")
        self.vault.upsert_episode(
            episode_id="ep-major", role_id=r_curr["id"], title="Foundations programme for SecretVendorX",
            start_date="2023-01", end_date="2025-06", period_label="2023–2025 · SecretVendorX",
            status="shipped", importance=3, summary_l1=ep_m["summary_l1"], decisions=ep_m["decisions"],
            shared_credit_l1=ep_m["shared_credit_l1"], outcome_l1=ep_m["outcome_l1"],
            tags=["platform-ops"], capabilities=ep_m["capabilities"], source_refs=ep_m["source_refs"],
        )
        self.vault.set_tier_projection(
            episode_id="ep-major", tier="L2",
            title="Foundations programme",
            summary="Built local-first launch rubrics across engineering teams, cutting launch delays by 24%.",
            approved=True,
        )
        pack_raw = export_vault(self.vault, tier="L2", fmt="agent_json")["content"]
        self.assertNotIn("SecretVendorX", pack_raw)
        pack = json.loads(pack_raw)
        self.assertEqual(len(pack["major_stories"]), 1)
        self.assertEqual(pack["major_stories"][0]["id"], "ep-major")
        self.assertEqual(pack["major_stories"][0]["sub_stories"][0]["id"], "ep-child")

        mcp_ro = CareerMCPServer(self.db_path, tier="L2", read_write=False)
        try:
            ov = mcp_ro.call_tool("career_overview", {})
            self.assertEqual(ov["major_story_count"], 1)
            self.assertEqual(ov["sub_story_count"], 1)
            self.assertTrue(any(c["name"] == "Operating Cadences" for c in ov["capabilities"]))

            lst = mcp_ro.call_tool("career_list_episodes", {})
            self.assertEqual(len(lst["major_stories"]), 1)
            self.assertEqual(lst["major_stories"][0]["sub_stories"][0]["id"], "ep-child")

            got_major = mcp_ro.call_tool("career_get_episode", {"episode_id": "ep-major"})
            self.assertEqual(len(got_major["episode"]["sub_stories"]), 1)
            got_child = mcp_ro.call_tool("career_get_episode", {"episode_id": "ep-child"})
            self.assertEqual(got_child["episode"]["parent_story"]["id"], "ep-major")
        finally:
            mcp_ro.close()

    def test_unlinked_only_does_not_truncate_behind_newer_linked_sources(self) -> None:
        # Regression test: LIMIT must be applied AFTER filtering out linked sources so older unlinked docs aren't hidden.
        linked_ids = []
        for i in range(12):
            s = self.vault.ingest_source(
                title=f"Newer linked doc {i}",
                raw_text=f"Recent linked work note {i} from 2026.",
                channel="slack",
                event_date=f"2026-01-{i + 10:02d}",
            )
            linked_ids.append(s["id"])
        self.vault.upsert_episode(
            episode_id="ep-recent",
            title="Recent work",
            summary_l1="I led recent work covered by 12 linked sources in 2026.",
            source_refs=linked_ids,
        )
        old_unlinked = []
        for i in range(5):
            s = self.vault.ingest_source(
                title=f"Older unlinked doc {i}",
                raw_text=f"Historical unlinked work note {i} from 2022.",
                channel="notion",
                event_date=f"2022-05-{i + 10:02d}",
            )
            old_unlinked.append(s["id"])

        found = self.vault.list_sources(unlinked_only=True, limit=5)
        self.assertEqual(len(found), 5)
        self.assertEqual({s["id"] for s in found}, set(old_unlinked))

    def test_setup_mcp_config_and_safe_client_install(self) -> None:
        cfg = build_mcp_config(self.db_path)
        priv_srv = cfg["private_mcp"]["mcpServers"]["career-context-private"]
        share_srv = cfg["share_mcp"]["mcpServers"]["career-context-shareable"]
        repo_root = str(Path(__file__).absolute().parent.parent)
        self.assertEqual(priv_srv["env"]["PYTHONPATH"], repo_root)
        self.assertEqual(share_srv["env"]["PYTHONPATH"], repo_root)
        self.assertIn("claude mcp add", cfg["claude_code_cmd"])
        self.assertIn("career-context-private", cfg["claude_code_cmd"])
        self.assertIn("codex mcp add career-context-private", cfg["codex_cmd"])
        self.assertTrue(Path(cfg["skill_path"]).name == "SKILL.md")
        self.assertIn("claude_desktop", cfg["config_paths"])
        self.assertIn("cursor", cfg["config_paths"])

        # Installing into an existing MCP config preserves unrelated servers and writes a .bak backup
        client_cfg_path = self.root / "claude_desktop_config.json"
        client_cfg_path.write_text(
            json.dumps({"mcpServers": {"existing-tool": {"command": "node", "args": ["tool.js"]}}}),
            encoding="utf-8",
        )
        res = install_mcp_client_config("claude-desktop", self.db_path, config_path_override=client_cfg_path)
        self.assertEqual(res["client"], "claude-desktop")
        self.assertTrue(Path(res["backup_path"]).exists())
        merged = json.loads(client_cfg_path.read_text(encoding="utf-8"))
        self.assertIn("existing-tool", merged["mcpServers"])
        self.assertIn("career-context-private", merged["mcpServers"])
        self.assertEqual(merged["mcpServers"]["career-context-private"]["env"]["PYTHONPATH"], repo_root)

        # CLI `setup --json` initializes a fresh vault and emits setup payload
        fresh_db = self.root / "fresh-setup" / "career.sqlite"
        buf = io.StringIO()
        from contextlib import redirect_stdout
        with redirect_stdout(buf):
            rc = career.main(["setup", str(fresh_db), "--json"])
        self.assertEqual(rc, 0)
        self.assertTrue(fresh_db.exists())
        payload = json.loads(buf.getvalue())
        self.assertEqual(Path(payload["db_path"]).resolve(), fresh_db.resolve())
        self.assertIn("claude_code_cmd", payload)

    def test_iterative_wider_and_deeper_prompts(self) -> None:
        self.vault.upsert_channel_scan(channel="slack", label="Slack", access_method="mcp", status="declared")
        self.vault.ingest_source(
            title="Long unlinked architecture memo",
            raw_text="Detailed architectural design note covering reliability trade-offs and latency reductions. " * 20,
            channel="notion",
            event_date="2025-02-10",
        )
        gaps = self.vault.audit_gaps()
        self.assertIn("wider_prompt", gaps)
        self.assertIn("deeper_prompt", gaps)
        self.assertIn("GO WIDER", gaps["wider_prompt"])
        self.assertIn("Slack", gaps["wider_prompt"])
        self.assertIn("GO DEEPER", gaps["deeper_prompt"])
        self.assertIn("unlinked", gaps["deeper_prompt"].lower())

        ui_html = Path(__file__).with_name("ui.html").read_text(encoding="utf-8")
        self.assertIn("copyWiderPrompt()", ui_html)
        self.assertIn("copyDeeperPrompt()", ui_html)
        self.assertIn("copyClaudeCodeCmd()", ui_html)

    def test_forwardable_export_is_concise_and_leak_checked(self) -> None:
        self.vault.add_sensitive_term("AcmeBank", replacement="an enterprise bank", category="customer")
        self.vault.add_sensitive_term("$14.2M", replacement="eight-figure volume", category="financial")
        role = self.vault.upsert_role(
            title="Staff Product Engineer",
            organization="Northstar Payments",
            start_date="2023-01",
            is_current=True,
        )
        s = self.vault.ingest_source(
            title="Checkout postmortem",
            raw_text="AcmeBank migrated $14.2M daily volume with zero downtime.",
            channel="doc",
        )
        for idx, imp in enumerate((3, 3, 2, 1), start=1):
            ep = self.vault.upsert_episode(
                episode_id=f"ep-{idx}",
                role_id=role["id"],
                title=f"Initiative {idx} for AcmeBank",
                summary_l1=f"Built initiative {idx} for AcmeBank ($14.2M).",
                outcome_l1=f"Shipped initiative {idx} cleanly.",
                shared_credit_l1="Partnered with platform SREs.",
                importance=imp,
                source_refs=[s["id"]],
            )
            self.vault.set_tier_projection(
                episode_id=ep["id"],
                tier="L2",
                title=f"Safe Initiative {idx}",
                summary=f"Led shadow-mode rollout {idx} for an enterprise bank.",
                outcome=f"Zero-downtime cutover {idx}.",
                shared_credit="Partnered with platform SREs.",
                approved=True,
            )

        out_md = self.root / "forwardable.md"
        res = export_vault(
            self.vault,
            tier="L2",
            fmt="forwardable",
            out_path=out_md,
            targets=["Flashbots", "Conduit"],
        )
        text = out_md.read_text(encoding="utf-8")
        self.assertTrue(res["leak_checked"])
        self.assertIn("# Maya Lin", text)
        self.assertIn("Staff Product Engineer — Payments & Distributed Systems", text)
        self.assertIn("## Selected Proof", text)
        self.assertIn("Safe Initiative 1", text)
        self.assertIn("Safe Initiative 2", text)
        self.assertIn("Safe Initiative 3", text)
        self.assertNotIn("Safe Initiative 4", text)  # capped to top 3 stories
        self.assertIn("Partnered with platform SREs.", text)
        self.assertIn("## Background", text)
        self.assertIn("Staff Product Engineer, Northstar Payments", text)
        self.assertIn("## Companies of Interest", text)
        self.assertIn("- Flashbots", text)
        self.assertIn("- Conduit", text)
        self.assertNotIn("AcmeBank", text)
        self.assertNotIn("$14.2M", text)

        # Filename follows the versioned export convention
        self.assertEqual(
            export_filename("Maya Lin", "L2", "forwardable"),
            "maya-lin-career-confidential-safe-forwardable.md",
        )

        # Sensitive term inside targets must be hard-blocked on L2
        with self.assertRaises(ValueError):
            export_vault(self.vault, tier="L2", fmt="forwardable", targets=["AcmeBank"])

        # CLI export --format forwardable --target ...
        cli_out = self.root / "cli-forwardable.md"
        buf = io.StringIO()
        from contextlib import redirect_stdout
        with redirect_stdout(buf):
            rc = career.main([
                "export", str(self.db_path),
                "--tier", "L2",
                "--format", "forwardable",
                "--target", "Uniswap",
                "--out", str(cli_out),
            ])
        self.assertEqual(rc, 0)
        self.assertIn("- Uniswap", cli_out.read_text(encoding="utf-8"))

        # Studio /api/export?tier=L2&format=forwardable&target=Helius
        app = StudioApp(self.db_path)
        try:
            status, hdrs, body = app.dispatch("GET", "/api/export?tier=L2&format=forwardable&target=Helius")
            self.assertEqual(status, 200)
            self.assertIn("text/markdown", hdrs["Content-Type"])
            self.assertIn("-forwardable.md", hdrs["Content-Disposition"])
            decoded = body.decode("utf-8")
            self.assertIn("- Helius", decoded)
            self.assertNotIn("AcmeBank", decoded)
        finally:
            app.close()

        ui_html = Path(__file__).with_name("ui.html").read_text(encoding="utf-8")
        self.assertIn("copyForwardable(SHARE_TIER)", ui_html)
        self.assertIn("format=forwardable&inline=true", ui_html)

    def test_three_zoom_scan_lines_role_stats_and_leak_blocking(self) -> None:
        self.vault.init(name="Jordan Lee", headline="Staff Engineer")
        self.vault.add_sensitive_term("ProjectAtlas", replacement="an internal platform", category="customer")

        role = self.vault.upsert_role(
            role_id="eng-lead",
            title="Staff Infrastructure Engineer",
            organization="Vanguard Labs",
            start_date="2023-01",
            end_date="2025-12",
            summary_l1="Private summary mentioning ProjectAtlas.",
            scope_l2="Owned core payment infrastructure and reliability across 14 backend services.",
            portfolio_stats=["99.98% uptime across 2 years", "38 production launches"],
        )
        self.assertEqual(role["portfolio_stats"], ["99.98% uptime across 2 years", "38 production launches"])

        self.vault.upsert_episode(
            episode_id="retry-storm",
            role_id="eng-lead",
            title="Stopped payment retry storms",
            start_date="2024-06",
            summary_l1="Payment workers saturated during ProjectAtlas bank timeouts.",
            context_l1="Upstream timeouts caused cascading queue retries.",
            contribution_l1="Profiled failure curve and shipped jittered backoff with a circuit breaker.",
            decisions=["Shipped jittered backoff instead of scaling worker fleets."],
            outcome_l1="Kept queues flat across two subsequent provider outages.",
            importance=3,
        )

        # Sensitive terms in scan_line must be hard-blocked
        with self.assertRaises(ValueError):
            self.vault.set_tier_projection(
                episode_id="retry-storm",
                tier="L2",
                title="Stopped payment retry storms",
                scan_line="Stopped ProjectAtlas queue storms with jittered backoff.",
                summary="Shipped jittered backoff.",
            )

        self.vault.set_tier_projection(
            episode_id="retry-storm",
            tier="L2",
            title="Stopped payment retry storms",
            scan_line="Stopped cascading payment queue storms without adding servers by shipping jittered backoff and a circuit breaker.",
            summary="Upstream bank timeouts were saturating payment workers every outage. I profiled the retry curve and shipped jittered backoff with a circuit breaker instead of scaling hardware.",
            outcome="Queues stayed flat through two subsequent provider outages.",
            shared_credit="Partnered with Payments SRE.",
            approved=True,
        )

        # Resume, forwardable, HTML, and agent_pack surface scan_line + role scope/stats cleanly without leaking summary_l1
        res_md = export_vault(self.vault, tier="L2", fmt="resume")["content"]
        self.assertIn("Owned core payment infrastructure", res_md)
        self.assertIn("99.98% uptime across 2 years", res_md)
        self.assertIn("Stopped cascading payment queue storms without adding servers", res_md)
        self.assertNotIn("ProjectAtlas", res_md)

        html_out = export_vault(self.vault, tier="L2", fmt="html")["content"]
        self.assertIn("<details><summary", html_out)
        self.assertIn("Stopped cascading payment queue storms without adding servers", html_out)
        self.assertIn("99.98% uptime across 2 years", html_out)
        self.assertNotIn("ProjectAtlas", html_out)

        # Sensitive term inside role portfolio_stats must be blocked on strict L2 export
        self.vault.upsert_role(
            role_id="eng-lead",
            title="Staff Infrastructure Engineer",
            organization="Vanguard Labs",
            start_date="2023-01",
            end_date="2025-12",
            scope_l2="Owned payment reliability.",
            portfolio_stats=["Led ProjectAtlas migration"],
        )
        with self.assertRaises(ValueError):
            export_vault(self.vault, tier="L2", fmt="resume")

    def test_problem_delta_ranking_beats_paperwork_volume(self) -> None:
        self.vault.init(name="Casey")
        # 10 noisy routine sources linked to an admin card with no stakes/decisions/claims
        admin_refs = [
            self.vault.ingest_source(
                title=f"Routine update {i}", raw_text=f"Signed off weekly checklist item {i}.",
                channel="email", event_date="2025-05-01",
            )["id"]
            for i in range(10)
        ]
        self.vault.upsert_episode(
            episode_id="routine-admin",
            title="Weekly checklist sign-offs",
            summary_l1="Completed recurring checklist updates across ten email threads.",
            source_refs=admin_refs,
        )

        # High-judgment story with only 2 sources, but clear stakes, agency, decisions, outcome, and anchored claims
        s1 = self.vault.ingest_source(
            title="Vendor API review", raw_text="API mismatch dropped fields; rejected manual CSV workaround and capped sync.",
            channel="slack", event_date="2025-06-01",
        )["id"]
        s2 = self.vault.ingest_source(
            title="Leadership sign-off", raw_text="Approved capping vendor integration to core forecasts.",
            channel="slack", event_date="2025-06-02",
        )["id"]
        self.vault.upsert_episode(
            episode_id="vendor-cap",
            title="Capped a brittle vendor integration",
            summary_l1="Diagnosed API field mismatches and stopped a manual CSV busywork trap.",
            context_l1="A month of broken vendor syncs threatened weekly manual data entry.",
            contribution_l1="Called the vendor directly, rejected their manual workaround, and proposed capping scope.",
            decisions=["Rejected error-prone manual CSV uploads.", "Capped sync to core forecasts only."],
            outcome_l1="Leadership approved narrowing or dropping the integration.",
            capabilities=["Vendor Judgment", "Systems Design"],
            source_refs=[s1, s2],
        )
        self.vault.upsert_claim(
            episode_id="vendor-cap",
            statement="Rejected manual CSV workaround and capped brittle sync.",
            evidence_quotes=[{"source_id": s1, "quote": "rejected manual CSV workaround and capped sync"}],
        )
        self.vault.upsert_claim(
            episode_id="vendor-cap",
            statement="Leadership approved capping vendor integration.",
            evidence_quotes=[{"source_id": s2, "quote": "Approved capping vendor integration to core forecasts"}],
        )

        ranked = self.vault.rank_stories()["stories"]
        self.assertEqual(ranked[0]["id"], "vendor-cap")
        self.assertGreater(ranked[0]["score"], ranked[1]["score"])
        self.assertEqual(ranked[0]["score"], sum(ranked[0]["parts"].values()))

    def test_cross_discipline_writing_quality_detectors(self) -> None:
        self.vault.init(name="Multi-Discipline Eval")
        # Multi-year role missing portfolio_stats & scope_l2 across four disciplines
        r_pm = self.vault.upsert_role(
            role_id="pm-role", title="Product Manager", organization="Northstar",
            start_date="2023-01", end_date="2025-06",
        )
        ep_jargon = self.vault.upsert_episode(
            episode_id="pm-launch", role_id=r_pm["id"], title="Shipped internal platform",
            start_date="2024-03", summary_l1="Built internal launch tracker.", outcome_l1="Used by teams.",
        )
        # Trigger all 4 detectors: insider jargon (DRI, CorePlatform BU, HeliosPortalOS, bare ZKP), bloated scan_line, legalese ("does not establish"), missing role stats
        self.vault.set_tier_projection(
            episode_id=ep_jargon["id"],
            tier="L2",
            title="Served as HeliosPortalOS DRI for CorePlatform BU ZKP launch",
            scan_line=" ".join(["word"] * 52),
            summary="Signed terms establish agreement. This rollout does not establish company-wide adoption across teams.",
        )
        g1 = self.vault.audit_gaps()
        self.assertEqual(g1["summary"]["insider_jargon_hits_count"], 1)
        self.assertEqual(g1["summary"]["bloated_scan_lines_count"], 1)
        self.assertEqual(g1["summary"]["legalese_hits_count"], 1)
        self.assertEqual(g1["summary"]["missing_role_portfolio_stats_count"], 1)
        self.assertIn("insider_jargon_leaks", g1["deepening_loop"]["blocking_gap_ids"])
        self.assertIn("bloated_scan_lines", g1["deepening_loop"]["blocking_gap_ids"])

        # Now rewrite cleanly in plain English with an explained acronym "(ZKP)", crisp scan_line, and role portfolio_stats
        self.vault.upsert_role(
            role_id="pm-role", title="Product Manager", organization="Northstar",
            start_date="2023-01", end_date="2025-06",
            scope_l2="Owned developer platform roadmap across 12 releases.",
            portfolio_stats=["12 production launches", "40% cut in onboarding time"],
        )
        self.vault.set_tier_projection(
            episode_id=ep_jargon["id"],
            tier="L2",
            title="Launched privacy-preserving verification workflow",
            scan_line="Cut partner onboarding friction by replacing manual checks with a zero-knowledge proof (ZKP) verification flow used across 12 launches.",
            summary="Partner teams waited days for manual compliance checks. I scoped a zero-knowledge proof (ZKP) verification flow with engineering and shipped it across 12 launches.",
            outcome="Reduced partner onboarding time by 40%.",
            approved=True,
        )
        g2 = self.vault.audit_gaps()
        self.assertEqual(g2["summary"]["insider_jargon_hits_count"], 0)
        self.assertEqual(g2["summary"]["bloated_scan_lines_count"], 0)
        self.assertEqual(g2["summary"]["legalese_hits_count"], 0)
        self.assertEqual(g2["summary"]["missing_role_portfolio_stats_count"], 0)

    def test_legacy_unmigrated_vault_readonly_migration_batch_sanitize_and_role_leaks(self) -> None:
        # 1. Build a pre-upgrade SQLite DB missing roles.scope_l2, roles.portfolio_stats_json, and tier_projections.scan_line
        legacy_path = self.root / "legacy.sqlite"
        with CareerVault(legacy_path) as v:
            v.init(name="Legacy User")
            v.upsert_role(role_id="r1", title="Engineer", organization="Acme", start_date="2023-01", end_date="2025-01")
            v.upsert_episode(episode_id="e1", role_id="r1", title="Built ETL pipeline", summary_l1="Moved data via RAG and JWT.")
            v.set_tier_projection(
                episode_id="e1", tier="L2", title="Built ETL pipeline",
                summary="Shipped ETL, RAG, and JWT auth across 4 regions, lifting MAU and NRR.", approved=True,
            )
            # Drop the 3 new columns by recreating legacy tables
            with v.conn:
                v.conn.execute("PRAGMA foreign_keys = OFF")
                v.conn.execute("ALTER TABLE roles RENAME TO roles_new")
                v.conn.execute("""CREATE TABLE roles (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, organization TEXT NOT NULL DEFAULT '',
                    start_date TEXT NOT NULL DEFAULT '', end_date TEXT NOT NULL DEFAULT '',
                    period_label TEXT NOT NULL DEFAULT '', is_current INTEGER NOT NULL DEFAULT 0,
                    summary_l1 TEXT NOT NULL DEFAULT '', source_refs_json TEXT NOT NULL DEFAULT '[]',
                    updated_at TEXT NOT NULL)""")
                v.conn.execute("""INSERT INTO roles SELECT id,title,organization,start_date,end_date,
                    period_label,is_current,summary_l1,source_refs_json,updated_at FROM roles_new""")
                v.conn.execute("DROP TABLE roles_new")
                v.conn.execute("ALTER TABLE tier_projections RENAME TO tp_new")
                v.conn.execute("""CREATE TABLE tier_projections (
                    episode_id TEXT NOT NULL REFERENCES episodes(id) ON DELETE CASCADE,
                    tier TEXT NOT NULL CHECK (tier IN ('L2', 'L3')), title TEXT NOT NULL, summary TEXT NOT NULL,
                    decisions_json TEXT NOT NULL DEFAULT '[]', outcome TEXT NOT NULL DEFAULT '',
                    shared_credit TEXT NOT NULL DEFAULT '', public_links_json TEXT NOT NULL DEFAULT '[]',
                    approved INTEGER NOT NULL DEFAULT 0, derived_from_sha256 TEXT NOT NULL,
                    updated_at TEXT NOT NULL, PRIMARY KEY (episode_id, tier))""")
                v.conn.execute("""INSERT INTO tier_projections SELECT episode_id,tier,title,summary,
                    decisions_json,outcome,shared_credit,public_links_json,approved,derived_from_sha256,updated_at FROM tp_new""")
                v.conn.execute("DROP TABLE tp_new")
                v.conn.execute("PRAGMA foreign_keys = ON")

        # 2. Read-only open on unmigrated DB must succeed across every read, gap audit, export, and L2 MCP call
        with CareerVault(legacy_path, readonly=True) as ro:
            self.assertEqual(ro.list_roles()[0]["portfolio_stats"], [])
            self.assertEqual(ro.list_episodes()[0]["tiers"]["L2"]["scan_line"], "")
            gaps_ro = ro.audit_gaps()
            # Standard industry acronyms (ETL, RAG, JWT, MAU, NRR) must NOT trigger false positives
            self.assertEqual(gaps_ro["summary"]["insider_jargon_hits_count"], 0)
            for fmt in ("resume", "forwardable", "html", "agent_pack", "agent_json"):
                self.assertTrue(export_vault(ro, tier="L2", fmt=fmt)["content"])
        mcp_ro = CareerMCPServer(legacy_path, tier="L2", read_write=False)
        try:
            res = mcp_ro.call_tool("career_search", {"query": "ETL"})
            self.assertEqual(len(res["hits"]), 1)
        finally:
            mcp_ro.close()

        # 3. Reopen read-write: auto-migrates cleanly, preserves scan_line on batch-sanitize, and flags role_leaks in audit_tier_leaks
        with CareerVault(legacy_path) as rw:
            rw.add_sensitive_term("SecretPartner", replacement="a partner", category="customer")
            rw.upsert_role(
                role_id="r1", title="Engineer", organization="Acme", start_date="2023-01", end_date="2025-01",
                scope_l2="Owned SecretPartner integration.", portfolio_stats=["10 launches"],
            )
            audit = rw.audit_tier_leaks("L2")
            self.assertFalse(audit["clean"])
            self.assertEqual(len(audit["role_leaks"]), 1)

            rw.upsert_role(
                role_id="r1", title="Engineer", organization="Acme", start_date="2023-01", end_date="2025-01",
                scope_l2="Owned core data pipelines.", portfolio_stats=["10 launches"],
            )
            rw.set_tier_projection(
                episode_id="e1", tier="L2", title="Built ETL pipeline",
                scan_line="Shipped reliable multi-region ETL pipelines without downtime.",
                summary="Shipped ETL, RAG, and JWT auth across 4 regions.", approved=True,
            )

        app = StudioApp(legacy_path)
        try:
            hdrs = {"Content-Type": "application/json", "X-Career-Token": app.token}
            status, _, body = app.dispatch("POST", "/api/tier/batch-sanitize", hdrs, json.dumps({"tier": "L2", "overwrite": True}).encode())
            self.assertEqual(status, 200)
            self.assertIn("e1", json.loads(body)["saved"])
            # Clean scan_line must be preserved after batch-sanitize
            self.assertEqual(
                app.vault.get_episode("e1")["tiers"]["L2"]["scan_line"],
                "Shipped reliable multi-region ETL pipelines without downtime.",
            )
        finally:
            app.close()

    def test_hardening_cli_demo_vault_scan_hygiene_and_exporter_parity(self) -> None:
        from contextlib import redirect_stdout
        # 1. Demo vault passes all writing-calibration quality checks out of the box
        demo_path = self.root / "demo-hardened.sqlite"
        with CareerVault(demo_path) as demo:
            demo.seed_demo_vault(force=True)
            gd = demo.audit_gaps()
            self.assertEqual(gd["summary"]["bloated_scan_lines_count"], 0)
            self.assertEqual(gd["summary"]["insider_jargon_hits_count"], 0)
            self.assertEqual(gd["summary"]["legalese_hits_count"], 0)
            self.assertEqual(gd["summary"]["missing_role_portfolio_stats_count"], 0)
            # Markdown and agent_pack exports surface scan_line and role portfolio_stats cleanly
            md_out = export_vault(demo, tier="L2", fmt="markdown")["content"]
            pack_out = export_vault(demo, tier="L2", fmt="agent_pack")["content"]
            self.assertIn("38% drop in European false declines", md_out)
            self.assertIn("**Summary:** Replaced blind checkout rule launches", md_out)
            self.assertIn("**Scan Line:** Replaced blind checkout rule launches", pack_out)

        # 2. CLI parity for upsert-role (--scope-l2, --portfolio-stat) and set-tier (--scan-line)
        cli_db = self.root / "cli-hardened.sqlite"
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(career.main(["init", str(cli_db), "--name", "Sam"]), 0)
            self.assertEqual(career.main([
                "upsert-role", str(cli_db), "--id", "r-cli", "--title", "Ops Lead", "--org", "Orbit",
                "--start", "2023-01", "--end", "2025-12",
                "--scope-l2", "Owned operations across 4 global teams.",
                "--portfolio-stat", "18 launches delivered", "--portfolio-stat", "$500K budget reconciled",
            ]), 0)
            self.assertEqual(career.main([
                "upsert-episode", str(cli_db), "--id", "e-cli", "--role-id", "r-cli",
                "--title", "Budget close", "--summary", "Reconciled the accelerator budget cleanly with Finance.",
            ]), 0)
            self.assertEqual(career.main([
                "set-tier", str(cli_db), "e-cli", "--tier", "L2", "--title", "Budget close",
                "--scan-line", "Reconciled a $500K programme budget cleanly with Finance across 18 partner payouts.",
                "--summary", "Reconciled the accelerator budget with Finance and closed partner payouts.",
                "--approved",
            ]), 0)
        with CareerVault(cli_db) as cv:
            r = cv.get_role("r-cli")
            self.assertEqual(r["scope_l2"], "Owned operations across 4 global teams.")
            self.assertEqual(r["portfolio_stats"], ["18 launches delivered", "$500K budget reconciled"])
            self.assertIn("Reconciled a $500K programme budget", cv.get_episode("e-cli")["tiers"]["L2"]["scan_line"])

            # 3. scan_line hygiene: inline bold (**) and parenthetical date-salad (>=3 dates) both caught
            cv.set_tier_projection(
                episode_id="e-cli", tier="L2", title="Budget close",
                scan_line="**Led delivery:** reconciled the budget cleanly.",
                summary="Reconciled the accelerator budget cleanly.",
            )
            self.assertEqual(cv.audit_gaps()["summary"]["bloated_scan_lines_count"], 1)
            cv.set_tier_projection(
                episode_id="e-cli", tier="L2", title="Budget close",
                scan_line="Ran event (Jul 2026), reconciled budget (Oct 2026), and shipped portal (Nov 2026).",
                summary="Reconciled the accelerator budget cleanly.",
            )
            self.assertEqual(cv.audit_gaps()["summary"]["bloated_scan_lines_count"], 1)
            # draft_sanitized_projection returns a clean starting scan_line
            draft = cv.draft_sanitized_projection("e-cli", "L2")
            self.assertTrue(draft["scan_line"])


def load_tests(loader, tests, pattern):
    """The single-module CI entry point needs the sibling suites only outside discovery."""
    if pattern is None:
        from v2 import test_resume_policy, test_rounds

        tests.addTests(loader.loadTestsFromModule(test_resume_policy))
        tests.addTests(loader.loadTestsFromModule(test_rounds))
    return tests


if __name__ == "__main__":
    unittest.main()
