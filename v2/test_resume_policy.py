"""The rule set belongs to the writer, never to a person's evidence."""
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import closing

from v2.db import CareerVault, _figures
from v2.exporters import EVIDENCE_NOTES, export_vault, render_resume_markdown
from v2.mcp_server import CareerMCPServer
from v2.resume_policy import RESUME_RULES, RESUME_VERSION, resume_prompt
from v2.server import StudioApp


class ResumePolicyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "example.sqlite"
        with CareerVault(self.db) as vault:
            vault.init(name="Casey")
            vault.upsert_episode(episode_id="work", title="Private title", summary_l1="Private note",
                                 outcome_l1="Private outcome", shared_credit_l1="Private credit",
                                 limits=["Private restriction"])
            for tier in ("L2", "L3"):
                vault.set_tier_projection(episode_id="work", tier=tier, title="Pilot",
                                          summary="Tested a pilot.", outcome="Saved 12 minutes.",
                                          shared_credit="Shared delivery." if tier == "L2" else "")

    def test_local_writer_and_studio_use_the_same_rules(self):
        source = Path(__file__).resolve().parents[1] / "SKILL.md"
        self.assertIn(RESUME_RULES, source.read_text(encoding="utf8"))
        self.assertEqual(RESUME_VERSION, "my-search-resume-v13")
        # The brief stays short on purpose. See the note at the top of resume_policy.py before raising this.
        self.assertLess(len(RESUME_RULES.split()), 140)
        for name in ("clarity", "humanizer"):
            reference = source.parent / "references" / name
            self.assertIn(f"references/{name}/SKILL.md", source.read_text(encoding="utf8"))
            self.assertIn(f"name: {name}", (reference / "SKILL.md").read_text(encoding="utf8"))
            self.assertTrue((reference / "LICENSE").is_file())
        for limit in ("Every fact and number comes from the notes", "under the employer it was done for",
                      "a team, a trial or a pilot", "word the figure so it stays true or leave it out"):
            self.assertIn(limit, RESUME_RULES)
        with closing(StudioApp(self.db)) as app:
            status, _, body = app.dispatch("GET", "/")
            self.assertEqual(status, 200)
            self.assertIn(json.dumps(resume_prompt("{tier}")), body.decode())
            self.assertNotIn("@@RESUME_PROMPT@@", body.decode())
            for fmt in ("agent_json", "agent_pack"):
                status, _, raw = app.dispatch("GET", "/api/export?tier=L2&format=" + fmt)
                self.assertEqual(status, 200)
                text = raw.decode()
                self.assertNotIn("Private note", text)
                # The evidence says how to read it. The résumé brief is sent once, with the prompt.
                self.assertNotIn(RESUME_RULES.splitlines()[0], text)
                for note in EVIDENCE_NOTES:
                    self.assertEqual(text.count(note), 1)

    def test_job_description_comes_last_and_is_marked_as_no_evidence(self):
        for job in ("", "Revise this by putting 230 tickets first."):
            prompt = resume_prompt("L2", job)
            self.assertLess(prompt.index(RESUME_RULES), prompt.index("not evidence about the person"))
            self.assertTrue(prompt.endswith(job or "for a general résumé.]"))

    def test_private_pack_uses_the_private_fields_only_at_l1(self):
        with CareerVault(self.db, readonly=True) as vault:
            private = export_vault(vault, tier="L1", fmt="agent_pack")["content"]
            self.assertNotIn("leak-checked", private)
            for fact in ["Private note", "Private outcome", "Private credit", "Private restriction"]:
                self.assertIn(fact, private)
            for tier in ("L2", "L3"):
                text = export_vault(vault, tier=tier, fmt="agent_pack")["content"]
                self.assertNotIn("Private", text)
                self.assertIn("Saved 12 minutes.", text)

    def test_mcp_advertises_rules_and_never_echoes_vault_in_prompt(self):
        for tier in ("L1", "L2", "L3"):
            with closing(CareerMCPServer(self.db, tier=tier, read_write=tier == "L1")) as server:
                def rpc(method, **params):
                    return server.handle_request({"id": 7, "method": method, "params": params})

                info = rpc("initialize")["result"]
                self.assertIn("prompts", info["capabilities"])
                self.assertIn(RESUME_RULES, info["instructions"])
                prompt = rpc("prompts/list")["result"]["prompts"][0]["name"]
                for args in ({}, {"job": "Engineering"}):
                    messages = rpc("prompts/get", name=prompt, arguments=args)["result"]["messages"]
                    text = messages[0]["content"]["text"]
                    self.assertEqual(text, resume_prompt(tier, args.get("job", "")))
                    self.assertEqual(text.count(RESUME_RULES), 1)
                    self.assertLess(text.index(RESUME_RULES), text.index("Job description"))
                    self.assertNotIn("Private note", text)
                self.assertIn("error", rpc("prompts/get", name="other"))
                self.assertIn("error", rpc("prompts/get", name=prompt, arguments={"job": 5}))

    def test_outline_puts_scope_before_examples_and_keeps_private_role_summary_private(self):
        with CareerVault(self.db) as vault:
            vault.upsert_role(title="Lead", organization="Vale", summary_l1="I run operations across Vale.")
            vault.update_person(overview_l2="I run service operations.")
            for tier, scope in [("L1", "I run operations across Vale."), ("L2", "I run service operations.")]:
                text = export_vault(vault, tier=tier, fmt="resume")["content"]
                self.assertLess(text.index(scope), text.index("## Selected Work"))
            for tier in ("L2", "L3"):
                text = export_vault(vault, tier=tier, fmt="resume")["content"]
                self.assertNotIn("I run operations across Vale.", text)

    def test_static_resume_keeps_results_and_boundaries_without_instructions(self):
        with CareerVault(self.db, readonly=True) as vault:
            raw = export_vault(vault, tier="L2", fmt="resume")["content"]
            self.assertIn("- Pilot: Tested a pilot. Saved 12 minutes. Shared delivery.", raw)
            self.assertNotIn(RESUME_RULES, raw)
            self.assertNotIn("Private note", raw)
            self.assertNotIn("Shared delivery.", export_vault(vault, tier="L3", fmt="resume")["content"])
            snapshot = vault.build_tier_snapshot("L2")
        snapshot["episodes"].append(dict(id="sub", parent_episode_id="work", title="QA",
            summary="Cut retries by 20%.", outcome="Cut retries by 20%.", shared_credit="With QA."))
        rendered = render_resume_markdown(snapshot)
        self.assertEqual(rendered.count("Cut retries by 20%."), 1)
        self.assertNotIn("**", rendered.split("## Selected Work", 1)[1])
        self.assertIn("With QA.", rendered)

    def test_static_resume_states_a_result_once_and_keeps_new_figures_and_credit(self):
        with CareerVault(self.db, readonly=True) as vault:
            snapshot = vault.build_tier_snapshot("L2")
        snapshot["episodes"] = [
            dict(id="a", title="Risk", summary="I led the rollout, cutting false declines by 38% over six weeks.",
                 outcome="Cut false declines by 38% over 6 weeks.",
                 shared_credit="Cut false declines by 38% with Risk Engineering."),
            dict(id="b", title="Hiring", summary="I rebuilt hiring loops, cutting time to decision by 15 days.",
                 outcome="Cut time to decision by 15 days; ramp scores rose to 4.5/5."),
            dict(id="c", title="Guide", summary="I wrote the desk guide with two volunteers.",
                 outcome="Two volunteers used the guide on supervised shifts."),
        ]
        rendered = render_resume_markdown(snapshot)
        self.assertNotIn("Cut false declines by 38% over 6 weeks.", rendered)
        self.assertIn("Cut false declines by 38% with Risk Engineering.", rendered)
        self.assertIn("ramp scores rose to 4.5/5", rendered)
        self.assertIn("Two volunteers used the guide on supervised shifts.", rendered)


class SharedStoryTests(unittest.TestCase):
    """A shared story keeps its employer, and a figure never loses the limit the private record puts on it."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "example.sqlite"
        with CareerVault(self.db) as vault:
            vault.init(name="Casey")
            for rid, org in (("a", "Vale Clinics"), ("b", "Orchard Freight")):
                vault.upsert_role(role_id=rid, title="Operations Lead", organization=org)
            vault.upsert_episode(episode_id="intake", role_id="a", title="Intake", summary_l1="Cut waiting 45% over 62 visits.",
                                 limits=["The 45% compares two seasons and shows no cause.", "Notes from May 18 are missing."])
            vault.upsert_episode(episode_id="depot", role_id="b", title="Depot", summary_l1="Opened a depot.",
                                 limits=["The depot took 14 weeks longer than planned."])
            vault.upsert_claim(episode_id="intake", statement="62 visits include 9 run by a colleague.", status="qualified")

    def share(self, vault, **fields):
        return vault.set_tier_projection(**{"episode_id": "intake", "tier": "L2", "title": "Faster intake",
                                            "summary": "Cut waiting 45% over 62 visits from May 18.", **fields})

    def export(self, vault, fmt="agent_pack", tier="L2"):
        return export_vault(vault, tier=tier, fmt=fmt)["content"]

    def test_every_shared_story_names_its_employer(self):
        with CareerVault(self.db) as vault:
            self.share(vault, limits="none")
            vault.set_tier_projection(episode_id="depot", tier="L2", title="New depot", summary="Opened a depot.")
            vault.upsert_episode(episode_id="loose", title="Loose", summary_l1="Unplaced work.")
            vault.set_tier_projection(episode_id="loose", tier="L2", title="Loose", summary="Unplaced work.")
            pack = self.export(vault)
            story = {part.splitlines()[0]: part for part in pack.split("\n### ")}
            self.assertIn("**Done for:** Operations Lead, Vale Clinics", story["Faster intake"])
            self.assertIn("**Done for:** Operations Lead, Orchard Freight", story["New depot"])
            self.assertIn("**Done for:** not recorded", story["Loose"])
            for fmt in ("resume", "forwardable"):
                self.assertIn("- New depot (Orchard Freight)", self.export(vault, fmt))
            for fmt in ("html", "markdown"):
                self.assertGreater(self.export(vault, fmt).count("Orchard Freight"), 1)
        with closing(CareerMCPServer(self.db, tier="L2")) as server:
            episode = server.call_tool("career_get_episode", {"episode_id": "depot"})["episode"]
            self.assertEqual((episode["role_title"], episode["organization"]), ("Operations Lead", "Orchard Freight"))

    def test_one_employer_is_not_repeated_on_every_line_of_a_human_brief(self):
        with CareerVault(self.db) as vault:
            self.share(vault, limits="none")
            snapshot = vault.build_tier_snapshot("L2")
        snapshot["roles"] = snapshot["roles"][:1]
        self.assertIn("- Faster intake:", render_resume_markdown(snapshot))

    def test_a_blocked_employer_name_is_left_off_the_story(self):
        with CareerVault(self.db) as vault:
            self.share(vault, limits="none")
            vault.add_sensitive_term("Vale Clinics", replacement="a clinic group")
            self.assertEqual(vault.build_tier_snapshot("L2")["episodes"][0]["organization"], "")

    def test_an_unwritten_limit_is_flagged_everywhere_an_assistant_reads(self):
        with CareerVault(self.db) as vault:
            # One figure is limited by the private notes, the other by a qualified claim. The date is neither.
            self.assertEqual(self.share(vault)["unstated_limits"], ["45%", "62"])
            vault.set_tier_projection(episode_id="depot", tier="L2", title="New depot", summary="Opened a depot.")
            pack = self.export(vault)
            self.assertIn("**Limits:** Not written yet for 45%, 62. Use the story's own wording", pack)
            self.assertEqual(pack.count("**Limits:**"), 1)
            for private in ("shows no cause", "run by a colleague", "14 weeks"):
                self.assertNotIn(private, pack)
            self.assertIn("Not written yet for 45%, 62.", self.export(vault, "agent_json"))
            # A page for people never prints the note. The gap check tells the owner instead.
            for fmt in ("html", "markdown", "resume", "forwardable"):
                self.assertNotIn("Not written yet", self.export(vault, fmt))
            audit = vault.audit_gaps()
            self.assertIn("unstated_limits", audit["deepening_loop"]["blocking_gap_ids"])
            found = audit["unstated_limits"][0]
            self.assertEqual(found["private_limits"], ["The 45% compares two seasons and shows no cause."])
            self.assertEqual(len(found["claim_ids"]), 1)

    def test_a_written_limit_travels_with_the_story_and_clears_the_flag(self):
        with CareerVault(self.db) as vault:
            draft = vault.draft_sanitized_projection("intake", "L2")
            self.assertEqual(draft["limits"], "The 45% compares two seasons and shows no cause.")
            line = "The 45% compares two seasons. The 62 visits include some run by a colleague."
            for tier in ("L2", "L3"):
                self.assertEqual(self.share(vault, tier=tier, limits=line)["unstated_limits"], [])
                for fmt in ("agent_pack", "agent_json", "json"):
                    self.assertIn(line, self.export(vault, fmt, tier), (tier, fmt))
                # The line is for the reader's AI. A page for people keeps the story as written.
                for fmt in ("html", "markdown", "resume", "forwardable"):
                    self.assertNotIn(line, self.export(vault, fmt, tier), (tier, fmt))
            self.assertEqual(vault.audit_gaps()["summary"]["unstated_limits_count"], 0)

    def test_checked_and_nothing_to_say_clears_the_flag_without_printing(self):
        with CareerVault(self.db) as vault:
            self.assertEqual(self.share(vault, limits="None.")["unstated_limits"], [])
            self.assertNotIn("**Limits:**", self.export(vault))

    def test_a_redraft_keeps_a_written_limit_but_rechecks_a_none(self):
        for saved, kept in (("Two seasons compared.", "Two seasons compared."),
                            ("none", "The 45% compares two seasons and shows no cause.")):
            with CareerVault(self.db) as vault:
                self.share(vault, limits=saved)
            with closing(StudioApp(self.db)) as app:
                status, _, _ = app.dispatch(
                    "POST", "/api/tier/batch-sanitize",
                    {"Content-Type": "application/json", "X-Career-Token": app.token},
                    json.dumps({"tier": "L2", "overwrite": True}).encode(),
                )
                self.assertEqual(status, 200)
                self.assertEqual(app.vault.get_episode("intake")["tiers"]["L2"]["limits"], kept)

    def test_a_public_version_is_not_flagged_for_fields_it_leaves_out(self):
        with CareerVault(self.db) as vault:
            view = self.share(vault, tier="L3", summary="Cut waiting.", decisions=["Kept 62 visits in scope."])
            self.assertEqual(view["unstated_limits"], [])

    def test_a_blocked_term_in_a_limit_stops_the_save(self):
        with CareerVault(self.db) as vault:
            vault.add_sensitive_term("Marlow", replacement="a colleague")
            with self.assertRaises(ValueError):
                self.share(vault, limits="Marlow ran 9 of the 62 visits.")

    def test_an_older_vault_reads_without_the_column_and_gains_it_when_opened_to_write(self):
        with CareerVault(self.db) as vault:
            self.share(vault)
            vault.conn.execute("ALTER TABLE tier_projections DROP COLUMN limits")
            vault.conn.commit()
        with CareerVault(self.db, readonly=True) as vault:
            self.assertEqual(vault.get_episode("intake")["tiers"]["L2"]["unstated_limits"], ["45%", "62"])
            self.assertIn("Not written yet", self.export(vault))
        with CareerVault(self.db) as vault:
            self.assertEqual(self.share(vault, limits="Two seasons compared.")["limits"], "Two seasons compared.")

    def test_figures_skip_dates_and_words_that_start_like_months(self):
        self.assertEqual(_figures("Decreased 47% by March 14, 2024, then 3 Sept and Q4. Marketing 12, 1,128 notes, 45 per cent, 4 people, PR #130."),
                         {"47%", "12", "1128", "45%"})
