"""Ariadne's own pages in a real browser, without a window. Needs Playwright; skipped where it is missing."""

import os
import shutil
import subprocess
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

from ariadne import check, common, disk, guard, meta, page
from ariadne.common import AriadneError
from tests.helpers import LONG, OPENED, hold, let_go, lsof_that
from tests.test_check import MAC, NPM, Base, run
from tests.test_partly import library

SHOTS = os.environ.get("ARIADNE_SHOTS")


@unittest.skipUnless(sync_playwright, "Playwright is not installed")
class Pages(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        super().setUp()
        self.picks = []
        self.shown = []         # in place of the Finder: no window may open during a test
        self.desk, self.door = self.make_desk(), guard.Door()
        self.addCleanup(self.desk.close)
        httpd = page.serve(self.desk, self.door)
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.url = "http://127.0.0.1:%d" % httpd.server_address[1]

    def make_desk(self):
        take = lambda prompt: self.picks.pop(0)
        return page.Desk(pick=take, pick_zip=take, show=self.shown.append, records_in=self.tmp / "records/backups.jsonl")

    def open(self, path="/", width=1280, height=800, scheme="light", strict=False, secret=None):
        ctx = self.browser.new_context(viewport={"width": width, "height": height}, color_scheme=scheme,
                                       bypass_csp=not strict)      # the waiting below needs eval
        ctx.set_default_timeout(1000 * LONG)     # a busy computer is slow, not wrong: only the state counts
        self.addCleanup(ctx.close)
        p = ctx.new_page()
        self.errors = []
        p.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        p.on("pageerror", lambda e: self.errors.append(str(e)))
        p.goto(self.url + path + "#" + (self.door.new_secret() if secret is None else secret))
        return p

    def at(self, p, title):
        p.wait_for_function("t => document.querySelector('h1') && document.querySelector('h1').textContent.includes(t)", arg=title)
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), p.viewport_size["width"], title)
        if SHOTS:
            name = "".join(c if c.isalnum() else "-" for c in title)
            p.screenshot(path=os.path.join(SHOTS, "app-%d-%s.png" % (p.viewport_size["width"], name)), full_page=True)

    def to_plan(self, p, name="Old laptop"):
        p.click("text=Choose a folder")
        self.at(p, "What is in")
        p.click("[aria-label='Back up %s']" % name)
        self.at(p, "Where should the backup go")
        p.click("text=Choose a place")

    def main_buttons(self, p):
        return p.eval_on_selector_all("main button:not(.quiet):not(.text)", "b => b.map(x => x.textContent)")

    def earlier(self, p, button):
        p.click("text=Your backups")
        p.click("text=" + button)

    def front(self, p):
        """The window comes to the front again."""
        p.wait_for_timeout(320)     # two events at once count as one
        p.evaluate("window.dispatchEvent(new Event('focus'))")

    def test_the_mark_goes_when_the_folder_changes(self):
        """On the list and on the result page, without a click."""
        self.picks = [str(self.root.parent), str(self.place)]
        p = self.open()
        self.to_plan(p)
        self.at(p, "A backup on this disk frees")
        p.click("text=Make and test the backup")
        self.at(p, "The backup works")
        self.front(p)
        p.wait_for_selector("text=nothing has changed")
        writer = hold(self, OPENED, self.root / "sub/data.bin")
        self.front(p)
        self.at(p, "Something may still be writing")
        self.assertIn("A program may have Old laptop or its backup open. Close that program, then click Back. Ariadne then compares them again.",
                      p.inner_text("main"))
        self.assertEqual(self.main_buttons(p), ["Back"])
        let_go(writer)
        self.front(p)
        self.at(p, "The backup works")
        (self.root / "photo.jpg").write_bytes(b"the only copy")
        self.front(p)
        self.at(p, "Changed since the backup")
        self.assertNotIn("The backup works", p.inner_text("main"))
        self.assertEqual(self.main_buttons(p), ["Back it up again"])
        p.click("button:text-is('Back')")
        p.wait_for_selector("text=Changed since the backup")
        self.assertNotIn("Backed up", p.inner_text("main"))
        (self.root / "photo.jpg").unlink()
        self.front(p)
        p.wait_for_selector("text=Backed up only on this same disk, checked at")
        writer = hold(self, OPENED, self.root / "sub/data.bin")
        self.front(p)
        p.wait_for_selector("text=A program may still be writing in it. Do not delete it yet. Close that program, then come back to this window.")
        self.assertNotIn("Backed up", p.inner_text("main"))
        let_go(writer)
        self.front(p)       # and coming back does compare again
        p.wait_for_selector("text=Backed up only on this same disk, checked at")
        os.unlink(self.desk.made["backup"])
        self.front(p)
        p.wait_for_selector("text=Its backup is not there any more")
        self.assertEqual(self.errors, [])

    @unittest.skipUnless(MAC, "elsewhere there is no birth time to know it by")
    def test_a_moved_backup_is_called_moved_on_every_page(self):
        """The list, the result page, by itself and by a click, and the page after "Bring back". Each has the way to its backups.
        The same for one in the Trash, which is a made-up one."""
        trash = self.place / ".Trash"
        trash.mkdir()
        self.picks = [str(self.root.parent), str(self.place)]
        p = self.open()
        self.to_plan(p)
        self.at(p, "A backup on this disk frees")
        p.click("text=Make and test the backup")
        self.at(p, "The backup works")
        backup = self.desk.made["backup"]

        def pictures(name):
            for width, scheme in ((390, "light"), (390, "dark"), (1280, "dark"), (1280, "light")):
                p.set_viewport_size({"width": width, "height": 800})
                p.emulate_media(color_scheme=scheme)
                self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), width)
                self.shot(p, name + "-" + scheme)
            self.assertNotRegex(p.inner_text("main"), "not there|The backup works|Backed up")
        for name, there, title, lead, listed, stopped in (
                ("moved", backup + ".aside", "The backup was moved, so it was not compared", "Do not delete anything yet. Show its backups",
                 "Its backup was moved, so it was not compared. Show its backups", "The backup was moved, so it was not brought back."),
                ("trash", str(trash / "one.zip"), "The backup is in the Trash", "Put it back before you delete anything. Show its backups",
                 "Its backup is in the Trash. Put it back before you delete anything. Show its backups",
                 "The backup is in the Trash, so it was not brought back.")):
            os.rename(backup, there)
            self.shown.clear()
            p.click("text=Show the backup in Finder")
            self.at(p, title)
            self.assertEqual(self.shown, [])
            self.assertIn(lead, p.inner_text("main"))
            self.assertEqual([t for t in p.locator("p.note").all_inner_texts() if backup in t], ["It was at " + backup])
            self.assertEqual(self.main_buttons(p), ["Back it up again"])
            pictures("result-" + name)
            os.rename(there, backup)
            self.front(p)
            self.at(p, "The backup works")
            os.rename(backup, there)
            self.front(p)
            self.at(p, title)
            p.click("button:text-is('Back')")
            p.wait_for_selector("text=" + listed[:40])
            self.idle()
            self.assertIn(listed, p.inner_text("main"))
            pictures("list-" + name)
            p.click("text=Show its backups")
            self.at(p, "Backups of Old laptop")
            self.assertIn(there, p.inner_text("main"))
            self.assertEqual("in the Trash" in p.inner_text("main"), name == "trash")
            os.rename(there, there + ".again")
            p.click("text=Bring back a copy")
            p.wait_for_selector("text=" + stopped)
            self.assertEqual(p.locator("main button").all_inner_texts(), ["Show its backups", "Choose another backup", "Back"])
            self.assertEqual(self.main_buttons(p), ["Show its backups"])
            pictures("bring-" + name)
            p.click("text=Show its backups")
            self.at(p, "Backups of Old laptop")
            self.assertIn(there + ".again", p.inner_text("main"))
            os.rename(there + ".again", backup)
            p.click("button:text-is('Back')")
            self.at(p, "What is in")
            self.idle()
            self.picks = [backup]
            self.desk.pick_zip = lambda prompt: backup
            self.earlier(p, "Test a backup again")
            self.at(p, "The backup works")
        os.unlink(backup)
        self.front(p)
        self.at(p, "The backup is not there any more")
        self.assertIn("It was at " + backup, p.inner_text("main"))
        self.shot(p, "result-gone-light")
        p.click("button:text-is('Back')")
        self.at(p, "What is in")
        self.idle()
        p.click("text=Your backups")
        self.at(p, "Your backups")
        self.assertEqual(p.locator("li.pick p.note").all_inner_texts()[0], "It was at " + backup)
        self.shot(p, "backups-gone-light")
        for state in ("offline", "unread"):        # it is there still, only out of reach
            with patch.object(page, "_where", lambda known, state=state: {"state": state, "path": known["backup"], "disk": "Stick"}):
                self.front(p)
                p.wait_for_function("b => document.querySelector('li.pick p.note').textContent === b", arg=backup)
        self.assertEqual(self.errors, [])

    def test_checking_is_said_and_the_page_stays_where_it_was(self):
        for n in range(12):
            (self.root.parent / ("folder %02d" % n)).mkdir()
            (self.root.parent / ("folder %02d" % n) / "a.txt").write_text("x")
        done = check.make_backup(self.root, self.place)
        self.desk.records.add(done)
        go_on, real = threading.Event(), check.still

        def slow(*made):
            go_on.wait(LONG)
            return real(*made)
        with patch.object(check, "still", slow):
            self.picks = [str(self.root.parent)]
            p = self.open()
            p.click("text=Choose a folder")
            p.wait_for_selector("text=Checking its backup")
            self.assertNotIn("Backed up", p.inner_text("main"))
            p.focus("[aria-label='Back up folder 07']")
            down = p.evaluate("scrollY")
            self.assertGreater(down, 0)
            go_on.set()
            p.wait_for_selector("text=Backed up only on this same disk, checked at")
        self.assertEqual(p.evaluate("[scrollY, document.activeElement.getAttribute('aria-label')]"), [down, "Back up folder 07"])

    def test_a_copy_tested_again_leads_to_the_original(self):
        """The way to a safe delete: copy the backup to another disk, test the copy there."""
        done = check.make_backup(self.root, self.place)
        copy = self.tmp / "copy.zip"
        shutil.copyfile(done["backup"], copy)
        for known in (False, True):
            if known:
                self.desk.records.add(done)
            self.picks = [str(copy)]
            p = self.open()
            with patch.object(check.meta, "same_disk", return_value=False):
                self.earlier(p, "Test a backup again")
                if not known:
                    self.at(p, "This backup works")
                    self.assertEqual(self.main_buttons(p), ["Compare with the original"])
                    self.picks = [str(self.root)]
                    p.click("text=Compare with the original")
                self.at(p, "The backup works")
                p.wait_for_selector("text=nothing has changed")
                self.assertEqual(self.main_buttons(p), ["Show the original in Finder"])
                self.shown.clear()
                p.click("text=Show the original in Finder")
                p.wait_for_function("!document.querySelector('button:disabled') && document.querySelector('h1').textContent === 'The backup works'")
                self.idle()
                self.assertEqual(self.shown, [str(self.root)])
                p.click("text=Back to the folders")
            self.at(p, "Which folder")
        (self.root / "more.txt").write_text("x")
        self.picks = [str(copy)]
        self.earlier(p, "Test a backup again")
        self.at(p, "This backup works")
        self.assertIn("the original has changed since", p.inner_text("main"))
        self.assertEqual(self.main_buttons(p), ["Back it up again"])
        shutil.rmtree(self.root)
        self.picks = [str(copy)]
        p.click("button:text-is('Back')")
        self.earlier(p, "Test a backup again")
        p.wait_for_selector("text=Keep this backup")
        self.assertEqual(self.errors, [])

    def test_no_claim_while_another_window_is_in_front(self):
        """With the Finder beside it, a photo can be added unseen."""
        self.picks = [str(self.root.parent), str(self.place)]
        p = self.open()

        def leave():
            p.evaluate("window.dispatchEvent(new Event('blur'))")

        def covered(name="Old laptop"):
            self.assertEqual(p.inner_text("main").split("\n"),
                             [name, "", "This may have changed while you were in another window.", "", "Click here to check again"])
            self.assertGreater(p.evaluate("document.querySelector('.shape').offsetHeight"), 100, "the page keeps its form")
            self.assertEqual(p.title(), "Ariadne")
        leave()
        self.at(p, "Which folder")      # nothing is claimed there
        self.front(p)
        self.to_plan(p)
        self.at(p, "A backup on this disk frees")
        leave()
        covered()
        self.front(p)
        self.at(p, "A backup on this disk frees")
        real = check.make_backup

        def away(*args):
            leave_now.wait(LONG)
            return real(*args)
        leave_now = threading.Event()
        with patch.object(check, "make_backup", away):
            p.click("text=Make and test the backup")
            self.at(p, "Making and testing")
            leave()
            self.at(p, "Making and testing")        # how far it is may be seen
            leave_now.set()
            p.wait_for_selector("text=This may have changed")     # but not its result
            covered()
        (self.root / "photo.jpg").write_bytes(b"the only copy")
        p.click("text=Click here to check again")
        self.at(p, "Changed since the backup")
        (self.root / "photo.jpg").unlink()
        p.click("button:text-is('Back')")
        p.wait_for_selector("text=Backed up only on this same disk, checked at")
        p.focus("[aria-label='Back up Old laptop']")
        leave()
        covered("chosen")
        self.front(p)
        p.wait_for_selector("text=Backed up only on this same disk, checked at")
        self.assertEqual(p.evaluate("document.activeElement.getAttribute('aria-label')"), "Back up Old laptop")
        self.assertEqual(self.errors, [])

    def test_a_name_cannot_turn_its_letters_around(self):
        name = "photo\u202egpj.exe"
        (self.root.parent / name).mkdir()
        (self.root.parent / name / "a").write_text("x")
        self.picks = [str(self.root.parent)]
        p = self.open()
        p.click("text=Choose a folder")
        p.wait_for_selector("text=photo\\u202egpj.exe")
        self.assertNotIn("\u202e", p.content())

    def test_stopping_is_said(self):
        """Clearing 100,000 files takes a while."""
        self.picks = [str(self.root.parent), str(self.place)]
        p = self.open()
        self.to_plan(p)
        self.at(p, "A backup on this disk frees")
        reached, go_on = threading.Event(), threading.Event()

        def slow(*args):
            reached.set()
            go_on.wait(LONG)
            check.tick()
        with patch.object(check, "make_backup", slow):
            p.click("text=Make and test the backup")
            reached.wait(LONG)
            p.click("text=Stop")
            self.at(p, "Stopping")
            self.assertEqual(p.query_selector_all("main button"), [])
            go_on.set()
            self.at(p, "A backup on this disk frees")

    def test_what_a_disk_taken_out_may_hold(self):
        for left, said in ((True, "A hidden unfinished copy may be left on that disk"), (False, "Nothing was left behind")):
            self.desk._show(**self.desk._stopped(AriadneError("missing", "x"), "bringing", {}), left=left)
            p = self.open()
            self.at(p, "Stopped")
            self.assertIn(said, p.inner_text("main"))

    def test_a_deleted_original_is_still_found(self):
        """Its line stays on the list, with the disk and the date of the backup, and the way back."""
        done = check.make_backup(self.root, self.place)
        self.desk.records.add(done)
        self.picks = [str(self.root.parent)]
        gone = "not found on this Mac\u2019s disk" if check.meta.MAC else "not found at its place"
        for width in (1280, 375):
            shutil.rmtree(self.root)
            p = self.open(width=width)
            self.at(p, "Which folder")
            p.click("text=Your backups")
            self.at(p, "Your backups")
            said = p.inner_text("main")
            local = time.localtime(done["made"])
            when = time.strftime("%B ", local) + str(local.tm_mday) + time.strftime(" at %H:%M", local)
            for words in ("Old laptop: " + gone, "as it was on " + when, str(self.desk.records.file),
                          "Keep this backup: it may be the only copy.",
                          "names, places, dates and fingerprints, not your files"):
                self.assertIn(words, said)
            self.picks = [str(self.root.parent)]
            p.click("button:text-is('Back')")
            self.at(p, "Which folder")
            p.click("text=Choose a folder")
            self.at(p, "chosen is empty")       # nothing else was in it
            p.wait_for_selector("text=Old laptop: " + gone)
            p.click("text=Bring it back")
            self.at(p, "There is room for Old laptop")
            self.assertIn("It goes into %s." % self.root.parent, p.inner_text("main"))
            p.click("text=Bring it back")
            self.at(p, "Old laptop is back")
            self.assertIn("It is as it was on " + when, p.inner_text("main"))
            self.assertTrue(self.root.is_dir())
            p.click("button:text-is('Back')")
            self.at(p, "What is in")
            p.wait_for_function("!document.querySelector('main').textContent.includes('Backups of folders that are not here now')")
            while self.desk.state().get("checking"):       # the program itself never empties the list under a job that still works on it
                time.sleep(.02)
            self.desk.list = {}
            self.desk._back()
        p = self.open()
        p.click("text=Your backups")
        self.at(p, "Your backups")
        for answer in ("Keep the list", "Yes, clear it"):       # asked once, in the page
            p.click("button:text-is('Clear the list')")
            self.assertTrue(self.desk.records.file.exists())
            self.assertIn("The backups stay", p.inner_text("main"))
            p.click("button:text-is('%s')" % answer)
        self.at(p, "No backups on the list")
        self.assertFalse(self.desk.records.file.exists())
        self.assertTrue(os.path.exists(done["backup"]))
        self.assertEqual(self.errors, [])

    def test_your_backups_in_order_with_one_main_button(self):
        """First those whose folder is gone, with the one button that stands out. The others say what the list says, with its time."""
        top = self.root.parent
        (top / "Recipes").mkdir()
        (top / "Recipes/soup.txt").write_text("x")
        for folder in (self.root, top / "Recipes"):
            self.desk.records.add(check.make_backup(folder, self.place))
        self.desk.records.add(check.make_backup(top / "Recipes", self.place))
        newest = self.desk.records.every()[-1]["backup"]
        for width, scheme in ((1280, "light"), (390, "dark"), (1280, "dark"), (390, "light")):
            self.picks = [str(top)]
            p = self.open(width=width, scheme=scheme)
            if self.desk.state()["step"] == "start":
                p.click("text=Choose a folder")
            self.at(p, "What is in")
            self.idle()     # before that it can be the line of the comparison before, a minute older
            at = next(r["backup"]["at"] for r in self.desk.state()["rows"] if r["name"] == "Recipes")
            line = p.wait_for_selector("text=Backed up only on this same disk, checked at " + at).inner_text()
            if self.root.exists():
                shutil.rmtree(self.root)
            p.click("text=Your backups")
            self.at(p, "Your backups")
            rows = p.eval_on_selector_all("li.pick", "l => l.map(x => x.innerText)")
            self.assertEqual([r.split("\n")[0].split(":")[0] for r in rows], ["Old laptop", "Recipes", "Recipes"])
            self.assertIn(line, rows[1])
            self.assertIn("a folder is at its place, not compared with this backup", rows[2])
            self.assertEqual(self.main_buttons(p), ["Bring it back"])
            self.shot(p, "backups-" + scheme)
            os.rename(newest, newest + ".aside")
            p.click("button:text-is('Back')")
            self.at(p, "What is in")
            if MAC:
                p.wait_for_selector("text=Its backup was moved, so it was not compared.")
                self.idle()
                self.assertNotIn("nother tested backup", p.inner_text("main"))
                self.assertNotIn("Backed up", p.inner_text("main"))
                self.shot(p, "list-moved-" + scheme)
            real = check.whereabouts        # and as if it could not be found
            lost = lambda path, then: {"state": "missing", "path": path, "disk": ""} if path == newest else real(path, then)
            with patch.object(check, "whereabouts", lost):
                self.front(p)
                p.wait_for_selector("text=Its backup is not there any more")
                p.wait_for_selector("text=Another tested backup is here.")
                self.idle()
                self.assertNotIn("Backed up", p.inner_text("main"))
                self.shot(p, "list-older-" + scheme)
            if MAC:
                self.front(p)
                p.wait_for_selector("text=Its backup was moved, so it was not compared.")
            p.click("text=Show its backups" if MAC else "text=Show it")
            self.at(p, "Backups of Recipes")
            self.assertEqual(p.locator("li.pick").count(), 2)
            self.assertEqual(p.inner_text("main").count(newest + ".aside"), 1, "one place is said once")
            self.shot(p, "backups-of-" + scheme)
            p.click("text=Bring back a copy")
            self.at(p, "There is room for Recipes")
            self.assertEqual(self.main_buttons(p), ["Bring back a copy"])
            self.shot(p, "room-" + scheme)
            with patch.object(page, "disk_free", lambda on: 1000):
                p.reload()
                self.at(p, "Not enough room")
            self.assertEqual(self.main_buttons(p), ["Put it elsewhere"])
            self.shot(p, "no-room-" + scheme)
            os.rename(newest + ".aside", newest)
            p.click("button:text-is('Back')")
            self.at(p, "Your backups")
            p.click("button:text-is('Back')")
            self.idle()
        self.assertEqual(self.errors, [])

    def shot(self, p, name):
        if SHOTS:
            p.screenshot(path=os.path.join(SHOTS, "app-%d-%s.png" % (p.viewport_size["width"], name)), full_page=True)

    def test_a_backup_brought_back(self):
        done = check.make_backup(self.root, self.place)
        for width in (1280, 375):
            self.picks = [done["backup"], str(self.tmp)]
            p = self.open(width=width)
            self.earlier(p, "Bring back another")
            self.at(p, "There is room for Old laptop")
            if width == 1280:       # exchanged while the page is shown
                os.utime(done["backup"])
                p.click("text=Bring it back")
                p.wait_for_selector("text=The backup file has changed meanwhile. This is what is in it now.")
                for size, scheme in ((390, "light"), (390, "dark"), (1280, "dark"), (1280, "light")):
                    p.set_viewport_size({"width": size, "height": 800})
                    p.emulate_media(color_scheme=scheme)
                    self.shot(p, "changed-meanwhile-" + scheme)
            self.assertRegex(p.inner_text("main"), r"It needs up to \d+\.\d MB on .*, and .* is free there\.")
            self.assertEqual(", named Old laptop 2, because Old laptop is taken." in p.inner_text("main"), width == 375)
            p.click("text=Bring it back")
            self.at(p, "is back")
            self.shown.clear()
            p.click("text=Show it in Finder")
            p.wait_for_function("!document.querySelector('button:disabled')")
            self.assertEqual(self.shown, [str(self.tmp / ("Old laptop" + (" 2" if width == 375 else "")))])
            p.click("button:text-is('Back')")
            self.at(p, "Which folder")

    def test_a_damaged_backup_is_called_that(self):
        bad = self.tmp / "bad.zip"
        bad.write_bytes(Path(check.make_backup(self.root, self.place)["backup"]).read_bytes()[:-9])
        self.picks = [str(bad)]
        p = self.open()
        self.earlier(p, "Test a backup again")
        self.at(p, "This backup is damaged")
        self.assertIn("Do not rely on it", p.inner_text("main"))
        self.assertNotIn("removed", p.inner_text("main"))
        self.picks = [str(bad), str(self.tmp)]
        p.click("button:text-is('Back')")
        self.earlier(p, "Bring back another")
        self.at(p, "This backup is damaged")
        self.assertIn("Do not rely on it", p.inner_text("main"))
        self.assertNotIn("as it was", p.inner_text("main"))
        self.picks = [None]
        p.click("text=Choose another backup")
        while self.picks:
            time.sleep(.02)
        self.idle()
        self.assertTrue(bad.exists())

    def test_nothing_leaves_this_mac_is_said_first(self):
        p = self.open()
        self.at(p, "Which folder")
        self.assertIn("Nothing leaves this Mac.", p.inner_text("main"))
        self.assertEqual(self.main_buttons(p), ["Choose a folder"])

    def idle(self):
        while self.desk.state().get("busy") or self.desk.state().get("checking"):
            time.sleep(.02)

    def test_folder_to_proven_backup(self):
        other = self.root.parent / "<b>build"
        other.mkdir()
        (other / "a.dat").write_text("x")
        os.mkfifo(other / "pipe")
        (self.root.parent / "nothing in it").mkdir()
        os.symlink("/etc/hosts", self.root / "way out")
        for width, height, scheme in ((1280, 800, "light"), (375, 667, "dark")):
            with self.subTest(width=width):
                self.desk.records.clear()
                self.desk._show(step="start", can=["choose"])
                self.picks = [str(self.root.parent), str(self.place)]
                p = self.open(width=width, height=height, scheme=scheme)
                self.at(p, "Which folder")
                p.click("text=Choose a folder")
                self.at(p, "What is in")
                self.assertEqual(p.inner_text("main").count("nly you can say"), 1)
                self.assertNotIn("before you delete", p.inner_text("main"))
                self.assertIn("nothing in it\n\nEmpty", p.inner_text("main"))
                p.click("[aria-label='Back up <b>build']")
                self.at(p, "Keep <b>build for now")
                self.assertIn("pipe", p.inner_text("main"))
                p.click("button:text-is('Back')")
                self.at(p, "What is in")
                p.click("[aria-label='Back up Old laptop']")
                self.at(p, "Where should the backup go")
                note = "1 link leads out of this folder. What it leads to is not in the backup."
                self.assertIn(note, p.inner_text("main"))
                p.click("text=Choose a place")
                self.at(p, "A backup on this disk frees")
                p.click("text=Make and test the backup")
                self.at(p, "The backup works")
                text = p.inner_text("main")
                for words in ("The original is still here", "Old laptop backup",
                              "It is on the same disk. Copy it to another one before you delete anything, then test the copy.", note):
                    self.assertIn(words, text)
                for words in ("ditto", "Dates and permissions", "Files with two names", "double-click"):       # a layman has no use for these
                    self.assertNotIn(words, text)
                p.click("summary")
                text = p.inner_text("details")
                for words in ("Files with two names", "Dates and permissions", "Only Ariadne brings back: files with two names", "double-click it"):
                    self.assertIn(words, text)
                self.assertEqual(self.main_buttons(p), ["Show the backup in Finder"])
                self.shown.clear()
                p.click("text=Show the backup in Finder")
                p.wait_for_function("!document.querySelector('button:disabled')")
                self.assertEqual(self.shown, [self.desk.state()["backup"]])
                p.click("text=Back to the folders")
                self.at(p, "What is in")
                p.wait_for_selector("text=Backed up only on this same disk")
                self.assertNotIn("\u2713", p.inner_text("main"))       # it is not shown like a safe one
                self.assertEqual(p.get_attribute("text=Backed up only on this same disk", "class"), "bad")
                self.assertIn("Copy the backup to another disk before you delete anything.", p.inner_text("main"))
                with patch.object(meta, "same_disk", return_value=False):
                    p.reload()
                    p.wait_for_selector("text=/\u2713 Backed up, checked at/")
                self.assertRegex(p.inner_text("main"), "\u2713 Backed up, checked at ..:..\n")
                self.assertEqual(self.errors, [])

    def test_both_numbers_are_said_before_the_work(self):
        p = self.open()
        self.at(p, "Which folder")
        plan = {"step": "plan", "can": ["back-up", "put", "back"], "name": "x", "enough": True, "rooms": [],
                "choice": {"folder": "/x", "to": "/y", "test_on": "/z"}, "backup_needs": 300e6, "test_fits": True}
        rooms = [{"need": 609e6, "free": 28.2e9, "for": ["backup", "test"], "disk": "this Mac"}]
        two = [{"need": 300e6, "free": 28.2e9, "for": ["backup"], "disk": "Stick"}, {"need": 309e6, "free": 1.2e6, "for": ["test"], "disk": "this Mac"}]
        lead = "On another disk it frees 38 MB, and one broken disk cannot take both."
        for more, title, texts, first in (
                ({"same_disk": True, "frees_about": 1.2e6, "frees_elsewhere": 38e6}, "A backup on this disk frees about 1.2 MB",
                 [lead, "No second disk? A USB stick with 300 MB free is enough."],
                 "Put it on another disk"),
                ({"same_disk": True, "frees_about": 0, "frees_elsewhere": 38e6}, "A backup on this disk frees almost nothing", [lead],
                 "Put it on another disk"),
                ({"same_disk": False, "frees_about": 38e6, "frees_elsewhere": 38e6, "rooms": [two[0], dict(two[1], free=1.2e9)]},
                 "There is room for the backup",
                 ["Deleting the original then frees 38 MB.",
                  "The backup needs up to 300 MB on Stick. 28.2 GB is free there.", "The test needs up to 309 MB on this Mac."], "Make and test the backup")):
            self.desk._show(**{**plan, "rooms": rooms, **more})
            with patch.object(self.desk, "_again"):
                p.reload()
                self.at(p, title)
            for text in [*texts, "Test copy in: /z"] + ["The backup and the test need up to 609 MB. You have 28.2 GB free."] * ("rooms" not in more):
                self.assertIn(text, p.inner_text("main"))
            self.assertEqual(p.inner_text("main button:not(.quiet):not(.text)"), first)

        short = {"same_disk": False, "frees_about": 38e6, "frees_elsewhere": 38e6, "enough": False, "can": ["put", "test-on", "back"], "older": True}
        for rooms, first in ((two, "Test on another disk"), ([dict(rooms[0], free=1)], "Put it elsewhere")):
            self.desk._show(**{**plan, **short, "rooms": rooms})
            with patch.object(self.desk, "_again"):
                p.reload()
                p.wait_for_selector("text=Your older backup stays.")
            self.assertEqual(self.main_buttons(p), [first])

    def shows(self, p, title, **view):
        self.desk._show(**view)
        with patch.object(self.desk, "_again"):
            p.reload()
            self.at(p, title)
        return p.inner_text("main")

    def test_a_stick_is_enough_only_when_the_test_fits(self):
        p = self.open()
        self.at(p, "Which folder")
        plan = {"step": "plan", "can": ["put", "test-on", "back"], "name": "x", "enough": False, "same_disk": True, "frees_about": 0, "frees_elsewhere": 5.4e9,
                "backup_needs": 5.4e9, "test_fits": False, "choice": {"folder": "/x", "to": "/y", "test_on": ""},
                "rooms": [{"need": 10.8e9, "free": 5.4e9, "for": ["backup", "test"], "disk": "this Mac"}]}
        said = self.shows(p, "Not enough room", **plan)
        self.assertNotIn("is enough", said)
        self.assertLess(said.index("5.4 GB is missing on this Mac."), said.index("On another disk it frees"))
        self.assertIn("tries at once whether that one works", said)
        self.assertEqual(self.main_buttons(p), ["Test on another disk"])
        said = self.shows(p, "Not enough room", **dict(plan, test_fits=True))
        self.assertIn("A USB stick with 5.4 GB free is enough.", said)
        self.assertEqual(self.main_buttons(p), ["Put it on another disk"])
        said = self.shows(p, "This disk cannot hold the backup", **dict(plan, file_limit="The disk holds no file of 4.3 GB or more."))
        self.assertIn("no file of 4.3 GB", said)
        self.assertNotIn("There is room", said)
        self.assertEqual(self.main_buttons(p), ["Put it elsewhere"])

    def test_duplicates_are_said_as_far_as_they_are_sure(self):
        p = self.open()
        self.at(p, "Which folder")
        said = self.shows(p, "The backup works", step="proven", can=["back"], name="x", backup="/b.zip", backup_bytes=5, back=[], links_outside=0, again=False,
                          at_time="14:32", from_disk=True, same_disk=False, snapshots=False, frees_at_least=0, frees_more=39e6,
                          choice={"folder": "/x", "to": "/", "test_on": ""}, grows={"empty": 0, "compressed": 0, "shared": 2, "bytes": 39e6})
        self.assertIn("Once you empty the Trash, 0 to 39 MB is free.", said)
        self.assertNotIn("Duplicates in this folder", said)     # why, is in the details
        self.assertNotIn("older version", said)
        p.click("summary")
        self.assertIn("If a duplicate elsewhere uses that too, it is not freed.", p.inner_text("main"))
        self.assertIn("Brought back, it takes 39 MB more than now, because of 2 duplicates that share data.", said)
        self.assertNotIn("almost nothing", said)

    def test_nothing_is_called_nothing_everywhere(self):
        """A folder that is wholly a duplicate of one elsewhere."""
        p = self.open()
        self.at(p, "Which folder")
        plan = {"step": "plan", "can": ["back-up", "put", "back"], "name": "x", "enough": True, "rooms": [], "test_fits": True, "backup_needs": 9e6,
                "frees_about": 0, "frees_more": 0, "frees_elsewhere": 0, "elsewhere_more": 0, "choice": {"folder": "/x", "to": "/y", "test_on": ""}}
        said = self.shows(p, "A backup on this disk frees almost nothing", same_disk=True, **plan)
        self.assertIn("On another disk it survives when this one breaks.", said)
        self.assertEqual(said.count("almost nothing"), 1)
        self.assertNotIn("everything", said)
        self.assertIn("Deleting the original then frees almost nothing.", self.shows(p, "There is room", same_disk=False, **plan))
        for least, more, words in ((0, 40e6, "frees 0 to 40 MB"), (0.4e6, 0, "frees almost nothing"), (900e6, 300e6, "frees 900 MB to 1.2 GB")):
            self.assertIn("Deleting the original then %s." % words, self.shows(p, "There is room", same_disk=False, **dict(
                plan, frees_elsewhere=least, elsewhere_more=more)))

    @unittest.skipUnless(MAC, "about macOS")
    def test_the_list_says_what_deleting_frees_and_what_does_not_come_back(self):
        top = self.root.parent
        (self.root / "film").write_bytes(os.urandom(5_000_000))
        shutil.copytree(self.root, top / "Another")
        subprocess.run(["/bin/cp", "-c", str(self.root / "film"), str(self.tmp / "outside")], check=True)
        self.picks = [str(top)]
        p = self.open()
        with patch.object(page.facts, "can_come_back", lambda root, seen, known=None: ("Because it can." if root.name == "Old laptop" else "", "")), \
                patch.object(page.versions, "TRACKED", 0), patch.object(page.versions.Count, "told", lambda count: 2):
            p.click("text=Choose a folder")
            self.at(p, "What is in")
            p.wait_for_selector("text=Can come back. Because it can.")
        rows = {r.split(",")[0]: r for r in p.eval_on_selector_all("li.pick", "l => l.map(x => x.innerText)")}
        self.assertIn("Deleting it frees almost nothing.", rows["Old laptop"])
        self.assertIn("The older versions of 2 documents do not come back.", rows["Old laptop"])
        self.assertNotIn("Deleting it", rows["Another"])        # it frees its size, which is said already
        self.assertNotIn("older versions", rows["Another"])     # nothing is said to come back

    def test_older_versions_are_said_before_and_after(self):
        """In the same short words: where the backup goes, in the plan, which can come first, and above the button that leads to the original."""
        p = self.open()
        self.at(p, "Which folder")
        choice = {"folder": "/x", "to": "/y", "test_on": ""}
        for title, more in (("Where should", {"step": "ready", "can": ["put", "back"], "files": 3, "bytes": 5, "links_outside": 0}),
                            ("There is room", {"step": "plan", "can": ["back-up", "put", "back"], "enough": True, "same_disk": False, "rooms": [],
                                               "test_fits": True}),
                            ("The backup works", {"step": "proven", "can": ["back", "show-original"], "backup": "/b.zip", "backup_bytes": 5, "back": [],
                                                  "links_outside": 0, "again": False, "at_time": "14:32", "from_disk": True, "same_disk": False,
                                                  "snapshots": False, "frees_at_least": 59e6, "frees_more": 0})):
            for n, words in ((0, None), (1, "1 document has older versions. The backup keeps only the newest."),
                             (-1, "Of each document, the backup keeps only the newest version."),
                             (3, "3 documents have older versions. The backup keeps only the newest.")):
                said = self.shows(p, title, name="x", choice=choice, versions=n, **more)
                self.assertIn(words, said) if words else self.assertNotIn("older version", said)
                self.assertEqual("kept whole" in said, title == "Where should" and not n)
        self.assertLess(said.index("3 documents have"), said.index("Show the original in Finder"))
        p.click("summary")
        self.assertIn("Restore a Copy", p.inner_text("main"))

    def test_a_photo_library_that_may_be_only_a_part(self):
        """Said in the list, before the work and where somebody decides about deleting; and then no step leads to deleting."""
        library(self.root / "Family.photoslibrary", listed=5)
        self.picks += [str(self.root.parent), str(self.place)]
        few = "At least 2 photos and videos in \u201cFamily.photoslibrary\u201d are not here at full size"
        with patch.object(meta, "same_disk", return_value=False):
            p = self.open(width=390)
            p.click("text=Choose a folder")
            self.at(p, "What is in")
            self.assertIn(few, p.inner_text("li.pick >> nth=0"))
            p.click("[aria-label='Back up Old laptop']")
            self.at(p, "Where should the backup go")
            self.assertIn("can be kept as it is here", p.inner_text("main"))
            self.assertIn(few, p.inner_text("main"))
            p.click("text=Choose a place")
            self.at(p, "There is room")
            self.assertIn(few, p.inner_text("main"))
            p.click("text=Make and test the backup")
            self.at(p, "The backup holds what is on this Mac")
        said = p.inner_text("main")
        self.assertIn(few, said)
        self.assertIn("Download Originals to this Mac", said)
        self.assertIn("Do not delete the original before that is settled.", said)
        self.assertNotIn("Trash", said)
        self.assertEqual(self.main_buttons(p), ["Back to the folders"])
        self.assertFalse(p.query_selector("text=Show the original"))

    def test_a_disk_pulled_out_is_said(self):
        self.picks = [str(self.root.parent), str(self.place)]
        p = self.open()
        self.to_plan(p)
        self.at(p, "A backup on this disk frees")
        told = AriadneError("disk_gone", "The disk \u201cStick\u201d was disconnected. Connect it again, then try again.")
        with patch.object(check, "make_backup", side_effect=told):
            p.click("text=Make and test the backup")
            self.at(p, "A disk was disconnected")
        self.assertIn("\u201cStick\u201d was disconnected", p.inner_text("main"))
        self.assertNotIn("reported an error", p.inner_text("main"))

    def test_an_empty_folder_is_only_called_empty(self):
        self.picks = [str(self.place)]
        p = self.open()
        p.click("text=Choose a folder")
        self.at(p, "place is empty")
        self.assertNotIn("Back it up", p.inner_text("main"))

    def test_a_folder_without_files_is_not_empty(self):
        top = self.tmp / "links"
        for name in ("only links", "only a pipe", "only a folder", "only the Finder's", "nothing"):
            (top / name).mkdir(parents=True)
        os.symlink("nowhere", top / "only links/a")
        os.symlink("nowhere", top / "only links/b")
        os.mkfifo(top / "only a pipe/pipe")
        (top / "only a folder/inside").mkdir()
        (top / "only the Finder's/.DS_Store").write_bytes(b"\0\0\0\1Bud1")
        self.picks = [str(top), str(self.place), str(top / "only links")]
        p = self.open()
        p.click("text=Choose a folder")
        self.at(p, "What is in links")
        said = {li.query_selector("b").inner_text(): (li.query_selector("p").inner_text(), li.query_selector("button") is not None)
                for li in p.query_selector_all("li.pick")}
        said.pop("All of links")
        self.assertEqual(said, {"only links": ("No files, 2 links.", True), "only a pipe": ("No files, 1 special file.", True),
                                "only a folder": ("No files, 1 folder.", True), "only the Finder's": ("No files.", True), "nothing": ("Empty", False)})
        p.click("[aria-label='Back up only links']")
        self.at(p, "Where should the backup go")
        p.click("text=Choose a place")
        p.click("text=Make and test")
        self.at(p, "The backup works")
        p.click("text=Back to the folders")
        p.click("text=Choose another folder")
        self.at(p, "What is in only links")

    def test_a_single_file_and_large_ones(self):
        top = self.tmp / "Downloads"
        (top / "one").mkdir(parents=True)
        with open(top / "one/film.mov", "wb") as f:
            f.truncate(1_440_000)
        (top / "one/film.mov").touch()
        for name, size in (("film.mp4", 52_300_000_000), ("disk.dmg", 100_000_000), ("small.dmg", 99_999_999)):
            with open(top / name, "wb") as f:
                f.truncate(size)        # takes no room
        os.symlink("film.mp4", top / "link.mp4")
        self.picks = [str(top)]
        p = self.open()
        p.click("text=Choose a folder")
        self.at(p, "What is in")
        text = p.inner_text("main")
        self.assertRegex(text, r"one, 1\.4 MB\s+1 file, a video, from \w+ \d+, \d{4}\.")
        self.assertRegex(text, r"Large files beside the folders\s+film.mp4, 52\.3 GB\s+disk.dmg, 100 MB\s")
        self.assertNotIn("small.dmg", text)
        self.assertNotIn("link.mp4", text)

    def test_one_size_in_all_places(self):
        """Below 10 MB with one decimal. What is needed is rounded up, here and in the messages of the program."""
        shown = {1: "under 0.1 MB", 1_440_000: "1.4 MB", 9_940_000: "9.9 MB", 9_960_000: "10 MB", 38_400_000: "38 MB", 1_240_000_000: "1.2 GB"}
        needed = {1: "0.1 MB", 1_440_000: "1.5 MB", 9_940_000: "10.0 MB", 9_960_000: "10 MB", 38_400_000: "39 MB", 1_240_000_000: "1.2 GB"}
        p = self.open()
        self.at(p, "Which folder")
        for n in shown:
            self.desk._show(step="plan", can=["put", "back"], name="x", enough=False, same_disk=False, choice={"folder": "/x", "to": "/y", "test_on": ""},
                            rooms=[{"need": n, "free": n, "for": ["backup"], "disk": "Stick"}], number=n)
            with patch.object(self.desk, "_again"):
                p.reload()
                p.wait_for_selector("text=The backup needs up to %s. You have %s free." % (needed[n], shown[n]))
            self.assertEqual(check._mb(n), needed[n])

    def test_a_refused_click_says_why(self):
        self.picks = [str(self.root.parent), str(self.place)]
        p = self.open()
        self.to_plan(p)
        self.at(p, "A backup on this disk frees")
        with patch.object(self.desk, "show", side_effect=AriadneError("missing", "It is not there any more.")):
            p.click("text=Make and test")
            self.at(p, "The backup works")
            p.click("text=Show the backup")
            p.wait_for_selector("[role=alert]")
        self.assertEqual(p.inner_text("[role=alert]"), "It is not there any more.")

    def test_each_reason_once_and_folders_further_down(self):
        work = self.root.parent / "Work"
        for name in ("one", "two"):
            (work / name / "photos").mkdir(parents=True)
            (work / name / "photos/a.jpg").write_bytes(name.encode() * 900)
            with zipfile.ZipFile(work / name / "photos.zip", "w") as z:
                z.write(work / name / "photos/a.jpg", "a.jpg")
        for n in range(5):
            os.mkfifo(self.root / ("pipe %d" % n))
        self.picks = [str(self.root.parent)]
        p = self.open()
        p.click("text=Choose a folder")
        self.at(p, "What is in")
        p.wait_for_selector("text=Further down, these can come back")
        text = p.inner_text("main")
        self.assertEqual((text.count("All of it came out of"), "Work/one/photos, under 0.1 MB" in text, "Work/two/photos" in text), (1, True, True))
        p.click("[aria-label='Back up Work/two/photos']")
        self.at(p, "Where should the backup go")
        p.click("button:text-is('Back')")
        self.at(p, "What is in")
        p.click("[aria-label='Back up Old laptop']")
        self.at(p, "Keep Old laptop for now")
        self.assertEqual(p.inner_text("main").count("connection between programs"), 1)
        self.assertIn("and 2 more", p.inner_text("main"))

    def test_why_it_cannot_tell(self):
        with patch.dict(os.environ, {"npm_config_cache": str(self.tmp / "npm"), "npm_config_userconfig": str(self.tmp / "npmrc")}):
            run.build({**NPM, "npm": {**NPM["npm"], "cache": {"left": "gone"}}}, self.root)
            self.picks = [str(self.root)]
            p = self.open()
            p.click("text=Choose a folder")
            self.at(p, "What is in")
            p.wait_for_selector("text=npm no longer keeps")
        self.assertEqual(p.inner_text("main").count("npm no longer keeps its download of one package on this Mac."), 1)
        self.assertNotIn("Can come back", p.inner_text("main"))

    def test_what_the_result_says_about_the_room(self):
        self.picks = [str(self.root.parent), str(self.place)]
        p = self.open()
        self.to_plan(p)
        self.at(p, "A backup on this disk frees")
        base = {"step": "proven", "can": ["back"], "name": "x", "backup": "/b.zip", "backup_bytes": 5, "back": [], "links_outside": 0,
                "again": False, "at_time": "14:32", "from_disk": True, "choice": {"folder": "/x", "to": "/", "test_on": ""}}
        for more, wanted, missing in (({"frees_at_least": 2e9, "snapshots": True, "same_disk": False},
                 "Once you empty the Trash, at least 2.0 GB is free. Your Mac may take a day", "almost"),
                                      ({"frees_at_least": 2e9, "snapshots": False, "same_disk": False},
                 "Once you empty the Trash, at least 2.0 GB is free.", "a day"),
                                      ({"frees_at_least": 0, "snapshots": True, "same_disk": False},
                 "almost nothing", "Your Mac"),
                                      ({"frees_at_least": 2e9, "snapshots": False, "same_disk": True},
                 "Copy it to another one before you delete anything", "Trash")):
            self.desk._show(**dict(base, **more))
            with patch.object(self.desk, "_again"):
                p.reload()
                self.at(p, "The backup works")
            self.assertIn(wanted, p.inner_text("main"))
            self.assertNotIn(missing, p.inner_text("main"))
            only = "Then this backup is the only copy. Of photos you cannot replace, keep a second one."
            self.assertEqual(only in p.inner_text("main"), not more["same_disk"])
        self.assertNotIn("Brought back, it takes", p.inner_text("main"))
        self.desk._show(**dict(base, frees_at_least=2e9, snapshots=False, same_disk=False, grows={"empty": 1, "compressed": 2, "shared": 2, "bytes": 40e6}))
        with patch.object(self.desk, "_again"):
            p.reload()
            p.wait_for_selector("text=Brought back, it takes 40 MB more than now, "
                                "because of 1 file with empty stretches, 2 files that macOS keeps compressed and 2 duplicates that share data.")

    def test_a_disk_that_was_only_read_from_memory(self):
        """No "The backup works", no word about deleting but the warning, not on the result page and not on the list. A test from the disk ends that."""
        self.picks = [str(self.root.parent), str(self.place)]
        p = self.open()
        with patch.object(disk, "forget", lambda raw: False), patch.object(check.meta, "same_disk", return_value=False):
            self.to_plan(p)
            self.at(p, "There is room for the backup")
            p.click("text=Make and test the backup")
            self.at(p, "One more test is needed")
            text = p.inner_text("main")
            self.assertIn("Do not delete anything yet.", text)
            self.assertIn("Eject the disk, connect it again, then test the backup again.", text)
            self.assertNotIn("Trash", text)
            self.assertEqual(self.main_buttons(p), ["Test the backup again"])
            backup = self.desk.made["backup"]
            p.click("text=Back to the folders")
            p.wait_for_selector("text=The last test could not read its backup from the disk.")
            self.assertNotIn("Backed up", p.inner_text("main"))
            self.picks = [backup]
            self.earlier(p, "Test a backup again")
            self.at(p, "One more test is needed")
            shutil.rmtree(self.root)
            self.picks = [backup]
            p.click("button:text-is('Test the backup again')")
            p.wait_for_selector("text=Ariadne could read this backup only from")
            self.assertEqual(self.main_buttons(p), ["Test the backup again"])
            self.picks = [backup]
            p.click("button:text-is('Test the backup again')")
            p.wait_for_function("!document.querySelector('button:disabled') && document.querySelector('h1').textContent === 'One more test is needed'")
            self.idle()
            p.click("button:text-is('Back')")
            self.at(p, "is empty")
            self.picks = [backup, str(self.tmp)]
            self.earlier(p, "Bring back another")
            self.at(p, "There is room for Old laptop")
            p.click("text=Bring it back")
            self.at(p, "is back")
            self.assertIn("could not read it back from the disk itself. Keep the backup.", p.inner_text("main"))
        if not disk.MAC:
            return
        shutil.move(str(self.tmp / "Old laptop"), str(self.root))
        with patch.object(check.meta, "same_disk", return_value=False):
            self.picks = [backup]
            p.click("button:text-is('Back')")
            self.earlier(p, "Test a backup again")
            self.at(p, "The backup works")
            p.click("text=Back to the folders")
            p.wait_for_selector("text=Backed up, checked at")

    def test_the_second_disk_is_named_before_a_place_is_chosen(self):
        self.picks = [str(self.root.parent)]
        p = self.open()
        p.click("text=Choose a folder")
        self.at(p, "What is in")
        p.click("[aria-label='Back up Old laptop']")
        self.at(p, "Where should the backup go")
        self.assertIn("To free space, choose a second disk. A USB stick will do.", p.inner_text("main"))

    def test_raw_pictures_are_photos(self):
        for end in ("nef", "cr3", "arw", "raf"):
            (self.root.parent / end).mkdir()
            (self.root.parent / end / ("a." + end)).write_bytes(b"x" * 200_000)
        self.picks = [str(self.root.parent)]
        p = self.open()
        p.click("text=Choose a folder")
        self.at(p, "What is in")
        self.assertEqual(p.inner_text("main").count("a photo, from"), 4)

    def test_no_backup_button_without_room_and_one_main_button(self):
        self.picks = [str(self.root.parent), str(self.place)]
        p = self.open()
        main_buttons = lambda: p.eval_on_selector_all("main button:not(.quiet):not(.text)", "b => b.map(x => x.textContent)")
        with patch.object(check, "disk_free", return_value=1000):
            self.to_plan(p)
            self.at(p, "Not enough room")
        self.assertNotIn("Make and test", p.inner_text("main"))
        self.assertEqual(main_buttons(), ["Put it on another disk"])
        self.picks = [str(self.root), str(self.place)]
        p.click("text=Put it on another disk")
        self.at(p, "Stopped")
        self.assertEqual(main_buttons(), ["Put it elsewhere"])
        p.click("text=Put it elsewhere")
        self.at(p, "A backup on this disk frees")
        self.assertEqual(main_buttons(), ["Put it on another disk"])        # the choice that frees space leads
        self.assertIn("Make and test the backup", p.inner_text("main"))
        self.assertIn("Backup in: " + str(self.place), p.inner_text("main"))
        with patch.object(check.archive, "_unpack", side_effect=AriadneError("digest_mismatch", "An unpacked file does not match its digest.")):
            p.click("text=Make and test")
            self.at(p, "The backup failed its test")
        self.assertIn("Ariadne removed that backup.", p.inner_text("main"))
        p.click("text=Try again")
        self.at(p, "The backup works")

    def test_folders_count_as_items_not_as_files(self):
        p = self.open()
        self.at(p, "Which folder")
        self.desk._show(step="looking", busy=True, can=["stop"], name="x")
        self.desk.work.files = 15
        with patch.object(self.desk, "_again"):
            p.reload()
            p.wait_for_selector("text=15 items so far")

    def test_the_name_is_said_beside_others_that_are_refused(self):
        p = self.open()
        self.at(p, "Which folder")
        view = {"step": "refused", "can": ["back"], "name": "Old laptop", "files": 1, "bytes": 1, "links_outside": 0,
                "choice": {"folder": "/x", "to": "", "test_on": ""}}
        said = self.shows(p, "Keep Old laptop", count=5, refused=[{"message": "A group.", "count": 5, "where": [".", "a", "b"]}], **view)
        self.assertRegex(said, r"A group\.\s+Old laptop\s+a\s+b\s+and 2 more")

    @unittest.skipUnless(MAC, "lsof is asked on macOS only")
    def test_says_what_it_still_waits_for(self):
        self.picks = [str(self.root.parent), str(self.place)]
        p = self.open(width=390)
        self.to_plan(p)
        self.at(p, "A backup on this disk frees")
        with patch.object(common, "SOON", .3), lsof_that("exec sleep %d" % LONG):
            p.click("text=Make and test the backup")
            p.wait_for_selector("text=Still waiting for macOS to say which files are open.")
            self.at(p, "Making and testing a backup of Old laptop")
            p.click("text=Stop")
            self.at(p, "A backup on this disk frees")

    def test_stop_and_how_far_it_is(self):
        self.picks = [str(self.root.parent), str(self.place)]
        p = self.open()
        self.to_plan(p)
        self.at(p, "A backup on this disk frees")
        reached, go_on, real = threading.Event(), threading.Event(), check.archive.unpack_open

        def slow(*args, **more):
            self.desk.work.done, self.desk.work.of = 1200000000, 3400000000
            reached.set()
            go_on.wait(LONG)
            return real(*args, **more)
        with patch.object(check.archive, "unpack_open", slow):
            p.click("text=Make and test the backup")
            self.at(p, "Making and testing a backup of Old laptop")
            reached.wait(LONG)
            p.wait_for_function("document.querySelector('.far').textContent === '35%'")
            self.assertEqual(p.inner_text("[aria-current=step]").split("\n")[0], "Unpack it again as a test")
            p.focus("text=Stop")
            p.wait_for_timeout(900)     # the numbers move on and take nothing from the keyboard
            self.assertEqual(p.evaluate("document.activeElement.textContent"), "Stop")
            p.keyboard.press("Enter")
            go_on.set()
            self.at(p, "A backup on this disk frees")
        self.assertIn("Stopped. Nothing was kept", p.inner_text("h1 + .said"))
        self.assertEqual(list(self.place.iterdir()), [])

    def test_the_keyboard_goes_on_from_the_new_heading(self):
        self.picks = [str(self.root.parent), str(self.place)]
        p = self.open()
        self.to_plan(p)
        self.at(p, "A backup on this disk frees")
        self.assertEqual(p.evaluate("document.activeElement.tagName"), "H1")

    def test_names_what_is_being_looked_at_from_the_start(self):
        self.picks = [str(self.root.parent)]
        p = self.open()
        p.evaluate("""() => { window.seen = new Set(); new MutationObserver(() => seen.add(document.querySelector('h1').textContent))
            .observe(document.getElementById('main'), {childList: true}); }""")
        self.picks.append(str(self.place))
        self.to_plan(p)
        self.at(p, "A backup on this disk frees")
        p.click("text=Make and test")
        self.at(p, "The backup works")
        for title in p.evaluate("[...seen]"):
            self.assertNotIn("undefined", title)
            self.assertNotRegex(title, r"(Checking|Looking through|needed for|backup of) ?$")

    def test_the_address_works_once(self):
        secret = self.door.new_secret()
        p = self.open(secret=secret)
        self.at(p, "Which folder")
        self.assertNotIn(secret, p.url)
        p.reload()
        self.at(p, "Which folder")
        self.at(self.open(secret=secret), "This address was used already")

    def test_a_long_list_says_how_many_are_left_out(self):
        self.picks = [str(self.root.parent)]
        (self.root.parent / "small").mkdir()
        p = self.open()
        with patch.object(page, "MOST_ROWS", 1):
            p.click("text=Choose a folder")
            self.at(p, "What is in")
        self.assertIn("1 more folder, each smaller, is not listed.", p.inner_text("main"))

    def test_text_of_twice_the_size_fits(self):
        shutil.copytree(self.root, self.root.parent / "Photographs2024", symlinks=True)
        self.picks = [str(self.root.parent), str(self.place)]
        p = self.open(width=375, height=667)
        p.evaluate("document.documentElement.style.fontSize = '200%'")
        self.to_plan(p)
        self.at(p, "A backup on this disk frees")

    def test_pages_work_under_their_own_strict_rules(self):
        self.picks = [str(self.root.parent)]
        p = self.open(strict=True)
        p.click("text=Choose a folder")
        p.wait_for_selector("[aria-label='Back up Old laptop']")
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
