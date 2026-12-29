"""End-to-end checks for private, resumable collection on fictional vaults."""
from __future__ import annotations

import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from urllib.parse import urlencode

from . import career, rounds
from .db import CareerVault
from .importers import import_github, import_slack
from .mcp_server import CareerMCPServer
from .server import StudioApp


def page_ids(page: dict) -> list[str]:
    items = page["attach_candidates"] + [
        s for group in page["potential_new_clusters"] for s in group["sources"]
    ]
    return [item["source_id"] for item in items]


class RoundTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "career.sqlite"
        self.v = CareerVault(self.db)
        self.addCleanup(self.v.close)
        self.v.init()

    def ready_story(self, *, questions=None):
        self.v.upsert_role(role_id="r", title="Developer", start_date="2021-01", end_date="2023-12")
        self.v.ingest_source(source_id="basis", title="Project log", raw_text="Recovery took two hours.")
        self.v.upsert_episode(
            episode_id="story", role_id="r", title="Northwest rollout recovery workshop",
            summary_l1="I documented the tradeoffs in the delivery plan. " * 5,
            decisions=["Restore from backup"], shared_credit_l1="Partnered with Operations.",
            outcome_l1="Recovered in two hours.", source_refs=["basis"], questions=questions,
        )
        self.v.upsert_claim(
            episode_id="story", statement="Recovered in two hours.",
            evidence_quotes=[{"source_id": "basis", "quote": "two hours"}],
        )
        self.v.set_tier_projection(episode_id="story", tier="L2", title="Workshop", summary="Recovery drill")
        self.assertTrue(self.v.next_round()["ready_to_stop"])

    def test_whole_archive_counts_and_tail_beyond_both_old_cutoffs(self):
        self.ready_story()
        # Populate metadata directly so the test does not need 5,000 filesystem commits.
        with self.v.conn:
            self.v.conn.executemany(
                """INSERT INTO sources (id, channel, title, event_date, captured_at, raw_text, content_sha256)
                   VALUES (?, 'doc', 'Northwest rollout recovery workshop', '2025-01-01', '2025', 'short', ?)""",
                ((f"s{i}", str(i)) for i in range(5001)),
            )
        self.v.ingest_source(source_id="old", channel="slack", title="Older note",
                             raw_text="Historical evidence " * 90, event_date="2018-04-02")
        gaps = self.v.audit_gaps(max_examples=0)
        self.assertEqual(gaps["substantive_unlinked"], [])
        self.assertEqual(self.v.next_round(limit=1)["deeper_sources"][0]["source_id"], "old")
        self.assertEqual(gaps["summary"]["sources_total"], 5003)
        self.assertEqual(gaps["sources_by_year"]["2018"], 1)
        self.assertEqual(gaps["summary"]["attach_candidates_count"], 5001)
        self.assertEqual(gaps["summary"]["unwritten_clusters_count"], 1)
        self.assertEqual(gaps["deepening_loop"]["pending_source_count"], 5002)
        self.assertFalse(gaps["deepening_loop"]["ready_to_stop"])
        self.assertEqual(self.v.get_status()["counts"]["sources"], 5003)
        app = StudioApp(self.db)
        self.addCleanup(app.close)
        status, _, body = app.dispatch("GET", "/api/state")
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertEqual(state["gaps"]["summary"], gaps["summary"])
        self.assertEqual(len(state["sources"]), 5003)
        self.assertNotIn("raw_text", state["sources"][0])

    def test_cursor_survives_ties_link_and_delete_without_losing_cluster_members(self):
        self.ready_story()
        expected = {f"id/{i}" for i in range(183)}
        for sid in expected:
            self.v.ingest_source(source_id=sid, title=sid, raw_text=f"Note {sid}", event_date="2022-01")
        with self.v.conn:
            self.v.conn.execute("UPDATE sources SET captured_at='2026-01-01'")
        app = StudioApp(self.db)
        self.addCleanup(app.close)
        first = self.v.triage_unlinked_sources()
        self.assertEqual(len(page_ids(first)), 80)
        ids = page_ids(first)
        self.v.link_sources_to_episode("story", ids[:5])
        self.v.delete_source(ids[-1])
        cursor = first["next_cursor"]
        while cursor:
            status, _, body = app.dispatch("GET", "/api/inbox/triage?" + urlencode({"cursor": cursor}))
            self.assertEqual(status, 200)
            page = json.loads(body)
            ids.extend(page_ids(page))
            cursor = page["next_cursor"]
            self.assertEqual(page["has_more"], bool(cursor))
        self.assertCountEqual(ids, expected)
        with self.assertRaises(ValueError):
            self.v.triage_unlinked_sources(cursor="bogus")
        with self.assertRaises(ValueError):
            self.v.triage_unlinked_sources(limit=0)

    def test_short_suggestion_and_single_chapter_source_both_require_resolution(self):
        self.ready_story()
        self.v.ingest_source(source_id="hint", title="Northwest rollout recovery workshop", raw_text="Sent.")
        plan = self.v.next_round()
        self.assertEqual(plan["blocking_gap_ids"], ["attach_candidates"])
        self.assertFalse(plan["ready_to_stop"])
        src = self.v.ingest_source(source_id="chapter", title="Q1", raw_text="Meeting moved.")
        self.v.upsert_narrative(kind="period", title="Q1", source_refs=["chapter"])
        plan = self.v.next_round()
        self.assertIn("period_only_sources", plan["blocking_gap_ids"])
        self.assertEqual({s["source_id"] for s in plan["deeper_sources"]}, {"chapter", "hint"})
        self.v.review_source("chapter", src["content_sha256"], reason="Schedule only")
        self.assertEqual(self.v.next_round()["pending_source_count"], 1)
        self.v.review_source("chapter", src["content_sha256"], reopen=True)
        self.assertEqual(self.v.next_round()["pending_source_count"], 2)
        self.v.review_source("chapter", src["content_sha256"], reason="Schedule only")
        self.v.ingest_source(source_id="chapter", title="Q1", raw_text="Launch decision.")
        self.assertEqual(self.v.next_round()["pending_source_count"], 2)
        with self.assertRaises(ValueError):
            self.v.review_source("chapter", src["content_sha256"], reason="Obsolete")

    def test_timeline_citations_stay_in_the_review_queue_across_pages(self):
        self.ready_story()
        ids = [f"note-{i}" for i in range(25)]
        for sid in ids:
            self.v.ingest_source(source_id=sid, title=sid, raw_text=f"Meeting notes {sid}")
        self.v.ingest_source(source_id="digest", title="Saved career period: Q1", raw_text="Summary")
        self.v.upsert_narrative(kind="period", title="Q1", source_refs=ids + ["digest"])
        self.v.link_sources_to_episode("story", ids[:1])
        self.assertEqual(self.v.get_status()["counts"]["unlinked_sources"], 0)
        self.assertEqual(self.v.get_status()["counts"]["pending_sources"], 24)
        self.assertEqual(self.v.next_round()["pending_source_count"], 24)
        app = StudioApp(self.db)
        self.addCleanup(app.close)
        state = json.loads(app.dispatch("GET", "/api/state")[2])
        expected = [s["id"] for s in state["sources"] if s["needs_review"]]
        self.assertCountEqual(expected, ids[1:])
        found = []
        cursor = None
        while True:
            page = self.v.triage_unlinked_sources(limit=8, cursor=cursor)
            self.assertEqual((page["pending_examined"], page["unlinked_examined"]), (8, 0))
            found.extend(page_ids(page))
            cursor = page["next_cursor"]
            if not cursor:
                break
        self.assertCountEqual(found, expected)
        self.assertFalse(any(e["kind"] == "unlinked_source" for e in self.v.get_timeline()))

    def test_followup_and_teaching_guidance_reaches_active_plans_and_copyable_prompts(self):
        self.ready_story()
        guidance = rounds.EVIDENCE_GUIDANCE
        self.v.upsert_channel_scan(channel="calendar", label="Workshops", access_method="connector")
        wider = self.v.next_round()
        self.assertEqual(wider["next_round"], "wider")
        self.assertIn("delivered sessions", wider["directive"])
        self.assertIn("attributed dialogue, chat and summaries", wider["directive"])
        self.assertIn("original filters", wider["directive"])
        self.assertIn("capped searches", wider["directive"])
        self.v.ingest_source(title="Workshop recap", raw_text="A participant tested the revised example.")
        self.v.upsert_channel_scan(channel="calendar", window="2021", window_state="exhausted")
        deeper = self.v.next_round()
        self.assertEqual(deeper["next_round"], "deeper")
        audit = self.v.audit_gaps()
        for mode, plan, other in (("wider", wider, "deeper"), ("deeper", deeper, "wider")):
            for output in (plan["directive"], audit[mode + "_prompt"]):
                self.assertEqual(output.count(guidance[mode]), 1)
                self.assertNotIn(guidance[other], output)
            self.assertEqual(audit[mode + "_prompt"].count(rounds.REVIEW_OFFER), 1)
        self.assertEqual(audit["deepening_prompt"].count(guidance["deeper"]), 1)
        for topic in ("what the person taught", "later independent use", "next case",
                      "independent reuse", "check speaker labels", "follow-ups in both directions",
                      "keep interpretations private", "same input", "shared outcomes", "supporting context"):
            with self.subTest(topic=topic):
                self.assertIn(topic, deeper["directive"])
        stalled = self.v.next_round(previous_checkpoint=deeper["checkpoint"])
        self.assertTrue(stalled["stalled"])
        self.assertNotIn(guidance["deeper"], stalled["directive"])

    def test_open_questions_survive_ready_story_without_inflating_depth(self):
        self.ready_story(questions=["Who used the runbook the next time?"])
        self.v.ingest_source(source_id="basis", title="Project log", raw_text="Recovery took two hours.", event_date="2021-04-02")
        plan = self.v.next_round()
        self.assertTrue(plan["ready_to_stop"])
        self.assertEqual(plan["follow_up_count"], 1)
        self.assertEqual(plan["follow_ups"], [{"episode_id": "story", "questions": ["Who used the runbook the next time?"],
                                             "latest_dated_source": "basis", "event_date": "2021-04-02"}])
        self.assertIn("follow_ups", self.v.audit_gaps()["deeper_prompt"])
        self.assertEqual(self.v.audit_gaps(max_examples=0)["deepening_loop"]["follow_ups"], [])

    def test_follow_up_order_and_full_inventory_beyond_the_first_page(self):
        for sid, importance, date in [("later", 2, "2025-02"), ("earliest", 1, "2019-01"),
                                      ("undated", 2, ""), ("pilot", 2, "2023-07")]:
            self.v.upsert_episode(episode_id=sid, title=sid, start_date=date, importance=importance,
                                  summary_l1="Tested the handoff.", questions=["Who used it?", "What changed?"])
        plan = self.v.next_round(limit=1)
        self.assertEqual(plan["follow_up_count"], 4)
        self.assertEqual(plan["follow_ups"][0]["episode_id"], "pilot")
        self.assertIsNone(plan["follow_ups"][0]["latest_dated_source"])
        self.assertEqual(self.v.get_status()["counts"]["open_questions"], 8)
        all_rows = self.v.audit_gaps(max_examples=plan["follow_up_count"])["deepening_loop"]["follow_ups"]
        self.assertEqual([r["episode_id"] for r in all_rows], ["pilot", "later", "undated", "earliest"])

    def test_alternating_batches_survive_reopen_and_wait_for_blocked_page(self):
        self.ready_story()
        self.v.upsert_channel_scan(channel="slack", label="Operations", access_method="connector")
        self.assertEqual([w["window"] for w in self.v.next_round()["wider_targets"]], ["2021", "2022", "2023"])
        item = self.v.ingest_source(title="Note", raw_text="Room booking only.")
        self.v.upsert_channel_scan(channel="slack", window="2021", window_state="more",
                                   resume="launch notes page 2", queries_run=["launch"])
        plan = self.v.next_round()
        self.assertEqual(plan["next_round"], "deeper")
        self.assertEqual(plan, self.v.next_round())
        mcp = CareerMCPServer(self.db, tier="L1", read_write=True)
        self.addCleanup(mcp.close)
        mcp.call_tool("career_review_source", {
            "source_id": item["id"], "content_sha256": item["content_sha256"], "reason": "Logistics"
        })
        resumed = mcp.call_tool("career_next_round", {"limit": 1})
        self.assertEqual(resumed["next_round"], "wider")
        self.assertEqual(resumed["wider_count"], 3)
        self.assertEqual(resumed["wider_targets"][0]["resume"], "launch notes page 2")
        self.assertNotIn("Room booking", json.dumps(resumed))
        for year in ("2021", "2023"):
            self.v.upsert_channel_scan(channel="slack", window=year, window_state="exhausted",
                                       queries_run=["launch", f"review {year}"], status="scanned")
        self.assertEqual(self.v.next_round()["wider_targets"][0]["window"], "2022")
        saved = self.v.upsert_channel_scan(channel="slack", window="2022", window_state="blocked",
                                           resume="Archive offline", status="scanned")
        self.assertEqual(saved["status"], "scanning")
        self.assertEqual(saved["access_method"], "connector")
        self.assertEqual(saved["label"], "Operations")
        self.assertEqual(saved["queries_run"], ["launch", "review 2021", "review 2023"])
        self.assertEqual(self.v.next_round()["next_round"], "blocked")
        self.assertFalse(self.v.next_round()["ready_to_stop"])
        self.v.upsert_channel_scan(channel="slack", status="scanned", window="2022", window_state="exhausted")
        self.assertTrue(self.v.next_round()["ready_to_stop"])
        self.v.upsert_channel_scan(channel="slack", status="scanned", remaining_notes="Read replies")
        self.assertFalse(self.v.next_round()["ready_to_stop"])

    def test_long_raw_read_paged_search_and_non_destructive_private_link(self):
        self.ready_story()
        private = CareerMCPServer(self.db, tier="L1", read_write=True)
        self.addCleanup(private.close)
        text = "r\u00e9sum\u00e9 \U0001F680 " + "markertoken " * 3000 + "Final decision"
        self.v.ingest_source(source_id="big", title="Long digest", raw_text=text)
        for i in range(3):
            self.v.ingest_source(source_id=str(i), title="Small", raw_text=f"markertoken {i} " + "other " * 90)
        first = private.call_tool("career_search", {"query": "markertoken", "limit": 2})
        self.assertEqual(len(first["sources"]), 2)
        second = private.call_tool("career_search", {"query": "markertoken", "limit": 2, "offset": first["next_offset"]})
        self.assertIsNone(second["next_offset"])
        self.assertCountEqual([s["source_id"] for s in first["sources"] + second["sources"]], ["big", "0", "1", "2"])
        chunks, offset = [], 0
        while offset is not None:
            page = private.call_tool("career_read_source", {"source_id": "big", "offset": offset, "max_chars": 1024})
            chunks.append(page["raw_text"])
            offset = page["next_offset"]
        self.assertEqual("".join(chunks), text)
        updated = private.call_tool("career_link_sources", {"episode_id": "story", "source_ids": ["big", "big"]})
        self.assertEqual(updated["source_refs"], ["basis", "big"])
        self.assertEqual(updated["shared_credit_l1"], "Partnered with Operations.")
        for tier in ("L2", "L3"):
            public = CareerMCPServer(self.db, tier=tier)
            self.addCleanup(public.close)
            self.assertFalse({"career_review_source", "career_next_round", "career_link_sources"} &
                             {t["name"] for t in public.tools()})
            with self.assertRaises(ValueError):
                public.call_tool("career_next_round", {})

    def test_stall_detection_and_interrupted_read_are_durable(self):
        self.ready_story()
        item = self.v.ingest_source(title="Notes", raw_text="Workshop. Later decision.")
        first = self.v.next_round()
        same = self.v.next_round(previous_checkpoint=first["checkpoint"])
        self.assertTrue(same["stalled"])
        self.assertFalse(same["ready_to_stop"])
        page = self.v.get_source(item["id"], max_chars=10)
        self.v.review_source(item["id"], page["content_sha256"], next_offset=page["next_offset"])
        with CareerVault(self.db) as resumed:
            new = resumed.next_round(previous_checkpoint=first["checkpoint"])
            self.assertFalse(new["stalled"])
            self.assertFalse(new["ready_to_stop"])
            target = new["deeper_sources"][0]
            rest = resumed.get_source(target["source_id"], offset=target["offset"])
            self.assertEqual(rest["raw_text"], "Later decision.")
            resumed.review_source(item["id"], page["content_sha256"], reason="Duplicate discussion")
            self.assertTrue(resumed.next_round()["ready_to_stop"])

    def test_distinct_event_locators_survive_duplicate_text_and_replay(self):
        records = [
            self.v.ingest_source(title="Update", raw_text="Shipped.", channel="slack", locator=locator)
            for locator in ("channel/a", "channel/b", "channel/b")
        ]
        self.assertNotEqual(records[0]["id"], records[1]["id"])
        self.assertEqual(records[1]["id"], records[2]["id"])
        self.assertTrue(records[2]["deduplicated"])
        self.assertEqual(self.v.get_status()["counts"]["sources"], 2)

    def test_more_than_ten_passes_follow_pages_and_finish_only_after_review(self):
        self.ready_story()
        self.v.upsert_channel_scan(channel="slack", status="declared")
        checkpoint = None
        reviewed = set()
        for i in range(12):
            plan = self.v.next_round(limit=1, previous_checkpoint=checkpoint)
            self.assertEqual(plan["next_round"], "wider")
            self.assertFalse(plan["stalled"])
            year = plan["wider_targets"][0]["window"]
            self.assertEqual(year, str(2021 + i // 4))
            last_page = i % 4 == 3
            source = self.v.ingest_source(title=f"Booking {i}", raw_text=f"Room {i} reserved", channel="slack")
            self.v.upsert_channel_scan(
                channel="slack", window=year, window_state="exhausted" if last_page else "more",
                resume="" if last_page else f"page {i % 4 + 2}", queries_run=[f"workshop {year}"],
                status="scanned" if i == 11 else "scanning",
            )
            review = self.v.next_round(limit=1, previous_checkpoint=plan["checkpoint"])
            self.assertEqual(review["next_round"], "deeper")
            self.assertFalse(review["ready_to_stop"])
            self.assertFalse(review["stalled"])
            sid = review["deeper_sources"][0]["source_id"]
            self.assertEqual(sid, source["id"])
            self.v.review_source(sid, source["content_sha256"], reason="Room reservation only")
            reviewed.add(sid)
            checkpoint = review["checkpoint"]
        self.assertEqual(len(reviewed), 12)
        self.assertTrue(self.v.next_round()["ready_to_stop"])
        self.assertEqual(self.v.get_status()["counts"]["sources"], 13)

    def test_stale_or_unanchored_claim_does_not_close_depth_gap(self):
        self.ready_story()
        self.v.ingest_source(source_id="basis", title="Correction", raw_text="Time unknown.")
        self.v.upsert_claim(episode_id="story", statement="Another claim, no quote.")
        self.assertIn("anchored_claims", self.v.next_round()["deeper_stories"][0]["missing"])

    def test_read_only_and_migration_from_existing_vault(self):
        self.ready_story()
        self.v.conn.executescript("DROP TABLE source_reviews; DROP TABLE scan_windows; DROP INDEX sources_by_hash;")
        with CareerVault(self.db, readonly=True) as old:
            self.assertTrue(old.next_round()["ready_to_stop"])
        with CareerVault(self.db) as upgraded:
            self.assertTrue(upgraded.next_round()["ready_to_stop"])
            self.assertIn("sources_by_hash", {row["name"] for row in upgraded.conn.execute("PRAGMA index_list(sources)")})
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(career.main(["channels", "set", str(self.db), "--channel", "gmail",
                                          "--window", "2021", "--window-state", "more", "--resume", "page 2"]), 0)
        self.assertEqual(json.loads(out.getvalue())["windows"][0]["resume"], "page 2")

    def test_slack_cross_day_thread_and_short_reply(self):
        folder = self.root / "slack" / "launch"
        folder.mkdir(parents=True)
        for index, item in enumerate([
            {"ts": "1700000000", "user": "Alex", "text": "What happened with the rollback?"},
            {"ts": "1700100000", "thread_ts": "1700000000", "user": "Maya", "text": "Resolved."},
            {"ts": "1700200000", "user": "Maya", "text": "Shipped."},
        ]):
            (folder / f"{index}.json").write_text(json.dumps([item]), encoding="utf-8")
        result = import_slack(self.v, folder.parent, author_filter="Maya")
        self.assertEqual(result["count"], 2)
        self.assertIn("Alex: What happened", self.v.get_source(result["items"][0]["id"])["raw_text"])

    def test_git_reads_past_100_and_reports_explicit_limits(self):
        repo = self.root / "work"
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        commits = "".join(
            f"commit refs/heads/main\ncommitter Maya <maya@example.com> {1700000000+i} +0000\ndata {len(msg)}\n{msg}\n"
            for i in range(103) for msg in [f"Update {i}"]
        )
        subprocess.run(["git", "-C", str(repo), "fast-import", "--quiet"], input=commits.encode(), check=True)
        subprocess.run(["git", "-C", str(repo), "symbolic-ref", "HEAD", "refs/heads/main"], check=True)
        limited = import_github(self.v, repo, max_commits=100)
        self.assertTrue(limited["has_more"])
        full = import_github(self.v, repo)
        self.assertEqual(full["count"], 103)
        self.assertFalse(full["has_more"])
        self.assertEqual(self.v.get_status()["counts"]["sources"], 103)
