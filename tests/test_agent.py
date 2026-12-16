"""Plan p.6 (agent decisions) and fault rows 1, 2 and 9: what the model sees, what it
may do, and how it stops."""

import json

from tests.helpers import Workspace
from ariadne import agent, flow, observe
from ariadne.common import MIB, read_json
from demo.fake_model_server import FakeModelServer

GOAL = {"need_mib": 16, "offline_restore": True, "keep_edits": True}


class AgentRuns(Workspace):
    def setUp(self):
        super().setUp()
        self.server = FakeModelServer("ok").start()

    def tearDown(self):
        self.server.stop()
        super().tearDown()

    def run_agent(self, goal=GOAL, backend="sim", url=None):
        return agent.run_agent(self.L, goal, backend, sim_url=url or self.server.url)

    def tools(self, res):
        return [s.get("tool") for s in res["steps"]]

    # -- the three variations from plan p.6 plus the viewer's goal change
    def test_local_edit_refuses_remote_and_proves(self):
        self.write_sign("OAK 2")
        res = self.run_agent()
        self.assertEqual(res["outcome"], "approval")
        self.assertEqual(self.tools(res), ["compare_base", "prove_archive", "ask_user"])
        self.assertEqual(res["steps"][0]["observation"]["status"], "mismatch")
        self.assertEqual(res["steps"][0]["observation"]["changed_files"], 1)
        self.assertTrue(self.root.is_dir(), "the agent never removes anything")

    def test_no_edit_and_remote_allowed_asks_first(self):
        res = self.run_agent(dict(GOAL, offline_restore=False))
        self.assertEqual(res["outcome"], "ask_remote")
        self.assertEqual(self.tools(res), ["compare_base", "ask_user"])
        self.assertIsNone(res["run_id"])

    def test_no_edit_but_offline_required_still_proves(self):
        res = self.run_agent()
        self.assertEqual(self.tools(res), ["compare_base", "prove_archive", "ask_user"])
        self.assertEqual(res["outcome"], "approval")

    def test_goal_raised_to_200_is_not_enough(self):
        self.write_sign("OAK 2")
        res = self.run_agent(dict(GOAL, need_mib=200))
        self.assertEqual(res["outcome"], "not_enough")
        self.assertEqual(res["question"], "Not enough saved this time. Widen the scope?")
        self.assertTrue(self.root.is_dir())
        self.assertEqual(flow.load_receipt(self.L, res["run_id"])["state"], "not_enough")

    def test_rules_mode_same_choices_without_a_model(self):
        self.write_sign("OAK 2")
        res = self.run_agent(backend="rules")
        self.assertEqual(self.tools(res), ["compare_base", "prove_archive", "ask_user"])
        self.assertEqual(res["label"], "Rules mode (no model)")
        self.assertFalse(self.L.model_log.exists())

    def test_at_most_three_decisions(self):
        self.write_sign("OAK 2")
        res = self.run_agent()
        self.assertLessEqual(len(res["steps"]), agent.MAX_DECISIONS)

    def test_novita_without_key_refuses_to_start(self):
        import os
        os.environ.pop("NOVITA_API_KEY", None)
        from ariadne.common import AriadneError
        with self.assertRaises(AriadneError) as cm:
            agent.run_agent(self.L, GOAL, "novita")
        self.assertEqual(cm.exception.code, "no_key")


class WhatTheModelSees(Workspace):
    """Fault rows 1-2: protected decoy never opened; synthetic marker read but never sent."""

    def test_privacy(self):
        info = read_json(self.base / "pristine" / "pristine.json")
        word = "SECRET PLUM"
        self.write_sign(word)
        observe.install()
        observe.set_watch([("protected", self.L.fixed / "protected"),
                           ("not_scanned", self.L.not_scanned),
                           ("project", self.root)])
        server = FakeModelServer("ok").start()
        try:
            res = agent.run_agent(self.L, GOAL, "sim", sim_url=server.url)
        finally:
            server.stop()
        self.assertEqual(res["outcome"], "approval")
        opens = observe.snapshot()["opens"]
        self.assertEqual(opens.get("protected", 0), 0, "protected decoy and thesis not opened")
        self.assertEqual(opens.get("not_scanned", 0), 0, "fake secret folder not opened")
        self.assertGreater(opens.get("project", 0), 0, "project files were read")
        log = self.L.model_log.read_text()
        bodies = [json.loads(line)["body"] for line in log.splitlines()]
        self.assertTrue(bodies)
        receipt = flow.load_receipt(self.L, res["run_id"])
        for forbidden in (word, "PLUM", info["marker"], info["record_marker"], "shop-app",
                          "sign", "projects/", "workspace", ".json", ".log",
                          receipt["manifest_digest"][:16], receipt["archive_digest"][:16]):
            self.assertNotIn(forbidden, log, forbidden)
        for body in bodies:
            user = json.loads(body["messages"][1]["content"])
            self.assertEqual(sorted(user), ["allowed", "goal", "item", "observations"])
            self.assertEqual(sorted(user["item"]), ["base", "id", "kind", "size_mib"])
            self.assertEqual(user["allowed"], agent.ALLOWED)
            self.assertEqual(body["max_tokens"], agent.MAX_TOKENS)
            self.assertIs(body["enable_thinking"], False)
        # the marker really is in a file the agent's tools read: read, but not sent
        self.assertIn(info["record_marker"], (self.root / "DATA-NOTICE.txt").read_text())


class ModelFailures(Workspace):
    """Fault row 9: invalid tool, raw path, timeout (plus no credit and malformed)."""

    def _stop(self, mode, code):
        self.write_sign("ELM 5")
        server = FakeModelServer(mode).start()
        try:
            res = agent.run_agent(self.L, GOAL, "sim", sim_url=server.url)
        finally:
            server.stop()
        self.assertEqual(res["outcome"], "stopped")
        self.assertEqual(res["code"], code)
        self.assertTrue(res["message"])
        self.assertIsNone(res["run_id"], "no action was taken")
        self.assertEqual(list(self.L.archives.iterdir()), [])
        self.assertTrue(self.root.is_dir())
        stops = self.events("agent_stop")
        self.assertEqual(len(stops), 1)
        self.assertFalse(stops[0]["action_taken"])
        return res

    def test_invalid_tool(self):
        self._stop("invalid_tool", "invalid_tool")

    def test_raw_path(self):
        self._stop("raw_path", "raw_path")

    def test_timeout(self):
        res = self._stop("timeout", "timeout")
        self.assertLess(res["steps"][0]["ms"], 4500)

    def test_no_credit(self):
        self._stop("no_credit", "no_credit")

    def test_empty_account_is_no_credit_not_a_bad_key(self):
        self._stop("no_balance", "no_credit")

    def test_malformed(self):
        self._stop("malformed", "malformed")

    def test_unreachable(self):
        self.write_sign("ELM 5")
        res = agent.run_agent(self.L, GOAL, "sim", sim_url="http://127.0.0.1:9/v1/chat/completions")
        self.assertEqual(res["code"], "unreachable")
        self.assertTrue(self.root.is_dir())

    def test_other_address_refused_before_any_request(self):
        self.write_sign("ELM 6")
        for url in ("file:///etc/passwd", "http://example.com/v1/chat/completions",
                    "ftp://127.0.0.1:21/"):
            res = agent.run_agent(self.L, GOAL, "sim", sim_url=url)
            self.assertEqual(res["code"], "bad_url", url)
            self.assertEqual(res["steps"][0]["n"], 1)
        self.assertTrue(self.root.is_dir())


class ParseDecision(Workspace):
    def test_parse(self):
        ok = {"choices": [{"message": {"content": '{"tool":"keep","why":"safe"}'}}]}
        self.assertEqual(agent.parse_decision(ok)["tool"], "keep")
        for content, code in (('{"tool":"rm","why":"x"}', "invalid_tool"),
                              ('{"tool":"keep","why":"see projects/shop-app"}', "raw_path"),
                              ('{"tool":"keep","why":"open sign.json"}', "raw_path"),
                              ("not json", "malformed")):
            with self.assertRaises(agent.AgentStop) as cm:
                agent.parse_decision({"choices": [{"message": {"content": content}}]})
            self.assertEqual(cm.exception.code, code)
