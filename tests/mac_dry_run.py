"""Cloud dry run of run_on_mac.sh before anything runs on the Mac.

Runs the real script with macOS stand-ins and injected failures:
  - PATH holds only the tools a stock Mac has (no unshare, uname says Darwin),
  - Python 3.15 (what the Mac used on Dec 13) for the full run, and Python 3.9 (the oldest
    we support) for verify.sh, when uv can find them,
  - a disk that acts like APFS (tests/apfs_shim): names that differ only in case are one
    file, and a removed folder's identity is not reused,
  - a fake Chrome (tests/fake_chrome.py) that gives the page 87 px less than the window,
    shoots the whole window, and reports layout faults found by tests/layout_check.py;
    on the still, replay and comparison pages it runs the real site/page-measure.js in a
    small DOM (tests/mini_dom.js) to decide whether the page loaded; it can also crash or
    return nothing,
  - the simulated model in timeout mode during the live run.
Then it checks that the dry run would have caught each Dec 13 Mac failure, by putting the
old fault back into a copy of the repo and expecting a failure ("canary" cases).
Writes evidence/mac-dry-run.json. Exit non-zero if any case does not behave as expected.

Stubbed here (cannot be checked in the cloud, only on the Mac): Chrome's own drawing (the
layout comes from WeasyPrint, which runs no JavaScript and has other fonts), Chrome's DOM
beyond what tests/mini_dom.js models (no CSS display rules, no layout sizes, the page's own
fetch scripts do not run: the data is filled in by Python), Chrome's real
viewport inset and screenshot size on macOS (screens.py measures both on the Mac), macOS
fonts, APFS habits other than letter case and folder identity, macOS df/awk/mktemp output
beyond what the script parses, Gatekeeper prompts, the Mac's real disk speed.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MAC_TOOLS = ["bash", "sh", "env", "mkdir", "date", "df", "awk", "tee", "grep", "rm", "mktemp",
             "dirname", "cat", "sed", "ls", "git", "head", "tail", "wc", "sleep", "cp", "mv", "tr"]


def find_python(version):
    try:
        p = subprocess.run([os.path.expanduser("~/.local/bin/uv"), "python", "find", version],
                           capture_output=True, text=True)
        if p.returncode == 0 and p.stdout.strip():
            return p.stdout.strip().splitlines()[-1]
    except OSError:
        pass
    return None


def shim(tmp: Path, py: str, name: str) -> Path:
    b = tmp / ("bin-" + name)
    b.mkdir()
    for t in MAC_TOOLS:
        real = shutil.which(t)
        if real:
            os.symlink(real, b / t)
    # python3 starts with the APFS shim on its path, also when verify.sh sets PYTHONPATH
    (b / "python3").write_text('#!/bin/sh\nexport PYTHONPATH="%s${PYTHONPATH:+:$PYTHONPATH}"\nexec "%s" "$@"\n'
                               % (REPO / "tests" / "apfs_shim", py))
    (b / "python3").chmod(0o755)
    node = shutil.which("node") or "/opt/node22/bin/node"
    if Path(node).exists():
        os.symlink(node, b / "node")
    (b / "uname").write_text('#!/bin/sh\nif [ "$1" = "-r" ]; then echo 24.1.0; else echo Darwin; fi\n')
    (b / "uname").chmod(0o755)
    # the fake Chrome runs on the cloud Python, which has WeasyPrint for the layout
    (b / "fake-chrome").write_text('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, REPO / "tests" / "fake_chrome.py"))
    (b / "fake-chrome").chmod(0o755)
    return b


def run(cmd, env, cwd=REPO, timeout=2400):
    t0 = time.time()
    p = subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout + p.stderr, round(time.time() - t0, 1)


def copy_repo(dst: Path) -> Path:
    files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=str(REPO),
                           capture_output=True, text=True, check=True).stdout.split("\n")
    for f in filter(None, files):
        src = REPO / f
        if src.is_file():
            (dst / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst / f)
    return dst


def edit(path: Path, old: str, new: str):
    s = path.read_text()
    if old not in s:
        raise SystemExit("canary edit failed: %r not in %s" % (old[:50], path))
    path.write_text(s.replace(old, new))


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="ariadne-macdry-"))
    py15 = find_python("3.15") or sys.executable
    py9 = find_python("3.9")
    b15 = shim(tmp, py15, "315")
    disk = tmp / "disk"     # everything the runs write goes here, and acts like APFS
    disk.mkdir()
    env = {"PATH": str(b15), "HOME": str(disk), "TMPDIR": str(disk), "APFS_ROOT": str(disk),
           "LANG": "en_US.UTF-8", "CHROME": str(b15 / "fake-chrome"), "ARIADNE_E2E_ROUNDS": "1",
           "ARIADNE_DWELL_S": "1.0"}
    cases = []

    def case(name, cmd, extra, expect_code, expect_text, cwd=REPO, refuse_text=()):
        e = dict(env, **extra)
        code, out, secs = run(cmd, e, cwd)
        ok = ((code == expect_code) if expect_code is not None else code != 0) and \
            all(t in out for t in expect_text) and not any(t in out for t in refuse_text)
        cases.append({"case": name, "exit": code, "expected_exit": expect_code if expect_code is not None else "not 0",
                      "ok": ok, "seconds": secs, "missing_text": [t for t in expect_text if t not in out],
                      "tail": out.strip().splitlines()[-8:]})
        print(("PASS " if ok else "FAIL ") + name + " (exit %d, %.1f s)" % (code, secs), flush=True)
        if not ok:
            print("\n".join(out.strip().splitlines()[-30:]), flush=True)
        return out

    out_dir = disk / "screens"
    # 1. the whole Mac script as the Mac would run it
    case("full run, Python %s, APFS-like disk, Chrome page 87 px short" % py_version(py15),
         ["bash", "run_on_mac.sh"], {}, 0, ["PASS python", "PASS verify.sh", "PASS screens", "all passed"])
    log = (REPO / "evidence" / "mac-run" / "run.log")
    log_text = log.read_text() if log.is_file() else ""
    rep_path = REPO / "evidence" / "mac-run" / "screens" / "report.json"
    rep = json.loads(rep_path.read_text()) if rep_path.is_file() else {}
    sizes = sorted({tuple(f["measure"].get("png_size", [])) for f in rep.get("frames", [])})
    cases.append({"case": "screens found the window for 900 and 813 and every PNG is 1440 x 900",
                  "ok": rep.get("window_heights") == {"900": 987, "813": 900} and sizes == [(1440, 900)],
                  "window_heights": rep.get("window_heights"), "png_sizes": [list(s) for s in sizes]})
    print(("PASS " if cases[-1]["ok"] else "FAIL ") + cases[-1]["case"], flush=True)
    cases.append({"case": "verify.sh ran every step and printed a summary",
                  "ok": log_text.count("PASS  ") >= 5 and "== Summary" in log_text})
    print(("PASS " if cases[-1]["ok"] else "FAIL ") + cases[-1]["case"], flush=True)
    # 2. the oldest Python we support
    if py9:
        b9 = shim(tmp, py9, "39")
        case("verify.sh on Python %s, APFS-like disk" % py_version(py9), ["bash", "verify.sh"],
             {"PATH": str(b9)}, 0, ["ALL CHECKS PASSED (5)"])
    else:
        cases.append({"case": "verify.sh on Python 3.9", "ok": False, "error": "uv found no Python 3.9"})
    # 3. Chrome that gives the page the whole window and shoots only the page
    case("Chrome with no inset, page-only screenshots", ["python3", "demo/screens.py", "--out", str(out_dir)],
         {"FAKE_CHROME_INSET": "0", "FAKE_CHROME_SHOT": "page"}, 0, ["frames checked, 0 failed"])
    # 4. failures the script must report, not hide
    case("Chrome missing", ["bash", "run_on_mac.sh"], {"CHROME": str(tmp / "nope")}, 2, ["FAIL chrome"])
    case("Chrome crashes", ["python3", "demo/screens.py", "--out", str(out_dir)],
         {"FAKE_CHROME_MODE": "crash"}, 1, ["STOPPED: could not read what the browser drew"])
    case("Chrome returns no result", ["python3", "demo/screens.py", "--out", str(out_dir)],
         {"FAKE_CHROME_MODE": "nodom"}, 1, ["STOPPED: could not read what the browser drew"])
    case("model times out in the live run", ["python3", "demo/screens.py", "--out", str(out_dir)],
         {"ARIADNE_SIM_MODE": "timeout"}, 1, ["STOPPED: live run stopped at 'agent_stopped' (timeout)"])
    # 5. canaries: put each Dec 13 fault back in a copy and expect the dry run to catch it
    can = copy_repo(tmp / "canary")
    edit(can / "tests" / "test_scan.py",
         '''        names = os.listdir(self.root)
        if "sign.json" in names and "Sign.JSON" in names:
            self.assertRefused("case_collision")   # case-sensitive disk: two files, refused
        else:''',
         '''        self.assertRefused("case_collision")
        if False:''')
    case("canary: old case-collision test fails on the APFS-like disk", [py15_wrapped(b15), "-m", "unittest",
         "tests.test_scan"], {"PYTHONPATH": str(can)}, None, ["test_case_collision_on_this_disk", "FAILED ("], cwd=can)
    edit(can / "demo" / "compare.py", '        refresh_root_identity(L, "P1")\n', "")
    case("canary: comparison without refreshing the folder identity fails (root_changed)",
         [py15_wrapped(b15), "-m", "unittest", "tests.test_compare"], {"PYTHONPATH": str(can)}, None,
         ["root_changed", "FAILED ("], cwd=can)
    css = can / "site" / "stage.css"
    # the Dec 13 layout: a middle row that grows with fixed-height content, and no [hidden] rule
    edit(css, "grid-template-rows: 64px minmax(0, 1fr) 118px;", "grid-template-rows: 64px 1fr 118px;")
    edit(css, ".center { flex: 1 1 0; width: 100%; display: flex; align-items: center; justify-content: center;\n"
              "          min-height: 0; }",
         ".center { flex: 1 1 auto; width: 100%; display: flex; align-items: center; justify-content: center; }")
    edit(css, "min-height: 0; overflow: hidden; }", "overflow: visible; }")
    edit(css, ".shop-mock { width: 980px; height: 100%; max-height: 430px;", ".shop-mock { width: 980px; height: 430px;")
    edit(css, ".shop-frame { width: 980px; height: 100%; max-height: 430px;", ".shop-frame { width: 980px; height: 430px;")
    edit(css, "[hidden] { display: none !important; }", "")
    # the run2 still/replay/comparison pages: the comparison ran past one screen, the replay numbers past 900 px
    cmp_html, rep_html = can / "site" / "compare.html", can / "site" / "replay.html"
    edit(cmp_html, ".cmp h1 { font: 700 44px/1.15 var(--sans); margin: 22px 0 6px; }",
         ".cmp h1 { font: 700 54px/1.15 var(--sans); margin: 32px 0 8px; }")
    edit(cmp_html, "padding: 10px 0;", "padding: 18px 0;")
    edit(cmp_html, "grid-template-columns: 280px 1fr 1fr; gap: 20px;", "grid-template-columns: 340px 1fr 1fr; gap: 24px;")
    edit(rep_html, "padding: 12px 20px; }", "padding: 20px 22px; }")
    edit(rep_html, ".num .v { font-size: 34px; font-weight: 700; margin: 2px 0;",
         ".num .v { font-size: 40px; font-weight: 700; margin: 6px 0;")
    edit(rep_html, ".replay h1 { font-size: 50px; margin: 12px 0 6px; }", ".replay h1 { font-size: 54px; margin: 18px 0 10px; }")
    # the run3 load check: it read document.body.textContent, which holds the page's own script source
    edit(can / "site" / "page-measure.js", "    var text = root.innerText;", "    var text = document.body.textContent;")
    for p in (can / "site" / "fixtures").glob("*.png"):
        p.unlink()
    (b15 / "fake-chrome-canary").write_text('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, can / "tests" / "fake_chrome.py"))
    (b15 / "fake-chrome-canary").chmod(0o755)
    out = case("canary: old layout faults are caught by screens.py",
               ["python3", "demo/screens.py", "--out", str(disk / "canary-screens")],
               {"PYTHONPATH": str(can), "CHROME": str(b15 / "fake-chrome-canary")}, 1,
               ["outside the window", "broken picture", "space-short box shown",
                "FAIL page compare", "more than one 900 px screen", "FAIL page replay", "below the first screen",
                "FAIL page still", "the page did not load its data"],
               cwd=can)
    del out
    shutil.rmtree(REPO / "evidence" / "mac-run", ignore_errors=True)  # the dry run's output is not Mac evidence
    shutil.rmtree(tmp, ignore_errors=True)
    report = {"made_by": "tests/mac_dry_run.py", "python_full_run": py_version(py15),
              "python_oldest": py_version(py9) if py9 else None,
              "stubbed": re.sub(r"\s+", " ", __doc__.split("Stubbed here")[1]).strip(), "cases": cases,
              "ok": all(c["ok"] for c in cases)}
    text = json.dumps(report, indent=1) + "\n"
    # no machine paths in the evidence
    for path, name in ((str(tmp), "<dry-run temp>"), (str(REPO), "<repo>"), (os.path.expanduser("~"), "<home>")):
        text = text.replace(path, name)
    text = re.sub(r"/(?:root|home/\w+|Users/\w+)/[^\s\"']*", "<path>", text)
    text = re.sub(r"/tmp/[^\s\"']*", "<temp path>", text)
    (REPO / "evidence" / "mac-dry-run.json").write_text(text)
    print("dry run: %d/%d cases as expected" % (sum(c["ok"] for c in cases), len(cases)))
    return 0 if report["ok"] else 1


def py_version(py):
    return subprocess.run([py, "--version"], capture_output=True, text=True).stdout.strip()


def py15_wrapped(b):
    return str(b / "python3")


if __name__ == "__main__":
    raise SystemExit(main())
