"""The page's server: who may ask, what is accepted, and what happens when two ask at once. And the command line."""

import contextlib
import http.client
import importlib
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import unittest
import zipfile
from unittest.mock import patch

from ariadne import check, common, facts, guard, page
from ariadne.common import AriadneError
from tests.helpers import HELD, LONG, ends_with, lsof_that, on_disk, until_held
from tests.test_check import HERE, MAC, Base


class PageServer(Base):
    def setUp(self):
        super().setUp()
        self.picks = []
        self.shown = []         # in place of the Finder: no window may open during a test
        self.desk, self.door = self.make_desk(), guard.Door()
        self.addCleanup(self.desk.close)
        self.httpd = page.serve(self.desk, self.door)
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.port = self.httpd.server_address[1]

    def make_desk(self):
        """A second one stands for Ariadne after a restart: the records are in the same file."""
        take = lambda prompt: self.picks.pop(0)
        return page.Desk(pick=take, pick_zip=take, show=self.shown.append, records_in=self.tmp / "records/backups.jsonl")

    def ask(self, method="POST", path="/api/choose", body="{}", **changed):
        headers = {"Host": "127.0.0.1:%d" % self.port, "X-Ariadne-Token": self.door.token}
        if method == "POST":
            headers.update({"Content-Type": "application/json", "Origin": "http://127.0.0.1:%d" % self.port})
        headers.update({k.replace("_", "-"): v for k, v in changed.items()})
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=LONG)
        c.putrequest(method, path, skip_host=True)
        for k, v in headers.items():
            if v is not None:
                c.putheader(k, v)
        if method == "POST":
            c.putheader("Content-Length", str(len(body)))
        c.endheaders(body.encode() if method == "POST" else None)
        r = c.getresponse()
        raw = r.read()
        self.headers = r.headers
        c.close()
        return r.status, raw

    def idle(self):
        while self.desk.state().get("busy") or self.desk.state().get("checking"):
            time.sleep(.02)
        return self.desk.state()

    def do(self, step, code=200, **data):
        status, raw = self.ask(path="/api/" + step, body=self.click(**data))
        self.assertEqual(status, code, raw)
        self.idle()
        return json.loads(raw)

    def click(self, **data):
        """What the page would send for the view as it stands."""
        v, number = self.desk.state(), data.get("number")
        choice = v.get("choice") if type(number) is not int or not 0 <= number < len(v.get("paths", [])) else v["paths"][number]
        return json.dumps(dict({"at": v["at"], "choice": choice}, **data))

    def listed(self, *names):
        """A list with the folders of these names, each with one file."""
        top = self.tmp / "top"
        for name in names:
            (top / name).mkdir(parents=True)
            (top / name / (name + ".txt")).write_text(name)
        self.picks.append(str(top))
        self.do("choose")
        return {r["name"]: n for n, r in enumerate(self.desk.state()["rows"])}

    def test_only_this_page_may_ask(self):
        for code, change in ((403, {"Host": "evil.example"}), (403, {"Origin": "http://evil.example"}), (403, {"Origin": "null"}),
                             (403, {"X_Ariadne_Token": None}), (403, {"X_Ariadne_Token": "x"}), (415, {"Content_Type": "text/plain"})):
            status, raw = self.ask(**change)
            self.assertEqual(status, code, change)
            self.assertEqual(set(json.loads(raw)), {"code", "message"})
        self.assertEqual(self.ask(body='{"a":"%s"}' % ("x" * 5000))[0], 413)
        self.assertEqual(self.ask(body="[]")[0], 400)
        self.assertEqual(self.ask("GET", "/", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("GET", "/../check.py")[0], 404)
        self.assertEqual(self.ask(path="/api/delete")[0], 404)
        self.assertEqual(self.desk.state()["step"], "start")

    def test_a_refusal_arrives_before_the_connection_ends(self):
        """On a busy computer the body comes after the answer. Closing with it unread would reset the connection."""
        with socket.create_connection(("127.0.0.1", self.port), timeout=LONG) as s:
            s.sendall(b"POST /api/choose HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nContent-Type: application/json\r\nContent-Length: 5000\r\n\r\n" % self.port)
            time.sleep(.3)
            s.sendall(b"x" * 5000)
            time.sleep(.3)
            told = b"".join(iter(lambda: s.recv(65536), b""))
        self.assertIn(b" 413 ", told.split(b"\r\n")[0])
        self.assertIn(b"too large", told)

    def test_another_program_on_this_computer_gets_nothing(self):
        """The page holds no token, the state needs one, and the secret in the address gives one only once."""
        for path in page.FILES:
            self.assertNotIn(self.door.token.encode(), self.ask("GET", path, X_Ariadne_Token=None)[1])
        self.assertEqual(self.ask("GET", "/api/state", X_Ariadne_Token=None)[0], 403)
        self.assertEqual(self.ask("GET", "/api/state")[0], 200)
        none = {"path": "/api/open", "X_Ariadne_Token": None}
        self.assertEqual(self.ask(body='{"secret": ""}', **none)[0], 403)
        secret = json.dumps({"secret": self.door.new_secret()})
        self.assertEqual(self.ask(body='{"secret": "x"}', **none)[0], 403)
        self.assertEqual(self.ask(body=secret, Origin="http://evil.example", **none)[0], 403)
        self.assertEqual(json.loads(self.ask(body=secret, **none)[1]), {"token": self.door.token})
        self.assertEqual(self.ask(body=secret, **none)[0], 403)

    def test_only_this_computer_is_answered(self):
        self.assertEqual(self.httpd.server_address[0], "127.0.0.1")
        self.assertEqual(self.httpd.socket.getsockname()[0], "127.0.0.1")

    def test_pages_load_with_their_rules(self):
        for path in page.FILES:
            self.assertEqual(self.ask("GET", path)[0], 200)
            self.assertEqual(self.headers["Content-Security-Policy"], guard.RULES)
        self.assertIn("default-src 'self'", guard.RULES)

    def short(self):
        """No room on any disk: the one time that another disk for the test is offered."""
        return patch.object(check, "disk_free", return_value=1000)

    def test_another_disk_for_the_test_only_when_room_is_short(self):
        self.do("look", number=self.listed("A")["A"])
        self.picks = [str(self.place)] * 2
        self.do("put")
        self.assertEqual(self.desk.state()["can"], ["back-up", "put", "back"])
        with self.short():
            self.do("put")
        self.assertEqual(self.desk.state()["can"], ["put", "test-on", "back"])

    def test_the_way_through(self):
        self.picks = [None, str(self.root.parent), None, str(self.root), str(self.place), str(self.tmp)]
        self.do("choose")
        self.assertEqual(self.desk.state()["step"], "start")        # cancelled
        self.do("choose")
        self.assertEqual([r["name"] for r in self.desk.state()["rows"]], ["Old laptop"])
        self.do("look", number=0)
        self.assertEqual((self.desk.state()["step"], self.desk.state()["files"]), ("ready", 3))
        self.do("put")
        self.assertEqual(self.desk.state()["step"], "ready")        # cancelled
        self.do("put")
        stopped = self.desk.state()
        self.assertEqual((stopped["step"], stopped["code"], stopped["can"]), ("stopped", "inside", ["put", "back"]))
        with self.short():
            self.do("put")
        self.do("test-on")
        self.assertEqual((self.desk.state()["step"], self.desk.state()["choice"]["test_on"]), ("plan", str(self.tmp)))
        self.do("back-up")
        self.assertEqual(self.desk.state()["step"], "proven")
        self.do("back")
        self.assertEqual(self.desk.state()["step"], "list")

    def test_another_place_is_always_offered(self):
        locked = self.tmp / "read only"
        locked.mkdir(mode=0o500)
        self.addCleanup(locked.chmod, 0o700)
        numbers = self.listed("A")
        self.do("look", number=numbers["A"])
        places = [str(self.tmp / "gone")] + ([str(locked)] if os.geteuid() else [])
        for bad in places:
            self.picks = [bad]
            self.do("put")
            self.assertEqual((self.desk.state()["step"], self.desk.state()["can"][0]), ("stopped", "put"), bad)
        self.picks = [str(self.place)]
        self.do("put")
        self.assertEqual(self.desk.state()["step"], "plan")

    def test_a_place_from_the_command_line_that_does_not_work_can_be_changed(self):
        self.desk.given = str(self.tmp / "gone")
        self.do("look", number=self.listed("A")["A"])
        self.do("put")
        self.assertEqual(self.desk.state()["step"], "stopped")
        self.picks = [str(self.place)]
        self.do("put")
        self.assertEqual(self.desk.state()["step"], "plan")

    def test_a_short_place_from_the_command_line_is_shown_in_full(self):
        self.desk.given = os.path.relpath(self.place)
        self.listed("A")
        self.do("look", number=0)
        self.do("put")
        self.assertEqual((self.idle()["step"], self.desk.state()["choice"]["to"]), ("plan", str(self.place)))

    def test_a_second_tab_cannot_change_which_folder_is_backed_up(self):
        numbers = self.listed("A", "B")
        self.do("look", number=numbers["A"])
        chosen = threading.Event()
        self.desk.pick = lambda prompt: chosen.wait(LONG) and str(self.place)
        at = self.click()
        self.assertEqual(self.ask(path="/api/put", body=at)[0], 200)
        now = self.desk.state()["at"]
        self.assertEqual(self.ask(path="/api/look", body=json.dumps({"at": now, "number": numbers["B"], "choice": str(self.tmp / "top/B")}))[0], 409)
        chosen.set()
        self.assertEqual(self.idle()["name"], "A")
        # the second tab still shows the list, or an older plan: its click is refused too
        self.assertEqual(self.ask(path="/api/back-up", body=at)[0], 409)
        self.do("back-up")
        with zipfile.ZipFile(self.desk.state()["backup"]) as z:
            self.assertIn("A/A.txt", z.namelist())

    def test_no_backup_without_room_or_before_a_check(self):
        numbers = self.listed("A")
        self.do("back-up", 409)
        self.do("look", number=numbers["A"])
        self.do("back-up", 409)
        self.picks = [str(self.place)]
        with patch.object(check, "disk_free", return_value=1000):
            self.do("put")
        self.assertEqual((self.desk.state()["enough"], self.desk.state()["can"]), (False, ["put", "test-on", "back"]))
        self.do("back-up", 409)

    def test_a_disk_that_fills_up_offers_another_one(self):
        self.do("look", number=self.listed("A")["A"])
        self.picks = [str(self.place)]
        self.do("put")
        with patch.object(check, "disk_free", return_value=1000):
            self.do("back-up")
        now = self.desk.state()
        self.assertEqual((now["code"], now["can"]), ("no_disk_space", ["put", "back-up", "test-on", "back"]))
        self.picks = [str(self.tmp)]
        self.do("test-on")
        self.do("back-up")
        self.assertEqual(self.desk.state()["step"], "proven")

    def test_a_failed_test_is_said_and_can_be_tried_again(self):
        self.do("look", number=self.listed("A")["A"])
        self.picks = [str(self.place)]
        self.do("put")
        with patch.object(check.archive, "_unpack", side_effect=AriadneError("digest_mismatch", "An unpacked file does not match.")):
            self.do("back-up")
        now = self.desk.state()
        self.assertEqual((now["step"], now["failed_test"], now["can"]), ("stopped", True, ["back-up", "put", "back"]))
        self.assertEqual(list(self.place.iterdir()), [])
        real = check.archive.write

        def damaged(raw, root, manifest):       # the place of the index, written wrong by the disk
            real(raw, root, manifest)
            raw.seek(-6, os.SEEK_END)
            raw.write(b"\xff\xff\xff\x7f")
        with patch.object(check.archive, "write", damaged):
            self.do("back-up")
        now = self.desk.state()
        self.assertEqual((now["failed_test"], now["code"], list(self.place.iterdir())), (True, "archive_bad", []))
        self.do("back-up")
        self.assertEqual(self.desk.state()["step"], "proven")

    def test_stop_works_at_every_stage(self):
        def wait(prompt):
            common.ask(["/bin/sleep", str(LONG)])
        self.desk.pick = wait
        ask = lambda step, **data: self.ask(path="/api/" + step, body=self.click(**data))[0]
        self.assertEqual([ask("choose"), ask("stop")], [200, 200])
        self.assertEqual(self.idle()["step"], "start")
        self.desk.pick = lambda prompt: self.picks.pop(0)
        numbers = self.listed("A", "B")
        slow = threading.Event()

        def held(real):
            def run(*args, **more):
                slow.wait(LONG)
                return real(*args, **more)
            return run
        for where, name, step, back in ((facts, "walk", "choose", "list"), (check, "look", "look", "list"), (check, "plan", "put", "ready"),
                                        (check, "make_backup", "back-up", "plan")):
            self.picks = [str(self.tmp / "top") if step == "choose" else str(self.place)]
            slow.clear()
            with patch.object(where, name, held(getattr(where, name))):
                self.assertEqual(ask(step, number=numbers["A"]), 200)
                if step != "choose":
                    self.assertEqual(self.desk.state()["name"], "A", "said from the first moment")
                self.assertEqual(ask("stop"), 200)
                slow.set()
                self.assertEqual(self.idle()["step"], back, step)
            self.assertEqual(list(self.place.iterdir()), [])
            if step != "choose":        # and now without a stop
                self.picks = [str(self.place)]
                if step != "back-up":
                    self.do(step, number=numbers["A"])
        self.assertIn("Nothing was kept", self.desk.state()["note"])
        self.assertEqual(ask("stop"), 409)

    def test_a_job_that_is_over_at_once_is_not_shown_as_busy(self):
        """With --folder the first look starts before the page is there."""
        start = threading.Thread.start

        def fast(thread):
            start(thread)
            thread.join(.5)
        with patch.object(threading.Thread, "start", fast):
            desk = page.Desk(folder=str(self.root.parent), records_in=self.tmp / "other.jsonl")
            self.addCleanup(desk.close)
        until = time.time() + LONG
        while desk.state().get("busy") and time.time() < until:
            time.sleep(.02)
        self.assertEqual(desk.state()["step"], "list")

    def test_the_end_waits_until_the_copies_are_cleared(self):
        cleared = []

        def pick(prompt):
            try:
                common.ask(["/bin/sleep", str(LONG)])
            finally:
                time.sleep(.5)      # as long as it takes to clear a large copy
                cleared.append(True)
        self.desk.pick = pick
        self.assertEqual(self.ask(body=json.dumps({"at": self.desk.state()["at"]}))[0], 200)
        self.desk.close()
        self.assertEqual(cleared, [True])
        self.assertEqual(self.ask(body=json.dumps({"at": self.desk.state()["at"]}))[0], 409)

    def test_says_how_far_it_is(self):
        self.do("look", number=self.listed("A")["A"])
        self.picks = [str(self.place)]
        self.do("put")
        seen, real = {}, check.make_backup

        def slow(root, place, trial, told):
            def tell(step):
                told(step)
                seen[step] = self.desk.state()
            done = real(root, place, trial, tell)
            seen["end"] = self.desk.state()
            return done
        with patch.object(check, "make_backup", slow):
            self.do("back-up")
        self.assertEqual([seen[s]["name"] for s in ("reading", "packing", "testing", "comparing")], ["A"] * 4)
        self.assertGreater(seen["end"]["done"]["bytes"], 0)
        self.assertGreaterEqual(seen["end"]["done"]["of"], seen["end"]["done"]["bytes"])

    @unittest.skipUnless(MAC, "lsof is asked on macOS only")
    def test_says_that_it_still_waits_and_can_be_stopped(self):
        self.do("look", number=self.listed("A")["A"])
        self.picks = [str(self.place)]
        self.do("put")
        with patch.object(common, "SOON", .3), lsof_that("exec sleep %d" % LONG):
            self.assertEqual(self.ask(path="/api/back-up", body=self.click())[0], 200)
            until = time.time() + LONG
            while not self.desk.state().get("done", {}).get("waits") and time.time() < until:
                time.sleep(.02)
            self.assertEqual(self.desk.state()["done"]["waits"], "which files are open")
            self.assertEqual(self.ask(path="/api/stop", body=self.click())[0], 200)
            self.assertEqual(self.idle()["step"], "plan")
        self.assertLess(time.time(), until)
        self.assertEqual(list(self.place.iterdir()), [])

    def test_no_step_goes_back_to_its_start(self):
        """Each has several parts, and one count for all of them that only goes up and ends with the step. Made of what cannot be packed
        smaller, of what can, and of a file with six names, each of which is read."""
        self.steps_of_all(self.film_and_names)

    def test_no_step_of_empty_files_either(self):
        def empty(top):
            for path in [p for p in top.rglob("*") if p.is_file()]:
                path.unlink()
            for n in range(40):
                (top / ("nothing %d" % n)).touch()
        self.steps_of_all(empty)

    @staticmethod
    def film_and_names(top):
        (top / "film.mov").write_bytes(os.urandom(9_000_000))
        (top / "log.txt").write_bytes(b"the same again " * 300_000)
        for n in range(5):
            os.link(top / "log.txt", top / ("name %d.txt" % n))

    def steps_of_all(self, fill):
        seen, desk = [], self.desk

        class Watched(common.Work):
            @property
            def done(self):
                return self.so_far

            @done.setter
            def done(self, n):
                self.so_far = n
                if n and desk.view.get("busy"):
                    seen.append((desk.view["step"], n / self.of if self.of else None, self.share()))

        def told(steps, whole=True):
            self.idle()
            for step in steps:
                shares = [(share, shown) for name, share, shown in seen if name == step]
                self.assertTrue(shares, step)
                self.assertNotIn(None, [s for s, _ in shares], step + " does not know how much there is")
                for now, then in zip(shares, shares[1:]):
                    self.assertLessEqual(now[0], then[0] + 1e-9, step)
                if whole:
                    self.assertEqual(shares[-1], (1, 1), step)      # neither early nor never
                else:
                    self.assertGreater(shares[-1][0], .4, step)
                self.assertEqual([shown for _, shown in shares], sorted(shown for _, shown in shares))
            seen.clear()
        with patch.object(page, "Work", Watched):
            number = self.listed("A")["A"]
            top = self.tmp / "top" / "A"
            fill(top)
            self.do("look", number=number)
            self.picks = [str(self.place)]
            self.do("put")
            seen.clear()
            self.do("back-up")
            told(("reading", "packing", "testing", "comparing"))
            self.assertEqual(desk.state()["step"], "proven")
            backup = desk.state()["backup"]
            self.do("again")
            told(("rechecking",))
            desk.pick_zip = lambda prompt: backup
            self.do("test-again")
            told(("retesting", "rechecking"))
            (top / "new.txt").write_text("x")
            self.do("test-again")
            seen.clear()
            self.do("again")        # the backup, then the folder, and no more as that has changed
            told(("rechecking",), whole=False)
            for listed in (True, False):
                self.do("back")
                self.do("backups")
                if listed:
                    self.do("bring-this", choice=self.idle()["kept"][0]["id"], number=0)
                else:
                    self.picks = [str(self.tmp)]
                    self.do("bring-back")
                self.assertEqual(self.idle()["step"], "room")
                seen.clear()
                self.do("bring-now")
                told(("bringing",))
                self.assertEqual(self.idle()["step"], "brought")

    def test_no_path_is_taken_from_the_page(self):
        self.picks = [str(self.root.parent)]
        self.do("choose", path="/etc")
        for number in (-1, 99, "/etc", None, True, 0.5):
            self.do("look", 409, number=number)
        self.do("back-up", 409, folder="/etc")

    def test_what_is_shown_is_what_is_used(self):
        """Another place was chosen, then the count of the room was stopped: the page shows the first place again."""
        other, tests = self.tmp / "other", self.tmp / "tests"
        other.mkdir()
        tests.mkdir()
        self.do("look", number=self.listed("A")["A"])
        self.picks = [str(self.place)]
        with self.short():
            self.do("put")
        first = self.desk.state()["choice"]
        self.assertEqual((first["to"], first["test_on"]), (str(self.place), ""))
        go_on, reached = threading.Event(), threading.Event()

        def slow(*args):
            reached.set()
            go_on.wait(LONG)
            common.tick()
        for step, folder in (("put", other), ("test-on", tests)):
            self.picks = [str(folder)]
            reached.clear()
            go_on.clear()
            with patch.object(check, "plan", slow):
                self.assertEqual(self.ask(path="/api/" + step, body=self.click())[0], 200)
                reached.wait(LONG)
                self.assertEqual(self.ask(path="/api/stop", body=self.click())[0], 200)
                go_on.set()
                self.assertEqual(self.idle()["choice"], first)
        self.picks = [str(self.place)]
        self.do("put")
        used, real = [], check.make_backup
        with patch.object(check, "make_backup", lambda root, place, trial, told: used.append((root, place, trial)) or real(root, place, trial, told)):
            self.do("back-up")
        self.assertEqual(used, [(self.tmp / "top/A", self.place, None)])
        self.assertEqual((len(list(self.place.iterdir())), list(other.iterdir())), (1, []))

    def test_a_click_has_to_repeat_what_is_shown(self):
        numbers = self.listed("A", "B")
        self.do("look", 409, number=numbers["A"], choice=str(self.tmp / "top/B"))
        self.do("look", number=numbers["A"])
        self.picks = [str(self.place)]
        with self.short():
            self.do("put")
        self.assertEqual(self.do("test-on", 409, choice={})["code"], "old_view")
        self.picks = [str(self.place)]
        self.do("put")
        shown = self.desk.state()["choice"]
        for other in (None, {}, dict(shown, to=str(self.tmp)), dict(shown, folder=str(self.tmp / "top/B")), dict(shown, test_on=str(self.tmp))):
            for step in ("back-up", "put"):
                self.assertEqual(self.do(step, 409, choice=other)["code"], "old_view")
        self.assertEqual((self.desk.state()["step"], list(self.place.iterdir())), ("plan", []))
        self.do("back-up")
        for step in ("show-backup", "show-original"):
            self.do(step, 409, choice=dict(shown, folder="/etc"))
        self.assertEqual(self.shown, [])

    def test_shows_only_the_two_known_places(self):
        self.do("show-backup", 409)
        self.do("look", number=self.listed("A")["A"])
        self.do("show-original", 409)
        self.picks = [str(self.place)]
        self.do("put")
        self.do("back-up")
        for step in ("show-backup", "show-original"):
            self.do(step, path="/etc", backup="/etc", folder="/etc")
        self.assertEqual(self.shown, [self.desk.state()["backup"], str(self.tmp / "top/A")])
        with patch.object(page, "ask") as ask:
            ask.return_value.returncode = 0
            page.show_in_finder(str(self.place))
            self.assertEqual(ask.call_args[0][0], ["/usr/bin/open", "-R", str(self.place)])
            with self.assertRaises(AriadneError):
                page.show_in_finder(str(self.place / "gone"))
            self.assertEqual(ask.call_count, 1)

    def test_a_test_disk_that_was_taken_out_can_be_changed(self):
        gone = self.tmp / "stick"
        gone.mkdir()
        self.do("look", number=self.listed("A")["A"])
        self.picks = [str(self.place), str(gone)]
        with self.short():
            self.do("put")
        self.do("test-on")
        gone.rmdir()
        self.do("back-up")
        now = self.desk.state()
        self.assertEqual((now["code"], now["can"]), ("missing", ["test-on", "put", "back-up", "back"]))
        self.assertIn("disk for the test", now["message"])
        self.picks = [str(self.place)]
        self.do("put")
        self.assertEqual((self.desk.state()["step"], self.desk.state()["choice"]["test_on"]), ("plan", ""))
        self.do("back-up")
        self.assertEqual(self.desk.state()["step"], "proven")

    def test_one_reason_is_said_once(self):
        many = self.root / "many"
        many.mkdir()
        for n in range(7):
            os.mkfifo(many / ("pipe %d" % n))
        os.chmod(self.root / "novel.txt", 0o1644)
        self.picks = [str(self.root.parent)]
        self.do("choose")
        self.do("look", number=0)
        self.assertEqual([(r["count"], r["where"][0]) for r in self.desk.state()["refused"]], [(7, "many/pipe 0"), (2, "novel.txt")])
        done = subprocess.run([sys.executable, "-m", "ariadne", "back-up", str(self.root), str(self.place)], cwd=HERE, capture_output=True, text=True)
        self.assertEqual((done.stderr.count("connection between programs"), "and 4 more" in done.stderr), (1, True), done.stderr)

    def test_says_before_the_work_what_is_freed(self):
        top = self.tmp / "top"
        (top / "Photos").mkdir(parents=True)
        (top / "Letters").mkdir()
        (top / "Photos/a.jpg").write_bytes(os.urandom(6_000_000))
        (top / "Letters/a.txt").write_bytes(b"the same line again and again\n" * 200_000)
        on_disk(top)
        self.picks = [str(top)]
        self.do("choose")
        numbers = {r["name"]: n for n, r in enumerate(self.desk.state()["rows"])}
        for name, same, least, most in (("Photos", True, 0, 100_000), ("Letters", True, 5_000_000, 6_100_000), ("Photos", False, 5_900_000, 6_100_000)):
            with patch.object(check.meta, "same_disk", return_value=same):
                self.do("look", number=numbers[name])
                self.picks = [str(self.place)]
                self.do("put")
                plan = self.desk.state()
                self.do("back-up")
                self.assertAlmostEqual(plan["frees_about"], self.desk.state()["frees_at_least"], delta=300_000)
            self.assertTrue(least <= plan["frees_about"] <= most, plan)
            self.assertGreaterEqual(plan["frees_elsewhere"], 5_900_000)
            self.do("back")

    def test_what_can_come_back_is_named_further_down(self):
        web = self.tmp / "top/Work/site/photos"
        web.mkdir(parents=True)
        (web / "a.jpg").write_bytes(b"x" * 3000)
        with zipfile.ZipFile(web.parent / "photos.zip", "w") as z:
            z.write(web / "a.jpg", "a.jpg")
        self.picks = [str(self.tmp / "top")]
        self.do("choose")
        seen = self.desk.state()
        self.assertEqual([(d["path"], d["bytes"]) for d in seen["deeper"]], [("Work/site/photos", 3000)])
        self.do("look", number=len(seen["rows"]) + 1)
        self.assertEqual(self.desk.state()["choice"]["folder"], str(web))

    def test_refusals_are_named(self):
        os.mkfifo(self.root / "pipe")
        self.picks = [str(self.root.parent)]
        self.do("choose")
        self.do("look", number=0)
        seen = self.desk.state()
        self.assertEqual((seen["step"], [r["where"] for r in seen["refused"]]), ("refused", [["pipe"]]))
        self.do("put", 409)

    def test_a_folder_that_may_not_be_read_says_where_to_allow_it(self):
        self.picks = [str(self.root.parent)]
        with patch.object(page.Path, "iterdir", side_effect=PermissionError(1, "Operation not permitted")):
            self.do("choose")
        self.assertEqual((self.desk.state()["code"], self.desk.state()["message"]), ("no_access", common.ACCESS))
        if MAC:
            self.assertIn("Privacy & Security", common.ACCESS)

    @unittest.skipIf(os.geteuid() == 0, "nothing is closed to this account")
    def test_a_folder_whose_own_permissions_close_it_says_so(self):
        self.root.chmod(0)
        self.addCleanup(self.root.chmod, 0o700)
        self.picks = [str(self.root)]
        self.do("choose")
        self.assertEqual((self.desk.state()["code"], self.desk.state()["message"]), ("no_access", common.OWN))
        if MAC:
            self.assertNotIn("System Settings", common.OWN)

    def test_the_largest_is_found_behind_hundreds_of_others(self):
        top = self.tmp / "crowded"
        for n in range(230):
            (top / ("d%03d" % n)).mkdir(parents=True)
        (top / "zz big").mkdir()
        (top / "zz big/x.bin").write_bytes(b"x" * 5000)
        self.picks = [str(top)]
        self.do("choose")
        seen = self.desk.state()
        self.assertEqual((seen["rows"][0]["name"], len(seen["rows"]), seen["left_out"]), ("zz big", page.MOST_ROWS, 231 - page.MOST_ROWS))

    def test_what_can_come_back_is_on_top(self):
        top = self.tmp / "top"
        for name, size in (("small", 10), ("large", 5000), ("photos", 100)):
            (top / name).mkdir(parents=True)
            (top / name / "a.bin").write_bytes(b"x" * size)
        with zipfile.ZipFile(top / "photos.zip", "w") as z:
            z.write(top / "photos/a.bin", "a.bin")
        self.picks = [str(top)]
        self.do("choose")
        self.assertEqual([(r["name"], bool(r["again"])) for r in self.desk.state()["rows"]], [("photos", True), ("large", False), ("small", False)])


class CommandLine(Base):
    def run_it(self, *args, **more):
        return subprocess.run([sys.executable, "-m", "ariadne", *map(str, args)], cwd=HERE, capture_output=True, text=True, timeout=LONG, **more)

    def test_a_refusal_ends_with_1_and_the_reason(self):
        os.mkfifo(self.root / "pipe")
        done = self.run_it("back-up", self.root, self.place)
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertRegex(done.stderr, r"connection between programs.*pipe")
        self.assertEqual(list(self.place.iterdir()), [])

    def test_the_folder_itself_is_refused_by_its_name(self):
        code = ("import sys; from unittest.mock import patch; from ariadne import __main__, meta\n"
                "with patch.object(meta, 'may_set_group', lambda gid: False): sys.exit(__main__.main(sys.argv[1:]))")
        done = subprocess.run([sys.executable, "-c", code, "back-up", ".", str(self.place)], cwd=self.root, env=dict(os.environ, PYTHONPATH=str(HERE)),
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 1)
        self.assertRegex(done.stderr, r"  %s, " % self.root.name)

    def test_a_folder_that_is_not_there(self):
        for args in ((self.tmp / "gone", self.place), (self.root, self.tmp / "gone")):
            done = self.run_it("back-up", *args)
            self.assertEqual((done.returncode, done.stderr), (1, "That folder is not there.\n"))

    def test_an_error_of_the_disk_is_told_in_words(self):
        code = ("import sys, errno; from unittest.mock import patch; from ariadne import __main__, archive\n"
                "with patch.object(archive, 'write', side_effect=OSError(errno.ENOSPC, 'x')): sys.exit(__main__.main(sys.argv[1:]))")
        done = subprocess.run([sys.executable, "-c", code, "back-up", str(self.root), str(self.place)], cwd=HERE, capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr.splitlines()[-1]), (1, "The disk is full."))

    def test_a_port_that_is_bad_or_taken(self):
        for bad in ("70000", "-1", "x"):
            done = self.run_it("--port", bad, "--no-browser")
            self.assertEqual(done.returncode, 2)
            self.assertIn("a number from 0 to 65535", done.stderr)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            done = self.run_it("--port", s.getsockname()[1], "--no-browser")
        self.assertEqual(done.returncode, 1)
        self.assertIn("in use", done.stderr)
        self.assertNotIn("Traceback", done.stderr)

    def test_codes_in_names_do_not_reach_the_terminal(self):
        os.mkfifo(self.root / "a\x1b]0;hello\x07\x9b2J")
        done = self.run_it("back-up", self.root, self.place)
        self.assertIn("a\\u001b]0;hello\\u0007\\u009b2J", done.stderr)
        root = self.tmp / "odd \x9b2J\u202e"
        root.mkdir()
        done = self.run_it("back-up", root, self.place)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotRegex(done.stdout + done.stderr, "[\x00-\x09\x0b-\x1f\x7f-\x9f\u202e]")
        self.assertTrue(os.path.exists(json.loads(done.stdout)["backup"]))      # still the true name

    def test_closing_the_window_of_the_page_clears_the_copies(self):
        (self.root / "large.bin").write_bytes(os.urandom(1000) * 60000)
        for sign in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
            env = dict(os.environ, TMPDIR=str(self.tmp / "temporary"))
            (self.tmp / "temporary").mkdir()
            sign_of_it = self.tmp / ("held " + sign.name)
            p = subprocess.Popen([sys.executable, "-c", HELD, "testing", str(sign_of_it), "--no-browser", "--folder", str(self.root.parent),
                                  "--to", str(self.place)],
                                 cwd=HERE, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            ends_with(self, p)
            port, secret = re.search(r":(\d+)/#(\S+)", p.stdout.readline()).groups()
            token = ""

            def ask(method, path, body=None):
                c = http.client.HTTPConnection("127.0.0.1", int(port), timeout=LONG)
                c.request(method, path, json.dumps(body), {"Content-Type": "application/json", "X-Ariadne-Token": token})
                out = json.loads(c.getresponse().read())
                c.close()
                return out
            token = ask("POST", "/api/open", {"secret": secret})["token"]
            for step in ("look", "put", "back-up"):
                while ask("GET", "/api/state").get("busy"):
                    time.sleep(.02)
                now = ask("GET", "/api/state")
                self.assertIn(step, now["can"])
                ask("POST", "/api/" + step, {"at": now["at"], "number": 0, "choice": now["paths"][0] if step == "look" else now["choice"]})
            until_held(self, p, sign_of_it)
            self.assertTrue(list((self.tmp / "temporary").glob(".ariadne-trial-*/folder/*")))
            p.send_signal(sign)
            _, said = p.communicate(timeout=LONG)
            self.assertEqual((p.returncode, said), (0, ""))
            self.assertEqual([list(self.place.iterdir()), list((self.tmp / "temporary").iterdir())], [[], []], sign)
            shutil.rmtree(self.tmp / "temporary")

    def test_does_not_say_that_a_browser_was_opened(self):
        main = importlib.import_module("ariadne.__main__")
        with patch.object(main, "webbrowser") as browser:
            for args, said in ((["--no-browser"], "Open this address in your browser: http"), ([], "Ariadne is open in your browser: http")):
                out = io.StringIO()
                with patch.object(main.Ending, "__init__", lambda self, work=None: setattr(self, "signal", 1)), contextlib.redirect_stdout(out):
                    self.assertEqual(main.main(args), 0)
                self.assertIn(said, out.getvalue())
            self.assertEqual(browser.open.call_count, 1)

    def test_version(self):
        from ariadne import __version__
        self.assertEqual(self.run_it("--version").stdout.strip(), "Ariadne " + __version__)


if __name__ == "__main__":
    unittest.main()
