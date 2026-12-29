"""The interview belongs to the person. These fixtures contain fictional evidence only."""
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from . import career
from .db import CareerVault
from .exporters import export_vault
from .importers import import_v1
from .mcp_server import CareerMCPServer
from .reflection import QUESTIONS, answer_question, propose_pattern, work_profile
from .server import StudioApp


class WorkReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "private.sqlite"
        self.v = CareerVault(self.path)
        self.addCleanup(self.v.close)
        self.v.init()

    def evidence(self):
        for sid, words in [("meeting", "Who owns the rollout?"), ("repeat", "Who owns the rollout?"),
                           ("follow", "We tried the spreadsheet."), ("later", "We went back to email.")]:
            self.v.ingest_source(source_id=sid, title=sid, raw_text=words)
        self.v.upsert_episode(episode_id="pilot", title="Delivery pilot", summary_l1="Tried a sheet.",
                              source_refs=["meeting", "follow"])

    def item(self, key="handoff"):
        return work_profile(self.v, key)["items"][0]

    def draft(self, topic="handoff", **changes):
        defaults = dict(topic=topic, revision=self.item(topic)["revision"],
                        observation="Private observation about the handover.", boundary="The team went back to email.",
                        question="What did you change for the next team?", source_refs=["meeting", "follow"],
                        counter_refs=["later"], episode_ids=["pilot"])
        return propose_pattern(self.v, **{**defaults, **changes})

    def test_interview_works_without_an_assistant_and_does_not_affect_collection(self):
        before = self.v.next_round()
        profile = work_profile(self.v)
        self.assertEqual(profile["next_topic"], "origins")
        self.assertEqual(len(profile["items"]), 9)
        self.assertTrue(all(not i["draft"] and i["question"].endswith("?") for i in profile["items"]))
        for i in profile["items"]:
            answer_question(self.v, topic=i["topic"], revision=i["revision"], position="own", text="A private note.")
        self.assertIsNone(work_profile(self.v)["next_topic"])
        self.assertIsNone(work_profile(self.v)["next_question"])
        self.assertEqual(self.v.next_round()["checkpoint"], before["checkpoint"])
        self.assertFalse(self.v.list_episodes())
        with CareerVault(self.path, readonly=True) as read:
            self.assertEqual(work_profile(read, "feedback")["items"][0]["answer"]["text"], "A private note.")
        item = self.item()
        answer_question(self.v, topic="handoff", revision=item["revision"], position="clear")
        self.assertFalse(self.item()["answer"])

    def test_sample_cannot_overwrite_a_person_who_started_with_the_interview(self):
        item = self.item()
        response = answer_question(self.v, topic="handoff", revision=item["revision"],
                                   position="own", text="I took the first shift.")
        with self.assertRaisesRegex(ValueError, "private work review"):
            self.v.seed_demo_vault()
        self.assertEqual(self.v.list_episodes(), [])
        self.assertEqual(response, self.item())

    def test_revising_a_draft_cannot_silently_reconfirm_it(self):
        self.evidence()
        first = self.draft()
        self.assertEqual(first, self.draft())
        self.assertEqual(work_profile(self.v)["next_question"], first["draft"]["question"])
        own = answer_question(self.v, topic="handoff", revision=first["revision"],
                              position="disagree", text="It was a temporary rota.")
        self.assertFalse(own["revised"])
        with self.assertRaisesRegex(ValueError, "changed"):
            self.draft(revision=first["revision"])
        new = self.draft(observation="The rota was temporary.")
        self.assertTrue(new["revised"])
        self.assertEqual(own["answer"], new["answer"])
        self.assertEqual(work_profile(self.v)["next_topic"], "handoff")
        with self.assertRaisesRegex(ValueError, "changed"):
            answer_question(self.v, topic="handoff", revision=own["revision"], position="fits")
        self.assertEqual(new, self.item())

    def test_changed_removed_and_replaced_evidence(self):
        self.evidence()
        first = self.draft()
        self.v.ingest_source(source_id="later", title="Newer note", raw_text="The pilot lasted a month.")
        changed = self.item()
        self.assertEqual(changed["changed_refs"], ["later"])
        self.assertNotEqual(first["revision"], changed["revision"])
        self.assertIsNone(work_profile(self.v)["next_question"])
        with self.assertRaisesRegex(ValueError, "current draft"):
            answer_question(self.v, topic="handoff", revision=changed["revision"], position="fits")
        self.v.ingest_source(source_id="later", title="Correction", raw_text="It lasted a week.")
        self.assertNotEqual(self.item()["revision"], changed["revision"])
        self.assertFalse(self.draft(boundary="The trial lasted a week.")["changed_refs"])
        self.v.upsert_episode(episode_id="pilot", title="Delivery pilot", summary_l1="Stopped after one week.")
        self.assertEqual(self.item()["changed_refs"], ["pilot"])
        self.v.delete_source("meeting")
        self.v.delete_episode("pilot")
        self.assertEqual(set(self.item()["changed_refs"]), {"pilot", "meeting"})

    def test_requires_real_ids_and_distinct_text_for_a_general_pattern(self):
        self.evidence()
        for values in [{"source_refs": []}, {"source_refs": "meeting"}, {"source_refs": ["unknown"]},
                       {"source_refs": ["later"]}, {"counter_refs": [1]}, {"episode_ids": ["missing"]},
                       {"boundary": " "}, {"question": " "}, {"observation": "x" * 2001},
                       {"topic": "pattern", "source_refs": ["meeting", "meeting", "repeat"]}]:
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.draft(**values)
        self.assertFalse(self.item()["draft"])
        self.assertTrue(self.draft("pattern")["draft"])
        with self.assertRaises(ValueError):
            work_profile(self.v, "bogus")

    def test_studio_auth_and_concurrent_answers(self):
        app = StudioApp(self.path)
        self.addCleanup(app.close)
        resp = json.loads(app.dispatch("GET", "/api/state")[2])
        item = resp["work_profile"]["items"][1]
        row = {"topic": item["topic"], "revision": item["revision"], "position": "own", "text": "My answer."}

        def post(body, auth=True):
            return app.dispatch("POST", "/api/work-answer", {"X-Career-Token": app.token} if auth else {},
                                json.dumps(body).encode())

        self.assertEqual(post(row, False)[0], 403)
        for bad in ({"text": ""}, {"text": "x" * 4001}, {"text": None}, {"position": "agree"},
                    {"position": "fits"}, {"position": "clear"}, {"draft": "pretend"}, {"topic": "other"}):
            self.assertEqual(post({**row, **bad})[0], 400)
        self.assertEqual(post(row)[0], 200)
        self.assertEqual(post({**row, "text": "A second tab."})[0], 409)
        self.assertEqual(self.item(item["topic"])["answer"]["text"], "My answer.")
        self.assertFalse(self.v.get_person()["overview_l1"])
        self.assertNotIn("My answer.", str([tuple(r) for r in self.v.conn.execute("SELECT * FROM activity_log")]))

    def test_private_interface_and_safe_exports(self):
        self.v.seed_demo_vault()
        private = CareerMCPServer(self.path, tier="L1", read_write=True)
        self.addCleanup(private.close)
        self.assertIn("career_propose_pattern", [t["name"] for t in private.tools()])
        item = private.call_tool("career_work_profile", {"topic": "pattern"})["items"][0]
        revised = private.call_tool("career_propose_pattern", {
            "topic": "pattern", "revision": item["revision"], "observation": "A private reading.", "boundary": "A limit.",
            "question": "What made it harder?", "source_refs": item["draft"]["source_refs"]})
        self.assertFalse(revised["answer"])
        answer_question(self.v, topic="pattern", revision=revised["revision"], position="partly", text="My correction.")
        with self.assertRaises(ValueError):
            private.call_tool("career_answer_question", {})
        self.assertNotIn("My correction.", json.dumps(private.call_tool("career_next_round", {})))
        for tier in ("L2", "L3"):
            share = CareerMCPServer(self.path, tier=tier)
            self.addCleanup(share.close)
            for tool in ("career_work_profile", "career_propose_pattern"):
                self.assertNotIn(tool, [t["name"] for t in share.tools()])
                with self.assertRaises(ValueError):
                    share.call_tool(tool, {})
            texts = [json.dumps(share.call_tool("career_overview", {}))]
            for fmt in ("json", "agent_json", "agent_pack", "resume", "forwardable", "html"):
                texts.append(export_vault(self.v, tier=tier, fmt=fmt)["content"])
            for raw in texts:
                self.assertNotIn("My correction.", raw)
                self.assertNotIn("A private reading.", raw)

    def test_v1_import_only_matches_private_reading_once(self):
        file = self.path.with_suffix(".html")
        packet = {"schema": "career-context/v1", "sources": [{"id": "s", "content": "Handoff notes."}],
                  "accounts": [{"id": "a", "title": "Pilot", "sourceRefs": ["s"]}],
                  "presentation": {"briefs": {"contextSha256": "a" * 64},
                                   "timelineReading": {"years": {"2022": {"title": "Earlier work"}}}}}
        reading = {"schema": "career-reading/v1", "contextSha256": "a" * 64, "audience": "private", "stories": [],
                   "workingPortrait": {"audience": "private", "reviewed": "2024-06-01", "synthesis": "Earlier view."},
                   "howIWork": [{"text": "Private example.", "accountIds": ["a", "no"], "sourceRefs": ["s", "no"]}]}

        def migrate(**fields):
            file.write_text(f'<script id="career-context-data">{json.dumps(packet)}</script>'
                            f'<script id="career-reading-data">{json.dumps({**reading, **fields})}</script>', encoding="utf-8")
            return import_v1(self.v, file)["work_readings_imported"]

        self.assertEqual(migrate(audience="public"), 0)
        self.assertEqual(migrate(workingPortrait={"audience": "public"}), 0)
        self.assertEqual(migrate(contextSha256="b" * 64), 0)
        self.assertEqual(migrate(), 1)
        item = self.item()
        answer = answer_question(self.v, topic="handoff", revision=item["revision"], position="own", text="My version.")
        self.assertEqual(migrate(), 0)
        self.assertEqual(answer, self.item())
        self.assertNotIn("Private example.", str(self.v.list_narratives()))
        profile = work_profile(self.v)
        self.assertEqual(len(profile["earlier_readings"]), 1)
        entry = profile["earlier_readings"][0]
        self.assertEqual(entry["synthesis"], "Earlier view.")
        self.assertEqual(entry["notes"], [{"text": "Private example.", "episode_ids": ["a"], "source_refs": ["s"]}])
        self.assertTrue(all(not it["draft"] for it in profile["items"]))

    def test_revision_archive_cannot_become_a_studio_database(self):
        old = self.path.with_name("career.sqlite")
        conn = sqlite3.connect(old)
        try:
            conn.executescript("CREATE TABLE metadata(key TEXT, value TEXT);"
                               "CREATE TABLE revisions(id TEXT, html TEXT);"
                               "INSERT INTO revisions VALUES('one','A private page');")
        finally:
            conn.close()
        before = old.read_bytes()
        for readonly in (True, False):
            with self.assertRaisesRegex(ValueError, "revision archive"):
                CareerVault(old, readonly=readonly)
        with redirect_stderr(io.StringIO()) as error:
            self.assertEqual(career.main(["setup", str(old)]), 1)
        self.assertIn("revision archive", error.getvalue())
        self.assertEqual(old.read_bytes(), before)

    def test_explicit_roles_appear_in_the_same_timeline_as_the_story(self):
        packet = {"schema": "career-context/v1", "accounts": [{"id": "one", "title": "Opening"}],
                  "presentation": {"experienceRoles": [
                      {"id": "a", "title": "Cook", "period": "April–May 2023", "accountIds": ["one"]},
                      {"id": "b", "title": "Chef", "period": "June 2023–present", "current": True}]}}
        target = self.path.with_suffix(".json")
        target.write_text(json.dumps(packet), encoding="utf-8")
        import_v1(self.v, target)
        self.assertEqual(self.v.get_episode("one")["role_id"], "a")
        self.assertEqual({r["id"]: (r["start_date"], r["end_date"]) for r in self.v.list_roles()},
                         {"a": ("2023-04", "2023-05"), "b": ("2023-06", "")})

    def test_preexisting_vault_works_read_only_and_upgrades_on_write(self):
        self.v.conn.executescript("DROP TABLE work_reflections; DROP TABLE work_readings;")
        with CareerVault(self.path, readonly=True) as reader:
            self.assertEqual(len(work_profile(reader)["items"]), len(QUESTIONS))
            self.assertFalse(reader._has_table("work_reflections"))
        with CareerVault(self.path) as writer:
            self.assertTrue(writer._has_table("work_reflections"))
            self.assertTrue(writer._has_table("work_readings"))

    def test_cli_uses_the_same_review(self):
        self.evidence()
        data = dict(topic="handoff", revision=self.item()["revision"], observation="A handoff.",
                    question="Who ran it later?", boundary="One example.", source_refs=["meeting"])
        with patch("sys.stdin", io.StringIO(json.dumps(data))), redirect_stdout(io.StringIO()):
            self.assertEqual(career.main(["propose-pattern", str(self.path)]), 0)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(career.main(["work-profile", str(self.path), "--topic", "handoff"]), 0)
        self.assertEqual(json.loads(output.getvalue())["next_question"], data["question"])


if __name__ == "__main__":
    unittest.main()
