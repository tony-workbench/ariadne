"""Cloud layout check of the still, replay and comparison pages at 1440 x 900 (no browser).

The Mac run on Dec 13 (run2) screenshotted these three pages but only checked that they
loaded. demo/screens.py now measures them at a page height of 900 in real Chrome; this
lays them out first with WeasyPrint (dev-only, no JavaScript), filling each page the way
its own script does from the recorded run (evidence/replay.json) and site/compare.json.
Rules (same as screens.judge_page): the still and the comparison fit one 900 px screen; the
replay page may scroll, but its title and numbers end inside the first 900 px; nothing is
wider than the window; no text under 20 px.
It also runs the real site/page-measure.js load check on each page in tests/mini_dom.js (Node):
the filled page must count as loaded and the page as first served (still empty) must not.
Usage: python3 tests/page_layout_check.py   (skips with exit 0 if WeasyPrint is missing)
"""

import html
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests"))

LABELS = [
    ("restored_sign", "Sign after offline restore"), ("net_saved_mib", "Net saved (MiB)"),
    ("restore_remote_connects", "Network connections during restore"),
    ("local_sign", "Word saved locally"), ("remote_sign", "GitHub copy said"),
    ("sign_matches", "Same word came back"),
    ("refused_remote", "Remote restore refused"), ("files_checked", "Files checked after unpacking"),
    ("render_cache_released", "Render frames released"), ("restore_ms", "Restore time (ms)"),
    ("stale_refusals", "Removals refused after a change"), ("failures", "Refusals and stops recorded"),
]
e = html.escape


def fill(page_html, ids):
    """Put text or markup into the elements with these ids, as the page script would."""
    for i, inner in ids.items():
        page_html, n = re.subn(r'(<(\w+)[^>]*\bid="%s"[^>]*>)(.*?)(</\2>)' % i,
                               lambda m, inner=inner: m.group(1) + inner + m.group(4), page_html, count=1, flags=re.S)
        assert n == 1, i
    return page_html


def recording(api=None):
    """The recorded run as /api/replay serves it: a given API answer, or evidence/replay.json."""
    if api is not None:
        return api, api.get("check") or {}
    from ariadne import replay
    data = json.loads((REPO / "evidence" / "replay.json").read_text(encoding="utf-8"))
    return data, replay.verify(data)


def replay_page(api=None):
    data, check = recording(api)
    nums, rec = check.get("numbers") or {}, check.get("recomputed") or {}
    cards = []
    for n, (key, text) in enumerate(LABELS):
        status = nums.get(key, "Not verified")
        value = "-" if status == "Not verified" else rec.get(key)
        value = {True: "Yes", False: "No"}.get(value, value) if isinstance(value, bool) else value
        cls = "ok" if status == "Verified" else ("bad" if status == "Mismatch" else "nv")
        cards.append('<div class="num%s"><div class="k">%s</div><div class="v">%s</div><div class="s %s">%s</div></div>'
                     % (' lead' if n < 3 else '', e(text), e(str(value)), cls, e(status)))
    events = "".join('<li value="%s"><b>%s</b></li>' % (e(str(x.get("seq"))), e(str(x.get("kind"))))
                     for x in data.get("events") or [])
    src = (REPO / "site" / "replay.html").read_text(encoding="utf-8")
    return fill(src, {"note": e(data.get("note") or ""), "nums": "".join(cards),
                      "check": e("\n".join(check.get("lines") or [])), "events": events}), "nums"


def still_page(api=None):
    data, check = recording(api)
    s = data.get("summary") or {}
    src = (REPO / "site" / "still.html").read_text(encoding="utf-8")
    space = ("Space freed this run: %.1f MiB (sample workspace quota)" % s["net_saved_mib"]
             if s.get("net_saved_mib") is not None else "Space: not verified")
    return fill(src, {"tag": "Recorded run" + (" - not verified" if check.get("ok") is False else ""),
                      "w1": e(s.get("local_sign") or "-"), "w3": e(s.get("restored_sign") or "-"),
                      "n3": e("All %s files match" % s["files_checked"]) if s.get("sign_matches") else "Not verified",
                      "space": e(space)}), "title"


def spread(xs):
    lo, hi = min(xs), max(xs)
    return str(lo) if lo == hi else "%s to %s" % (lo, hi)


def compare_page(api=None):
    d = json.loads((REPO / "site" / "compare.json").read_text(encoding="utf-8"))
    max_net = max(max(m["measured_net_mib"]) for m in d["methods"] if m.get("bar"))
    rows = []
    for m in d["methods"]:
        if not m.get("bar"):
            rows.append('<div class="row"><div class="name">%s</div><details class="nobar"><summary>%s Why?</summary><div>%s</div></details></div>'
                        % ((e(m["label"]),) + tuple(e(x) for x in (m["reason"].split(". ", 1)[0] + ".", m["reason"].split(". ", 1)[1]))))
            continue
        best = min(m["files_brought_back"])
        rows.append(
            '<div class="row"><div class="name">%s</div>'
            '<div class="cell"><div class="bar" style="width:%.2f%%"></div><span class="num">%s MiB %s</span></div>'
            '<div class="cell"><div class="bar %s" style="width:%.2f%%"></div><span class="num">%s of %s files. Word kept in %s of %s runs.</span></div></div>'
            % (e(m["label"]), 100 * max(m["measured_net_mib"]) / max_net, spread(m["measured_net_mib"]),
               ", as estimated" if spread(m["estimate_net_mib"]) == spread(m["measured_net_mib"]) else "(estimated %s)" % spread(m["estimate_net_mib"]),
               "keep" if best == m["files_in_project"] else "none", max(2, 100 * best / m["files_in_project"]),
               spread(m["files_brought_back"]), m["files_in_project"], m["word_kept"], m["runs"]))
    src = (REPO / "site" / "compare.html").read_text(encoding="utf-8")
    return fill(src, {"sub": e("%s runs per method on the same synthetic project." % d["runs_per_method"]),
                      "rows": "".join(rows),
                      "foot": e("Made by %s, version %s, seed %s. Scope: %s. The workspace is reset to the same snapshot before every run."
                                % (d["made_by"], d["ariadne_version"], d["seed"], d["scope"]))}), "h1"


def check(name, page_html, key, may_scroll, height=900):
    from weasyprint import CSS, HTML
    from layout_check import boxes, label
    page_html = page_html.replace('href="/site/stage.css"', 'href="%s"' % (REPO / "site" / "stage.css").as_uri())
    page_html = re.sub(r'<script.*?</script>', '', page_html, flags=re.S)
    doc_src = HTML(string=page_html, base_url=str(REPO))
    doc = doc_src.render(stylesheets=[CSS(string="@page { size: 1440px %dpx; margin: 0 }" % height)])
    problems, smallest, key_bottom, bottom = [], 999, None, 0
    if len(doc.pages) > 1 and not may_scroll:
        problems.append("page is taller than one %d px screen (%d screens)" % (height, len(doc.pages)))
    for n, pg in enumerate(doc.pages):
        for b in boxes(pg._page_box, []):
            el = getattr(b, "element", None)
            if el is None or not hasattr(b, "border_box_x"):
                continue
            x, y, w, h = b.border_box_x(), b.border_box_y(), b.border_width(), b.border_height()
            if w > 0 and (x + w > 1441 or x < -1):
                problems.append("wider than the window: %s" % label(el))
            if el.tag not in ("html", "body") and h > 0:
                bottom = max(bottom, n * height + y + h)
            if (el.get("id") == key or el.tag == key) and type(b).__name__ != "TextBox":
                key_bottom = max(key_bottom or 0, n * height + y + h)   # a box split over screens: its last part
            if type(b).__name__ == "TextBox" and b.text.strip():
                smallest = min(smallest, b.style["font_size"])
    if key_bottom is None:
        problems.append("could not find %s" % key)
    elif key_bottom > height:
        problems.append("%s ends at %d px, below the first screen" % (key, key_bottom))
    if smallest < 20:
        problems.append("text at %s px" % smallest)
    return sorted(set(problems)), {"screens": len(doc.pages), "key": key, "key_bottom_px": key_bottom,
                                   "content_px": round(bottom), "min_text_px": smallest}


VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


def tree(page_html):
    """The page as a browser holds it: every element and text node, inline <script> source included."""
    from html.parser import HTMLParser
    root = {"tag": "#root", "children": []}
    stack = [root]

    class P(HTMLParser):
        def handle_starttag(self, tag, attrs):
            el = {"tag": tag, "attrs": {k: (v if v is not None else "") for k, v in attrs}, "children": []}
            stack[-1]["children"].append(el)
            if tag not in VOID:
                stack.append(el)

        def handle_startendtag(self, tag, attrs):
            self.handle_starttag(tag, attrs)
            if tag not in VOID:
                stack.pop()

        def handle_endtag(self, tag):
            for i in range(len(stack) - 1, 0, -1):
                if stack[i]["tag"] == tag:
                    del stack[i:]
                    break

        def handle_data(self, data):
            stack[-1]["children"].append(data)

    P(convert_charrefs=True).feed(page_html)
    html_el = next(c for c in root["children"] if isinstance(c, dict) and c["tag"] == "html")
    return html_el


def node_bin():
    for c in (os.environ.get("NODE"), shutil.which("node"), "/opt/node22/bin/node"):
        if c and os.path.exists(c):
            return c
    return None


def load_check(page_html, url, width=1440, height=900):
    """Run the real site/page-measure.js on the page in tests/mini_dom.js and return what it wrote.
    Raises if Node is missing or the script fails, so a dry run never assumes the page loaded."""
    node = node_bin()
    if node is None:
        raise RuntimeError("Node is needed to run site/page-measure.js in the dry run")
    data = json.dumps({"tree": tree(page_html), "url": url, "width": width, "height": height,
                       "script": str(REPO / "site" / "page-measure.js")})
    r = subprocess.run([node, str(REPO / "tests" / "mini_dom.js")], input=data, capture_output=True,
                       text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError("page-measure.js failed in the dry run: " + r.stderr.strip()[-400:])
    return json.loads(r.stdout)


PAGES = {"still": (still_page, False), "replay": (replay_page, True), "compare": (compare_page, False)}


def load_checks():
    """The real page-measure.js on each page: filled must be loaded, as first served must not."""
    out, failed = {}, 0
    for name, (build, _) in PAGES.items():
        filled = load_check(build()[0], "http://127.0.0.1/%s?measure=1" % name)["loaded"]
        empty = load_check((REPO / "site" / ("%s.html" % name)).read_text(encoding="utf-8"),
                           "http://127.0.0.1/%s?measure=1" % name)["loaded"]
        ok = filled is True and empty is False
        failed += not ok
        out[name] = {"filled_loaded": filled, "empty_loaded": empty}
        print(("PASS " if ok else "FAIL ") + "load check %s: filled page loaded=%s, empty page loaded=%s" % (name, filled, empty))
    return out, failed


def main():
    loads, load_failed = load_checks() if node_bin() else ({}, 0)
    if not node_bin():
        print("load check: skipped (Node not installed)")
    try:
        import weasyprint  # noqa: F401
    except ImportError:
        print("page layout: skipped (WeasyPrint not installed)")
        return 1 if load_failed else 0
    out, failed = {}, 0
    for name, (build, may_scroll) in PAGES.items():
        page_html, key = build()
        p, info = check(name, page_html, key, may_scroll)
        out[name] = dict(info, problems=p, load_check=loads.get(name))
        failed += bool(p)
        print(("PASS " if not p else "FAIL ") + name + " %s" % info + ("" if not p else "  " + "; ".join(p)))
    (REPO / "evidence" / "page-layout-check.json").write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print("page layout: 3 checked, %d failed; load check: %d failed" % (failed, load_failed))
    return 1 if failed or load_failed else 0


if __name__ == "__main__":
    sys.exit(main())
