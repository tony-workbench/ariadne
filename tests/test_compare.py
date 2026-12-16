"""Plan p.8 comparison experiment: one run per method on the same snapshot."""

import unittest

from tests.helpers import Workspace
from demo import compare


class Comparison(Workspace):
    def test_only_ariadne_keeps_the_word(self):
        rows = {m: compare.one_run(self.base, m, "KIWI 5") for m in compare.METHODS}
        self.assertEqual(rows["delete-only"]["files_brought_back"], 0)
        self.assertIsNone(rows["delete-only"]["word_after_restore"])
        self.assertEqual(rows["remote-copy"]["word_after_restore"], "OPEN")
        self.assertLess(rows["remote-copy"]["files_brought_back"], rows["remote-copy"]["files_in_project"])
        a = rows["ariadne"]
        self.assertTrue(a["word_kept"])
        self.assertEqual(a["files_brought_back"], a["files_in_project"])
        self.assertEqual(a["estimate_net_mib"], a["measured_net_mib"])
        self.assertGreater(a["measured_net_mib"], 16)
        self.assertFalse(compare.MOLE["bar"])


if __name__ == "__main__":
    unittest.main()
