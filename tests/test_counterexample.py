"""Plan page 5 counterexample and page 6 goal change: when the proven saving is below
the goal, the agent says so, asks, and keeps the original. Nothing is removed first."""

from tests.helpers import Workspace
from ariadne import agent
from demo.counterexample import run


class Counterexamples(Workspace):
    def test_media_heavy_project_is_not_enough(self):
        out = run(self.base, need_mib=16)
        self.assertEqual(out["outcome"], "not_enough")
        self.assertEqual(out["question"], "Not enough saved this time. Widen the scope?")
        self.assertEqual(out["tools"], ["compare_base", "prove_archive", "ask_user"])
        self.assertLess(out["net_saved_mib"], 16)
        self.assertEqual(out["receipt_state"], "not_enough")
        self.assertTrue(out["original_kept"])
        self.assertFalse([e for e in self.events("removed")])

    def test_goal_raised_to_200_same_project(self):
        self.write_sign("WIDE 2")
        res = agent.run_agent(self.L, {"need_mib": 200, "offline_restore": True}, backend="rules")
        self.assertEqual(res["outcome"], "not_enough")
        net = res["receipt"]["net_bytes"] / 1048576
        self.assertTrue(140 < net < 200, net)
        self.assertTrue(self.root.exists())
        self.assertFalse(self.events("removed"))
