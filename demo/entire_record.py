"""Record a real Entire checkpoint for the refusal rule (plan p.8, Entire).

    python3 demo/entire_record.py

Builds a throwaway git repository in a temp folder (never pushed), turns on Entire with the
Claude Code hooks, asks Claude Code to add the rule Ariadne's executor also enforces ("an
approval only covers the version that was verified"), runs the tests, commits, and exports
the checkpoint Entire tied to that commit into evidence/entire/. Needs the `entire` and
`claude` command-line tools, signed in. Paths of the temp folder are replaced by demo-repo/.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "evidence" / "entire"
GIT_ID = ["-c", "user.name=tony-workbench", "-c", "user.email=tony-workbench@users.noreply.github.com"]

BEFORE = '''def approve(receipt, current_digest):
    """Return True when the removal may go ahead."""
    return receipt["state"] == "verified"
'''
TEST = '''from executor import approve


def test_verified_receipt_is_approved():
    assert approve({"state": "verified", "manifest_digest": "a1"}, "a1") is True
'''
PROMPT = ("In executor.py, approve(receipt, current_digest) returns True for any verified receipt. "
          "Add a refusal rule: an approval only covers the version that was verified, so return False "
          "when receipt['manifest_digest'] differs from current_digest. Add a test in test_executor.py "
          "showing an old approval is refused after the files changed. Edit only these two files. "
          "Reply in one short English sentence.")


def run(cmd, cwd, **kw):
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True, **kw).stdout


def tests_pass(repo: Path) -> list:
    code = ("import test_executor as t\n"
            "names = [n for n in dir(t) if n.startswith('test_')]\n"
            "[getattr(t, n)() for n in names]\nprint(' '.join(names))")
    return run([sys.executable, "-c", code], repo).split()


def main() -> int:
    for tool in ("entire", "claude"):
        if not shutil.which(tool):
            print("%s is not installed." % tool)
            return 2
    tmp = Path(tempfile.mkdtemp(prefix="ariadne-entire-"))
    repo = tmp / "demo-repo"
    try:
        repo.mkdir()
        run(["git", "init", "-q", "-b", "main"], repo)
        (repo / "executor.py").write_text(BEFORE)
        (repo / "test_executor.py").write_text(TEST)
        run(["git", "add", "-A"], repo)
        run(["git"] + GIT_ID + ["commit", "-q", "-m", "Executor approves a verified receipt"], repo)
        run(["entire", "enable", "--agent", "claude-code"], repo, env=dict(os.environ, ACCESSIBLE="1"))
        run(["git", "add", "-A"], repo)
        run(["git"] + GIT_ID + ["commit", "-q", "-m", "Turn on Entire session tracking"], repo)
        reply = run(["claude", "-p", PROMPT, "--model", "sonnet", "--permission-mode", "acceptEdits",
                     "--allowedTools", "Read,Edit,Write", "--setting-sources", "project,local",
                     "--exclude-dynamic-system-prompt-sections"], repo, stdin=subprocess.DEVNULL)
        passed = tests_pass(repo)
        run(["git", "add", "executor.py", "test_executor.py"], repo)
        run(["git"] + GIT_ID + ["commit", "-q", "-m",
                                "Refuse an approval when the files changed after the trial restore"], repo)
        sha = run(["git", "rev-parse", "HEAD"], repo).strip()
        trailer = run(["git", "log", "-1", "--format=%(trailers:key=Entire-Checkpoint,valueonly)"], repo).strip()
        if not trailer:
            print("Entire did not tie a checkpoint to the commit.")
            return 1
        meta = json.loads(run(["entire", "checkpoint", "explain", trailer, "--json", "--no-pager"], repo))
        full = run(["entire", "checkpoint", "explain", trailer, "--full", "--no-pager"], repo)
        diff = run(["git", "show", "--format=commit %H%n%s%n%n%(trailers)", sha], repo)

        def clean(text: str) -> str:
            return re.sub(re.escape(str(repo.resolve())) + "|" + re.escape(str(repo)), "demo-repo", text)

        OUT.mkdir(parents=True, exist_ok=True)
        record = {"label": "Real Entire checkpoint (Entire CLI %s) of a Claude Code session in a throwaway "
                           "repository that was never pushed." % run(["entire", "version"], repo).split()[2],
                  "commit": sha, "checkpoint": trailer, "tests_after_change": passed,
                  "agent_reply": reply.strip(),
                  "same_rule_in_ariadne": "ariadne/flow.py _execute: code stale_receipt, "
                                          "'That receipt belonged to the previous version.'",
                  "entire": meta}
        (OUT / "checkpoint.json").write_text(clean(json.dumps(record, indent=1)) + "\n")
        (OUT / "transcript.txt").write_text(clean(full))
        (OUT / "commit.diff").write_text(clean(diff))
        print("checkpoint %s on commit %s, tests: %s" % (trailer, sha[:7], ", ".join(passed)))
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
