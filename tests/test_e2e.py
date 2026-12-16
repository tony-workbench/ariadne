"""The 60-second flow over HTTP, many rounds with random words (the "aha" floor).

Each round: reset, the viewer's word is saved in the shop, Help me make room, the remote
copy is refused, the archive is proved, the person approves, the folder is removed, the
preview renders and the frames are freed, offline restore from the local archive, the
shop reopens on a new address with the same word, the word is edited again and a
refresh shows the edit. Rounds: ARIADNE_E2E_ROUNDS (default 5). Per-round timings go to
ARIADNE_E2E_OUT when set.
"""

import json
import os
import random
import string
import time
import urllib.error
import urllib.request

from tests.helpers import Workspace
from ariadne import app as stage_app
from ariadne import observe
from demo.fake_model_server import FakeModelServer

CHARS = string.ascii_letters + string.digits + " !?.'&#-"


def random_word(rng):
    n = rng.randint(1, 12)
    w = "".join(rng.choice(CHARS) for _ in range(n)).strip() or "A"
    return w


def get(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.read()


def post(url, body=None):
    req = urllib.request.Request(url, data=json.dumps(body or {}).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


class SixtySecondFlow(Workspace):
    def setUp(self):
        super().setUp()
        os.environ["ARIADNE_DWELL_S"] = "0.3"
        self.sim = FakeModelServer("ok", latency_ms=50).start()
        self.stage = stage_app.Stage(self.base, backend="sim", sim_url=self.sim.url)
        self.stage.reset_ui()
        self.stage.start_shop()
        self.httpd = stage_app.serve(self.stage, 0)
        self.B = "http://127.0.0.1:%d" % self.httpd.server_address[1]

    def tearDown(self):
        self.stage.stop_shop()
        self.httpd.shutdown()
        self.httpd.server_close()
        self.sim.stop()
        os.environ.pop("ARIADNE_DWELL_S", None)
        super().tearDown()

    def state(self):
        return json.loads(get(self.B + "/api/state"))

    def wait(self, frames, timeout=30.0, seen=None):
        t0 = time.time()
        while time.time() - t0 < timeout:
            s = self.state()
            if seen is not None and (not seen or seen[-1] != s["frame"]):
                seen.append(s["frame"])
            if s["frame"] in frames:
                return s
            if s.get("error") and s["frame"] not in frames:
                pass
            time.sleep(0.03)
        self.fail("waited for %s, last frame %s, error %s" % (frames, s["frame"], s.get("error")))

    def one_round(self, word):
        t = {}
        seen = []
        t0 = time.time()
        code, _ = post(self.B + "/api/reset")
        self.assertEqual(code, 200)
        s = self.wait({"start"}, seen=seen)
        self.assertEqual(s["local_sign"], "OPEN")
        self.assertEqual(s["short_mib"], 16.0)
        old_shop = s["shop_url"]
        # viewer's word, saved in the shop like the browser form does
        code, _ = post(s["shop_url"] + "api/sign", {"text": word})
        self.assertEqual(code, 200)
        s = self.wait({"saved"}, seen=seen)
        self.assertEqual(s["local_sign"], word)
        t1 = time.time()
        post(self.B + "/api/make-room")
        s = self.wait({"route_failed"}, seen=seen)
        self.assertEqual(s["remote_sign"], "OPEN")
        t["remote_refused_s"] = round(time.time() - t1, 2)
        s = self.wait({"verified"}, seen=seen)
        t["verified_s"] = round(time.time() - t1, 2)
        r = s["receipt"]
        self.assertEqual(r["checked_files"], r["file_count"])
        self.assertEqual(r["sign_at_verify"], word)
        self.assertTrue(r["launch_check"]["ok"] and r["launch_check"]["sign_matches"])
        self.assertGreaterEqual(r["net_mib"], 16.0)
        self.assertTrue(s["consent"])
        t2 = time.time()
        post(self.B + "/api/approve")
        s = self.wait({"rendered"}, timeout=40, seen=seen)
        t["removed_and_rendered_s"] = round(time.time() - t2, 2)
        self.assertFalse(s["project"]["exists"])
        self.assertTrue(s["render"]["cache_released"])
        self.assertEqual(s["quota"]["render_cache"], 0.0)
        png = get(self.B + "/preview/" + s["render"]["preview"].split("/")[-1])
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        self.assertIn(b"acTL", png)
        t3 = time.time()
        post(self.B + "/api/restore")
        s = self.wait({"reopened"}, timeout=40, seen=seen)
        t["restore_s"] = round(time.time() - t3, 2)
        self.assertEqual(s["local_sign"], word)
        self.assertNotEqual(s["shop_url"], old_shop, "new server, new address")
        self.assertEqual(s["restore"]["remote_connects"], 0)
        self.assertEqual(json.loads(get(s["shop_url"] + "sign.json"))["text"], word)
        self.assertIn(b'data-testid="sign"', get(s["shop_url"]))
        # keep working: edit and refresh
        edited = (word + "!")[:20]
        code, _ = post(s["shop_url"] + "api/sign", {"text": edited})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(get(s["shop_url"] + "sign.json"))["text"], edited)
        s = self.state()
        self.assertEqual(s["frame"], "reopened")
        self.assertEqual(s["local_sign"], edited)
        t["total_s"] = round(time.time() - t0, 2)
        expected = ["start", "saved", "thinking", "route_failed", "verified", "removing",
                    "rendering", "rendered", "restoring", "reopened"]
        # polling may skip a short frame, but never shows one out of order
        idx = [expected.index(f) for f in seen if f in expected]
        self.assertEqual(idx, sorted(idx), seen)
        self.assertEqual([f for f in seen if f not in expected + ["resetting"]], [], seen)
        # replay for this round verifies
        rep = json.loads(get(self.B + "/api/replay"))
        self.assertTrue(rep["check"]["ok"], rep["check"]["lines"])
        self.assertEqual(rep["check"]["recomputed"]["restored_sign"], word)
        return dict(t, word=word, frames=seen)

    def test_many_rounds_random_words(self):
        rounds = int(os.environ.get("ARIADNE_E2E_ROUNDS", "5"))
        seed = int(os.environ.get("ARIADNE_E2E_SEED", str(int(time.time()))))
        rng = random.Random(seed)
        words = ["KIWI 7", "Bao!", "x"] + [random_word(rng) for _ in range(max(0, rounds - 3))]
        results = []
        for i, w in enumerate(words[:rounds]):
            res = self.one_round(w)
            res["round"] = i + 1
            results.append(res)
        out = os.environ.get("ARIADNE_E2E_OUT")
        if out:
            with open(out, "w") as fh:
                json.dump({"seed": seed, "rounds": len(results), "passed": len(results),
                           "results": results}, fh, indent=1)

    def test_live_failure_stale_then_second_word(self):
        """The one failure shown on stage: change the sign after Trial restore done."""
        post(self.B + "/api/reset")
        s = self.wait({"start"})
        post(s["shop_url"] + "api/sign", {"text": "FIRST"})
        self.wait({"saved"})
        post(self.B + "/api/make-room")
        s = self.wait({"verified"})
        post(s["shop_url"] + "api/sign", {"text": "SECOND"})
        post(self.B + "/api/approve")
        s = self.wait({"stale"})
        self.assertTrue(s["project"]["exists"])
        self.assertEqual(s["local_sign"], "SECOND")
        self.assertEqual(s["error"]["message"], "That receipt belonged to the previous version.")
        post(self.B + "/api/check-again")
        s = self.wait({"verified"})
        self.assertEqual(s["receipt"]["sign_at_verify"], "SECOND")
        post(self.B + "/api/approve")
        self.wait({"rendered"}, timeout=40)
        post(self.B + "/api/restore")
        s = self.wait({"reopened"}, timeout=40)
        self.assertEqual(s["local_sign"], "SECOND")
        rep = json.loads(get(self.B + "/api/replay"))
        self.assertTrue(rep["check"]["ok"])
        self.assertEqual(rep["check"]["recomputed"]["stale_refusals"], 1)

    def test_thirty_second_version_skips_render(self):
        """Plan p.4: the 30-second version removes and reopens offline, no preview render."""
        code, out = post(self.B + "/api/version", {"version": "30s"})
        self.assertEqual((code, out["skip_render"]), (200, True))
        self.assertEqual(post(self.B + "/api/version", {"version": "90s"})[0], 400)
        post(self.B + "/api/reset")
        s = self.wait({"start"})
        post(s["shop_url"] + "api/sign", {"text": "PLUM 3"})
        self.wait({"saved"})
        post(self.B + "/api/make-room")
        self.wait({"verified"})
        seen = []
        post(self.B + "/api/approve")
        s = self.wait({"removed"}, timeout=40, seen=seen)
        self.assertNotIn("rendering", seen)
        self.assertFalse(s["project"]["exists"])
        self.assertFalse((s.get("render") or {}).get("preview"))
        post(self.B + "/api/restore")
        s = self.wait({"reopened"}, timeout=40)
        self.assertEqual(s["local_sign"], "PLUM 3")
        rep = json.loads(get(self.B + "/api/replay"))
        self.assertTrue(rep["check"]["ok"], rep["check"]["lines"])
        post(self.B + "/api/version", {"version": "60s"})
        self.assertFalse(self.state()["skip_render"])

    def test_damaged_video_clip_keeps_restore(self):
        """A damaged source clip stops only the preview: the screen shows "removed",
        the archive stays and the word comes back offline."""
        post(self.B + "/api/reset")
        s = self.wait({"start"})
        clip = self.stage.layout.fixed / "media-library" / "shop-clip.avi"
        with open(clip, "r+b") as fh:
            fh.seek(clip.stat().st_size // 2)
            fh.truncate()
        post(s["shop_url"] + "api/sign", {"text": "FIG 4"})
        self.wait({"saved"})
        post(self.B + "/api/make-room")
        self.wait({"verified"})
        post(self.B + "/api/approve")
        s = self.wait({"removed", "rendered"}, timeout=40)
        self.assertEqual(s["frame"], "removed")
        self.assertEqual(s["render"]["error"]["code"], "render_failed")
        self.assertEqual(list(self.stage.layout.render_cache.glob("*/frame-*.rgb")), [])
        post(self.B + "/api/restore")
        s = self.wait({"reopened"}, timeout=40)
        self.assertEqual(s["local_sign"], "FIG 4")
        rep = json.loads(get(self.B + "/api/replay"))
        self.assertTrue(rep["check"]["ok"], rep["check"]["lines"])

    def test_reset_copy_failure_preserves_live_sign(self):
        from unittest.mock import patch
        from demo.reset import reset
        before = self.state()
        self.assertIsNotNone(before["local_sign"])
        with patch("demo.reset.shutil.copytree", side_effect=OSError("copy interrupted")):
            with self.assertRaisesRegex(OSError, "copy interrupted"):
                reset(self.base)
        self.assertEqual(self.state()["local_sign"], before["local_sign"])

    def test_viewer_changes_goal(self):
        post(self.B + "/api/reset")
        s = self.wait({"start"})
        post(s["shop_url"] + "api/sign", {"text": "WIDE"})
        self.wait({"saved"})
        post(self.B + "/api/goal", {"need_mib": 200})
        post(self.B + "/api/make-room")
        s = self.wait({"not_enough"})
        self.assertTrue(s["project"]["exists"])
        self.assertIsNone(s["consent"])

    def test_stage_pages_served(self):
        for path in ("/", "/replay", "/still", "/compare", "/site/compare.json", "/site/stage.js", "/site/stage.css"):
            self.assertTrue(get(self.B + path))
        rep = json.loads(get(self.B + "/api/replay?src=replay-sample.json"))
        self.assertTrue(rep["check"]["ok"], rep["check"]["lines"])
        self.assertEqual(rep["summary"]["restored_sign"], rep["summary"]["local_sign"])
        for bad in ("../ariadne/app.py", "fixtures%2Fstart.json", "stage.html", "nope.json", "compare.json"):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                get(self.B + "/api/replay?src=" + bad)
            caught.exception.close()
