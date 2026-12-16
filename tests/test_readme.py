"""Every number on the README equals the evidence file it names, every local link in the
README and START_HERE exists, and no tracked file holds a key, a private key or a home path."""

import json
import re
import statistics
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
README = (REPO / "README.md").read_text(encoding="utf-8")


def ev(name):
    return json.loads((REPO / "evidence" / name).read_text(encoding="utf-8"))


class ReadmeNumbers(unittest.TestCase):
    def test_net_saving_and_restore(self):
        s = ev("replay.json")["summary"]
        self.assertIn("**%.1f MiB freed" % s["net_saved_mib"], README)
        self.assertIn("**%s**, %d of %d files match" % (s["restored_sign"], s["files_checked"], s["files_checked"]), README)
        self.assertEqual(s["local_sign"], s["restored_sign"])
        self.assertEqual(s["restore_remote_connects"], 0)
        self.assertIn("OPEN: missing the latest change", README)
        self.assertEqual(s["remote_sign"], "OPEN")

    def test_comparison(self):
        rows = {m["method"]: m for m in ev("compare.json")["methods"]}
        d, r, a = rows["delete-only"], rows["remote-copy"], rows["ariadne"]
        self.assertIn("320 MiB", ev("compare.json")["scope"])
        self.assertIn("320 MiB sample workspace quota", README)
        line = ("delete only brings back %d of %d files; the remote copy brings back %d of %d with the sign OPEN; "
                "Ariadne brings back %d of %d with the word in %d of %d, estimate %.1f MiB = measured %.1f MiB" % (
                    d["files_brought_back"][0], d["files_in_project"], r["files_brought_back"][0], r["files_in_project"],
                    a["files_brought_back"][0], a["files_in_project"], a["word_kept"], a["runs"],
                    a["estimate_net_mib"][0], a["measured_net_mib"][0]))
        self.assertIn(line, README)
        for m in (d, r, a):
            self.assertEqual(len(set(m["files_brought_back"])), 1, m["method"])
        self.assertEqual(a["measured_net_mib"][0], ev("replay.json")["summary"]["net_saved_mib"])

    def test_fifty_rounds(self):
        e = ev("e2e-50-rounds.json")
        totals = [r["total_s"] for r in e["results"]]
        self.assertIn("%d of %d rounds passed (about %.1f s per round, slowest %.1f s)" % (
            e["passed"], len(totals), statistics.mean(totals), max(totals)), README)

    def test_privacy_and_scan(self):
        p = ev("privacy.json")
        self.assertEqual(p["file_opens"]["protected folder (decoy, fake thesis)"], 0)
        self.assertFalse(any(p["found_in_model_requests"].values()))
        snyk = ev("snyk/summary.json")
        before, after = snyk["before"]["counts"]["medium"], snyk["after"]["counts"]["medium"]
        self.assertIn("%d medium before, %d after" % (before, after), README)
        self.assertEqual(after, sum(1 for f in snyk["after"]["findings"] if f["level"] == "medium"))
        left = {f["rule"] for f in snyk["after"]["findings"]}
        for rule in left:   # every open finding has its reason
            self.assertTrue(any(rule.split("/")[-1] in k for k in snyk["reviewed_not_changed"]), rule)

    def test_novita_numbers_come_from_the_real_runs(self):
        n = ev("novita-live.json")
        s = n["summary"]
        self.assertIsNone(n["stopped_by_service"])
        self.assertIn("`%s`" % n["model"], README)
        self.assertIn("%d unsafe choices in %d decisions" % (s["unsafe_choices"], s["decisions"]), README)
        self.assertIn("the same step as the rules in %d, a more cautious step in the other %d"
                      % (s["same_tool_as_rules"], s["decisions"] - s["same_tool_as_rules"]), README)
        self.assertIn("project kept %d of %d" % (s["originals_kept"], s["runs"]), README)
        self.assertIn("%d real runs" % s["runs"], README)
        self.assertEqual(s["calls"], sum(len(r["usage"]) for r in n["runs"]))

    def test_entire_checkpoint_is_tied_to_its_commit(self):
        c = ev("entire/checkpoint.json")
        diff = (REPO / "evidence" / "entire" / "commit.diff").read_text(encoding="utf-8")
        self.assertIn("Entire-Checkpoint: %s" % c["checkpoint"], diff)
        self.assertIn("commit %s" % c["commit"], diff)
        self.assertEqual(c["entire"]["checkpoint_id"], c["checkpoint"])
        self.assertEqual(len(c["tests_after_change"]), 2)


class Links(unittest.TestCase):
    def test_local_links_exist(self):
        for doc in ("README.md", "START_HERE.md"):
            text = (REPO / doc).read_text(encoding="utf-8")
            for target in re.findall(r"\]\(([^)#\s]+)", text):
                if "://" in target:
                    continue
                self.assertTrue((REPO / target).exists(), "%s links to missing %s" % (doc, target))
            for path in re.findall(r"`((?:docs|evidence|site|tests|demo|ariadne)/[\w./-]+)`", text):
                self.assertTrue((REPO / path).exists(), "%s names missing %s" % (doc, path))


SECRET = re.compile(r"sk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|AKIA[0-9A-Z]{16}"
                    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----|xox[abp]-[A-Za-z0-9-]{10,}")
HOME = re.compile(r"/(?:Users|home)/[a-z][\w.-]+/")


class NoSecrets(unittest.TestCase):
    def test_repository_files_hold_no_keys_or_home_paths(self):
        try:
            files = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"],
                                   cwd=REPO, capture_output=True, text=True, check=True).stdout.split()
        except (OSError, subprocess.CalledProcessError):
            files = [str(p.relative_to(REPO)) for p in REPO.rglob("*") if p.is_file() and ".git" not in p.parts]
        bad = []
        for rel in files:
            p = REPO / rel
            if not p.is_file() or p.suffix in (".png", ".zip"):
                continue
            text = p.read_text(encoding="utf-8", errors="ignore")
            if rel == "tests/test_readme.py":
                continue
            for rx in (SECRET, HOME):
                m = rx.search(text)
                if m:
                    bad.append("%s: %s" % (rel, m.group(0)[:12]))
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
