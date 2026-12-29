"""A private reading can get narrower when duplicate or contrary accounts turn up."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path

from . import career
from .db import CareerVault
from .exporters import export_vault
from .mcp_server import CareerMCPServer
from .reflection import ReviewConflict, answer_question, propose_pattern, work_evidence, work_profile
from .work_evidence import assess


class WorkEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "review.sqlite"
        self.v = CareerVault(self.path)
        self.addCleanup(self.v.close)
        self.v.init()
        self.rows = []
        for n, (sid, setting) in enumerate(zip("abcd", ["Delivery", "Risk", "Training", "Delivery"])):
            self.source(sid, event_date=f"202{n}-02-01")
            self.rows.append(dict(event=f"change-{sid}", setting=setting, kind="support",
                                  summary=f"A different team used {sid}.",
                                  action=dict(source_id=sid, quote=f"Wrote {sid}."),
                                  later=dict(source_id=sid, quote=f"Reused {sid}.", kind="response")))

    def source(self, sid, words="", **kwargs):
        return self.v.ingest_source(source_id=sid, title=sid,
                                    raw_text=words or f"🗂 Wrote {sid}. Reused {sid}. Back. Back.", **kwargs)

    def item(self, topic="pattern"):
        return work_profile(self.v, topic)["items"][0]

    def args(self, rows=None, scope="pattern", topic="pattern"):
        rows = deepcopy(self.rows[:3] if rows is None else rows)
        refs = {k: list(dict.fromkeys(r[p]["source_id"] for r in rows if r["kind"] == k
                                      for p in ("action", "later") if p in r)) for k in ("support", "challenge")}
        return dict(topic=topic, revision=self.item(topic)["revision"], observation="Private hypothesis.",
                    boundary="Only across the teams that tried it.", question="Which part was yours?",
                    source_refs=refs["support"], counter_refs=refs["challenge"],
                    comparison=dict(scope=scope, alternative="Other teams had the same deadline.",
                                    search="Read the archived revisions too.", cases=rows))

    def test_check_exposes_spans_in_codepoints_and_can_be_repeated(self):
        before = self.v.next_round()["checkpoint"]
        self.rows[1]["later"]["kind"] = "record"
        self.rows[2].pop("later")
        self.rows[3]["kind"] = "challenge"
        item = propose_pattern(self.v, **self.args(self.rows))
        self.assertEqual(item["checks"], dict(scope="pattern", support=3, challenges=1, settings=3,
            followed_through=2, months=["2020-02", "2021-02", "2022-02"], survives_removal=True))
        passage = item["draft"]["comparison"]["cases"][0]["action"]
        self.assertNotIn("quote", passage)
        s = self.v.get_source(passage["source_id"])
        self.assertEqual(s["raw_text"][passage["start"]:passage["end"]], "Wrote a.")
        self.assertEqual(passage["content_sha256"], s["content_sha256"])
        self.assertEqual(propose_pattern(self.v, **self.args(self.rows)), item)
        self.assertEqual(self.v.next_round()["checkpoint"], before)
        self.assertEqual(list(self.v.source_inventory(pending_only=True)), list(self.v.source_inventory()))

    def test_remove_any_one_case_without_relying_on_the_challenge_or_self(self):
        for rows in [self.rows[:2], self.rows[:2] + [self.rows[3]]]:
            with self.assertRaisesRegex(ValueError, "Removing any"):
                propose_pattern(self.v, **self.args(rows))
        self.rows[2]["setting"] = "  RISK "
        self.assertTrue(propose_pattern(self.v, **self.args(self.rows))["checks"]["survives_removal"])
        self.rows[0]["later"]["kind"] = "self"
        self.rows[1]["later"]["kind"] = "self"
        self.rows[2].pop("later")
        with self.assertRaisesRegex(ValueError, "Removing any"):
            propose_pattern(self.v, **self.args(self.rows))
        narrower = propose_pattern(self.v, **self.args(self.rows, "comparison"))
        self.assertFalse(narrower["checks"]["survives_removal"])
        self.assertEqual(narrower["checks"]["followed_through"], 1)
        self.rows[2]["kind"] = "challenge"
        self.rows[0]["later"]["kind"] = "record"
        with self.assertRaisesRegex(ValueError, "Removing any"):
            propose_pattern(self.v, **self.args(self.rows))
        args = self.args()
        del args["comparison"]
        self.assertEqual(propose_pattern(self.v, **args)["checks"]["scope"], "example")

    def test_no_laundering_one_origin_into_many_cases(self):
        for first, second in [
            (dict(url="https://space.slack.com/archives/C11/p1700100000000001"),
             dict(url="https://space.slack.com/archives/C11/p1788332?thread_ts=1700100000.000001&cid=C11")),
            (dict(url="https://docs.google.com/document/d/example/edit?tab=t.1"),
             dict(url="https://docs.google.com/document/u/1/d/example/view#heading=h.x")),
            (dict(url="https://github.com/Sample/Example/pull/15/files"),
             dict(locator="https://github.com/sample/example/pull/15#issuecomment-123")),
            (dict(metadata={"event_id": "Stage one"}), dict(metadata={"event_id": "  STAGE  one"})),
            (dict(locator="minutes-1"), dict(locator="minutes-1")),
        ]:
            with self.subTest(second=second):
                self.source("a", **first)
                self.source("b", **second)
                with self.assertRaisesRegex(ValueError, "share an event"):
                    propose_pattern(self.v, **self.args())
        self.source("a")
        self.source("b")
        self.rows[1]["event"] = "  Change-A  "
        with self.assertRaisesRegex(ValueError, "share an event"):
            propose_pattern(self.v, **self.args())
        self.rows[1]["event"] = "changed"
        self.source("copy", self.v.get_source("a")["raw_text"])
        self.rows[1]["later"] = dict(source_id="copy", quote="Reused a.", kind="response")
        with self.assertRaisesRegex(ValueError, "share an event"):
            propose_pattern(self.v, **self.args())
        self.assertFalse(self.item()["draft"])

    def test_separate_events_can_depend_on_one_reviewer_or_project(self):
        self.rows[0]["groups"] = ["reviewer-A", "Launch X", "launch x"]
        self.rows[1]["groups"] = ["  reviewer-a  "]
        self.rows[2]["groups"] = ["Launch   X"]
        with self.assertRaisesRegex(ValueError, "shared group"):
            propose_pattern(self.v, **self.args())
        comparison = propose_pattern(self.v, **self.args(scope="comparison"))
        self.assertFalse(comparison["checks"]["survives_removal"])
        self.assertEqual(comparison["checks"]["shared_groups"]["launch x"],
                         {"support": 2, "challenges": 0, "remaining": {"settings": 1, "followed_through": 1}})
        self.rows[1]["kind"] = "challenge"
        self.rows[2]["groups"] = ["reviewer-a"]
        self.rows[3]["setting"] = "Support"
        args = self.args(self.rows, "comparison")
        check = propose_pattern(self.v, **args)["checks"]["shared_groups"]["reviewer-a"]
        self.assertEqual((check["support"], check["challenges"]), (2, 1))
        self.rows[2].pop("groups")
        item = propose_pattern(self.v, **self.args(self.rows))
        self.assertTrue(item["checks"]["survives_removal"])
        self.assertEqual(work_evidence(self.v, "pattern")["checks"], item["checks"])
        for bad in [True, "x", [""], [None], ["x"] * 7, ["a" * 81]]:
            self.rows[0]["groups"] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                propose_pattern(self.v, **self.args(self.rows))

    def test_remove_the_project_and_reviewer_in_one_pass(self):
        self.rows[0]["groups"] = ["reviewer A", "project"]
        self.rows[1]["groups"] = ["Reviewer A"]
        self.rows[2]["groups"] = ["project"]
        self.rows[3]["setting"] = "Support"
        with self.assertRaisesRegex(ValueError, "shared groups together"):
            propose_pattern(self.v, **self.args(self.rows))
        item = propose_pattern(self.v, **self.args(self.rows, scope="comparison"))
        check = item["checks"]
        self.assertTrue(all(g["remaining"]["settings"] == 2 for g in check["shared_groups"].values()))
        self.assertFalse(check["survives_removal"])
        self.assertEqual(check["combined_removal"], {"change-a": {
            "removed": 3, "remaining": {"settings": 1, "followed_through": 1}}})
        legacy = dict(item["draft"]["comparison"], scope="pattern")
        self.assertEqual(assess(legacy)["scope"], "comparison")
        self.assertEqual(legacy["scope"], "pattern")

    def test_one_large_example_has_scope_but_is_not_repetition(self):
        single = self.rows[:1]
        for basis in ["documented", "estimate"]:
            single[0]["extent"] = dict(source_id="a", quote="Reused a.", text="One division", basis=basis)
            item = propose_pattern(self.v, **self.args(single, "example"))
            self.assertEqual(item["checks"]["scope"], "example")
            self.assertFalse(item["checks"]["survives_removal"])
            self.assertEqual(item["checks"]["support"], 1)
            self.assertEqual(item["checks"]["followed_through"], 1)
            case = item["draft"]["comparison"]["cases"][0]
            self.assertNotIn("quote", case["extent"])
            self.assertEqual(case["extent"]["basis"], basis)
            self.assertEqual(case["extent"]["start"], case["later"]["start"])
        with self.assertRaisesRegex(ValueError, "one event"):
            propose_pattern(self.v, **self.args(self.rows, "example"))
        for changes in ({"quote":"absent"}, {"basis":"fact"}, {"text":""}, {"source_id":"b"},
                        {"score": 1}, {"text":"x"*201}):
            args = self.args(single, "example")
            args["comparison"]["cases"][0]["extent"].update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                propose_pattern(self.v, **args)
        single[0]["extent"].update(source_id="b", quote="Reused b.")
        with self.assertRaisesRegex(ValueError, "share an event"):
            propose_pattern(self.v, **self.args())

    def test_other_topics_can_depend_on_the_same_project_without_reusing_a_story(self):
        first, second = deepcopy(self.rows[:2]), deepcopy(self.rows[2:])
        first[0]["groups"] = ["pilot", "reader"]
        second[0]["groups"] = [" Pilot ", "different"]
        second[1].update(kind="challenge", groups=["PILOT"])
        propose_pattern(self.v, **self.args(first, "comparison", "origins"))
        propose_pattern(self.v, **self.args(second, "comparison", "decisions"))
        with CareerVault(self.path, readonly=True) as v:
            for filtered in (False, True):
                page = work_evidence(v, "origins", unlinked=filtered, query="absent")
                self.assertEqual(page["groups_in_other_topics"], {"pilot": {"decisions": ["change-c", "change-d"]}})
                self.assertFalse(page["shared_events"] or page["shared_citations"] or page["leads"])
            self.assertEqual(work_evidence(v, "decisions")["groups_in_other_topics"],
                             {"pilot": {"origins": ["change-a"]}})
            self.assertEqual(work_evidence(v, "follow-up")["groups_in_other_topics"], {})

    def test_look_beyond_every_story_and_review_including_direct_copies(self):
        self.source("story", url="https://docs.google.com/document/d/one/edit")
        self.v.upsert_episode(title="Another job", summary_l1="A story", source_refs=["story"])
        self.source("other-cut", "More on this.", url="https://docs.google.com/document/d/one/view")
        self.source("same", self.v.get_source("a")["raw_text"])
        self.source("same-incident", "Another version.", metadata={"event_id": " Change-A "})
        self.source("outside", "More examples.")
        self.source("outside-two", "More decisions.")
        propose_pattern(self.v, **self.args())
        with CareerVault(self.path, readonly=True) as v:
            page = work_evidence(v, "decisions", query="More", unlinked=True, limit=1)
            self.assertEqual(page["excluded_elsewhere"], 1)
            self.assertEqual(page["next_offset"], 1)
            page2 = work_evidence(v, "decisions", query="More", unlinked=True, offset=1)
            self.assertEqual({r["id"] for r in page["leads"] + page2["leads"]}, {"outside", "outside-two"})
            self.assertEqual({r["id"] for r in work_evidence(v, "feedback", unlinked=True)["leads"]},
                             {"d", "outside", "outside-two"})
            self.assertEqual(work_evidence(v, "decisions")["uncited"], 10)
            self.assertNotIn("same-incident", {r["id"] for r in work_evidence(v, "pattern", unlinked=True)["leads"]})
            with self.assertRaises(ValueError):
                work_evidence(v, "decisions", unlinked=1)

    def test_broad_settings_but_both_observed_results_depend_on_one_team(self):
        self.rows[0]["groups"] = self.rows[1]["groups"] = ["team"]
        self.rows[2]["later"]["kind"] = "self"
        self.rows[3].pop("later")
        with self.assertRaisesRegex(ValueError, "shared group"):
            propose_pattern(self.v, **self.args(self.rows))
        self.rows[2]["later"]["kind"] = "record"
        self.assertTrue(propose_pattern(self.v, **self.args(self.rows))["checks"]["survives_removal"])

    def test_long_career_includes_old_recent_and_undated_on_the_first_page(self):
        for year in range(1985, 2020):
            self.source(str(year), event_date=f"{year}-03-01")
        self.source("undated")
        page = work_evidence(self.v, "feedback", limit=3)
        self.assertEqual({r["id"] for r in page["leads"]}, {"1985", "d", "undated"})
        rest = work_evidence(self.v, "feedback", offset=page["next_offset"], limit=100)
        self.assertEqual(page["leads"] + rest["leads"], work_evidence(self.v, "feedback", limit=100)["leads"])
        with self.assertRaises(ValueError):
            work_evidence(self.v, None)

    def test_ambiguous_missing_mislabelled_overlapping_and_misplaced_passages(self):
        self.source("copy", self.v.get_source("a")["raw_text"])
        for later in [
            {"quote": "Back."}, {"quote": "wrong quote"}, {"kind": "guess"},
            {"quote": "Wrote a."}, {"quote": "a. Reused a."}, {"source_id": "absent"},
            {"source_id": "copy", "quote": "Wrote a. Reused"}, {"extra": "guess"},
            {"quote": " "}, {"quote": 3}, {"quote": "x"*601}
        ]:
            with self.subTest(fields=list(later)), self.assertRaises(ValueError):
                rows = deepcopy(self.rows[:3])
                rows[0]["later"].update(later)
                propose_pattern(self.v, **self.args(rows))
        bad = self.args()
        bad["comparison"]["cases"][0]["kind"] = "challenge"
        with self.assertRaisesRegex(ValueError, "counter_refs"):
            propose_pattern(self.v, **bad)
        for field, value in [("search", ""), ("alternative", "  "), ("scope", "strong"),
                             ("cases", self.rows[:1]), ("cases", None), ("score", 1)]:
            bad = self.args()
            bad["comparison"][field] = value
            with self.assertRaises(ValueError):
                propose_pattern(self.v, **bad)
        self.assertFalse(self.item()["draft"])

    def test_migrated_platform_labels_are_not_event_ids_but_original_links_still_count(self):
        def excerpt(sid, doc):
            self.source(sid, f"Wrote {sid}. Reused {sid}.\n\nhttps://docs.google.com/document/d/{doc}/edit",
                        locator="Drive", metadata={"v1_kind": "source_excerpt"})
        excerpt("a", "first")
        excerpt("b", "second")
        self.assertTrue(propose_pattern(self.v, **self.args())["checks"]["survives_removal"])
        excerpt("b", "first")
        with self.assertRaisesRegex(ValueError, "share an event"):
            propose_pattern(self.v, **self.args())

    def test_first_reads_vary_by_topic_without_wording_bias(self):
        for period in range(4):
            for channel in ("email", "slack", "calendar", "github", "doc"):
                self.source(f"s{period}-{channel}", channel=channel, event_date=f"201{period}-03-01")
        def draw(topic):
            return [r["id"] for r in work_evidence(self.v, topic, limit=4)["leads"]]
        pages = [draw(topic) for topic in ("origins", "feedback", "handoff", "communication", "tradeoffs")]
        self.assertGreater(len({i for page in pages for i in page}), 4)
        self.source(pages[0][0], "Changed the wording entirely.", event_date="2010-03-01",
                    channel=pages[0][0].split("-")[1])
        self.assertEqual(draw("origins"), pages[0])

    def test_changed_origin_or_removed_text_reopens_topic_and_keeps_correction(self):
        current = propose_pattern(self.v, **self.args())
        prior = answer_question(self.v, topic="pattern", revision=current["revision"],
                                position="partly", text="I had help.")
        self.source("a", event_date="2020-02-01", metadata={"event_id": "actually one project"})
        now = self.item()
        self.assertEqual(now["checks"]["scope"], "stale")
        self.assertEqual(now["changed_refs"], ["a"])
        self.assertEqual(now["answer"]["text"], "I had help.")
        with self.assertRaises(ReviewConflict):
            answer_question(self.v, topic="pattern", revision=prior["revision"], position="fits")
        self.v.conn.execute("DELETE FROM sources WHERE id='a'")
        self.assertNotEqual(now["revision"], self.item()["revision"])
        self.assertEqual(self.item()["checks"]["scope"], "stale")

    def test_page_over_entire_inventory_including_background_duplicates_and_multiple_chunks(self):
        propose_pattern(self.v, **self.args())
        propose_pattern(self.v, **self.args(topic="communication"))
        self.source("copy", self.v.get_source("a")["raw_text"])
        for y in range(4):
            for channel in ("email", "slack", "github"):
                self.source(f"{channel}{y}", f"Annual review {channel} {y}. " * 230,
                            channel=channel, event_date=f"202{y}-08-11")
        row = self.v.get_source("email0")
        self.v.review_source(row["id"], row["content_sha256"], reason="Background.")
        with CareerVault(self.path, readonly=True) as v:
            start = work_evidence(v, "pattern", limit=5)
            self.assertEqual(len({r["event_date"][:4] for r in start["leads"]}), 5)
            self.assertGreaterEqual(len({r["channel"] for r in start["leads"]}), 3)
            self.assertEqual(start["shared_events"]["change-a"], ["communication"])
            self.assertEqual(start["shared_citations"]["a"], ["communication"])
            self.assertEqual((start["cited"], start["uncited"]), (3, 14))
            self.assertTrue(next(r for r in start["leads"] if r["id"] == "copy")["same_text_as_citation"])
            page, out = start, []
            while True:
                out.extend(page["leads"])
                if page["next_offset"] is None:
                    break
                page = work_evidence(v, "pattern", limit=3, offset=page["next_offset"])
            self.assertEqual(out, work_evidence(v, "pattern", limit=100)["leads"])
            self.assertEqual(len({r["id"] for r in out}), 14)
            self.assertIn("email0", [r["id"] for r in out])
            selected = work_evidence(v, "pattern", query="annual review", limit=100)
            self.assertEqual(len(selected["leads"]), 12)
            self.assertEqual(selected["uncited"], sum(r["uncited"] for r in selected["by_year_channel"]))
            self.assertFalse(work_evidence(v, "pattern", query="absent")["leads"])
            self.assertFalse(work_evidence(v, "pattern", offset=50)["leads"])
            for opts in (dict(offset=-1), dict(limit=True), dict(limit=101), dict(query=None), dict(query="x"*501)):
                with self.assertRaises(ValueError):
                    work_evidence(v, "pattern", **opts)
            with self.assertRaises(ValueError):
                work_evidence(v, "unknown")

    def test_cli_mcp_parity_and_privacy(self):
        client = CareerMCPServer(self.path, tier="L1", read_write=True)
        self.addCleanup(client.close)
        self.assertIn("career_work_evidence", {t["name"] for t in client.tools()})
        item = client.call_tool("career_propose_pattern", self.args())
        answer_question(self.v, topic="pattern", revision=item["revision"], position="partly", text="Private answer.")
        result = client.call_tool("career_work_evidence", {"topic":"pattern", "limit":2})
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(career.main(["work-evidence", str(self.path), "--topic", "pattern", "--limit", "2"]), 0)
        self.assertEqual(json.loads(out.getvalue()), result)
        self.assertNotIn("Private answer", out.getvalue())
        self.assertNotIn("Other teams had the same deadline", out.getvalue())
        fresh = client.call_tool("career_work_evidence", {"topic": "feedback", "unlinked": True})
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(career.main(["work-evidence", str(self.path), "--topic", "feedback", "--unlinked"]), 0)
        self.assertEqual(json.loads(out.getvalue()), fresh)
        self.assertEqual(fresh["excluded_elsewhere"], 3)
        self.assertEqual([r["id"] for r in fresh["leads"]], ["d"])
        for tier in ("L2","L3"):
            share = CareerMCPServer(self.path, tier=tier)
            self.addCleanup(share.close)
            self.assertNotIn("career_work_evidence", {t["name"] for t in share.tools()})
            with self.assertRaises(ValueError):
                share.call_tool("career_work_evidence", {"topic": "pattern"})
            for fmt in ("json", "agent_json", "agent_pack", "resume", "forwardable", "html"):
                public = export_vault(self.v, tier=tier, fmt=fmt)["content"]
                self.assertNotIn("Other teams had the same deadline", public)
                self.assertNotIn("Private answer", public)
