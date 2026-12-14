"""The rule set belongs to the writer, never to a person's evidence."""
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import closing

from v2.db import CareerVault
from v2.exporters import export_vault, render_resume_markdown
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
        self.assertEqual(RESUME_VERSION, "my-search-resume-v12")
        self.assertLess(len(RESUME_RULES.split()), 115)
        for name in ("clarity", "humanizer"):
            reference = source.parent / "references" / name
            self.assertIn(f"references/{name}/SKILL.md", source.read_text(encoding="utf8"))
            self.assertIn(f"name: {name}", (reference / "SKILL.md").read_text(encoding="utf8"))
            self.assertTrue((reference / "LICENSE").is_file())
        self.assertIn("Never invent, round up or infer", RESUME_RULES)
        self.assertIn("Skip unsupported requirements", RESUME_RULES)
        self.assertIn("Separate personal actions from team results", RESUME_RULES)
        self.assertIn("essential qualifiers or drop the claim", RESUME_RULES)
        self.assertIn("Preserve every result in the notes", RESUME_RULES)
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
                if fmt == "agent_json":
                    obj = json.loads(text)
                    self.assertEqual(obj["resume_policy_version"], RESUME_VERSION)
                    text = obj["ai_reader_instructions"]
                self.assertEqual(text.count(RESUME_RULES), 1)

    def test_scope_precedes_details_even_for_a_revision_with_no_known_owner(self):
        phases = [
            "Exclude confidential details, including individual compensation",
            "Lead roles with scope",
            "Lead bullets with decisions or changes",
            "Omit administrative tallies, reply counts and campaign hire counts",
            "Group by capability",
            "up to five distinct stories",
            "Prioritise original systems and tools",
            "strongest numbers, tools and results",
            "Check every line",
            "Does it prove scope, judgment or impact?",
            "Reframe or cut weak lines",
            "Recheck facts",
            "Flat bullets, no inline bold",
            "Separate independent projects",
        ]
        for job in ("", "Revise this by putting 230 tickets first."):
            prompt = resume_prompt("L2", job)
            positions = [prompt.index(phase) for phase in phases]
            self.assertEqual(positions, sorted(positions))
            review = prompt.index("Keep a single outcome singular")
            self.assertLess(positions[-1], review)
            self.assertLess(review, prompt.index("Target job description"))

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
                    self.assertLess(text.index(RESUME_RULES), text.index("Target job description"))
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
