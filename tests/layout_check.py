"""Cloud layout check of every stage frame, with no browser (brief B.9 dry run).

The Mac run on Dec 13 found layout faults the old fake Chrome could not see: the quota bar
pushed off the screen, a viewport of 813 px instead of 900, labels cut inside the bar,
red boxes covering labels, a broken preview image, a ghost box that never hid.
This check lays out the real stage.css with WeasyPrint (an HTML/CSS layout engine, dev-only,
not used by the app) for every recorded frame, in recorded-facts mode and in live mode,
at 1440 x 900 and 1440 x 813, and fails on: anything outside the window, text boxes that
overlap, text cut inside its box, a missing image, a hidden element that still shows, and
a live shop page taller than its frame. It also writes PNGs so a person can look.

WeasyPrint is not a browser: it does not run JavaScript, and its fonts differ from macOS.
So this does not replace the Mac run; it catches layout faults before it.
Usage: python3 tests/layout_check.py [--png DIR]   (skips with exit 0 if WeasyPrint is missing)
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HEIGHTS = (900, 813)


def node():
    return os.environ.get("NODE") or shutil.which("node") or "/opt/node22/bin/node"


def render(mode, names):
    r = subprocess.run([node(), str(REPO / "tests" / "render_static.js"), mode] + names,
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def localize(html):
    html = html.replace('href="/site/stage.css"', 'href="%s"' % (REPO / "site" / "stage.css").as_uri())
    missing = []

    def img(m):
        src = m.group(1)
        name = src.rsplit("/", 1)[-1]
        p = REPO / "site" / "fixtures" / name
        if not p.is_file():
            missing.append(src)
        return 'src="%s"' % p.as_uri()
    html = re.sub(r'src="(/(?:site/fixtures|preview)/[^"]+)"', img, html)
    return html, missing


def boxes(box, out):
    out.append(box)
    for c in getattr(box, "children", []) or []:
        boxes(c, out)
    return out


def label(el):
    if el is None:
        return "?"
    return el.get("id") or el.get("class") or el.tag


def check_page(html, height, png=None):
    from weasyprint import CSS, HTML
    page_css = CSS(string="@page { size: 1440px %dpx; margin: 0 } html, body { overflow: hidden }" % height)
    doc_src = HTML(string=html, base_url=str(REPO))
    doc = doc_src.render(stylesheets=[page_css])
    page = doc.pages[0]
    parent = {}
    root = doc_src.etree_element
    for p in root.iter():
        for c in p:
            parent[c] = p

    def inside(a, b):  # a inside b
        while a is not None:
            if a is b:
                return True
            a = parent.get(a)
        return False

    def hidden(el):
        while el is not None:
            if el.get("hidden") is not None:
                return True
            el = parent.get(el)
        return False
    problems = []
    if len(doc.pages) > 1:
        late = sorted({label(getattr(x, "element", None)) for pg in doc.pages[1:]
                       for x in boxes(pg._page_box, []) if getattr(x, "element", None) is not None
                       and type(x).__name__ not in ("TextBox", "LineBox")})
        problems.append("runs past the %d px window: %s" % (height, ", ".join(l for l in late if l not in ("?",))[:160]))
    all_boxes = boxes(page._page_box, [])
    texts = []
    seen = set()
    for b in all_boxes:
        el = getattr(b, "element", None)
        if el is None or not hasattr(b, "border_box_x"):
            continue
        x, y, w, h = b.border_box_x(), b.border_box_y(), b.border_width(), b.border_height()
        if hidden(el) and w > 0 and h > 0:
            k = ("hidden", label(el))
            if k not in seen:
                seen.add(k)
                problems.append("hidden but shown: %s" % label(el))
        if (y + h > height + 1 or x + w > 1441 or x < -1 or y < -1) and w > 0 and h > 0:
            k = ("out", label(el))
            if k not in seen:
                seen.add(k)
                problems.append("outside the %d px window: %s (bottom %d)" % (height, label(el), y + h))
        if type(b).__name__ == "TextBox" and b.text.strip():
            texts.append((el, x, y, w, h, b))
    # text cut: a text run wider than the block that clips it
    for el, x, y, w, h, b in texts:
        cls = el.get("class") or ""
        if any(c in cls.split() for c in ("seg", "ghost", "title", "quota-text", "net")):
            blk = next((bb for bb in all_boxes if getattr(bb, "element", None) is el
                        and type(bb).__name__ in ("BlockBox", "FlexBox", "InlineBlockBox")), None)
            if blk is not None and x + w > blk.content_box_x() + blk.width + 1:
                problems.append("text cut: %s '%s'" % (cls, b.text.strip()[:24]))
    # text boxes that overlap and are not one inside the other
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            a, b = texts[i], texts[j]
            if a[0] is b[0] or inside(a[0], b[0]) or inside(b[0], a[0]):
                continue
            ow = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
            oh = min(a[2] + a[4], b[2] + b[4]) - max(a[2], b[2])
            if ow > 2 and oh > 2:
                problems.append("overlap: '%s' / '%s'" % (a[5].text.strip()[:16], b[5].text.strip()[:16]))
    # the red change boxes must not reach the labels above or below
    whos = [t for t in texts if (t[0].get("class") or "") in ("who", "cap")]
    for bx in all_boxes:
        el = getattr(bx, "element", None)
        if el is not None and el.get("class") == "diff" and hasattr(bx, "border_box_y"):
            for t in whos:
                ow = min(bx.border_box_x() + bx.border_width(), t[1] + t[3]) - max(bx.border_box_x(), t[1])
                oh = min(bx.border_box_y() + bx.border_height(), t[2] + t[4]) - max(bx.border_box_y(), t[2])
                if ow > 0 and oh > 0:
                    problems.append("red box covers '%s'" % t[5].text.strip())
    # nothing may stick out of its row (top bar, middle, quota bar): the rows clip
    rows = {}
    for bx in all_boxes:
        el = getattr(bx, "element", None)
        if el is not None and (el.get("class") or "") in ("topbar", "main", "quota") and hasattr(bx, "border_box_y"):
            rows[el] = (bx.border_box_y(), bx.border_box_y() + bx.border_height())
    for bx in all_boxes:
        el = getattr(bx, "element", None)
        if el is None or el in rows or not hasattr(bx, "border_box_y") or bx.border_height() <= 0:
            continue
        for row, (top, bottom) in rows.items():
            if inside(el, row) and (bx.border_box_y() < top - 1 or bx.border_box_y() + bx.border_height() > bottom + 1):
                k = ("row", label(el))
                if k not in seen:
                    seen.add(k)
                    problems.append("sticks out of the %s row: %s" % (row.get("class"), label(el)))
    # WeasyPrint does not apply a percentage height inside a flex item, so the shop frame's
    # height comes from the rule Chrome follows: height 100% of .center, at most 430 px,
    # less its 3 px border on each side.
    frame_h = None
    has_frame = any((getattr(bx, "element", None) is not None and
                     (bx.element.get("class") or "").split()[:1] == ["shop-frame"]) for bx in all_boxes)
    if has_frame:
        center = next((bx for bx in all_boxes if getattr(bx, "element", None) is not None
                       and bx.element.get("id") == "center" and hasattr(bx, "border_height")), None)
        if center is not None:
            frame_h = min(430.0, center.border_height()) - 6
    if png:
        pdf = png.with_suffix(".pdf")
        doc.write_pdf(str(pdf))
        subprocess.run(["pdftoppm", "-png", "-r", "96", "-singlefile", str(pdf), str(png.with_suffix(""))], check=False)
        pdf.unlink()
    return sorted(set(problems)), frame_h


def shop_fits(height):
    """The real shop page, laid out at the size of the live frame, must fit inside it."""
    from weasyprint import CSS, HTML
    src = (REPO / "demo" / "shop_template" / "index.html").read_text()
    src = re.sub(r"<script>.*?</script>", "", src, flags=re.S)
    src = src.replace('data-testid="sign">...<', 'data-testid="sign">KIWI 7<').replace(
        '<div class="products" id="products"></div>',
        '<div class="products" id="products">Kiwi tart 6.50  ·  Lemon bar 4.25  ·  Rye loaf 7.00</div>')
    doc = HTML(string=src).render(stylesheets=[CSS(string="@page { size: 974px %dpx; margin: 0 }" % height)])
    bottom = top = None
    for b in boxes(doc.pages[0]._page_box, []):
        el = getattr(b, "element", None)
        if el is not None and el.get("id") in ("sign", "products", "editor"):
            y, h = b.border_box_y(), b.border_box_y() + b.border_height()
            top = y if top is None else min(top, y)
            bottom = h if bottom is None else max(bottom, h)
    return (top is not None and top >= 34 - 1 and bottom <= height + 1), top, bottom


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--png", help="write one PNG per frame and height here")
    ap.add_argument("--json", default=str(REPO / "evidence" / "layout-check.json"))
    a = ap.parse_args(argv)
    try:
        import weasyprint  # noqa: F401
    except ImportError:
        print("SKIP layout check: WeasyPrint is not installed (pip install weasyprint)")
        return 0
    names = sorted(p.stem for p in (REPO / "site" / "fixtures").glob("*.json"))
    out_dir = Path(a.png) if a.png else None
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
    results, failed = [], 0
    for mode in ("fixture", "live"):
        pages = render(mode, names)
        for name in names:
            html, missing = localize(pages[name])
            for h in HEIGHTS:
                png = out_dir / ("%s-%s-%d.png" % (mode, name, h)) if out_dir else None
                problems, frame_h = check_page(html, h, png)
                problems += ["missing image: %s" % m for m in missing]
                if mode == "live" and frame_h is not None:
                    ok, top, bottom = shop_fits(int(frame_h)) if frame_h >= 200 else (False, None, "300+")
                    if not ok:
                        problems.append("live shop page needs %s px, frame is %d px" % (bottom, frame_h))
                failed += bool(problems)
                results.append({"mode": mode, "frame": name, "height": h, "problems": problems})
                print(("PASS " if not problems else "FAIL ") + "%s %s %d" % (mode, name, h) +
                      ("" if not problems else "  " + "; ".join(problems[:6])))
    import weasyprint
    Path(a.json).write_text(json.dumps({"made_by": "tests/layout_check.py", "engine": "WeasyPrint %s" % weasyprint.__version__,
                                        "heights": HEIGHTS, "checked": len(results), "failed": failed,
                                        "results": results}, indent=1) + "\n")
    print("layout: %d checked, %d failed" % (len(results), failed))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
