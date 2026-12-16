"""Real-browser check of the stage at 1440 x 900 (plan p.3, brief B.5).

Needs a Chrome or Chromium binary (--chrome, or $CHROME). For every recorded frame
(site/fixtures) and for five frames of a live run it saves a screenshot and asks the
browser what it actually drew (stage.js ?measure=1, read back with --dump-dom). It then
checks the page 3 rules: title 48-60 px, code word >= 72 px, all text >= 24 px, at most
one main action, at most two helper lines, nothing outside the window, no text cut or
overlapping, no broken picture, the ghost box only when space is short, the badge
"Offline restore" after an offline restore, and the live shop page inside its frame.

Headless Chrome can give the page fewer pixels than the window (the Dec 13 Mac run got
813 of 900). So it first finds the window height that gives the page exactly 900 px and
takes the screenshots there (each PNG must be 1440 x 900), then measures every frame a
second time with a page height of 813 px, so a smaller window still shows everything.
Writes <out>/report.json and exits non-zero if any frame fails or the browser fails.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import struct
import urllib.request
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

MAC_CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
LIVE_FRAMES = ["saved", "route_failed", "verified", "rendered", "reopened"]
PAGE_HEIGHTS = (900, 813)   # the screenshots use the first; the second is measured too
WINDOW = {"h": 900}         # window heights found by find_window(), keyed by page height


def find_chrome(arg):
    for c in (arg, os.environ.get("CHROME"), MAC_CHROME, shutil.which("google-chrome"),
              shutil.which("chromium"), shutil.which("chromium-browser")):
        if c and Path(c).exists():
            return c
    return None


def chrome(binary, profile, args, timeout=40, window_h=900):
    cmd = [binary, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
           "--no-default-browser-check", "--user-data-dir=%s" % profile, "--window-size=1440,%d" % window_h,
           "--force-device-scale-factor=1"] + args
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def measure(binary, profile, url, window_h):
    sep = "&" if "?" in url else "?"
    d = chrome(binary, profile, ["--virtual-time-budget=2500", "--dump-dom", url + sep + "measure=1"],
               window_h=window_h)
    m = re.search(r'<pre id="measure"[^>]*>(.*?)</pre>', d.stdout or "", re.S)
    if d.returncode != 0 or not m:
        raise RuntimeError("could not read what the browser drew for %s" % url)
    return json.loads(html.unescape(m.group(1)))


def find_window(binary, profile, url):
    """Window height that gives the page each of PAGE_HEIGHTS, found by asking the page."""
    found = {}
    for want in PAGE_HEIGHTS:
        h = want
        for _ in range(4):
            got = measure(binary, profile, url, h)["viewport"][1]
            if got == want:
                found[want] = h
                break
            h += want - got
        else:
            raise RuntimeError("no window height gives the page %d px (last page height %s)" % (want, got))
    return found


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        raise RuntimeError("%s is not a PNG" % path)
    return list(struct.unpack(">II", head[16:24]))


def png_keep_top(path, rows):
    """Keep the top `rows` rows of an 8-bit RGB/RGBA PNG (no extra libraries)."""
    data = Path(path).read_bytes()
    pos, chunks = 8, []
    while pos < len(data):
        n, kind = struct.unpack(">I4s", data[pos:pos + 8])
        chunks.append((kind, data[pos + 8:pos + 8 + n]))
        pos += 12 + n
    ihdr = chunks[0][1]
    w, h, depth, ctype = struct.unpack(">IIBB", ihdr[:10])
    if depth != 8 or ctype not in (2, 6) or ihdr[12] != 0:
        raise RuntimeError("cannot crop this PNG (depth %d, colour type %d)" % (depth, ctype))
    bpp = 3 if ctype == 2 else 4
    raw = zlib.decompress(b"".join(c for k, c in chunks if k == b"IDAT"))
    stride = w * bpp
    prev = bytearray(stride)
    out = bytearray()
    for y in range(min(rows, h)):
        f = raw[y * (stride + 1)]
        line = bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for x in range(stride):
            a = line[x - bpp] if x >= bpp else 0
            b = prev[x]
            c = prev[x - bpp] if x >= bpp else 0
            if f == 1:
                line[x] = (line[x] + a) & 255
            elif f == 2:
                line[x] = (line[x] + b) & 255
            elif f == 3:
                line[x] = (line[x] + ((a + b) >> 1)) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        out += b"\x00" + line
        prev = line

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xffffffff)
    new_ihdr = struct.pack(">II", w, min(rows, h)) + ihdr[8:]
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", new_ihdr) +
                           chunk(b"IDAT", zlib.compress(bytes(out), 6)) + chunk(b"IEND", b""))


def shoot(binary, profile, url, png):
    """Screenshot at a page height of 900, then measure at 900 and at 813."""
    r = chrome(binary, profile, ["--virtual-time-budget=2500", "--screenshot=%s" % png, url],
               window_h=WINDOW[900])
    if r.returncode != 0 or not Path(png).is_file() or Path(png).stat().st_size < 1000:
        raise RuntimeError("screenshot failed for %s: %s" % (url, (r.stderr or "")[-300:]))
    size = png_size(png)
    if size[0] == 1440 and size[1] > 900:   # some Chrome builds shoot the whole window
        png_keep_top(png, 900)
        size = png_size(png)
    m = measure(binary, profile, url, WINDOW[900])
    m["png_size"] = size
    m["at_813"] = measure(binary, profile, url, WINDOW[813])
    return m


def shoot_page(binary, profile, url, png):
    """Still, replay and comparison pages: screenshot at a page height of 900 and measure there."""
    r = chrome(binary, profile, ["--virtual-time-budget=2500", "--screenshot=%s" % png, url],
               window_h=WINDOW[900])
    if r.returncode != 0 or not Path(png).is_file() or Path(png).stat().st_size < 1000:
        raise RuntimeError("screenshot failed for %s" % url)
    size = png_size(png)
    if size[0] == 1440 and size[1] > 900:
        png_keep_top(png, 900)
        size = png_size(png)
    m = measure(binary, profile, url, WINDOW[900])
    m["png_size"] = size
    return m


def judge_page(m, page):
    """The still and the comparison are shown on stage, so each fits one 1440 x 900 screen.
    The replay page is a record that may scroll, but its title and numbers are on the first screen."""
    problems = []
    if m.get("viewport") != [1440, 900]:
        problems.append("viewport %s, not 1440 x 900" % m.get("viewport"))
    if m.get("png_size") != [1440, 900]:
        problems.append("screenshot is %s, not 1440 x 900" % m.get("png_size"))
    if not m.get("loaded"):
        problems.append("the page did not load its data")
    if page in ("still", "compare") and (m.get("page_px") or 0) > 900:
        problems.append("page is %s px tall, more than one 900 px screen" % m.get("page_px"))
    if (m.get("key_bottom_px") or 0) > 900:
        problems.append("title or numbers end at %s px, below the first screen" % m.get("key_bottom_px"))
    if (m.get("min_text_px") or 0) < 20:
        problems.append("text at %s px" % m.get("min_text_px"))
    for k, label in (("wider_than_window", "wider than the window"), ("cut_text", "cut-off text"),
                     ("broken_images", "broken picture")):
        if m.get(k):
            problems.append("%s: %s" % (label, ", ".join(m[k][:4])))
    return problems


def judge_one(m, expect_word, page_h):
    problems = []
    if m.get("viewport") != [1440, page_h]:
        problems.append("viewport %s, not 1440 x %d" % (m.get("viewport"), page_h))
    if not (48 <= (m.get("title_px") or 0) <= 60):
        problems.append("title %s px" % m.get("title_px"))
    if m.get("title_cut"):
        problems.append("title cut off")
    if expect_word and (m.get("code_word_px") or 0) < 72:
        problems.append("code word %s px" % m.get("code_word_px"))
    if (m.get("min_text_px") or 0) < 24:
        problems.append("text at %s px (%s)" % (m.get("min_text_px"), m.get("smallest")))
    if m.get("primary_buttons", 0) > 1:
        problems.append("%d main actions" % m["primary_buttons"])
    if m.get("helper_lines", 0) > 2:
        problems.append("%d helper lines" % m["helper_lines"])
    if m.get("outside_viewport"):
        problems.append("outside the window: %s" % ", ".join(m["outside_viewport"]))
    if m.get("cut_text"):
        problems.append("text cut: %s" % "; ".join(m["cut_text"]))
    if m.get("overlaps"):
        problems.append("text overlaps: %s" % "; ".join(m["overlaps"]))
    if m.get("broken_images"):
        problems.append("broken picture: %s" % ", ".join(m["broken_images"]))
    if "ghost_expected" in m and bool(m.get("ghost_shown")) != bool(m.get("ghost_expected")):
        problems.append("space-short box %s" % ("shown when not short" if m.get("ghost_shown") else "missing"))
    if m.get("frame") == "reopened" and m.get("net_badge") != "Offline restore":
        problems.append("badge reads '%s' after an offline restore" % m.get("net_badge"))
    if m.get("shop_live") and m.get("shop_content_px") and m.get("shop_frame_px") is not None \
            and m["shop_content_px"] > m["shop_frame_px"] + 1:
        problems.append("live shop page needs %s px, frame is %s px" % (m["shop_content_px"], m["shop_frame_px"]))
    return problems


def judge(m, expect_word):
    problems = judge_one(m, expect_word, 900)
    if "png_size" in m and m["png_size"] != [1440, 900]:
        problems.append("screenshot is %s, not 1440 x 900" % m["png_size"])
    if "at_813" in m:
        problems += ["at 813 px: " + p for p in judge_one(m["at_813"], expect_word, 813)]
    return problems


WORD_FRAMES = {"saved", "route_failed", "checking_again", "stale", "reopened"}


def get(url):
    with urllib.request.urlopen(url, timeout=10) as r:  # nosec B310 - loopback only
        return json.loads(r.read().decode())


def post(url, body=None):
    req = urllib.request.Request(url, data=json.dumps(body or {}).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:  # nosec B310 - loopback only
        return json.loads(r.read().decode())


def wait(base_url, frame, timeout=60):
    t0 = time.time()
    s = {}
    while time.time() - t0 < timeout:
        s = get(base_url + "/api/state")
        if s["frame"] == frame:
            return s
        if s["frame"] in ("agent_stopped", "prove_failed") and frame not in ("agent_stopped", "prove_failed"):
            raise RuntimeError("live run stopped at '%s' (%s)" % (s["frame"], (s.get("agent") or {}).get("code")))
        time.sleep(0.05)
    raise RuntimeError("live run never reached '%s' (last '%s')" % (frame, s.get("frame")))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome")
    ap.add_argument("--out", default=str(REPO / "evidence" / "screens"))
    ap.add_argument("--base", default=None, help="demo base folder (default: a new temp folder)")
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    binary = find_chrome(args.chrome)
    report = {"chrome": binary, "frames": [], "ok": False}
    if not binary:
        report["error"] = "No Chrome or Chromium found. Pass --chrome or set CHROME."
        (out / "report.json").write_text(json.dumps(report, indent=1) + "\n")
        print(report["error"])
        return 2
    os.environ.setdefault("ARIADNE_DWELL_S", "8")  # hold the refusal long enough to photograph it
    from ariadne import app as stage_app
    from demo.fake_model_server import FakeModelServer
    from demo.reset import reset
    from demo.generate import generate_pristine, pristine_ok
    from ariadne.common import Layout
    tmp = Path(tempfile.mkdtemp(prefix="ariadne-screens-"))
    base = Path(args.base) if args.base else tmp / "base"
    base.mkdir(parents=True, exist_ok=True)
    (base / ".ariadne-demo-base").write_text("screens\n")
    if not pristine_ok(Layout(base)):
        generate_pristine(Layout(base))
    reset(base)
    sim = FakeModelServer(os.environ.get("ARIADNE_SIM_MODE", "ok"), 300).start()
    stage = stage_app.Stage(base, backend="sim", sim_url=sim.url)
    stage.reset_ui()
    stage.start_shop()
    httpd = stage_app.serve(stage, 0)
    B = "http://127.0.0.1:%d" % httpd.server_address[1]
    profile = tmp / "chrome-profile"
    failed = 0
    try:
        WINDOW.update(find_window(binary, profile, B + "/?fixture=start"))
        report["window_heights"] = {str(k): v for k, v in WINDOW.items() if k != "h"}
        print("window heights for page heights 900 / 813: %d / %d" % (WINDOW[900], WINDOW[813]))
        for fx in sorted((REPO / "site" / "fixtures").glob("*.json")):
            name = fx.stem
            png = out / ("frame-%s.png" % name)
            m = shoot(binary, profile, B + "/?fixture=" + name, str(png))
            p = judge(m, name in WORD_FRAMES)
            failed += bool(p)
            report["frames"].append({"source": "recorded facts", "frame": name, "png": png.name, "measure": m, "problems": p})
            print(("PASS " if not p else "FAIL ") + name + ("" if not p else "  " + "; ".join(p)))
        # live run: the real shop in the iframe, real archive, real restore
        post(B + "/api/reset")
        wait(B, "start")
        st = get(B + "/api/state")
        post(st["shop_url"] + "api/sign", {"text": "KIWI 7"})
        for frame in LIVE_FRAMES:
            if frame == "route_failed":
                post(B + "/api/make-room")
            elif frame == "rendered":
                post(B + "/api/approve")
            elif frame == "reopened":
                post(B + "/api/restore")
            wait(B, frame)
            png = out / ("live-%s.png" % frame)
            m = shoot(binary, profile, B + "/", str(png))
            p = judge(m, frame in WORD_FRAMES)
            if frame in ("saved", "reopened") and not m.get("shop_live"):
                p.append("the live shop did not load in the frame")
            failed += bool(p)
            report["frames"].append({"source": "live run", "frame": frame, "png": png.name, "measure": m, "problems": p})
            print(("PASS live " if not p else "FAIL live ") + frame + ("" if not p else "  " + "; ".join(p)))
        # the five-second still, the replay page of this same run and the comparison page
        for page in ("still", "replay", "compare"):
            png = out / ("page-%s.png" % page)
            try:
                m = shoot_page(binary, profile, B + "/" + page, str(png))
                p = judge_page(m, page)
            except RuntimeError as exc:
                m, p = {}, [str(exc)]
            failed += bool(p)
            report["pages"] = report.get("pages", []) + [{"page": page, "png": png.name, "ok": not p,
                                                          "measure": m, "problems": p}]
            print(("PASS page " if not p else "FAIL page ") + page + ("" if not p else "  " + "; ".join(p)))
        report["ok"] = failed == 0
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as exc:
        report["error"] = str(exc)
        print("STOPPED: %s" % exc)
    finally:
        stage.stop_shop()
        httpd.shutdown()
        sim.stop()
        shutil.rmtree(tmp, ignore_errors=True)
    report["failed"] = failed
    (out / "report.json").write_text(json.dumps(report, indent=1) + "\n")
    print("%d frames checked, %d failed%s" % (len(report["frames"]), failed,
                                              "" if report["ok"] else " (not all checks passed)"))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
