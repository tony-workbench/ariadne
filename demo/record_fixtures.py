"""Drive a real stage through every screen state and save /api/state for each one.

The saved facts (site/fixtures/<frame>.json) come from real runs, not hand-written
JSON. They let the stage draw any frame without a live shop server (?fixture=name),
which is how the 1440 x 900 screenshots are taken, and they feed tests/ui_check.js.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from ariadne import app as stage_app  # noqa: E402
from ariadne import flow  # noqa: E402
from demo.fake_model_server import FakeModelServer  # noqa: E402
from demo.reset import reset  # noqa: E402

OUT = REPO / "site" / "fixtures"


def _get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.loads(r.read().decode())


def _post(url, body=None):
    req = urllib.request.Request(url, data=json.dumps(body or {}).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return {"http": e.code}


class Recorder:
    def __init__(self, base: Path):
        os.environ["ARIADNE_DWELL_S"] = "1.0"
        self.sim = FakeModelServer("ok", latency_ms=50).start()
        self.stage = stage_app.Stage(base, backend="sim", sim_url=self.sim.url)
        self.stage.reset_ui()
        self.stage.start_shop()
        self.httpd = stage_app.serve(self.stage, 0)
        self.B = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        self.saved = {}
        self.pictures = {}

    def state(self):
        return _get(self.B + "/api/state")

    def wait(self, frame, timeout=40):
        t0 = time.time()
        while time.time() - t0 < timeout:
            s = self.state()
            if s["frame"] == frame:
                return s
            time.sleep(0.02)
        raise SystemExit("did not reach %s (last %s, error %s)" % (frame, s["frame"], s.get("error")))

    def wait_code(self, code, timeout=40):
        t0 = time.time()
        while time.time() - t0 < timeout:
            s = self.state()
            if s["frame"] == "restore_blocked" and ((s.get("restore") or {}).get("error") or {}).get("code") == code:
                return s
            time.sleep(0.02)
        raise SystemExit("restore was not blocked with %s" % code)

    def keep(self, s, name=None):
        name = name or s["frame"]
        s = dict(s)
        s["shop_url"] = None  # fixtures draw a still copy of the shop, not a live server
        s["shop_port"] = None
        s["recorded_from_real_run"] = True
        prev = (s.get("render") or {}).get("preview")
        if prev:  # the stage shows the real preview of this run in recorded-facts mode too
            src = self.stage.layout.workspace / prev
            self.pictures[Path(prev).name] = src.read_bytes()
        self.saved[name] = s

    def word(self, w):
        s = self.state()
        _post(s["shop_url"] + "api/sign", {"text": w})
        return self.wait("saved")

    def reset(self):
        _post(self.B + "/api/reset")
        return self.wait("start")

    def run(self):
        self.keep(self.reset())
        self.keep(self.word("KIWI 7"))
        _post(self.B + "/api/make-room")
        self.keep(self.wait("thinking", 10))
        self.keep(self.wait("route_failed"))
        self.keep(self.wait("verified"))
        _post(self.B + "/api/approve")
        self.keep(self.wait("rendering"))
        self.keep(self.wait("rendered"))
        _post(self.B + "/api/restore")
        self.keep(self.wait("reopened"))
        # 30-second version: no render, straight to offline reopen
        self.reset()
        self.word("PLUM 3")
        _post(self.B + "/api/version", {"version": "30s"})
        _post(self.B + "/api/make-room")
        self.wait("verified")
        _post(self.B + "/api/approve")
        self.keep(self.wait("removed"))
        _post(self.B + "/api/restore")
        self.wait("reopened")
        _post(self.B + "/api/version", {"version": "60s"})
        # live failure: stale receipt
        self.reset()
        self.word("FIRST")
        _post(self.B + "/api/make-room")
        s = self.wait("verified")
        _post(s["shop_url"] + "api/sign", {"text": "SECOND"})
        _post(self.B + "/api/approve")
        self.keep(self.wait("stale"))
        # viewer raises the goal
        self.reset()
        self.word("WIDE")
        _post(self.B + "/api/goal", {"need_mib": 200})
        _post(self.B + "/api/make-room")
        self.keep(self.wait("not_enough"))
        _post(self.B + "/api/goal", {"need_mib": 0})
        # damaged archive refused (3-minute version)
        self.reset()
        self.word("CRACK")
        _post(self.B + "/api/fault", {"name": "truncate_archive"})
        _post(self.B + "/api/make-room")
        self.keep(self.wait("prove_failed"))
        # model failure
        self.reset()
        self.word("ELM 5")
        bad = FakeModelServer("invalid_tool").start()
        self.stage.sim_url = bad.url
        _post(self.B + "/api/make-room")
        self.keep(self.wait("agent_stopped"))
        self.stage.sim_url = self.sim.url
        bad.stop()
        # remote copy matches and offline restore not required
        self.reset()
        self.stage.goal["offline_restore"] = False
        _post(self.B + "/api/make-room")
        self.keep(self.wait("remote_matches"))
        self.stage.goal["offline_restore"] = True
        # restore target taken
        self.reset()
        self.word("TAKEN")
        _post(self.B + "/api/make-room")
        self.wait("verified")
        _post(self.B + "/api/approve")
        self.wait("rendered")
        os.environ["ARIADNE_FAKE_DISK_FREE_MIB"] = "10"
        _post(self.B + "/api/restore")
        self.keep(self.wait_code("no_disk_space"), "restore_blocked_no_space")
        del os.environ["ARIADNE_FAKE_DISK_FREE_MIB"]
        L = self.stage.layout
        (L.project_dir("projects/shop-app")).mkdir()
        (L.project_dir("projects/shop-app") / "mine.txt").write_text("not ours")
        _post(self.B + "/api/restore")
        self.keep(self.wait_code("target_exists"))
        # interrupted after staging: isolated
        self.reset()
        self.word("HALT")
        _post(self.B + "/api/make-room")
        self.wait("verified")
        st = flow.load_state(L)
        rid = st["run_id"]
        self.stage.stop_shop()
        staged = L.staging / rid / "shop-app"
        staged.parent.mkdir(parents=True, exist_ok=True)
        os.rename(L.project_dir("projects/shop-app"), staged)
        st.update({"phase": "staged", "staged": staged.relative_to(L.workspace).as_posix()})
        flow.save_state(L, st)
        flow.reconcile(L)
        self.stage.reset_ui()
        self.keep(self.wait("isolated"))
        _post(self.B + "/api/put-back")
        self.keep(self.wait("put_back"))

    def close(self):
        self.stage.stop_shop()
        self.httpd.shutdown()
        self.sim.stop()


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="ariadne-fixtures-"))
    base = tmp / "base"
    base.mkdir()
    (base / ".ariadne-demo-base").write_text("fixtures\n")
    cache = Path(os.environ.get("ARIADNE_TEST_CACHE", Path(tempfile.gettempdir()) / "ariadne-test-cache"))
    if (cache / "pristine" / "pristine.json").exists():
        os.symlink(cache / "pristine", base / "pristine")
    reset(base)
    rec = Recorder(base)
    try:
        rec.run()
    finally:
        rec.close()
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.png"):
        old.unlink()
    for pic, data in rec.pictures.items():
        (OUT / pic).write_bytes(data)
    for name, facts in rec.saved.items():
        (OUT / ("%s.json" % name)).write_text(json.dumps(facts, indent=1, sort_keys=True) + "\n")
    print("Saved %d fixtures: %s" % (len(rec.saved), ", ".join(sorted(rec.saved))))
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
