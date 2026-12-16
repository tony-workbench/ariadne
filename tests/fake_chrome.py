#!/usr/bin/env python3
"""Stand-in for Chrome used only by the cloud dry run of run_on_mac.sh.

It cannot run the page's JavaScript, so its numbers come from elsewhere, and it is built to
fail the way the Mac's Chrome failed on Dec 13, not to pass:
- The page gets FAKE_CHROME_INSET px less than the window (default 87: a 900 px window gave
  the page 813 px on the Mac), so demo/screens.py must find the right window height.
- --screenshot writes a PNG of the whole window (FAKE_CHROME_SHOT=window, default) or of
  the page only (=page), so the size check and the crop are exercised.
- --dump-dom lays out the same frame with tests/layout_check.py (WeasyPrint, stage.css,
  frames.js) at the page height and reports what it finds as the measure fields stage.js
  reports: things outside the window, cut text, overlaps, broken pictures, the ghost box,
  the badge, the live shop frame. Sizes (title, code word, smallest text) come from stage.css.
FAKE_CHROME_MODE=crash makes it exit 1; =nodom omits the result.
Without WeasyPrint it reports no layout faults and says so ("layout": "not checked").
"""

import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tests"))


def png(path, w, h):
    raw = b"".join(b"\x00" + bytes([250, 246, 238]) * w for _ in range(h))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def facts_for(url):
    u = urllib.parse.urlparse(url)
    q = urllib.parse.parse_qs(u.query)
    base = "%s://%s" % (u.scheme, u.netloc)
    if "fixture" in q:
        return json.loads((REPO / "site" / "fixtures" / (q["fixture"][0] + ".json")).read_text()), True
    with urllib.request.urlopen(base + "/api/state", timeout=5) as r:  # nosec B310 - loopback only
        return json.loads(r.read().decode()), False


def layout(f, fixture, page_h):
    """Measure fields from a WeasyPrint layout of this frame at this page height."""
    try:
        import layout_check as L
        import weasyprint  # noqa: F401
    except ImportError:
        return {"layout": "not checked"}
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as t:
        json.dump(f, t)
    try:
        html, missing = L.localize(L.render("fixture" if fixture else "live", [t.name])[t.name])
    finally:
        os.unlink(t.name)
    problems, frame_h = L.check_page(html, page_h)
    out = {"outside_viewport": [], "cut_text": [], "overlaps": [], "broken_images": list(missing),
           "layout": "WeasyPrint"}
    hidden_shown = []
    for p in problems:
        if p.startswith(("outside the", "runs past", "sticks out")):
            out["outside_viewport"].append(p)
        elif p.startswith("text cut"):
            out["cut_text"].append(p)
        elif p.startswith(("overlap", "red box")):
            out["overlaps"].append(p)
        elif p.startswith("hidden but shown"):
            hidden_shown.append(p.split(": ", 1)[1])
        else:
            out["overlaps"].append(p)
    out["hidden_shown"] = hidden_shown
    if frame_h is not None:
        ok, top, bottom = L.shop_fits(int(frame_h)) if frame_h >= 200 else (False, None, 9999)
        out["shop_frame_px"] = int(frame_h)
        out["shop_content_px"] = int(bottom) if bottom is not None else None
    return out


def page_measure(url, page, win_w, page_h):
    """The still, replay and comparison pages: lay them out with tests/page_layout_check.py,
    filled from this run's /api/replay as the page scripts would, and report what page-measure.js reports.
    "loaded" comes from running the real site/page-measure.js on the filled page (inline scripts kept)
    in tests/mini_dom.js, so a load check that reads the wrong text fails here as it does in Chrome."""
    sys.path.insert(0, str(REPO / "tests"))
    import page_layout_check as P
    api = None
    if page != "compare":
        base = "%s://%s" % urllib.parse.urlparse(url)[:2]
        with urllib.request.urlopen(base + "/api/replay", timeout=10) as r:  # nosec B310 - loopback only
            api = json.loads(r.read().decode("utf-8"))
    build, may_scroll = P.PAGES[page]
    page_html, key = build(api)
    problems, info = P.check(page, page_html, key, may_scroll, height=page_h)
    js = P.load_check(page_html, url, width=win_w, height=page_h)
    m = {"page": page, "viewport": [win_w, page_h],
         "page_px": max(page_h, info["content_px"]) if info["screens"] == 1 else info["content_px"],
         "key_bottom_px": info["key_bottom_px"], "min_text_px": info["min_text_px"],
         "wider_than_window": [p for p in problems if p.startswith("wider")],
         "cut_text": [], "broken_images": [], "loaded": js["loaded"], "fake": True}
    print('<html><body><pre id="measure" hidden="">%s</pre></body></html>' %
          json.dumps(m).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    return 0


def main():
    mode = os.environ.get("FAKE_CHROME_MODE", "ok")
    inset = int(os.environ.get("FAKE_CHROME_INSET", "87"))
    args = sys.argv[1:]
    if mode == "crash":
        sys.stderr.write("fake chrome: simulated crash\n")
        return 1
    url = args[-1]
    win = next((a.split("=", 1)[1] for a in args if a.startswith("--window-size=")), "1440,900")
    win_w, win_h = (int(x) for x in win.split(","))
    page_h = win_h - inset
    shot = [a for a in args if a.startswith("--screenshot=")]
    if shot:
        png(shot[0].split("=", 1)[1], win_w, win_h if os.environ.get("FAKE_CHROME_SHOT", "window") == "window" else page_h)
        return 0
    if "--dump-dom" not in args:
        return 0
    if mode == "nodom":
        print("<html><body></body></html>")
        return 0
    page = urllib.parse.urlparse(url).path.strip("/")
    if page in ("still", "replay", "compare"):
        return page_measure(url, page, win_w, page_h)
    f, fixture = facts_for(url)
    node = os.environ.get("NODE", "node")
    js = ("const F=require(%r);F.setFixture(%s);const f=JSON.parse(require('fs').readFileSync(0,'utf8'));"
          "const v=F.frameView(f);const q=F.quotaView(f);"
          "console.log(JSON.stringify({p:(String(v.actions).match(/class=\"primary\"/g)||[]).length,h:v.helpers.length,"
          "w:/class=\"(word|bigword|mock-sign)\"/.test(v.center),g:!!q.ghost}))") % (
        str(REPO / "site" / "frames.js"), "true" if fixture else "false")
    r = subprocess.run([node, "-e", js], input=json.dumps(f), capture_output=True, text=True)
    c = json.loads(r.stdout)
    css = (REPO / "site" / "stage.css").read_text()
    title = int(re.search(r"\.title \{ font: 700 (\d+)px", css).group(1))
    word = int(re.search(r"\.signcard \.word \{ font: 700 (\d+)px", css).group(1))
    live = (not fixture) and bool(f.get("shop_url")) and bool((f.get("project") or {}).get("exists"))
    shop_px = int(re.search(r"\.sign \{ font: 700 (\d+)px",
                            (REPO / "demo" / "shop_template" / "index.html").read_text()).group(1))
    word_px = max(word if c["w"] else 0, shop_px if live else 0) or None
    off = f.get("frame") == "reopened" and (f.get("restore") or {}).get("remote_connects") == 0
    lay = layout(f, fixture, page_h)
    if not fixture:   # a live preview is served by the stage itself: ask it, as the browser would
        base = "%s://%s" % urllib.parse.urlparse(url)[:2]
        still = []
        for src in lay.get("broken_images", []):
            try:
                with urllib.request.urlopen(base + src, timeout=5) as r:  # nosec B310 - loopback only
                    if r.read(8) == b"\x89PNG\r\n\x1a\n":
                        continue
            except OSError:
                pass
            still.append(src)
        lay["broken_images"] = still
    m = {"frame": f["frame"], "viewport": [win_w, page_h], "title_px": title, "title_cut": False,
         "code_word_px": word_px, "min_text_px": 24, "smallest": "body",
         "primary_buttons": c["p"], "helper_lines": min(c["h"], 2),
         "outside_viewport": lay.get("outside_viewport", []), "cut_text": lay.get("cut_text", []),
         "overlaps": lay.get("overlaps", []), "broken_images": lay.get("broken_images", []),
         "net_badge": "Offline restore" if off else "Online",
         "ghost_expected": c["g"], "ghost_shown": c["g"] or "ghost" in lay.get("hidden_shown", []),
         "shop_live": live, "shop_frame_px": lay.get("shop_frame_px") if live else None,
         "shop_content_px": lay.get("shop_content_px") if live else None,
         "layout": lay.get("layout"), "fake": True}
    print('<html><body><pre id="measure" hidden="">%s</pre></body></html>' %
          json.dumps(m).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
