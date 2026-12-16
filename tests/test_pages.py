"""The online demo (demo/build_pages.py): it builds, every page uses relative paths so it
works under any folder on a static host, the tour only uses recorded screens that exist,
and the replay data shipped with it verifies."""

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "demo"))
import build_pages  # noqa: E402

ABSOLUTE = re.compile(r"""(?:href|src)="/(?!/)|fetch\('/(?:site|api)/""")


class OnlineDemo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = build_pages.build(Path(cls.tmp.name) / "ariadne")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_pages_exist(self):
        for name in ("index.html", "replay.html", "still.html", "compare.html", ".nojekyll",
                     "site/stage.css", "site/tour.js", "site/api-replay.json", "site/compare.json"):
            self.assertTrue((self.out / name).is_file(), name)

    def test_no_absolute_paths(self):
        for p in list(self.out.glob("*.html")) + list((self.out / "site").glob("*.js")):
            text = p.read_text(encoding="utf-8")
            if p.name == "stage.js":   # recorded mode returns before any call to the server
                text = re.sub(r"post\('/api/[a-z-]+'", "", text).replace("fetch('/api/state'", "")
            self.assertIsNone(ABSOLUTE.search(text), "%s: %s" % (p.name, ABSOLUTE.search(text)))

    def test_every_local_file_referenced_exists(self):
        for p in self.out.glob("*.html"):
            for ref in re.findall(r"""(?:href|src)="([^"#?]+)\"""", p.read_text(encoding="utf-8")):
                if "://" not in ref:
                    self.assertTrue((self.out / ref).is_file(), "%s -> %s" % (p.name, ref))

    def test_tour_steps_are_recorded_screens(self):
        tour = (self.out / "site" / "tour.js").read_text(encoding="utf-8")
        steps = re.findall(r"fixture: '([a-z_]+)'", tour)
        self.assertGreaterEqual(len(steps), 6)
        for s in steps:
            self.assertTrue((self.out / "site" / "fixtures" / (s + ".json")).is_file(), s)
        self.assertIn('<script src="site/tour.js">', (self.out / "index.html").read_text(encoding="utf-8"))

    def test_replay_data_verifies(self):
        d = json.loads((self.out / "site" / "api-replay.json").read_text(encoding="utf-8"))
        self.assertTrue(d["check"]["ok"])
        self.assertGreater(len(d["events"]), 0)


if __name__ == "__main__":
    unittest.main()
