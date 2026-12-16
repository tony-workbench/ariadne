"""Static checks that need no browser: page 3 type sizes in the stylesheet, every
frame's copy (via tests/ui_check.js on Node, when Node is installed), no CJK in any
shipped file, and no external addresses in the stage pages."""

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CJK = re.compile("[\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff00-\uffef]")
SHIPPED = (".py", ".js", ".html", ".css", ".md", ".sh", ".json", ".txt", ".toml", ".cfg", "")
SKIP_DIRS = {".git", "demo-workspace", "__pycache__", "node_modules", ".cache", "_site"}


def css_px(selector):
    css = (REPO / "site" / "stage.css").read_text()
    m = re.search(r"(^|\n)" + re.escape(selector) + r"\s*\{([^}]*)\}", css)
    if not m:
        raise AssertionError("selector %s not in stage.css" % selector)
    body = m.group(2)
    size = re.search(r"font-size:\s*(\d+)px", body) or re.search(r"font:[^;]*?(\d+)px", body)
    return int(size.group(1))


def node():
    for c in ("node", "/opt/node22/bin/node"):
        p = shutil.which(c) or (c if Path(c).exists() else None)
        if p:
            return p
    return None


class TypeSizes(unittest.TestCase):
    def test_title_between_48_and_60(self):
        self.assertTrue(48 <= css_px(".title") <= 60)

    def test_code_word_at_least_72(self):
        self.assertGreaterEqual(css_px(".signcard .word"), 72)
        self.assertGreaterEqual(css_px(".bigword"), 72)

    def test_body_text_at_least_24(self):
        for sel in ("body", ".helpers", ".agent", ".quota-text", ".box .small", ".signcard .cap",
                    ".side-note", ".shop-mock .mock-note"):
            self.assertGreaterEqual(css_px(sel), 24, sel)

    def test_no_text_below_24_anywhere(self):
        css = (REPO / "site" / "stage.css").read_text()
        for m in re.finditer(r"(?:font-size:\s*|font:[^;{}]*?\s)(\d+)px", css):
            self.assertGreaterEqual(int(m.group(1)), 24, m.group(0))

    def test_stage_is_1440_by_900(self):
        # 1440 wide, at most 900 tall, and it fits a smaller window (the Mac's headless Chrome
        # gave the page 813 px): the middle row shrinks instead of pushing the quota bar out
        css = (REPO / "site" / "stage.css").read_text()
        self.assertIn("width: 1440px; height: 100vh; max-height: 900px;", css)
        self.assertIn("grid-template-rows: 64px minmax(0, 1fr) 118px;", css)

    def test_hidden_really_hides(self):
        # display: flex on .ghost beat the hidden attribute on Dec 13
        css = (REPO / "site" / "stage.css").read_text()
        self.assertIn("[hidden] { display: none !important; }", css)

    def test_change_boxes_do_not_cover_labels(self):
        css = (REPO / "site" / "stage.css").read_text()
        rule = re.search(r"\.diff \{([^}]*)\}", css).group(1)
        self.assertIn("display: inline-block", rule)
        self.assertNotIn("outline", rule)

    def test_recorded_previews_exist(self):
        # every preview picture a recorded frame points to is in site/fixtures
        for fx in (REPO / "site" / "fixtures").glob("*.json"):
            prev = (json.loads(fx.read_text()).get("render") or {}).get("preview")
            if prev:
                self.assertTrue((REPO / "site" / "fixtures" / Path(prev).name).is_file(), fx.name)


@unittest.skipUnless(node(), "Node is not installed")
class FrameCopy(unittest.TestCase):
    def test_every_frame_meets_page_3_rules(self):
        p = subprocess.run([node(), str(REPO / "tests" / "ui_check.js")], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn(" 0 failed", p.stdout)

    def test_scripts_parse(self):
        for f in ("frames.js", "stage.js", "tour.js", "page-measure.js"):
            p = subprocess.run([node(), "--check", str(REPO / "site" / f)], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)


class Escaping(unittest.TestCase):
    def test_server_values_are_escaped_before_html(self):
        """Every receipt, error or state field that frames.js puts into HTML goes through esc()
        or mib(); the frame title is set with textContent, so it may stay plain."""
        bad = []
        for n, line in enumerate((REPO / "site" / "frames.js").read_text().splitlines(), 1):
            if "v.title =" in line or "primary(" in line:   # primary() escapes its label
                continue
            for m in re.finditer(r"(?:\+|^)\s*\(?\b([fre])\.[A-Za-z_]+\b(?!\s*\()", line):
                before = line[:m.start(1)]
                if not re.search(r"(esc|mib)\($", before.rstrip(" (")) and "esc(" not in line[max(0, m.start() - 6):m.start(1)]:
                    bad.append("%d: %s" % (n, line.strip()[:80]))
        self.assertEqual(bad, [], "unescaped values in frames.js")

    def test_messages_to_the_shop_name_its_origin(self):
        for name in ("site/stage.js", "demo/shop_template/index.html"):
            text = (REPO / name).read_text()
            self.assertIsNone(re.search(r"postMessage\([^;]*'\*'\s*\)", text), name + " posts to '*'")
            self.assertIn("ev.origin !==", text, name)


class Text(unittest.TestCase):
    def shipped(self):
        for p in REPO.rglob("*"):
            if p.is_file() and not (set(p.relative_to(REPO).parts) & SKIP_DIRS) and p.suffix in SHIPPED:
                yield p

    def test_no_cjk_in_any_shipped_file(self):
        bad = []
        for p in self.shipped():
            try:
                if CJK.search(p.read_text(encoding="utf-8")):
                    bad.append(str(p.relative_to(REPO)))
            except UnicodeDecodeError:
                pass
        self.assertEqual(bad, [])

    def test_stage_pages_load_nothing_from_the_internet(self):
        for p in (REPO / "site").rglob("*"):
            if p.suffix in (".html", ".js", ".css"):
                text = p.read_text()
                self.assertIsNone(re.search(r"(src|href)=[\"']https?://|url\(https?://|fetch\([\"']https?://", text), p)

    def test_fixtures_come_from_real_runs(self):
        fx = list((REPO / "site" / "fixtures").glob("*.json"))
        self.assertGreaterEqual(len(fx), 15)
        for p in fx:
            self.assertIn('"recorded_from_real_run": true', p.read_text(), p)


if __name__ == "__main__":
    unittest.main()
