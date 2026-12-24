"""The demo page in a real browser, without a window. Needs Playwright; skipped where it is missing."""

import base64
import functools
import os
import tempfile
import threading
import time
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from tests.helpers import LONG

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None
else:
    import make_pictures

SITE = Path(__file__).resolve().parent.parent / "site"
SHOTS = os.environ.get("ARIADNE_SHOTS")
SIZES = ((1280, 800), (390, 844), (375, 667))
ABOVE = ("#pair", "#program", "#words", "#harm", "#get")      # nothing here may jump
NOTES = {"latin": "a quite long note about soup and bay leaves, sixty letters!!", "one word": "W" * 60,
         "emoji": "\U0001F9E1\U0001F468\u200d\U0001F469\u200d\U0001F467" * 30, "hindi": "\u0915" * 60,
         "arabic": ("\u0648\u0631\u0642\u062a\u0627 \u063a\u0627\u0631 " * 6)[:60].strip()}


class Server(ThreadingHTTPServer):
    request_queue_size = 64     # with the usual 5 a busy computer refuses some of a browser's many connections


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@unittest.skipUnless(sync_playwright, "Playwright is not installed")
class DemoPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = Server(("127.0.0.1", 0), functools.partial(Quiet, directory=str(SITE)))
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def page(self, size=(375, 667), scheme="light", before="", wait=True, motion="reduce", strict=False, **more):
        ctx = self.browser.new_context(viewport={"width": size[0], "height": size[1]}, color_scheme=scheme,
                                       reduced_motion=motion, bypass_csp=not strict, **more)      # the waiting below needs eval
        ctx.set_default_timeout(1000 * LONG)     # a busy computer is slow, not wrong: only the state counts
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        self.errors = []
        page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        if before:
            page.add_init_script(before)
        page.goto("http://127.0.0.1:%d/" % self.httpd.server_address[1], wait_until="commit" if not wait else "load")
        if wait:
            self.ready(page)
        return page

    def ready(self, page):
        page.wait_for_function("!document.getElementById('harm').disabled && !['there', 'gone'].includes(document.getElementById('pair').dataset.state)")

    def places(self, page):
        return page.evaluate("ids => ids.map(q => Math.round(document.querySelector(q).getBoundingClientRect().top + scrollY))",
                             list(ABOVE))

    def shot(self, page, name):
        if SHOTS:
            page.screenshot(path=os.path.join(SHOTS, name + ".png"), full_page=True)

    def said(self, page):
        return page.inner_text("#said")

    def test_first_screen(self):
        for size in SIZES:
            for scheme in ("light", "dark"):
                with self.subTest(size=size, scheme=scheme):
                    page = self.page(size, scheme)
                    self.shot(page, "demo-%d-%s" % (size[0], scheme))
                    self.assertEqual(self.said(page), "Example: both deleted, one came back")
                    self.assertEqual(page.inner_text("#go"), "Delete this sample note and bring it back")
                    self.assertNotIn("demo", page.inner_text("body").lower())
                    wide, low = page.evaluate("[document.documentElement.scrollWidth, document.getElementById('go').getBoundingClientRect().bottom]")
                    self.assertLessEqual(wide, size[0])
                    self.assertLessEqual(low, size[1])
                    self.assertEqual(self.errors, [])

    def test_whole_note_shows(self):
        for size in SIZES:
            page = self.page(size)
            for name, note in NOTES.items():
                with self.subTest(size=size, note=name):
                    page.fill("#words", note)
                    self.assertEqual(page.inner_text("#hint"), "")
                    page.click("#go")
                    page.wait_for_selector("[data-state=back]")
                    self.ready(page)
                    self.shot(page, "note-%d-%s" % (size[0], name.replace(" ", "")))
                    self.assertEqual(page.inner_text("#note").strip(), note)
                    inside = page.evaluate("""() => { const r = document.createRange(), n = document.getElementById('note');
                        r.selectNodeContents(n); const c = n.parentNode.getBoundingClientRect();
                        return [...r.getClientRects()].every(b => b.left >= c.left && b.right <= c.right + 1 && b.top >= c.top - 1 && b.bottom <= c.bottom + 1)
                            && parseFloat(getComputedStyle(n).fontSize) >= 16; }""")
                    self.assertTrue(inside)
                    self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), size[0])

    def test_too_long_is_said_and_nothing_is_cut(self):
        page = self.page()
        page.fill("#words", "x" * 63)
        self.assertEqual(page.inner_text("#hint"), "At most 60 characters. Take out 3.")
        self.assertTrue(page.is_visible("label[for=words]"), "the field keeps its name beside the hint")
        page.click("#go")
        self.assertEqual(self.said(page), "Example: both deleted, one came back")
        page.click("#harm")             # works all the same, with the note that is on the card
        page.wait_for_selector("[data-state=refused]")
        self.assertEqual(page.inner_text("#note"), "Grandma's soup: two bay leaves")
        self.assertEqual(page.input_value("#words"), "x" * 63)
        self.ready(page)
        page.click("#harm")
        page.fill("#words", "x" * 60)
        self.assertEqual(page.inner_text("#hint"), "")

    def test_empty_note_is_asked_for(self):
        page = self.page()
        page.fill("#words", "   ")
        for button in ("#go",):
            page.click(button)
            self.assertEqual(page.inner_text("#hint"), "Write a note first.")
            self.assertEqual(self.said(page), "Example: both deleted, one came back")

    def test_state_follows_the_note(self):
        page = self.page()
        page.click("#harm")
        page.wait_for_selector("[data-state=refused]")
        self.ready(page)
        self.assertEqual((page.inner_text("#go"), page.is_disabled("#go")), ("Delete refused", True))
        self.assertEqual(page.inner_text(".lost").strip(), page.inner_text("#note"))      # nothing was deleted, on neither side
        self.assertNotIn("deleted", page.inner_text("main").replace("Backup broken, so nothing was deleted", ""), "said once")
        page.fill("#words", "another note")
        page.press("#words", "Enter")
        self.assertEqual(self.said(page), "Backup broken, so nothing was deleted")
        page.click("#harm")
        page.wait_for_selector("[data-state=kept]")
        self.assertEqual(self.said(page), "Repaired and tested. Nothing deleted yet")
        self.assertNotIn("another", page.inner_text("#note"))
        page.click("#go")
        page.wait_for_selector("[data-state=back]")
        self.assertEqual([page.inner_text("#note"), self.said(page)], ["another note", "Both deleted, one came back"])

    def test_a_repair_makes_a_new_backup(self):
        """The backup in the browser's storage is another one afterwards, and it opens. When that fails, the page does not say it is fine."""
        kept = """let core; Object.defineProperty(window, 'AriadneCore', {get: () => core, set: (made) => { core = made;
            const open = made.openDisk; made.openDisk = async () => window.theDisk = await open(); }});"""
        backup = """async () => { const zip = (await theDisk.read('backup'))['Old laptop.zip'], C = AriadneCore;
            const whole = async () => C.same(await C.marks(await C.unpack(zip)), await C.marks(await theDisk.read('folder')));
            return [theDisk.kind, (await C.marks({zip})).zip, await whole().catch(() => false)]; }"""
        page = self.page(before=kept)
        page.click("#harm")
        page.wait_for_selector("[data-state=refused]")
        self.ready(page)
        kind, broken, whole = page.evaluate(backup)
        self.assertEqual((kind, whole), ("files", False))
        page.click("#harm")
        page.wait_for_selector("[data-state=kept]")
        kind, mended, whole = page.evaluate(backup)
        self.assertNotEqual(mended, broken)
        self.assertTrue(whole)
        self.ready(page)
        page.click("#harm")
        page.wait_for_selector("[data-state=refused]")
        self.ready(page)
        page.evaluate("AriadneCore.repair = async () => ({ok: false})")
        page.click("#harm")
        page.wait_for_function("document.getElementById('said').textContent === 'Still broken, so nothing was deleted'")
        self.assertTrue(page.is_disabled("#go"))

    def test_nothing_jumps(self):
        for size in SIZES:
            with self.subTest(size=size):
                page = self.page(size, before="const g = navigator.storage.getDirectory.bind(navigator.storage);"
                                              "navigator.storage.getDirectory = () => new Promise(r => setTimeout(() => r(g()), 500));", wait=False)
                page.wait_for_selector("#get")
                page.wait_for_load_state("load")
                first = self.places(page)
                self.ready(page)
                seen = [first, self.places(page)]
                for state, button in (("refused", "#harm"), ("kept", "#harm"), ("back", "#go")):
                    page.click(button)
                    page.wait_for_selector("[data-state=%s]" % state)
                    self.ready(page)
                    self.shot(page, "state-%d-%s" % (size[0], state))
                    seen.append(self.places(page))
                page.fill("#words", "")
                page.click("#go")
                seen.append(self.places(page))
                self.assertLessEqual(max(abs(a - b) for row in seen for a, b in zip(row, first)), 1, seen)    # rounding

    def test_the_program_is_on_the_first_screen(self):
        """And the two notes differ before anything has happened."""
        for size in SIZES[:2]:
            page = self.page(size, motion="no-preference", wait=False)
            page.wait_for_function("pair.dataset.state === 'there' && copy.offsetWidth && document.querySelector('#program img').complete")
            self.assertLess(page.evaluate("document.querySelector('#program img').getBoundingClientRect().top") + 180, size[1])
            wide = [354] * 3 if size[0] > 800 else [286] * 3     # in the size they were taken in, and smaller than real on a phone
            self.assertEqual(page.eval_on_selector_all("picture img", "i => i.map(x => x.offsetWidth)"), wide)

    def test_the_pictures_are_no_buttons(self):
        """What they show is said above each one, and that it is an example. A click on one below the download does nothing and leads nowhere."""
        for size in ((1280, 800), (390, 844)):
            page = self.page(size)
            self.assertEqual(page.eval_on_selector_all("picture", "p => p.map(x => !!x.closest('a, button'))"), [True, False, False])
            self.assertEqual(page.inner_text("#program h2"), "Ariadne with example folders")
            self.assertTrue(page.evaluate("""[...document.querySelectorAll('figure')]
                .filter(f => f.querySelector('picture')).every(f => f.firstElementChild.getBoundingClientRect().bottom
                    <= f.querySelector('picture').getBoundingClientRect().top)"""))
            self.assertEqual(page.content().count("Example: "), 3)      # the first line, and the two pictures below
            for n in (1, 2):
                picture = page.locator("picture").nth(n)
                picture.scroll_into_view_if_needed()
                box, at = picture.bounding_box(), page.evaluate("scrollY")
                page.mouse.click(box["x"] + 60, box["y"] + 60)
                self.assertEqual([page.evaluate("location.hash"), page.evaluate("scrollY")], ["", at])
            self.assertEqual(page.eval_on_selector("picture", "p => getComputedStyle(p).pointerEvents"), "none")

    def test_the_pictures_are_of_the_finished_pages(self):
        """Taken anew here, while the program is slow to look for its backups, and compared dot by dot. A page that still loads
        would differ in more than one dot of a hundred, and so would a picture of an older program."""
        real = make_pictures.page.records.Records.newest_first

        def slow(*args):
            time.sleep(1.5)
            return real(*args)
        with tempfile.TemporaryDirectory() as tmp:
            home, to = Path(tmp).resolve() / "home", Path(tmp) / "pictures"
            home.mkdir()
            to.mkdir()
            with patch.object(make_pictures.page.records.Records, "newest_first", slow):
                make_pictures.app(self.browser, home, to)
            p = self.browser.new_page()
            self.addCleanup(p.close)
            names = sorted(f.name for f in to.iterdir())
            self.assertEqual(names, sorted(f.name for f in SITE.glob("app-*.png")))
            for name in names:
                both = ["data:image/png;base64," + base64.b64encode((where / name).read_bytes()).decode() for where in (SITE, to)]
                other = p.evaluate("""async (both) => {
                    const dots = await Promise.all(both.map(async (url) => {
                        const img = new Image(); img.src = url; await img.decode();
                        const c = document.createElement('canvas'); c.width = img.width; c.height = img.height;
                        const g = c.getContext('2d'); g.drawImage(img, 0, 0); return g.getImageData(0, 0, c.width, c.height).data; }));
                    if (dots[0].length !== dots[1].length) { return 1; }
                    let n = 0;
                    for (let i = 0; i < dots[0].length; i += 4) { if (Math.abs(dots[0][i] - dots[1][i]) > 40) { n += 1; } }
                    return n / (dots[0].length / 4); }""", both)
                self.assertLess(other, .01, name)

    def test_the_first_picture_leads_to_the_download(self):
        for size in ((375, 667), (1280, 800)):
            page = self.page(size)
            page.locator("#program a").click()
            page.wait_for_function("() => location.hash === '#get' && document.getElementById('get').getBoundingClientRect().top < innerHeight / 2")

    def test_the_pictures_end_at_a_clean_edge(self):
        """The last lines of each one are empty, so nothing in it is cut through."""
        page = self.page()
        self.assertEqual(page.evaluate("""async () => { const cut = [];
            for (const name of ['list', 'result', 'back']) { for (const dark of ['', '-dark']) {
                const i = new Image(); i.src = 'app-' + name + dark + '.png'; await i.decode();
                const c = document.createElement('canvas'); c.width = i.width; c.height = 16;
                const x = c.getContext('2d'); x.drawImage(i, 0, 16 - i.height);
                const d = new Uint32Array(x.getImageData(0, 0, c.width, 16).data.buffer); if (d.some(v => v !== d[0])) { cut.push(name + dark); } } }
            return cut; }"""), [])

    def test_the_source_is_linked(self):
        self.assertEqual(self.page().get_attribute("footer a", "href"), "https://github.com/tony-workbench/ariadne")

    def test_no_word_stands_alone_on_a_phone(self):
        for size in SIZES[1:]:
            page = self.page(size)
            last, wide = page.evaluate("""() => { const r = document.createRange(), s = document.querySelector('h1 span:last-child'); r.selectNodeContents(s);
                const w = [...r.getClientRects()].map(b => b.width); return [w[w.length - 1], Math.max(...w)]; }""")
            self.assertGreater(last, wide / 2)
            edge = page.evaluate("""() => { const b = document.querySelector('.lost b'), r = document.createRange(); r.selectNodeContents(b);
                const c = b.parentNode.getBoundingClientRect();
                return Math.min(...[...r.getClientRects()].map(x => Math.min(x.left - c.left, c.right - x.right))); }""")
            self.assertGreaterEqual(edge, 12)

    def test_nothing_is_said_to_be_freed(self):
        """The note is back on the disk after the round, so no number of freed space stands beside it."""
        page = self.page()
        self.assertNotRegex(page.inner_text("main"), "(?i)freed|[0-9] MB|measured")

    def test_the_advice_stands_at_the_field(self):
        for size in SIZES:
            page = self.page(size)
            page.fill("#words", "x" * 70)
            field, hint, button = page.evaluate("[words, document.getElementById('hint'), go].map(e => e.getBoundingClientRect().top)")
            self.assertTrue(field < hint < button, size)

    def test_a_click_during_the_example_is_done_right_after_it(self):
        """No button is grey for seconds, and none is passed over."""
        for button, state, words in (("#go", "back", "Both deleted, one came back"),
                                     ("#harm", "refused", "Backup broken, so nothing was deleted")):
            page = self.page(motion="no-preference", wait=False)
            page.wait_for_function("b => pair.dataset.state === 'there' && said.textContent.startsWith('Example') && !document.querySelector(b).disabled",
                                   arg=button)
            self.assertEqual(page.inner_text(".lost").strip(), "Grandma's soup: two bay leaves")
            page.fill("#words", "my own")
            page.click(button)
            page.wait_for_function("w => said.textContent === w", arg=words)
            self.ready(page)
            self.assertEqual((page.inner_text("#note"), page.get_attribute("#pair", "data-state")), ("my own", state))
            self.assertEqual(page.evaluate("document.activeElement.id"), button[1:])
            self.assertEqual(page.inner_text(".lost").strip(), "Gone for good" if state == "back" else "my own")       # and nothing below it
            if state == "back":         # later rounds are shown at their own speed again
                page.evaluate("""() => { window.seen = {}; new MutationObserver(() => seen[pair.dataset.state] = performance.now())
                    .observe(pair, {attributeFilter: ['data-state']}); }""")
                page.click(button)
                page.wait_for_function("seen.gone && seen.back > seen.gone")
                self.assertGreater(page.evaluate("seen.back - seen.gone"), 1000)        # told by the page, as this test can be late itself

    def test_a_browser_that_cannot_do_it_says_no_numbers(self):
        page = self.page(before="delete window.CompressionStream", wait=False)
        page.wait_for_selector("[data-state=refused]")
        self.assertEqual(self.said(page), "This browser cannot try it out")
        self.assertTrue(page.is_disabled("#harm"))
        page.click("#go")
        page.wait_for_selector("[data-state=refused]")
        self.assertNotIn("0.0 MB", page.inner_text("main"))

    def test_the_keyboard_stays_where_it_was(self):
        page = self.page()
        at = lambda: page.evaluate("document.activeElement.id")
        for button, state in (("go", "back"), ("harm", "refused"), ("harm", "kept"), ("go", "back")):
            page.focus("#" + button)
            page.keyboard.press("Enter")
            if state == "back":
                page.wait_for_function("said.textContent === 'Both deleted, one came back'")
            page.wait_for_selector("[data-state=%s]" % state)
            self.ready(page)
            self.assertEqual(at(), button, state)

    def test_text_of_twice_the_size_fits(self):
        page = self.page()
        page.evaluate("document.documentElement.style.fontSize = '200%'")
        page.evaluate("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")      # drawn like that once
        self.shot(page, "demo-375-twice")
        self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 375)
        cut = page.evaluate("[...document.querySelectorAll('.paper i, button, .get, h1, h2')]"
                            ".filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.id || e.tagName)")
        self.assertEqual(cut, [])

    def test_links_and_buttons_are_large_enough_to_touch(self):
        for size in (*SIZES, (768, 1024)):
            page = self.page(size)
            low = page.evaluate("[...document.querySelectorAll('.get, button, input, .load')]"
                                ".map(e => e.getBoundingClientRect().height).filter(h => h && h < 44)")
            self.assertEqual(low, [], size)

    def test_works_under_its_own_strict_rules(self):
        page = self.page(strict=True, wait=False)
        page.wait_for_selector("[data-state=back]")
        self.assertEqual(self.said(page), "Example: both deleted, one came back")
        self.assertEqual(self.errors, [])
        ran = page.evaluate("""() => { const s = document.createElement('script'); s.textContent = 'window.ran = true';
            document.head.append(s); return window.ran === true; }""")
        self.assertFalse(ran, "a script written into the page must not run")

    def test_says_where_the_files_are(self):
        self.assertIn("real files", self.page().inner_text("#where"))
        page = self.page(before="navigator.storage.getDirectory = () => Promise.reject(new Error('none'))")
        self.assertIn("memory", page.inner_text("#where"))
        self.assertEqual(self.said(page), "Example: both deleted, one came back")

    def test_way_to_the_tool(self):
        page = self.page()
        page.click(".get")
        self.assertIn("#get", page.url)
        text = page.inner_text("#get")
        for words in ("Nothing leaves your Mac", "You do the deleting", "Python 3.9 or newer first", "Open Anyway", "Where it is",
                      "do not need Ariadne", "photos and video"):
            self.assertIn(words, text)
        self.assertNotIn("ditto", text)
        self.assertEqual(page.inner_text("#mac"), "Setup takes four steps. macOS will warn you.\nDownload Ariadne for Mac")
        self.assertEqual(len(page.query_selector_all("#get ol li")), 4)
        self.assertFalse(page.is_visible("#phone"))
        for picture in page.query_selector_all(".real img"):
            picture.scroll_into_view_if_needed()
            self.assertTrue(picture.evaluate("async (i) => { await i.decode(); return i.naturalWidth === 708; }"))

    def test_the_first_look_plays_once_and_stops(self):
        page = self.page(motion="no-preference", wait=False,
                         before="window.seen = []; addEventListener('DOMContentLoaded', () => new MutationObserver("
                                "() => seen.push(pair.dataset.state + ' ' + said.textContent))"
                                ".observe(pair, {attributes: true}))")
        self.ready(page)
        page.wait_for_timeout(3000)
        self.assertEqual(page.evaluate("[...new Set(seen.map(s => s.split(' ')[0]))]"), ["gone", "back"])
        self.assertTrue(all("Example: " in s for s in page.evaluate("seen")), page.evaluate("seen"))
        self.assertEqual(self.said(page), "Example: both deleted, one came back")

    def test_a_phone_sends_the_link_to_the_mac(self):
        """There is no use in a download there. A share sheet if there is one, else a copy, else the address to read."""
        phone = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1"
        copy = "Object.defineProperty(navigator, 'share', {value: undefined}); Object.defineProperty(navigator, 'clipboard', {value: {writeText: %s}});"
        for before, wanted in (("Object.defineProperty(navigator, 'share', {value: async (x) => { window.got = x.url; }});", "Ariadne runs on a Mac."),
                               (copy % "async (x) => { window.got = x; }", "Link copied. Open it on your Mac."),
                               (copy % "async (x) => { window.got = x; throw new Error('no'); }", "On your Mac, open https://tony-workbench.github.io/ariadne/")):
            page = self.page((390, 844), before=before, user_agent=phone)
            self.assertFalse(page.is_visible("#mac"))
            self.assertFalse(page.is_visible("#get ol"), "steps for a download that is not offered there")
            self.assertEqual(page.get_attribute(".get", "href"), "#phone")
            page.click(".get")          # goes to the button, not to a picture
            page.wait_for_function("send.getBoundingClientRect().bottom < innerHeight / 2 && scrollY > 0")
            page.click("#send")
            page.wait_for_function("window.got && sent.textContent === %r" % wanted)
            self.assertEqual(page.evaluate("got"), "https://tony-workbench.github.io/ariadne/")
        ipad = self.page((768, 1024), before="Object.defineProperty(navigator, 'maxTouchPoints', {value: 5});")       # calls itself a Mac
        self.assertTrue(ipad.is_visible("#send"))

    def test_the_red_can_be_read(self):
        """Contrast of 4.5 to 1 for "Gone for good" on its card, in light and dark."""
        for scheme in ("light", "dark"):
            ink, card = self.page(scheme=scheme).evaluate("""() => { const b = document.querySelector('.lost b');
                return [getComputedStyle(b).color, getComputedStyle(b.parentNode).backgroundColor].map(c => c.match(/\\d+/g).slice(0, 3).map(Number)); }""")
            light = lambda c: sum(w * ((v / 255 / 12.92) if v / 255 <= .03928 else ((v / 255 + .055) / 1.055) ** 2.4) for w, v in zip((.2126, .7152, .0722), c))
            low, high = sorted((light(ink), light(card)))
            self.assertGreaterEqual((high + .05) / (low + .05), 4.5, scheme)


if __name__ == "__main__":
    unittest.main()
