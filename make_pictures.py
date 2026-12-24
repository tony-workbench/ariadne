"""Makes the pictures on the website and in the README: the real program and the real page, on made-up folders.

    python3 make_pictures.py

Needs Playwright. No window opens and nothing outside a temporary folder and site/ is written.
"""

import functools
import os
import shutil
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from ariadne import check, disk, guard, page

SITE = Path(__file__).resolve().parent / "site"
YEARS = {2019: 1560000000, 2023: 1690000000, 2025: 1750000000}


class Server(ThreadingHTTPServer):
    request_queue_size = 64


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def fill(folder: Path, files: dict, year: int) -> None:
    for name, size in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(os.urandom(size))
        os.utime(path, (YEARS[year], YEARS[year]))


def shoot(p, desk, name: str, title: str, tmp: Path, to: Path) -> None:
    """The same page in light and dark, and only when the one with exactly this title is there and nothing is being worked on.
    The temporary folder stands for a second disk, so it is called like one, and the day and time at which the picture was
    taken are left out."""
    while desk.state().get("busy") or desk.state().get("checking"):
        p.wait_for_timeout(100)
    p.wait_for_selector("h1:text-is('%s')" % title)
    p.wait_for_function("() => !document.querySelector('main').innerText.includes('Checking')")
    p.evaluate(r"""tmp => { document.querySelectorAll('.lead.good').forEach((e) => e.remove());
        document.querySelectorAll('main p').forEach((e) => { e.textContent = e.textContent.replace(tmp, '/Volumes')
            .replace(/, as it was on [A-Z][a-z]+ \d+(, \d+)? at \d\d:\d\d/, ''); }); }""", str(tmp))
    p.evaluate("""() => { for (const e of document.querySelectorAll('body *')) {        // nothing is cut through at the lower edge
        const low = e.getBoundingClientRect().bottom; if (!e.children.length && low > innerHeight - 12) { e.style.visibility = 'hidden'; } } }""")
    for scheme in ("light", "dark"):
        p.emulate_media(color_scheme=scheme)
        p.screenshot(path=to / ("%s%s.png" % (name, "-dark" if scheme == "dark" else "")))


def app(browser, tmp: Path, to: Path) -> None:
    home = tmp / "Home"
    fill(home / "Old laptop", {"photos/%s %d.jpg" % (n, i): 2_100_000 for n in ("Beach", "Garden") for i in range(14)}, 2019)
    fill(home / "Holiday films", {"Lisbon %d.mov" % i: 30_000_000 for i in range(1, 4)}, 2023)
    fill(home / "Recipes", {"Soup %d.txt" % i: 60_000 for i in range(1, 21)}, 2025)
    (tmp / "Extra disk").mkdir()
    picks = [str(home), str(tmp / "Extra disk")]
    desk = page.Desk(pick=lambda _: picks.pop(0), show=lambda _: None, records_in=tmp / "records.jsonl")
    door = guard.Door()
    httpd = page.serve(desk, door)
    with patch.object(check.meta, "same_disk", return_value=False), patch.object(disk, "name", lambda path: "Extra disk"):
        p = browser.new_context(viewport={"width": 354, "height": 568}, device_scale_factor=2).new_page()
        p.set_default_timeout(900000)       # a busy Mac is slow
        p.goto("http://127.0.0.1:%d/#%s" % (httpd.server_address[1], door.new_secret()))
        p.click("text=Choose a folder")
        shoot(p, desk, "app-list", "What is in Home", tmp, to)
        p.click("[aria-label='Back up Old laptop']")
        p.click("text=Choose a place")
        p.click("button:text-is('Make and test the backup')")
        shoot(p, desk, "app-result", "The backup works", tmp, to)
        shutil.rmtree(home / "Old laptop")
        p.click("text=Back to the folders")
        p.click("text=Your backups")
        shoot(p, desk, "app-back", "Your backups", tmp, to)
        p.context.close()
    httpd.shutdown()
    httpd.server_close()
    desk.close()


def preview(browser) -> None:
    httpd = Server(("127.0.0.1", 0), functools.partial(Quiet, directory=str(SITE)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    p = browser.new_page(viewport={"width": 1200, "height": 630}, color_scheme="light")
    p.goto("http://127.0.0.1:%d/" % httpd.server_address[1])
    p.wait_for_selector("[data-state=back]")
    p.evaluate("document.getElementById('form').hidden = true")       # it would be cut in half
    p.wait_for_timeout(1000)
    p.screenshot(path=SITE / "preview.png")
    httpd.shutdown()
    httpd.server_close()


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="ariadne-pictures-")).resolve()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            app(browser, tmp, SITE)
            preview(browser)
            browser.close()
    finally:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
