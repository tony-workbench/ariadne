"""The chain behind ./verify.sh (plan p.11): in a new temp folder, with no account,
generate -> change the word -> refuse the old approval -> trial restore -> clean ->
reopen offline -> check the new word and the bytes. Any failed step exits non-zero.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from ariadne import flow, observe, replay  # noqa: E402
from ariadne.common import MIB, AriadneError, Layout, canonical_digest, write_json_atomic  # noqa: E402
from ariadne.render import render_preview  # noqa: E402
from ariadne.scan import scan_project  # noqa: E402
from demo.generate import generate_pristine  # noqa: E402
from demo.reset import reset  # noqa: E402

STEPS = []


def step(name, ok, detail=""):
    STEPS.append({"step": name, "ok": bool(ok), "detail": detail})
    print("%s  %s%s" % ("PASS" if ok else "FAIL", name, ("  (" + detail + ")") if detail else ""))
    if not ok:
        raise SystemExit(1)


def sign(layout, word):
    write_json_atomic(layout.project_dir("projects/shop-app") / "sign.json", {"text": word})


OFFLINE_CHILD = r"""
import sys, json, socket, fcntl, struct
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
f = struct.unpack('16sH', fcntl.ioctl(s, 0x8913, struct.pack('16sH22x', b'lo', 0))[:18])[1]
fcntl.ioctl(s, 0x8914, struct.pack('16sH22x', b'lo', f | 1))
try:
    socket.create_connection(('1.1.1.1', 443), timeout=2); online = True
except OSError:
    online = False
from pathlib import Path
from ariadne.common import Layout
from ariadne import flow, observe
observe.install(); observe.begin('restore')
L = Layout(Path(sys.argv[1]))
res = flow.restore_offline(L, sys.argv[2])
observe.end()
print(json.dumps({'online': online, 'sign': res['sign'], 'remote': observe.snapshot()['phase_remote'].get('restore', 0)}))
"""


def restore_offline(layout, run_id):
    """Linux: a child process in an empty network namespace (no network at all).
    Elsewhere: in this process, counting every non-loopback connection attempt."""
    if shutil.which("unshare"):
        probe = subprocess.run(["unshare", "-rn", sys.executable, "-c", "pass"], capture_output=True)
        if probe.returncode == 0:
            r = subprocess.run(["unshare", "-rn", sys.executable, "-c", OFFLINE_CHILD,
                                str(layout.base), run_id], capture_output=True, text=True,
                               env=dict(os.environ, PYTHONPATH=str(REPO)), timeout=120)
            if r.returncode != 0:
                step("restore with the network off", False, r.stderr.strip()[-300:])
            out = json.loads(r.stdout.strip().splitlines()[-1])
            out["how"] = "child process in an empty network namespace (unshare -rn)"
            return out
    observe.install()
    observe.begin("restore")
    res = flow.restore_offline(layout, run_id)
    observe.end()
    return {"online": None, "sign": res["sign"], "remote": observe.snapshot()["phase_remote"].get("restore", 0),
            "how": "same process; non-loopback connections counted by an audit hook"}


def main() -> int:
    t0 = time.time()
    tmp = Path(tempfile.mkdtemp(prefix="ariadne-verify-"))
    try:
        base = tmp / "base"
        base.mkdir()
        (base / ".ariadne-demo-base").write_text("verify.sh\n")
        L = Layout(base)
        sizes = generate_pristine(L)
        reset(base)
        step("generate synthetic workspace", L.project_dir("projects/shop-app").is_dir(),
             "project %.1f MiB, synthetic logs %.1f MiB" % (sizes["project_bytes"] / MIB, sizes["log_bytes"] / MIB))

        sign(L, "TEAL 1")
        cmp = flow.compare_base(L, "P1")
        step("remote copy refused (word missing)", cmp["status"] == "mismatch", "%d changed file" % cmp["changed_files"])

        r1 = flow.prove_archive(L, "P1", 16 * MIB)
        c1 = flow.create_consent(L, r1["run_id"])
        step("trial restore of the first word", r1["state"] == "verified", "%d files checked" % r1["checked_files"])

        sign(L, "TEAL 2")
        try:
            flow.execute_removal(L, c1["consent_id"])
            refused = False
        except AriadneError as exc:
            refused = exc.code == "stale_receipt"
        step("old approval refused after the word changed", refused and L.project_dir("projects/shop-app").is_dir())

        r2 = flow.prove_archive(L, "P1", 16 * MIB)
        step("trial restore of the new word", r2["state"] == "verified" and r2["sign_at_verify"] == "TEAL 2",
             "net %.1f MiB" % (r2["net_bytes"] / MIB))
        c2 = flow.create_consent(L, r2["run_id"])
        flow.execute_removal(L, c2["consent_id"])
        step("original folder removed, archive kept", not L.project_dir("projects/shop-app").exists()
             and (L.workspace / r2["archive_location"]).is_file())

        rp = render_preview(L)
        step("preview rendered, temp frames released", rp["cache_released"] and rp["preview_bytes"] > 0,
             "%d frames" % rp["frames"])

        off = restore_offline(L, r2["run_id"])
        step("reopened with the network off", off["sign"] == "TEAL 2" and off["remote"] == 0 and off["online"] is not True,
             off["how"])

        restored = scan_project(L, "P1")
        same = canonical_digest(restored["files"]) == r2["manifest_digest"]
        step("restored bytes match the manifest", same, "%d files" % len(restored["files"]))

        sign(L, "TEAL 3")
        step("sign edited again after restore", json.loads((L.project_dir("projects/shop-app") / "sign.json").read_text())["text"] == "TEAL 3")

        data = replay.build(L)
        chk = replay.verify(data)
        step("replay recomputes every number", chk["ok"], "%d events" % data["event_count"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("chain: %d steps passed in %.1f s" % (len(STEPS), time.time() - t0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
