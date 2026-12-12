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
        self.assertIn("smaller scale", RESUME_RULES)
        self.assertIn("work the person did not do", RESUME_RULES)
        self.assertIn("experienced hiring manager for this role", RESUME_RULES)
        self.assertIn("Rank relevant stories by scope and impact", RESUME_RULES)
        self.assertIn("responsibility and outcome first", RESUME_RULES)
        self.assertIn("activity count", RESUME_RULES)
        self.assertIn("stronger evidence or omit", RESUME_RULES)
        self.assertIn("team results separately", RESUME_RULES)
        self.assertIn("essential qualifiers or drop the claim", RESUME_RULES)
        self.assertIn("Keep every concrete result in the notes", RESUME_RULES)
        self.assertIn("Select only the strongest", RESUME_RULES)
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

    def test_static_resume_keeps_results_and_boundaries_without_instructions(self):
        with CareerVault(self.db, readonly=True) as vault:
            raw = export_vault(vault, tier="L2", fmt="resume")["content"]
            self.assertIn("- **Pilot**: Tested a pilot. Saved 12 minutes. Shared delivery.", raw)
            self.assertNotIn(RESUME_RULES, raw)
            self.assertNotIn("Private note", raw)
            self.assertNotIn("Shared delivery.", export_vault(vault, tier="L3", fmt="resume")["content"])
            snapshot = vault.build_tier_snapshot("L2")
        snapshot["episodes"].append(dict(id="sub", parent_episode_id="work", title="QA",
            summary="Cut retries by 20%.", outcome="Cut retries by 20%.", shared_credit="With QA."))
        rendered = render_resume_markdown(snapshot)
        self.assertEqual(rendered.count("Cut retries by 20%."), 1)
        self.assertIn("With QA.", rendered)
