"""Comparison experiment (plan p.8, "if time allows"; plan p.5-7 for the Mole rule).

On the same resettable demo workspace, from the same snapshot, each method runs three
times. Every run records the version, what the method may write, the scope, the free
space at the start, the net change after it acts, and how many project files can be
brought back. The estimate a method gives before acting and the measured change are
kept in separate columns.

Methods (all inside the sample workspace, synthetic data):
  delete-only   remove the project folder, as a plain cleaner does
  remote-copy   remove the folder and rely on the remote copy to bring it back
  ariadne       prove the local archive, ask, remove, restore offline

Mole is a separate macOS tool. It is not run here: `mo clean` has no option to limit
it to one folder, so by the plan's rule there is no Mole bar. `mo purge --paths` can be
pointed at a folder but only removes build folders (node_modules, target, build, dist,
and the like), which the demo project does not have. No Mole code is copied.

Writes evidence/compare.json and site/compare.json (the page /compare reads it).
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from ariadne import __version__, flow  # noqa: E402
from ariadne.common import MIB, Layout, canonical_digest, write_json_atomic  # noqa: E402
from ariadne.quota import breakdown  # noqa: E402
from ariadne.scan import refresh_root_identity, scan_project  # noqa: E402
from demo.generate import GENERATOR_VERSION, SEED, generate_pristine  # noqa: E402
from demo.reset import reset  # noqa: E402

RUNS = 3
WORDS = ["TEAL 1", "MINT 2", "PEAR 3"]
SCOPE = "projects/shop-app inside the sample workspace (320 MiB quota)"
MOLE = {
    "method": "mole",
    "label": "Mole (independent macOS tool)",
    "ran": False,
    "bar": False,
    "reason": ("Not run. `mo clean` has no option to limit it to one folder, so it cannot "
               "be held to the same scope and, by the plan's rule, gets no bar. "
               "`mo purge --paths` can be pointed at a folder but only removes build folders "
               "(node_modules, target, build, dist and the like); the demo project has none, "
               "and purge deletes permanently. Mole runs on macOS only. No Mole code is copied."),
    "source": "https://raw.githubusercontent.com/tw93/Mole/HEAD/README.md",
}
METHODS = {
    "delete-only": {"label": "Delete only", "may_write": ["projects/shop-app"]},
    "remote-copy": {"label": "Rely on the remote copy", "may_write": ["projects/shop-app"]},
    "ariadne": {"label": "Ariadne", "may_write": ["projects/shop-app", "archives", "receipts",
                                                   "staging", ".ariadne"]},
}


def _sign_file(L: Layout) -> Path:
    return L.project_dir("projects/shop-app") / "sign.json"


def _word_now(L: Layout):
    p = _sign_file(L)
    return json.loads(p.read_text())["text"] if p.is_file() else None


def one_run(base: Path, method: str, word: str) -> dict:
    reset(base)
    L = Layout(base)
    write_json_atomic(_sign_file(L), {"text": word})
    before = scan_project(L, "P1")
    total_files = len(before["files"])
    start = breakdown(L)
    t0 = time.time()
    root = L.project_dir("projects/shop-app")
    if method in ("delete-only", "remote-copy"):
        estimate = start["project"]
        shutil.rmtree(root)
    else:
        receipt = flow.prove_archive(L, "P1", 16 * MIB)
        estimate = receipt["net_bytes"]
        consent = flow.create_consent(L, receipt["run_id"])
        flow.execute_removal(L, consent["consent_id"])
    after_remove = breakdown(L)
    measured = start["used"] - after_remove["used"]
    restored_files = 0
    if method == "remote-copy":
        root.mkdir(parents=True)
        for p in sorted((L.remote / "shop-app").iterdir()):
            shutil.copyfile(p, root / p.name)
        # A re-download makes a new folder. Some file systems (APFS) never reuse the old
        # folder's identity, so the harness registers the new folder before it counts files.
        refresh_root_identity(L, "P1")
        mine = {f["path"]: f["sha256"] for f in before["files"]}
        got = scan_project(L, "P1")
        restored_files = sum(1 for f in got["files"] if mine.get(f["path"]) == f["sha256"])
    elif method == "ariadne":
        flow.restore_offline(L, receipt["run_id"])
        got = scan_project(L, "P1")
        restored_files = total_files if canonical_digest(got["files"]) == before["digest"] else 0
    word_after = _word_now(L)
    return {
        "method": method, "word": word,
        "free_at_start_mib": round(start["free"] / MIB, 1),
        "estimate_net_mib": round(estimate / MIB, 1),
        "measured_net_mib": round(measured / MIB, 1),
        "files_in_project": total_files,
        "files_brought_back": restored_files,
        "word_after_restore": word_after,
        "word_kept": word_after == word,
        "seconds": round(time.time() - t0, 2),
    }


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="ariadne-compare-"))
    try:
        base = tmp / "base"
        base.mkdir()
        (base / ".ariadne-demo-base").write_text("compare\n")
        generate_pristine(Layout(base))
        rows = []
        for method in METHODS:
            for i in range(RUNS):
                r = one_run(base, method, WORDS[i])
                rows.append(r)
                print("%-12s run %d  free %.1f  estimate %.1f  measured %.1f  back %d/%d  word %s" % (
                    method, i + 1, r["free_at_start_mib"], r["estimate_net_mib"], r["measured_net_mib"],
                    r["files_brought_back"], r["files_in_project"], r["word_after_restore"]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    summary = []
    for method, meta in METHODS.items():
        mine = [r for r in rows if r["method"] == method]
        summary.append({
            "method": method, "label": meta["label"], "ran": True, "bar": True,
            "runs": len(mine), "may_write": meta["may_write"], "scope": SCOPE,
            "measured_net_mib": [r["measured_net_mib"] for r in mine],
            "estimate_net_mib": [r["estimate_net_mib"] for r in mine],
            "files_brought_back": [r["files_brought_back"] for r in mine],
            "files_in_project": mine[0]["files_in_project"],
            "word_kept": sum(1 for r in mine if r["word_kept"]),
        })
    summary.append(MOLE)
    out = {
        "label": "Comparison experiment. Synthetic data, sample workspace quota.",
        "made_by": "demo/compare.py",
        "ariadne_version": __version__, "generator_version": GENERATOR_VERSION, "seed": SEED,
        "snapshot": "the same generated workspace, reset before every run",
        "runs_per_method": RUNS, "scope": SCOPE, "methods": summary, "rows": rows,
    }
    for dest in (REPO / "evidence" / "compare.json", REPO / "site" / "compare.json"):
        dest.write_text(json.dumps(out, indent=1) + "\n")
    ok = all(r["word_kept"] for r in rows if r["method"] == "ariadne") and \
        not any(r["word_kept"] for r in rows if r["method"] != "ariadne")
    print("comparison %s" % ("as expected" if ok else "NOT as expected"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
