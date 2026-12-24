"""What the documents say has to match the files, and nothing private is in the repository."""

import ast
import hashlib
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
README = (HERE / "README.md").read_text(encoding="utf-8")

CACHES = {".git", "__pycache__", ".cache", ".ruff_cache", ".mypy_cache", ".pytest_cache", ".DS_Store"}       # what git passes over; a copy may have no git


def tracked():
    listed = ["git", "ls-files", "-co", "--exclude-standard"]
    out = [] if not shutil.which("git") else subprocess.run(listed, cwd=HERE, capture_output=True, text=True).stdout.split("\n")
    files = [HERE / n for n in out if n] or [p for p in HERE.rglob("*") if not CACHES & set(p.relative_to(HERE).parts)]
    return [p for p in files if p.is_file() and p.suffix not in (".woff2", ".png", ".jpg", ".mp4", ".zip")]


def east_asian(text):
    return [c for c in text if 0x2e80 <= ord(c) <= 0x9fff or 0xac00 <= ord(c) <= 0xd7af or 0xf900 <= ord(c) <= 0xfaff or 0x20000 <= ord(c) <= 0x3ffff]


class Documents(unittest.TestCase):
    def test_numbers_match_the_benchmark(self):
        r = json.loads((HERE / "bench/result.json").read_text())
        for row in ("| Folders changed by a check | %d of %d |" % (r["folders_changed"], r["folders"]),
                    "| Losses not named, or wrong refusals | %d of %d |" % (r["losses_not_named"], r["folders"]),
                    "| Damaged backups accepted | %d of %d |" % (r["damaged_backups_accepted"], r["damaged_backups_tried"])):
            self.assertIn(row, README)
        decisions, lost = (HERE / "docs/decisions.md").read_text(), []
        for name in ("blind-6", "blind-7", "blind-8", "blind-9", "blind-10", "blind-11", "blind-12", "blind-13", "blind-14"):
            now = [x for x in r["rows"] if x["set"] == name]
            can = sum(x["replaceable"] for x in now)
            still = sum(bool(x["again"]) and x["replaceable"] for x in now)
            lost += [x["id"] for x in now if x["replaceable"] and not x["again"] and x["name"] != "__pycache__"]
            first = json.loads((HERE / ("bench/result-%s.json" % name)).read_text())["rows"]
            wrong = [x["id"] for x in first if x["again"] and not x["replaceable"]]
            found = sum(bool(x["again"]) and x["replaceable"] for x in first)
            self.assertIn("| `%s` | %d of %d | %d of %d |" % (name, found, can, len(wrong), len(now) - can), decisions)
            for case in wrong:
                self.assertIn("`%s`" % case, decisions)
        self.assertIn("`%s`, `%s` and `%s` are not found" % tuple(lost[:3]), decisions)
        reasons = decisions.split("| Folder | Why nothing is said |")[1].split("\n\n")[0]
        reasons += decisions.split("| Folder | Why nothing is said | When npm wrote it |")[1].split("\n\n")[0].replace("\n| `", "\n`")
        self.assertEqual(sorted(re.findall(r"`([gk]\d+)`", reasons)), sorted(lost[3:]))
        self.assertIn('made %d new folders, opened once, on the finished program: Ariadne said "Can come back" of %d of the %d that can, '
                      "and wrongly of %d of the %d that cannot" % (len(now), found, can, len(wrong), len(now) - can), README)
        self.assertEqual((still, len(wrong)), (found, 0))       # what was added after it cost none of these
        self.assertEqual(r["wrongly_said_to_come_back"], 0)
        for name in ("blind-4", "blind-9", "blind-10", "blind-11", "blind-12", "blind-13", "blind-14"):
            self.assertIn(hashlib.sha256((HERE / ("bench/%s.json" % name)).read_bytes()).hexdigest(), (HERE / ("bench/%s.txt" % name)).read_text())
        every = [x for x in r["rows"] if x["replaceable"]]
        python = [x["set"] for x in every if x["name"] == "__pycache__"]
        self.assertIn("it finds %d of %d; %d of these are a `__pycache__`" % (sum(bool(x["again"]) for x in every), len(every), len(python)), README)
        self.assertIn("%d of the %d in all sets, and %d of the 29 in `blind-13`" % (len(python), len(every), python.count("blind-13")), decisions)
        self.assertIn("**%d of %d** deliberately damaged" % (r["damaged_backups_accepted"], r["damaged_backups_tried"]), README)
        sets = [p for p in (HERE / "bench").glob("*.json") if not p.name.startswith("result")]
        self.assertEqual(r["folders"], sum(len(json.loads(p.read_text())) for p in sets))

    def test_what_decides_is_as_it_is_written_down(self):
        """All that facts.py uses, and what that uses in turn."""
        told = dict(line.split()[::-1] for line in (HERE / "bench/deciding.txt").read_text().splitlines()
                    if re.fullmatch(r"[0-9a-f]{64}  ariadne/\w+\.py", line))
        used, todo = set(), ["facts"]
        while todo:
            name = todo.pop()
            used.add("ariadne/%s.py" % name)
            for node in ast.walk(ast.parse((HERE / ("ariadne/%s.py" % name)).read_text())):
                if isinstance(node, ast.ImportFrom) and node.level:
                    todo += [n for n in ([node.module] if node.module else [a.name for a in node.names]) if "ariadne/%s.py" % n not in used]
        self.assertEqual(told, {n: hashlib.sha256((HERE / n).read_bytes()).hexdigest() for n in used})

    def test_the_old_results_are_counted_from_the_files(self):
        """The first and the last three columns of the table on guessing, from the saved answers."""
        table = [[c.strip() for c in row.split("|")[1:-1]] for row in (HERE / "docs/decisions.md").read_text().splitlines()]
        rows = {("open" if "written on" in r[0] else r[0].strip("`")): r for r in table if len(r) == 9 and " of " in r[1]}
        again = {"cache", "rebuild", "installer", "logs"}
        model = [r for r in json.loads((HERE / "bench/result-model.json").read_text())["rows"] if r["file"] == "open"]
        for name, row in rows.items():
            expect = {c["id"]: c["expect"] for c in json.loads((HERE / ("bench/%s.json" % name)).read_text())}
            kinds = {r["id"]: r["rules"] for r in model} if name == "open" else \
                {r["id"]: r["kind"] for r in json.loads((HERE / ("bench/result-%s.json" % name)).read_text())["rows"]}
            right = unknown = lost = eight = 0
            for case, kind in kinds.items():
                wanted = expect[case]["kinds"]
                same = kind in wanted or kind != "unknown" and (kind in again) in {k in again for k in wanted if k != "unknown"}
                eight += kind in wanted
                right += same
                unknown += kind == "unknown" and not same
                lost += kind in again and not same
            total = len(kinds)
            self.assertEqual([row[1], row[5], row[6], row[7], row[8]],
                             ["%d of %d" % (eight, total), "%d of %d" % (right, total), str(unknown), str(total - right - unknown), str(lost)], name)
        self.assertEqual(len(rows), 6)

    def test_who_wrote_the_sets(self):
        for p in tracked():
            self.assertNotRegex(p.read_text(encoding="utf-8"), "written by " + "people", str(p))

    def test_version(self):
        version = re.search(r'"(.+)"', (HERE / "ariadne/__init__.py").read_text().split("__version__")[1]).group(1)
        self.assertEqual(re.findall(r"^## \[(\d.*?)\]", (HERE / "CHANGELOG.md").read_text(), re.M)[0], version)
        if shutil.which("git"):
            tags = subprocess.run(["git", "tag", "--points-at", "HEAD"], cwd=HERE, capture_output=True, text=True).stdout.split()
            self.assertTrue(not tags or "v" + version in tags, tags)

    def test_readme(self):
        self.assertLessEqual(len(README.splitlines()), 120)
        for target in re.findall(r"\]\((?!https?:)([^)#]+)\)", README):
            self.assertTrue((HERE / target).exists(), target)
        for target in re.findall(r"`((?:ariadne|bench|site|tests|docs)/[\w./-]*)`", README):
            self.assertTrue((HERE / target).exists(), target)

    def test_the_buttons_have_the_names_that_the_readme_gives(self):
        script = (HERE / "ariadne/pages/folder.js").read_text(encoding="utf-8")
        steps = README.split("## Back up a folder of your own")[1].split("```")[0]
        for name in re.findall(r"\*\*([A-Z][^*]+)\*\*", steps):
            if name not in ("Ariadne", "Done", "Privacy & Security", "Open Anyway"):
                self.assertIn("'%s'" % name.replace("\u2026", "\\u2026"), script)
        self.assertNotIn("backup here'", script)

    def test_pictures_with_made_up_numbers_say_example(self):
        said = re.findall(r"<figcaption>(.*?)</figcaption>", (HERE / "site/index.html").read_text())
        self.assertEqual([s[:9] for s in said], ["Example: "] * 2)

    def test_the_room_for_the_test_is_said(self):
        for text in (README, (HERE / "site/index.html").read_text()):
            self.assertIn("the test needs the size of the folder once more", text)
            self.assertRegex(text, "formatted as APFS|Mac format, APFS")
            self.assertIn("tries it as soon as you choose it", text)

    def test_every_refusal_is_in_the_table_and_has_a_test(self):
        says = {"name": "backslash", "read_failed": "cannot be read", "xattr": "do not fit", "folder_access": "cannot be read", "special": "Pipes",
                "placeholder": "cloud service",
                "hard_link": "second name", "owner": "another account", "group": "not in", "special_mode": "Set-id", "flags": "only the system can set",
                "nested_mount": "mounted inside", "case_collision": "capitals"}
        code = "".join(p.read_text() for p in (HERE / "ariadne").glob("*.py"))
        tests = "".join(p.read_text() for p in (HERE / "tests").glob("test_*.py") if p.name != "test_docs.py")
        table = README.split("## What comes back")[1].split("##")[0]
        found = set(re.findall(r'refuse\("([a-z_]+)"', code))
        self.assertGreater(len(found), 8)
        for name in found:
            self.assertIn(says.get(name, name), table, name)
            self.assertIn('"%s"' % name, tests, name)

    def test_english_and_nothing_private(self):
        for p in tracked():
            text = p.read_text(encoding="utf-8")
            if p != HERE / "bench/blind-14.json":       # Japanese names of files are among its cases, and it stays byte for byte as its author wrote it
                self.assertFalse(east_asian(text), p)
            if p.parent != HERE / "bench" or p.suffix != ".json":        # the sets stay as they were opened, and the results name their folders
                plain = re.sub(r"\\u(?:\{([0-9a-fA-F]{1,6})\}|([0-9a-fA-F]{4}))", lambda m: chr(min(int(m[1] or m[2], 16), sys.maxunicode)), text)
                self.assertFalse(east_asian(plain), p)
            self.assertIsNone(re.search(r"/Users/(?!me\b|you\b|Shared\b)\w+|sk-(?!test)[A-Za-z0-9]{8,}|AKIA[0-9A-Z]{16}|AIza[\w-]{30}|"
                                        "BEGIN [A-Z ]*PRIVATE KEY", text), p)
            self.assertNotIn("\u2014", text, p)


if __name__ == "__main__":
    unittest.main()
