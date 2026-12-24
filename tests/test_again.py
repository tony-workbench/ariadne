"""What the page says about a backup holds at the moment it says so: folder and backup are compared each time it is shown."""

import contextlib
import importlib
import io
import json
import os
import shutil
import subprocess
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from ariadne import archive, bring, check, disk, facts, meta, page, records, trial
from ariadne.common import AriadneError
from tests.helpers import LONG, MAPPED, OPENED, hold, let_go
from tests.test_check import BUD, MAC, Base
from tests.test_server import PageServer as _PageServer

SAYS_SO = {"proven"}        # steps whose page says that a folder has a backup
SPOT = {"mount": "/", "disk": 1, "number": 2, "born": 3, "size": 0, "written": 0}


class Aging(_PageServer):
    def backed_up(self, *names):
        """The list, with a backup of the first folder."""
        self.numbers = self.listed(*names)
        self.folder = self.tmp / "top" / names[0]
        self.make_it()
        return Path(self.desk.state()["backup"])

    def make_it(self):
        self.do("look", number=0)
        self.picks.append(str(self.place))
        self.do("put")
        self.do("back-up")
        now = self.desk.state()
        self.assertEqual(now["step"], "proven", now.get("message"))

    def bring(self, which, number=0):
        """Both clicks: what it needs and where it goes, then the work."""
        self.do("bring-this", number=number, choice=which)
        now = self.idle()
        if now["step"] == "room":
            self.do("bring-now")

    def marks(self):
        v = self.idle()
        rows = {r["name"]: r for r in [*v["rows"], dict(v["whole"], name="*")]}
        rows.update({d["path"]: d for d in v["deeper"]})
        return {n: r["backup"]["state"] for n, r in rows.items() if "backup" in r}

    def ways(self, backup):
        """Everything that can happen between two looks, what is said then, and how to undo it."""
        inside, raw = self.folder / "A.txt", backup.read_bytes()
        old = os.lstat(inside)

        def new_file():
            (self.folder / "photo.jpg").write_bytes(b"the only copy")

        def changed_file():
            inside.write_text("B")
            os.utime(inside, ns=(old.st_atime_ns, old.st_mtime_ns))     # same size, same date

        def damaged():
            backup.write_bytes(raw[:50] + bytes([raw[50] ^ 1]) + raw[51:])
        yield new_file, "changed", (self.folder / "photo.jpg").unlink
        yield changed_file, "changed", lambda: (inside.write_text("A"), os.utime(inside, ns=(old.st_atime_ns, old.st_mtime_ns)))
        yield (lambda: inside.chmod(0o600)), "changed", lambda: inside.chmod(old.st_mode & 0o777)
        held = []
        yield (lambda: held.append(hold(self, OPENED, inside))), "open", lambda: let_go(held.pop())
        yield damaged, "damaged", lambda: backup.write_bytes(raw)
        yield (lambda: backup.rename(self.tmp / "elsewhere.zip")), "moved" if MAC else "gone", lambda: (self.tmp / "elsewhere.zip").rename(backup)

    def test_the_list(self):
        """Shown by Back, by coming to the front again, and after a new choice of the same folder."""
        backup = self.backed_up("A", "B")
        self.do("back")
        self.assertEqual(self.marks(), {"A": "same"})
        for change, said, undo in self.ways(backup):
            for look in ("again", "choose"):
                time.sleep(.02)
                when = os.lstat(self.folder)
                change()
                if look == "choose":
                    self.picks.append(str(self.tmp / "top"))
                self.do(look)
                self.assertEqual(self.marks(), {"A": said}, look)
                undo()
                os.utime(self.folder, ns=(when.st_atime_ns, when.st_mtime_ns))
                self.do("again")
                self.assertEqual(self.marks(), {"A": "same"})

    def test_whole_and_further_down_too(self):
        deep = self.tmp / "top/Work/photos"
        deep.mkdir(parents=True)
        (deep / "a.jpg").write_bytes(b"x" * 3000)
        with zipfile.ZipFile(deep.parent / "photos.zip", "w") as z:
            z.write(deep / "a.jpg", "a.jpg")
        self.picks = [str(self.tmp / "top")]
        self.do("choose")
        for number, name, folder in ((2, "Work/photos", deep), (1, "*", self.tmp / "top")):
            self.do("look", number=number)
            self.picks = [str(self.place)]
            self.do("put")
            self.do("back-up")
            self.do("back")
            self.assertEqual(self.marks()[name], "same")
            (folder / "new.jpg").write_text("x")
            self.do("again")
            if name == "*":
                self.assertEqual(self.marks(), {"*": "changed", "Work/photos": "same"})
            else:
                self.assertEqual(self.marks(), {})      # it can no longer come back, so it is not on the list
                (folder / "new.jpg").unlink()

    def test_the_result_page(self):
        """Coming to the front again, and the step before the original is shown in the Finder."""
        backup = self.backed_up("A")
        for change, said, undo in self.ways(backup):
            for look in ("again", "show-original"):
                when = os.lstat(self.folder)
                self.shown.clear()
                change()
                self.do(look)
                now = self.idle()
                self.assertEqual((now["step"], now.get("state"), self.shown), ("aged", said, []), look)
                self.assertEqual(now["can"], ["look-again"] * (said != "open") + ["older"] * (said == "moved") + ["back"])
                undo()
                os.utime(self.folder, ns=(when.st_atime_ns, when.st_mtime_ns))
                self.do("again")
                self.assertEqual(self.idle()["step"], "proven")
        self.do("show-original")
        self.assertEqual(self.shown, [str(self.folder)])
        shutil.rmtree(self.folder)
        self.do("again")
        self.assertEqual((self.idle()["state"], self.desk.state()["can"]), ("away", ["bring-this", "back"]))

    def test_from_changed_to_a_new_backup(self):
        self.backed_up("A")
        (self.folder / "photo.jpg").write_text("x")
        self.do("again")
        self.do("look-again")       # straight to the place of the last one, which nobody has to choose again
        now = self.desk.state()
        self.assertEqual((now["step"], now["choice"]["to"], now["older"], now["can"]), ("plan", str(self.place), True, ["back-up", "put", "back"]))
        self.do("back-up")
        self.do("back")
        self.assertEqual(self.marks(), {"A": "same"})

    def test_the_page_of_all_backups_says_the_same_as_the_list(self):
        """With the time of the same comparison, as long as nothing was changed since."""
        self.backed_up("A", "B")
        with patch.object(page, "clock", lambda: "11:02"):
            self.do("back")
            on_list = next(r["backup"] for r in self.idle()["rows"] if r["name"] == "A")
        self.assertEqual((on_list["state"], on_list["at"]), ("same", "11:02"))

        def last():
            self.do("again" if self.desk.state()["step"] == "backups" else "backups")
            return self.idle()["kept"][0]["last"]
        said = last()
        for key in ("state", "at", "same_disk", "from_disk"):
            self.assertEqual(said[key], on_list[key], key)
        writer = hold(self, OPENED, self.folder / "A.txt")
        self.assertEqual(last()["state"], "open")
        let_go(writer)
        for change, _, undo in self.ways(Path(self.desk.records.every()[-1]["backup"])):
            change()
            now = last()
            self.assertIn(now.get("state"), ("since", "open", None))
            self.assertNotEqual(now.get("state"), "same")
            undo()
        self.assertEqual(last(), {"state": "since", "at": "11:02"}, "a change and back again is a change")
        self.do("back")
        self.assertEqual((self.marks(), last()["state"]), ({"A": "same"}, "same"))

    def compared(self):
        """The page of all backups, after the list has compared the folder A."""
        self.backed_up("A", "B")
        self.do("back")
        self.assertEqual(self.marks(), {"A": "same"})
        return Path(self.desk.records.every()[-1]["backup"])

    def last(self):
        self.do("again" if self.desk.state()["step"] == "backups" else "backups")
        return self.idle()["kept"][0]["last"].get("state")

    def test_what_is_open_is_asked_before_a_look_at_the_folder(self):
        """A program that lets go just before it is asked for has left a time of change by then."""
        self.compared()
        real = meta.written

        def late(*args, **more):
            (self.folder / "A.txt").write_text("B")
            return real(*args, **more)
        with patch.object(meta, "written", late):
            self.assertEqual(self.last(), "since")

    def test_a_backup_that_is_here_again_is_not_called_changed(self):
        backup = self.compared()
        for state in ("offline", "gone", "unread"):
            with patch.object(check, "still", lambda *made, state=state: {"state": state, "disk": "Stick"}):
                self.do("again" if self.desk.state()["step"] == "list" else "back")
                self.assertEqual(self.marks(), {"A": state})
            backup.rename(self.tmp / "aside.zip")
            (self.tmp / "aside.zip").rename(backup)     # the system notes a new time
            self.assertIsNone(self.last(), state)

    def test_open_is_said_only_while_it_is(self):
        self.compared()
        writer = hold(self, OPENED, self.folder / "A.txt")
        self.do("again")
        self.assertEqual(self.marks(), {"A": "open"})
        self.assertEqual(self.last(), "open")
        let_go(writer)
        self.assertIsNone(self.last(), "closed, but not compared since")
        self.do("back")
        self.assertEqual((self.marks(), self.last()), ({"A": "same"}, "same"))

    def test_one_file_at_two_places_is_one_backup(self):
        """Moved, brought back from there, and so noted twice."""
        backup = self.compared()
        moved = self.tmp / "moved"
        moved.mkdir()
        backup.rename(moved / backup.name)
        self.desk.records.add(dict(self.desk.records.every()[-1], backup=str(moved / backup.name)))
        self.assertEqual(len(self.desk.records.newest_first()), 2)
        old = os.lstat(moved / backup.name)
        raw = (moved / backup.name).read_bytes()
        os.chmod(moved / backup.name, 0o600)
        (moved / backup.name).write_bytes(raw[:50] + bytes([raw[50] ^ 1]) + raw[51:])
        os.utime(moved / backup.name, ns=(old.st_atime_ns, old.st_mtime_ns))
        self.do("again")
        row = next(r for r in self.idle()["rows"] if r["name"] == "A")["backup"]
        self.assertEqual((row["state"], row["older"]), ("damaged", 0))
        there = str(moved / backup.name)        # one that was only tested, not noted at this place
        self.assertEqual(self.desk._older(str(self.folder), {"backup": there, "digest": "0" * 64}, "damaged"), 0)
        # and one other file, noted under two places as well, counts once
        other = check.make_backup(self.folder, self.place)
        first = self.desk.records.every()[-1]
        self.desk.records.own = []
        self.desk.records.add(other)
        self.desk.records.add(dict(other, backup=str(Path(other["backup"]).parent / ".." / self.place.name / Path(other["backup"]).name)))
        self.desk.records._write(first)
        self.do("again")
        row = next(r for r in self.idle()["rows"] if r["name"] == "A")["backup"]
        self.assertEqual((row["state"], row["older"]), ("damaged", 1))

    def test_a_backup_that_was_only_moved_is_not_called_gone(self):
        """With and without an older one, and with the same file on the list twice. In no case is the folder called backed up."""
        newest = self.compared()
        first = self.desk.records.every()[-1]
        moved = self.tmp / "moved.zip"

        def row():
            self.do("again" if self.desk.state()["step"] == "list" else "back")
            found = next(r for r in self.idle()["rows"] if r["name"] == "A")["backup"]
            return found["state"], found["older"]
        for older in (False, True):
            if older:
                self.desk.records.clear()
                self.desk.records.add(check.make_backup(self.folder, self.place))
                self.desk.records._write(first)
            newest.rename(moved)
            self.assertEqual(row(), ("moved", 0) if MAC else ("gone", int(older)))
            if MAC:
                self.do("older", choice=str(self.folder))
                now = self.idle()
                self.assertEqual((now["name"], [(k["now"]["state"], k["last"]) for k in now["kept"]][0], len(now["kept"])),
                                 ("A", ("moved", {}), 1 + older))
                self.desk.records._write(dict(first, backup=str(moved)))        # noted at its new place too, and lost there
                moved.rename(self.tmp / "again.zip")
                self.assertEqual(row(), ("moved", 0))
                (self.tmp / "again.zip").rename(moved)
                self.desk.records._write(first)
            moved.rename(newest)
        os.unlink(newest)
        self.assertEqual(row(), ("gone", 1), "really gone, with an older one")
        self.desk.records.clear()
        self.desk.records._write(first)
        self.assertEqual(row(), ("gone", 0), "really gone, alone")
        self.do("older", 409, choice=str(self.folder))

    @unittest.skipUnless(MAC, "elsewhere there is no birth time to know it by")
    def test_no_page_calls_a_moved_backup_gone(self):
        """The list, the result page, a click on it, a backup tested again, and one that is moved right before it is brought back; to another
        place and to a made-up Trash. Each leads to its backups, and none calls the folder backed up. Really gone is still called that."""
        folder, trash = str(self.tmp / "top" / "A"), self.tmp / ".Trash"
        trash.mkdir()
        said = {"moved": "The backup was moved, so it was not brought back.", "gone": "The backup is not there any more.",
                "trash": "The backup is in the Trash, so it was not brought back."}

        def clean():
            if self.idle()["step"] != "list":
                self.do("back")
                self.idle()
            self.desk.records.clear()
            for f in there.values():
                f.unlink(missing_ok=True)
            for d in (self.tmp / "top", self.place):
                shutil.rmtree(d)
            self.place.mkdir()

        def leads():
            """As far as it is still on the disk."""
            now = self.idle()
            self.assertEqual("older" in now["can"], state != "gone")
            if state != "gone":
                self.do("older", choice=folder)
                now = self.idle()
                self.assertEqual((now["step"], now["name"], now["kept"][0]["now"]["state"], now["kept"][0]["last"]), ("backups", "A", state, {}))

        def is_said(step):
            now = self.idle()
            self.assertEqual((now["step"], now.get("state") if step == "aged" else now["message"], now["moved"]),
                             (step, state if step == "aged" else said[state], "" if state == "gone" else folder))
            leads()
        there = {"moved": self.tmp / "moved.zip", "trash": trash / "backup.zip"}
        for state in said:
            def take():
                os.unlink(backup) if state == "gone" else backup.rename(there[state])
            with self.subTest(state=state, look="the list"):
                backup = self.backed_up("A")
                self.do("back")
                self.assertEqual(self.marks(), {"A": "same"})
                take()
                self.do("again")
                self.assertEqual(self.marks(), {"A": state})
                if state != "gone":
                    leads()
                clean()
            for look in ("again", "show-backup", "show-original"):
                if state == "gone" and look == "show-backup":
                    continue        # the Finder is asked, which says that it is not there
                with self.subTest(state=state, look=look):
                    backup = self.backed_up("A")
                    self.shown.clear()
                    take()
                    self.do(look)
                    self.assertEqual(self.idle()["step"], "aged")
                    if state != "gone":
                        there[state].rename(backup)
                        self.do("again")
                        self.assertEqual(self.idle()["step"], "proven", "and back at its place it is compared again")
                        take()
                        self.do(look)
                    self.assertEqual(self.shown, [])
                    is_said("aged")
                    clean()
            with self.subTest(state=state, look="tested again"):
                backup = self.with_backup(True)
                take()
                self.do("again")
                is_said("aged")
                clean()
            for before in ("backups", "room"):
                with self.subTest(state=state, look=before):
                    backup = self.backed_up("A")
                    self.do("back")
                    self.idle()
                    self.do("backups")
                    now = self.idle()
                    if before == "room":
                        self.do("bring-this", choice=now["kept"][0]["id"], number=0)
                        self.assertEqual(self.idle()["step"], "room")
                    take()
                    if before == "room":
                        self.do("bring-now")
                    else:
                        self.do("bring-this", choice=now["kept"][0]["id"], number=0)
                    is_said("stopped")
                    clean()

    @unittest.skipUnless(MAC, "elsewhere there is no birth time to know it by")
    def test_a_backup_of_another_folder_with_the_same_name_is_not_taken_for_it(self):
        """X/A was backed up, then Y/A to the same place and name. One of the two backups is deleted, the other moved or put in the Trash.
        What is said of X/A is about its own, on the list, the result page, after a test and when it is brought back."""
        trash, aside, other = self.tmp / ".Trash", self.tmp / "aside", self.tmp / "Y" / "A"
        for d in (trash, aside, other):
            d.mkdir(parents=True)
        (other / "A.txt").write_text("another")
        for to, state, looks in ((aside, "moved", ("the list", "again", "tested again", "room")), (trash, "trash", ("the list",))):
            for its in (True, False):
                for look in looks:
                    with self.subTest(state=state, its=its, look=look):
                        backup = self.with_backup(True) if look == "tested again" else self.backed_up("A")
                        folder = str(self.folder)
                        if look in ("the list", "room"):
                            self.do("back")
                            self.idle()
                        if look == "room":
                            self.do("backups")
                            self.do("bring-this", choice=self.idle()["kept"][0]["id"], number=0)
                            self.assertEqual(self.idle()["step"], "room")
                        backup.rename(to / "one.zip") if its else os.unlink(backup)
                        second = check.make_backup(other, self.place)
                        self.assertEqual(second["backup"], str(backup))
                        self.desk.records.add(second)
                        os.unlink(backup) if its else backup.rename(to / "one.zip")
                        self.do("bring-now" if look == "room" else "again")
                        now = self.idle()
                        if look == "the list":
                            self.assertEqual(self.marks(), {"A": state if its else "gone"})
                        elif look == "room":
                            self.assertEqual((now["code"], now["moved"]), ("backup_moved", folder) if its else ("backup_gone", ""))
                        else:
                            self.assertEqual((now["step"], now["state"], now["moved"]), ("aged", state, folder) if its else ("aged", "gone", ""))
                        if look == "the list" and not its:
                            self.do("older", 409, choice=folder)
                        else:
                            self.assertEqual("older" in now["can"], its or look == "the list")
                        if its:
                            self.do("older", choice=folder)
                            self.assertEqual([(k["folder"], k["now"]["state"]) for k in self.idle()["kept"]], [(folder, state)])
                        if self.idle()["step"] != "list":
                            self.do("back")
                            self.idle()
                        self.desk.records.clear()
                        (to / "one.zip").unlink()
                        shutil.rmtree(self.tmp / "top")

    @unittest.skipUnless(MAC, "elsewhere there is no birth time to know it by")
    def test_a_later_backup_with_the_same_name_is_not_taken_for_it(self):
        """Both of the same folder. The result page is about the first, which is deleted; the second was moved."""
        backup = self.backed_up("A")
        os.unlink(backup)
        (self.folder / "more").write_text("x")
        second = check.make_backup(self.folder, self.place)
        self.assertEqual(second["backup"], str(backup))
        self.desk.records.add(second)
        backup.rename(self.tmp / "one.zip")
        self.do("again")
        now = self.idle()
        self.assertEqual((now["step"], now["state"], now["moved"]), ("aged", "gone", ""))

    @unittest.skipUnless(MAC, "elsewhere there is no birth time to know it by")
    def test_a_backup_used_in_the_trash_does_not_count(self):
        """Its folder brought back from there, or compared with it there. The backup is whole, but goes when the Trash is emptied."""
        trash = self.tmp / ".Trash"
        trash.mkdir()
        backup = self.backed_up("A")
        there = trash / backup.name
        backup.rename(there)
        shutil.rmtree(self.folder)
        self.do("back")
        self.idle()
        self.do("backups")
        self.bring(self.idle()["kept"][0]["id"])
        self.assertEqual(self.idle()["step"], "brought")
        self.do("back")
        self.picks = [str(self.tmp / "top")]
        self.do("choose")
        self.assertEqual(self.marks(), {"A": "trash"})
        there.rename(backup)        # as the page says, and then all is as before
        self.do("again")
        self.assertEqual(self.marks(), {"A": "same"})
        self.do("backups")
        now = self.idle()["kept"]
        self.assertEqual([(k["now"]["state"], k["original"]["state"], k["last"]["state"]) for k in now], [("here", "here", "same")])
        backup.rename(there)
        self.desk.records.add(dict(self.desk.records.every()[-1], backup=str(there)))       # also when it was noted there
        self.do("back")
        self.assertEqual(self.marks(), {"A": "trash"})
        self.do("backups")
        self.assertEqual([(k["now"]["state"], k["last"]) for k in self.idle()["kept"]], [("trash", {})] * len(self.idle()["kept"]))
        self.do("back")
        self.idle()
        self.desk.pick_zip = lambda prompt: str(there)
        for known in (True, False):
            if not known:
                self.desk.records.clear()
            self.do("test-again")
            now = self.idle()
            if not known:
                self.assertEqual((now["step"], now["state"]), ("tested", "unknown"))
                self.picks = [str(self.folder)]
                self.do("compare")
                now = self.idle()
            self.assertEqual((now["step"], now["state"], now["moved"], now["was"]), ("aged", "trash", str(self.folder) if known else "", False))
            self.do("back")
            self.idle()

    @unittest.skipUnless(MAC, "elsewhere there is no birth time to know it by")
    def test_a_backup_tested_in_the_trash_and_put_back(self):
        """The page says to put it back. Then it is compared at its place, and only what that says counts."""
        trash = self.tmp / ".Trash"
        trash.mkdir()
        for changed in (False, True):
            backup = self.backed_up("A")
            there = trash / backup.name
            backup.rename(there)
            self.do("back")
            self.idle()
            self.desk.pick_zip = lambda prompt, there=there: str(there)
            self.do("test-again")
            now = self.idle()
            self.assertEqual((now["step"], now["state"], now["moved"]), ("aged", "trash", str(self.folder)))
            there.rename(backup)
            if changed:
                (self.folder / "more").write_text("x")
            self.do("again")
            now = self.idle()
            self.assertEqual((now["step"], now["backup"], now.get("state")), ("tested", str(backup), "changed") if changed else ("proven", str(backup), None))
            self.do("back")
            self.assertEqual(self.marks(), {"A": "changed" if changed else "same"})
            self.desk.records.clear()
            backup.unlink()
            shutil.rmtree(self.tmp / "top")

    def test_the_last_place_is_not_taken_over_when_it_is_in_the_trash(self):
        backup = self.backed_up("A")
        self.do("back")
        self.do("look", number=0)
        self.assertEqual((self.idle()["step"], self.desk.state()["choice"]["to"]), ("plan", str(self.place)))
        self.do("back")
        trash = self.tmp / ".Trash"
        trash.mkdir()
        self.desk.records.add(dict(self.desk.records.every()[-1], backup=shutil.copyfile(backup, trash / "one.zip").as_posix()))
        self.do("back" if self.idle()["step"] != "list" else "again")
        self.do("look", number=0)
        self.assertEqual((self.idle()["step"], self.desk.state()["choice"]["to"]), ("ready", ""))

    def test_no_backup_goes_into_the_trash(self):
        for name in (".Trash", ".Trashes/501", ".Trash/old"):
            place = self.tmp / name
            place.mkdir(parents=True, exist_ok=True)
            self.listed(*([] if (self.tmp / "top").exists() else ["A"]))
            self.do("look", number=0)
            self.picks.append(str(place))
            self.do("put")
            now = self.idle()
            self.assertEqual((now["step"], now["code"], now["can"][0]), ("stopped", "in_trash", "put"))
            self.do("back")
            self.idle()

    def test_a_backup_that_changes_right_after_the_comparison_is_changed_since(self):
        backup = self.compared()
        real = check.still

        def then_changed(*made):
            found = real(*made)
            os.chmod(backup, 0o600)
            backup.write_bytes(backup.read_bytes()[:-1] + b"x")
            return found
        with patch.object(check, "still", then_changed):
            self.do("again")
            self.assertEqual(self.marks(), {"A": "same"})
        self.assertEqual(self.last(), "since")

    def while_asked(self, what, change):
        """macOS takes long for an answer, and somebody works on meanwhile."""
        real, done = getattr(meta, what), []

        def slow(*args):
            said = real(*args)
            if not done:
                done.append(change())
            return said
        self.addCleanup(lambda: self.assertTrue(done, "it was not asked"))
        return patch.object(meta, what, slow)

    def test_a_change_while_macos_is_asked_is_seen(self):
        """What a deleted original frees is asked before the last look at the two, on every way to the page that says it."""
        for what in ("has_snapshots", "same_disk"):
            for look in ("again", "show-original", "tested"):
                for part, said in (("folder", "changed"), ("backup", "damaged")):
                    with self.subTest((what, look, part)):
                        shutil.rmtree(self.tmp / "top", ignore_errors=True)
                        backup = self.backed_up("A")
                        self.shown.clear()

                        def change(part=part, backup=backup):
                            if part == "folder":
                                (self.folder / "new.txt").write_text("the only copy")
                            else:
                                os.chmod(backup, 0o600)
                                backup.write_bytes(backup.read_bytes()[:-1] + b"x")
                        if look == "tested":
                            self.picks = [str(backup)]
                        with self.while_asked(what, change):
                            self.do("test-again" if look == "tested" else look)
                            now = self.idle()
                        self.assertNotIn(now["step"], SAYS_SO)
                        self.assertEqual((now["state"], self.shown), (said, []))
                        self.do("back")
                        self.idle()

    def test_the_lists_look_last_too(self):
        backup = self.compared()
        edit = lambda: (self.folder / "new.txt").write_text("x")
        self.do("backups")
        self.assertEqual(self.idle()["kept"][0]["last"]["state"], "same")
        with self.while_asked("same_disk", edit):       # the page of all backups
            self.do("again")
            self.assertEqual(self.idle()["kept"][0]["last"]["state"], "since")
        (self.folder / "new.txt").unlink()
        self.do("back")
        now = check.as_it_stands(self.folder)
        with self.while_asked("same_disk", edit):       # the list
            self.do("again")
            self.assertEqual(self.marks()["A"], "changed")
        self.assertNotEqual(check.as_it_stands(self.folder), now)
        self.assertTrue(backup.exists())

    def test_the_time_is_that_of_the_last_look(self):
        backup, times = self.backed_up("A"), iter(["10:01", "10:02", "10:03"])
        with patch.object(page, "clock", lambda at=None: next(times)):
            self.do("again")
            self.assertEqual((self.idle()["step"], self.desk.state()["at_time"], next(times)), ("proven", "10:01", "10:02"))
        synced = []
        with patch.object(check, "full_sync_file", lambda place: synced.append(time.time())):
            looked = check.make_backup(self.folder, self.place)["looked"]
        self.assertLessEqual(looked, synced[0])
        with patch.object(bring, "full_sync_file", lambda place: synced.append(time.time())):
            self.assertLessEqual(bring.bring_back(backup, self.tmp)["looked"], synced[1])

    def test_can_come_back_is_said_of_the_last_look(self):
        """Older versions and room are asked first. For a folder in the list, and for one further down."""
        for deep in ("photos", "Work/photos"):
            top = self.tmp / deep.replace("/", " ")
            photos = top / deep
            photos.mkdir(parents=True)
            (photos / "a.jpg").write_bytes(b"x" * 3000)
            with zipfile.ZipFile(photos.parent / "photos.zip", "w") as z:
                z.write(photos / "a.jpg", "a.jpg")
            self.picks = [str(top)]
            self.do("choose")
            said = lambda: [r for r in [*self.idle()["rows"], *self.desk.state()["deeper"]] if r["folder"] == str(photos) and r["again"]]
            self.assertTrue(said())
            real = page.glance

            def slow(folder, photos=photos, real=real):
                out = real(folder)
                if folder == photos:
                    (photos / "new.jpg").write_bytes(b"y")
                return out
            with self.subTest(deep), patch.object(page, "glance", slow):
                if deep == "photos":        # said at once, before anything is proven again
                    self.assertEqual([r["again"] for r in self.desk._gather(top)["rows"]], [""])
                    (photos / "new.jpg").unlink()
                self.do("again")
                self.assertEqual(said(), [])

    @unittest.skipUnless(os.access(trial.HOLDS_IN, os.X_OK), "only macOS holds a program in like this")
    def test_a_trial_ends_the_answer_for_the_next_folder(self):
        """One folder is proven anew. Meanwhile a program writes into the next one through memory, which no date shows, and keeps it open."""
        top, zips = self.tmp / "two", []
        for name in ("a", "b"):
            (top / name).mkdir(parents=True)
            (top / name / "a.jpg").write_bytes(name.encode() * (5000 if name == "a" else 3000))
            zips.append(top / (name + ".zip"))
            with zipfile.ZipFile(zips[-1], "w") as z:
                z.write(top / name / "a.jpg", "a.jpg")
        self.picks = [str(top)]
        self.do("choose")
        said = lambda: {r["name"]: bool(r["again"]) for r in self.idle()["rows"]}
        self.assertEqual(said(), {"a": True, "b": True})
        compare, holds, held = self.desk._compare_all, trial.holds, []

        def touched():      # after the list was made, and before it is gone through
            if not held:
                os.utime(zips[0])
            compare()

        def meanwhile(root, *args):
            if root.name == "a" and not held:
                held.append(hold(self, MAPPED, top / "b/a.jpg"))
            return holds(root, *args)
        with patch.object(self.desk, "_compare_all", touched), patch.object(trial, "holds", meanwhile):
            self.do("again")
            self.assertEqual((said(), len(held)), ({"a": True, "b": False}, 1))
        let_go(held[0])

    @unittest.skipUnless(MAC, "lsof is asked on macOS only")
    def test_a_slow_answer_is_waited_for_once_in_a_pass(self):
        """And not once more for each folder that was proven before."""
        top, count = self.tmp / "many", []
        for n in range(4):
            photos = top / ("p%d" % n)
            photos.mkdir(parents=True)
            (photos / "a.jpg").write_bytes(b"%d" % n * 3000)
            with zipfile.ZipFile(top / ("p%d.zip" % n), "w") as z:
                z.write(photos / "a.jpg", "a.jpg")
            self.picks = [str(top)]
            self.do("choose")
            self.assertEqual([bool(r["again"]) for r in self.idle()["rows"]], [True] * (n + 1))
            with patch.object(meta, "open_files", side_effect=lambda *a, real=meta.open_files: (time.sleep(1.1), real(*a))[1]) as asked:
                self.do("again")
                self.assertEqual([bool(r["again"]) for r in self.idle()["rows"]], [True] * (n + 1))
            count.append(asked.call_count)
        self.assertEqual(count, [2] * 4)        # when the list is made, and when it is gone through

    def test_the_command_line_looks_last_too(self):
        backup = self.backed_up("A")
        main, out = importlib.import_module("ariadne.__main__"), io.StringIO()
        with patch.dict(os.environ, ARIADNE_RECORDS=str(self.desk.records.file)), patch.object(main.Ending, "__init__", lambda self, work=None: None), \
                self.while_asked("same_disk", lambda: (self.folder / "new.txt").write_text("x")), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main.main(["test-again", str(backup)]), 1)
        self.assertEqual(json.loads(out.getvalue())["original_is"], "changed")

    def test_the_backup_that_was_looked_at_is_the_one_that_is_brought_back(self):
        """Something else takes its place while old leftovers are cleared."""
        backup = self.compared()
        (self.tmp / "other/A").mkdir(parents=True)
        (self.tmp / "other/A/A.txt").write_text("something else")
        other = Path(check.make_backup(self.tmp / "other/A", self.tmp)["backup"])
        shutil.rmtree(self.folder)
        self.do("backups")
        self.do("bring-this", number=0, choice=self.idle()["kept"][0]["id"])
        self.assertEqual(self.idle()["step"], "room")
        real = check.clear_leftovers
        with patch.object(check, "clear_leftovers", lambda on: (other.exists() and os.replace(other, backup), real(on))[1]):
            self.do("bring-now")
        self.assertEqual((self.idle()["step"], self.desk.state()["code"]), ("stopped", "archive_changed"))
        self.assertFalse(self.folder.exists())

    def test_an_exchanged_backup_is_shown_again_before_it_is_brought_back(self):
        """One that is not on the list, so that nothing but the page has said what is in it."""
        made = {}
        for name in ("one", "two"):
            (self.tmp / name).mkdir()
            (self.tmp / name / "a.txt").write_text(name)
            made[name] = Path(check.make_backup(self.tmp / name, self.place)["backup"])
        to = self.tmp / "to"
        to.mkdir()
        link = self.tmp / "link.zip"
        link.symlink_to(made["one"])
        good = made["one"].read_bytes()

        def lead_elsewhere():
            link.unlink()
            link.symlink_to(made["two"])

        def write_over():
            shutil.copyfile(made["two"], made["one"])
        for picked, exchange in ((link, write_over), (link, lead_elsewhere), (made["one"], write_over)):
            os.chmod(made["one"], 0o600)
            made["one"].write_bytes(good)
            self.picks += [str(picked), str(to)]
            self.do("backups" if self.desk.state()["step"] == "start" else "again")
            self.idle()
            self.do("bring-back")
            self.assertEqual((self.idle()["step"], self.desk.state()["name"]), ("room", "one"))
            exchange()
            self.do("bring-now")
            now = self.idle()
            self.assertEqual((now["step"], now["name"], "changed meanwhile" in now["note"], os.listdir(to)), ("room", "two", True, []))
            if picked is link:
                self.do("backups")
                self.idle()
        self.do("bring-now")
        self.assertEqual((self.idle()["step"], os.listdir(to)), ("brought", ["two"]))

    def test_backups_whose_folder_is_gone_come_first(self):
        top = self.tmp / "top"
        for name in "ABC":
            (top / name).mkdir(parents=True)
            (top / name / "x").write_text(name)
            self.desk.records.add(check.make_backup(top / name, self.place))
        shutil.rmtree(top / "A")
        with patch.object(page, "MOST_KEPT", 2):
            self.do("backups")
        now = self.idle()
        self.assertEqual(([k["name"] for k in now["kept"]], now["left_out"]), (["A", "C"], 1))

    def test_older_backups_are_named_when_the_newest_cannot_be_used(self):
        """Only that they are there. The folder is not called backed up for them."""
        first = self.backed_up("A", "B")
        self.do("back")
        self.idle()
        self.do("look", number=self.numbers["A"])       # to the same place as before
        self.do("back-up")
        newest = Path(self.desk.state()["backup"])
        self.assertNotEqual(first, newest)
        self.do("back")
        row = lambda: next(r for r in self.idle()["rows"] if r["name"] == "A")["backup"]
        self.assertEqual((row()["state"], row()["older"]), ("same", 0))
        real = check.whereabouts
        away = lambda path, then: {"state": "offline", "path": path, "disk": "Stick"} if path == str(newest) else real(path, then)
        newest.rename(self.tmp / "aside.zip")
        with patch.object(check, "whereabouts", away):
            self.do("again")
            self.assertEqual((row()["state"], row()["older"]), ("offline", 1))
            self.do("older", 409, choice=str(self.tmp / "top/B"))
            self.do("older", choice=str(self.folder))
            now = self.idle()
            self.assertEqual((now["step"], now["name"], [(k["backup"], k["there"]) for k in now["kept"]]),
                             ("backups", "A", [(str(newest), False), (str(first), True)]))
            self.do("again")
            self.assertEqual((self.idle()["folder"], len(self.idle()["kept"])), (str(self.folder), 2))
            self.bring(now["kept"][1]["id"], 1)
            self.assertEqual((self.idle()["step"], Path(self.idle()["folder"]).name), ("brought", "A 2"))
            shutil.rmtree(self.folder)
            self.do("back")
            self.assertEqual([(k["there"], k["older"]) for k in self.idle()["kept"]], [(False, 1)], "also when the folder is gone")
        os.chmod(first, 0o600)
        first.write_bytes(b"x")
        (self.tmp / "aside.zip").unlink()
        self.do("again")
        self.assertEqual([(k["there"], k["older"]) for k in self.idle()["kept"]], [(False, 0)], "one that was written to is not called tested")

    def test_back_leads_to_the_list_from_a_changed_backup(self):
        backup = self.backed_up("A", "B")
        os.chmod(backup, 0o600)
        backup.write_bytes(backup.read_bytes()[:-1] + b"x")
        self.do("again")
        self.assertEqual((self.idle()["step"], self.desk.state()["state"]), ("aged", "damaged"))
        self.do("back")
        self.assertEqual(self.idle()["step"], "list")

    def test_the_room_is_said_before_anything_is_unpacked(self):
        self.backed_up("A")
        self.do("back")
        self.idle()
        self.do("backups")
        self.do("bring-this", number=0, choice=self.idle()["kept"][0]["id"])
        now = self.idle()
        self.assertEqual((now["step"], now["goes_to"], now["another"], now["enough"]), ("room", str(self.tmp / "top/A 2"), True, True))
        self.assertTrue(0 < now["need"] < 4_000_000 and now["can"] == ["bring-now", "bring-to", "backups"])
        self.assertEqual([f.name for f in (self.tmp / "top").iterdir()], ["A"])
        self.do("bring-now", 409, choice=dict(now["choice"], into="/"))
        with patch.object(page, "disk_free", lambda on: 5):
            self.do("again")
        self.assertEqual((self.idle()["enough"], self.desk.state()["can"]), (False, ["bring-to", "backups"]))
        self.picks.append(None)
        self.do("bring-to")
        self.assertEqual(self.idle()["step"], "room")
        self.picks.append(str(self.place))
        self.do("bring-to")
        self.assertEqual((self.idle()["goes_to"], self.desk.state()["another"]), (str(self.place / "A"), False))
        self.do("bring-now")
        self.assertEqual((self.idle()["step"], (self.place / "A/A.txt").read_text()), ("brought", "A"))

    def with_backup(self, known=True):
        backup = self.backed_up("A")
        if not known:
            self.desk.records.clear()
        (self.folder / "more").write_text("x")
        self.desk.pick_zip = lambda prompt: str(backup)
        self.do("back")
        self.idle()
        self.do("test-again")
        now = self.idle()
        self.assertEqual((now["step"], now["state"]), ("tested", "changed" if known else "unknown"))
        return backup

    def test_this_backup_works_is_not_said_again_of_another_file(self):
        """Damaged, locked or deleted after its test: by a comparison, a cancelled one, or a second look."""
        for known in (True, False):
            backup = self.with_backup(known)
            raw = backup.read_bytes()
            for state, change, undo in (("damaged", lambda: backup.write_bytes(raw[:-1] + b"x"), lambda: backup.write_bytes(raw)),
                                        ("unread", lambda: backup.chmod(0), lambda: backup.chmod(0o600)),
                                        ("gone", lambda: backup.rename(self.tmp / "away.zip"), lambda: (self.tmp / "away.zip").rename(backup))):
                if state == "unread" and not os.geteuid():
                    continue
                for step, picks in (("compare", [str(self.folder)]), ("compare", [None]), ("again", [])):
                    with self.subTest(known=known, state=state, step=step, picks=picks):
                        self.picks = list(picks)
                        change()
                        self.do(step)
                        now = self.idle()
                        self.assertEqual((now["step"], now["state"]), ("aged", "moved" if known and MAC and state == "gone" else state))
                        undo()
                        self.do("again")
                        self.assertEqual(self.idle()["step"], "tested")
            self.do("back")
            self.idle()
            shutil.rmtree(self.tmp / "top")
            shutil.rmtree(self.place)
            self.place.mkdir()

    def test_a_backup_that_goes_while_the_original_is_compared(self):
        backup = self.backed_up("A")
        self.desk.pick_zip = lambda prompt: str(backup)
        self.do("back")
        self.idle()
        with patch.object(check, "still", return_value={"state": "gone"}):
            self.do("test-again")
            self.assertEqual((self.idle()["step"], self.desk.state()["state"]), ("aged", "gone"))

    def test_an_old_note_lends_nothing_to_a_new_result(self):
        """Every value of a note is made wrong, one after the other. What the page says and notes is what this run found, with a
        disk that can be read past the memory and with one that cannot."""
        backup = self.backed_up("A")
        truth = self.desk.records.every()[-1]
        other = dict(truth["folder_spot"], number=5)
        wrong = {"folder": str(self.tmp / "top"), "backup": str(self.tmp / "other.zip"), "digest": "0" * 64, "content": "0" * 64, "made": 1,
                 "from_disk": None, "folder_spot": other, "backup_spot": other}
        self.assertEqual(set(wrong), set(truth), "a new value of a note needs its line here")
        for now in (True, False):
            for key, value in wrong.items():
                with self.subTest(key, now=now), patch.object(disk, "forget", lambda raw, now=now: now):
                    self.desk.records.clear()
                    self.desk.records._write(dict(truth, **{key: not now if key == "from_disk" else value}))
                    self.picks.append(str(backup))
                    self.do("test-again")
                    if self.idle()["step"] == "tested":     # it did not know the original, or a wrong one
                        self.assertIn(key, ("folder", "digest"))
                        self.assertEqual((self.desk.state()["from_disk"], "test-again" in self.desk.state()["can"]), (now, not now))
                        self.picks.append(str(self.folder))
                        self.do("compare")
                    view = self.idle()
                    self.assertEqual(view["step"], "proven")
                    self.assertEqual({k: view[k] for k in truth}, dict(truth, from_disk=now))
                    self.assertEqual(self.desk.records.by_folder()[str(self.folder)], dict(truth, from_disk=now))
                    self.do("again")
                    self.assertEqual(self.idle()["from_disk"], now)
                    self.do("back")
                    self.assertEqual([r["backup"]["from_disk"] for r in self.idle()["rows"]], [now])

    def test_a_folder_brought_back_is_noted_as_this_run_found_it(self):
        self.backed_up("A")
        truth = self.desk.records.every()[-1]
        self.do("back")
        for now in (True, False):
            self.desk.records.clear()
            self.desk.records._write(dict(truth, content="0" * 64, made=1, from_disk=not now))
            shutil.rmtree(self.folder)
            self.do("backups")
            with patch.object(disk, "forget", lambda raw, now=now: now):
                self.bring(self.desk.state()["kept"][0]["id"])
            self.assertEqual(self.desk.state()["step"], "brought")
            note = self.desk.records.every()[-1]
            self.assertEqual([note[k] for k in ("content", "made", "from_disk")], [truth["content"], truth["made"], now])
            self.do("back")
            self.assertEqual((self.marks(), self.desk.state()["rows"][0]["backup"]["from_disk"]), ({"A": "same"}, now))

    def test_a_weaker_test_counts_also_when_the_folder_differs(self):
        """The folder is as it was a moment later: then the list may not go by the test before."""
        backup = self.backed_up("A")
        (self.folder / "more").write_text("x")
        with patch.object(disk, "forget", lambda raw: False):
            self.picks.append(str(backup))
            self.do("test-again")
            self.assertEqual((self.idle()["step"], self.desk.state()["state"]), ("tested", "changed"))
        self.assertFalse(self.desk.records.by_folder()[str(self.folder)]["from_disk"])

    def test_what_comes_back_larger_is_counted_anew(self):
        self.backed_up("A")
        self.desk.made["grows"] = {"empty": 9, "compressed": 9, "bytes": 9}
        self.do("again")
        self.assertEqual(self.idle()["grows"]["bytes"], 0)

    def test_links_that_lead_out_are_still_said_after_a_later_test(self):
        (self.tmp / "top/A").mkdir(parents=True)
        os.symlink("/etc/hosts", self.tmp / "top/A/out")
        done = check.make_backup(self.tmp / "top/A", self.place)
        self.desk.pick_zip = lambda prompt: done["backup"]
        self.do("test-again")
        self.assertEqual((self.idle()["step"], self.desk.state()["links_outside"]), ("tested", 1))
        self.picks = [str(self.tmp / "top/A")]
        self.do("compare")
        self.assertEqual((self.idle()["step"], self.desk.state()["links_outside"]), ("proven", 1))

    def test_a_folder_brought_back_and_deleted_is_not_called_back(self):
        self.backed_up("A")
        shutil.rmtree(self.folder)
        self.do("back")
        now = self.idle()
        self.bring(now["kept"][0]["id"])
        self.assertEqual(self.idle()["step"], "brought")
        self.do("again")
        self.assertEqual(self.idle()["step"], "brought")
        shutil.rmtree(self.folder)
        self.do("again")
        self.assertEqual(self.idle()["step"], "list")

    def test_the_last_place_is_only_used_when_it_is_there(self):
        self.backed_up("A")
        self.do("back")
        self.idle()
        self.do("look", number=0)
        self.assertEqual(self.desk.state()["step"], "plan")
        self.place.rename(self.tmp / "elsewhere")
        self.do("back")
        self.idle()
        self.do("look", number=0)
        self.assertEqual((self.desk.state()["step"], self.desk.state()["choice"]["to"]), ("ready", ""))

    def test_the_backup_of_a_deleted_folder_is_still_found(self):
        """The list, the page of all backups, and the way back to where the folder was."""
        self.backed_up("A")
        made = self.desk.state()["made"]
        self.assertTrue(time.time() - 600 < made <= time.time())
        shutil.rmtree(self.folder)
        self.do("back")
        now = self.idle()
        self.assertEqual([(k["name"], k["original"]["state"] in ("missing", "absent"), k["there"], k["made"]) for k in now["kept"]], [("A", True, True, made)])
        self.do("backups")
        now = self.idle()
        self.assertEqual((now["step"], len(now["kept"]), now["file"]), ("backups", 1, str(self.desk.records.file)))
        self.do("bring-this", 409, number=0, choice="/other.zip")
        self.do("bring-this", 409, number=1, choice=now["kept"][0]["id"])
        self.bring(now["kept"][0]["id"])
        now = self.idle()
        self.assertEqual((now["step"], now["folder"], now["made"]), ("brought", str(self.folder), made))
        self.assertEqual((self.folder / "A.txt").read_text(), "A")
        self.do("back")
        self.assertEqual(self.idle()["kept"], [])

    def test_a_damaged_backup_and_a_missing_one_are_told_apart(self):
        """And while the original is there, a new backup is the first way on."""
        backup = self.backed_up("A")
        good = backup.read_bytes()

        def write(raw=good[:-1] + b"x"):        # into the file that is there
            os.chmod(backup, 0o600)
            with open(backup, "r+b") as f:
                f.write(raw)
            os.utime(backup, ns=(1, 1))
        for there, first in ((True, "look-again"), (False, "bring-back")):
            for damage, code in ((write, "backup_damaged"), (backup.unlink, "backup_gone")):
                self.do("back")
                self.idle()
                self.do("backups")
                now = self.idle()
                damage()
                self.bring(now["kept"][0]["id"])
                now = self.idle()
                self.assertEqual((now["code"], now["can"][0]), (code, first))
                if code == "backup_damaged":
                    self.do("back")
                    self.idle()
                    self.do("backups")
                    self.assertTrue(self.idle()["kept"][0]["touched"], "said on the list before anybody needs it")
            if there:
                self.do("look-again", choice=now["choice"])
                self.assertIn(self.idle()["step"], ("plan", "ready"))
                self.do("back")
                self.idle()
                shutil.rmtree(self.tmp / "top")
                backup = self.backed_up("A")
                shutil.rmtree(self.folder)

    @unittest.skipUnless(MAC, "elsewhere there is no birth time to know it by")
    def test_another_folder_with_the_name_of_the_original(self):
        backup = self.backed_up("A")
        shutil.rmtree(self.folder)
        self.folder.mkdir()
        (self.folder / "mine.txt").write_text("x")
        self.do("again")
        self.assertEqual(self.idle()["state"], "other")
        self.do("back")
        now = self.idle()
        self.assertEqual((self.marks(), [k["original"]["state"] for k in now["kept"]]), ({"A": "other"}, ["other"]))
        self.assertTrue(backup.exists())
        self.picks = [str(backup)]
        self.do("test-again")
        now = self.idle()
        self.assertEqual((now["step"], now["state"], now["where"]["state"]), ("tested", "other", "other"))

    def test_only_the_backup_that_was_tested_is_brought_back(self):
        backup = self.backed_up("A")
        shutil.rmtree(self.folder)
        os.chmod(backup, 0o600)
        with open(backup, "ab") as f:
            f.write(b"x")
        self.do("back")
        now = self.idle()
        self.bring(now["kept"][0]["id"])
        now = self.idle()
        self.assertEqual((now["step"], now["code"], self.folder.exists()), ("stopped", "backup_damaged", False))

    def test_the_list_of_backups_can_be_cleared(self):
        backup = self.backed_up("A")
        self.do("back")
        self.idle()
        self.do("backups")
        self.idle()
        self.do("clear")
        now = self.idle()
        self.assertEqual((now["step"], now["kept"], "clear" in now["can"]), ("backups", [], False))
        self.assertEqual((self.desk.records.file.exists(), backup.exists()), (False, True))
        self.do("back")
        self.assertEqual(self.marks(), {})

    def test_a_change_while_it_is_compared_counts(self):
        """The file was read already when somebody writes into it."""
        backup, real = self.backed_up("A"), check.same_file

        def late(*args):
            (self.folder / "A.txt").write_text("B")
            return real(*args)
        with patch.object(check, "same_file", late):
            self.do("again")
        self.assertEqual(self.idle()["state"], "changed")
        self.assertEqual(real(str(backup), "0" * 64), "damaged")

    def test_while_it_is_compared_nothing_is_claimed(self):
        self.backed_up("A", "B")
        go_on, real = threading.Event(), check.still

        def slow(*made):
            go_on.wait(LONG)
            return real(*made)
        with patch.object(check, "still", slow):
            self.assertEqual(self.ask(path="/api/again", body="{}")[0], 200)
            now = self.desk.state()
            self.assertEqual((now["step"], now["busy"], now["can"]), ("rechecking", True, ["stop"]))
            self.assertEqual(self.ask(path="/api/stop", body=self.click())[0], 200)     # then nobody knows: not back to the claim
            until = time.time() + LONG
            go_on.set()
            while self.desk.state()["step"] != "list" and time.time() < until:
                time.sleep(.01)
            go_on.clear()
            self.ask(path="/api/again", body="{}")
            until = time.time() + LONG
            while self.desk.state()["checking"] != "backups" and time.time() < until:
                time.sleep(.01)
            rows = {r["name"]: r.get("backup") for r in self.desk.state()["rows"]}
            self.assertEqual(rows, {"A": {"state": "checking"}, "B": None})
            # a click on the list does not wait for it, and what the old look finds out is not shown any more
            self.assertEqual(self.ask(path="/api/look", body=self.click(number=self.numbers["B"]))[0], 200)
            go_on.set()
            self.assertEqual(self.idle()["name"], "B")
        time.sleep(.1)
        self.assertEqual((self.desk.state()["step"], self.desk.state()["name"]), ("ready", "B"))

    def test_can_come_back_is_proven_each_time(self):
        photos = self.tmp / "top/photos"
        photos.mkdir(parents=True)
        (photos / "a.jpg").write_bytes(b"x" * 3000)
        with zipfile.ZipFile(self.tmp / "top/photos.zip", "w") as z:
            z.write(photos / "a.jpg", "a.jpg")
        self.picks = [str(self.tmp / "top")]
        self.do("choose")
        row = lambda: self.desk.state()["rows"][0]
        self.assertTrue(row()["again"])
        go_on, real = threading.Event(), facts.look

        def slow(*args):
            go_on.wait(LONG)
            return real(*args)
        (photos / "new.jpg").write_bytes(b"y")
        with patch.object(facts, "look", slow):
            self.ask(path="/api/again", body="{}")
            self.assertEqual((row()["again"], row()["proving"]), ("", True))
            go_on.set()
            self.idle()
        self.assertEqual((row()["again"], row()["files"], row()["proving"]), ("", 2, False))

    def test_room_and_reasons_are_counted_again(self):
        self.do("look", number=self.listed("A")["A"])
        (self.tmp / "top/A/more.txt").write_text("x")
        self.do("again")
        self.assertEqual(self.idle()["files"], 2)
        self.picks = [str(self.place)]
        self.do("put")
        with patch.object(check, "disk_free", return_value=1000):
            self.do("again")
            self.assertEqual((self.idle()["step"], self.desk.state()["enough"]), ("plan", False))
        self.do("again")
        self.assertTrue(self.idle()["enough"])

    def test_a_click_that_comes_with_the_window_is_taken(self):
        """The click that brings the window to the front arrives while the page is being checked."""
        self.do("look", number=self.listed("A")["A"])
        self.picks = [str(self.place)]
        self.do("put")
        click, go_on, real = self.click(), threading.Event(), check.plan

        def slow(*args):
            go_on.wait(LONG)
            return real(*args)
        with patch.object(check, "plan", slow):
            self.ask(path="/api/again", body="{}")
            self.assertTrue(self.desk.state()["busy"])
            wrong = json.dumps(dict(json.loads(click), choice={"folder": "/etc"}))
            self.assertEqual(self.ask(path="/api/back-up", body=wrong)[0], 409)
            self.assertTrue(self.desk.state()["busy"], "a refused click does not stop the check")
            self.assertEqual(self.ask(path="/api/back-up", body=click)[0], 200)
            go_on.set()
            self.assertEqual(self.idle()["step"], "proven")

    def test_nothing_to_check_changes_nothing(self):
        at = self.desk.state()["at"]
        self.do("again")
        self.assertEqual((self.desk.state()["step"], self.desk.state()["at"]), ("start", at))

    def test_a_chosen_folder_that_went_away(self):
        self.listed("A")
        shutil.rmtree(self.tmp / "top")
        self.do("again")
        self.assertEqual((self.idle()["step"], self.desk.state()["can"]), ("stopped", ["choose"]))

    def test_after_a_restart(self):
        backup = self.backed_up("A", "B")
        self.desk.close()
        self.desk = self.make_desk()
        self.addCleanup(self.desk.close)
        self.httpd.RequestHandlerClass = page.make_handler(self.desk, self.door)
        self.picks = [str(self.tmp / "top")]
        self.do("choose")
        self.assertEqual(self.marks(), {"A": "same"})
        (self.folder / "photo.jpg").write_text("x")
        self.do("again")
        self.assertEqual(self.marks(), {"A": "changed"})
        os.unlink(backup)
        self.do("again")
        self.assertEqual(self.marks(), {"A": "gone"})

    def test_the_end_while_a_list_is_checked(self):
        self.backed_up("A")
        go_on, real = threading.Event(), check.still

        def slow(*made):
            go_on.wait(.5)
            return real(*made)
        with patch.object(check, "still", slow):
            self.ask(path="/api/back", body=self.click())
            self.desk.close()
        self.assertFalse([j for j in self.desk.jobs if j.is_alive()])


for _name in dir(_PageServer):      # its own tests run where they are written
    if _name.startswith("test_"):
        setattr(Aging, _name, None)
del _PageServer


class Whereabouts(Base):
    """What is said about a folder that is not at its place."""

    def setUp(self):
        super().setUp()
        self.near = Path(os.path.realpath(self.tmp)) / "near"
        self.old = self.near / "Old photos"
        self.old.mkdir(parents=True)
        self.then = check.spot(str(self.old))

    def now(self):
        return check.whereabouts(str(self.old), self.then)

    def test_only_what_was_looked_at_is_said(self):
        """It may be on another disk, so nothing is ever called deleted; and what has its name need not be it."""
        self.assertEqual(self.now()["state"], "here")
        self.old.rmdir()
        self.assertEqual(self.now()["state"], "missing" if MAC else "absent")
        (self.near / "takes the number that is free now").mkdir()
        self.old.mkdir()
        if MAC:
            self.assertEqual(self.now(), {"state": "other", "path": str(self.old)})

    @unittest.skipUnless(MAC, "elsewhere there is no birth time to know it by")
    def test_something_else_at_the_place_of_a_backup(self):
        backup = self.near / "a.zip"
        backup.write_bytes(b"x" * 100)
        then = check.spot(str(backup))
        backup.rename(self.near / "older.zip")
        backup.write_bytes(b"junk")
        self.assertEqual(check.whereabouts(str(backup), then), {"state": "moved", "path": str(self.near / "older.zip")})
        (self.near / "older.zip").unlink()
        self.assertEqual(check.whereabouts(str(backup), then)["state"], "other")

    def test_a_backup_that_was_written_to(self):
        backup = self.near / "a.zip"
        backup.write_bytes(b"x" * 100)
        then = check.spot(str(backup))
        self.assertFalse(check.touched(str(backup), then))
        with open(backup, "r+b") as f:
            f.write(b"y")
        os.utime(backup, ns=(1, then["written"] + 5))
        self.assertTrue(check.touched(str(backup), then))

    @unittest.skipUnless(MAC, "only macOS finds a folder by its number")
    def test_moved_is_found(self):
        new = self.near.parent / "new name"
        self.old.rename(new)
        self.assertEqual(self.now(), {"state": "moved", "path": str(new)})
        trash = self.near.parent / ".Trash"
        trash.mkdir()
        new.rename(trash / "Old photos")
        self.assertEqual(self.now(), {"state": "trash", "path": str(trash / "Old photos")})
        with patch.object(meta.os, "open", side_effect=PermissionError):
            self.assertEqual(self.now(), {"state": "moved", "path": ""})

    def test_the_folder_around_it_has_another_name(self):
        self.near.rename(self.near.parent / "far")
        with patch.object(meta, "find_moved", return_value=None), patch.object(meta, "can_find", return_value=False):       # as on a disk that cannot be asked
            self.assertEqual(self.now(), {"state": "around", "path": str(self.old), "missing": str(self.near)})

    def test_a_disk_that_is_not_connected(self):
        self.then["mount"] = "/Volumes/No such stick"
        self.old.rmdir()
        self.assertEqual((self.now()["state"], self.now()["disk"]), ("offline", "No such stick"))
        with patch.object(check.os.path, "ismount", return_value=True), patch.object(meta, "disk_number", return_value=5):
            self.assertEqual(self.now()["state"], "offline")        # another stick with the same name
        made = {"backup": str(self.old), "backup_spot": self.then}
        self.assertEqual(check.still(made), {"state": "offline", "disk": "No such stick"})

    def test_what_cannot_be_asked_is_not_called_deleted(self):
        with patch.object(check.os, "lstat", side_effect=PermissionError):
            self.assertEqual(self.now()["state"], "unread")

    @unittest.skipUnless(MAC, "disk images are part of macOS")
    def test_a_stick_for_windows(self):
        """It has no birth date and cannot be asked for a number."""
        def tool(*args):
            subprocess.run(["/usr/bin/hdiutil", *args], check=True, stdout=subprocess.DEVNULL)
        mount = self.near / "stick"
        mount.mkdir()

        def attach(size):
            image = str(self.near / ("%s.dmg" % size))
            if not os.path.exists(image):
                tool("create", "-quiet", "-size", size, "-fs", "ExFAT", "-volname", "STICK", image)
            tool("attach", "-quiet", "-nobrowse", "-mountpoint", str(mount), image)
        attach("30m")
        try:
            self.old = mount / "photos"
            self.old.mkdir()
            self.then = check.spot(str(self.old))
            self.assertEqual(self.then["mount"], str(mount))
            tool("detach", "-quiet", str(mount))
            self.assertEqual((self.now()["state"], self.now()["disk"]), ("offline", "stick"))
            attach("40m")
            self.assertEqual(self.now()["state"], "offline")
            tool("detach", "-quiet", str(mount))
            attach("30m")
            self.assertEqual(self.now()["state"], "here")
            self.old.rename(mount / "other")
            self.assertEqual(self.now(), {"state": "moved", "path": str(mount / "other")})
            shutil.rmtree(mount / "other")
            self.assertEqual(self.now()["state"], "absent")
        finally:
            subprocess.run(["/usr/bin/hdiutil", "detach", "-quiet", "-force", str(mount)], check=False)


class Records(Base):
    def setUp(self):
        super().setUp()
        self.file = self.tmp / "records/backups.jsonl"
        self.rec = records.Records(self.file)

    def note(self, folder, backup, **more):
        """Of made-up places: that is not looked at here."""
        with patch.object(check, "spot", lambda path: dict(SPOT)):
            self.rec.add(dict({"folder": folder, "backup": backup, "digest": "1" * 64, "content": "2" * 64, "made": 1}, **more))

    def test_a_line_is_never_trusted_or_lost(self):
        self.note("/a", "/a.zip")
        with open(self.file, "ab") as f:
            good = {"folder": "/b", "backup": "/b.zip", "digest": "1" * 64, "content": "2" * 64, "made": 1, "folder_spot": SPOT, "backup_spot": SPOT}
            for bad in (b"\xff\xfe", b"[]", b"[" * 100000, b"7", *(json.dumps(dict(good, **c)).encode() for c in (
                    {"folder": 7}, {"folder": "b"}, {"backup": "/b\0"},
                    {"backup": "/b\ud800"}, {"folder": "/\udfff"}, {"backup_spot": dict(SPOT, mount="/\ud800")},
                    {"digest": "x"}, {"content": None}, {"made": "<b>"}, {"made": True}, {"made": -1},
                    {"made": 2 ** 70}, {"folder_spot": None}, {"backup_spot": {}}, {"backup_spot": dict(SPOT, mount="x")},
                    {"folder_spot": dict(SPOT, number="1")})), b'{"folder": "/c", "back'):
                f.write(bad + b"\n" if bad[-4:] != b"back" else bad)        # the last one was cut short
        self.note("/a", "/a 2.zip", digest="3" * 64)
        self.assertEqual([r["backup"] for r in self.rec.every()], ["/a.zip", "/a 2.zip"])
        self.assertEqual([r["backup"] for r in self.rec.newest_first()], ["/a 2.zip", "/a.zip"])
        self.assertEqual(self.rec.by_folder()["/a"]["backup"], "/a 2.zip")
        self.assertEqual((self.rec.of("1" * 64)["backup"], self.rec.of("9" * 64)), ("/a.zip", None))
        self.assertEqual((os.lstat(self.file).st_mode & 0o777, os.lstat(self.file.parent).st_mode & 0o777), (0o600, 0o700))

    def test_a_name_that_went_to_another_backup(self):
        """A's backup was given another name, and B's took the one that was free."""
        self.note("/a", "/x.zip")
        self.note("/b", "/x.zip", digest="3" * 64)
        self.note("/b", "/x.zip", digest="3" * 64)
        self.assertEqual([r["folder"] for r in self.rec.newest_first()], ["/b", "/a"])
        self.assertEqual(len({records.number(r) for r in self.rec.every()}), 2)

    def test_the_file_is_read_once_until_it_changes(self):
        """Thousands of rows ask for it; and what another window added counts at once."""
        self.note("/a", "/a.zip")
        self.rec.every()
        with patch.object(records.json, "loads", side_effect=AssertionError("read again")):
            for _ in range(5):
                self.assertEqual(len(self.rec.every()), 1)
        other = records.Records(self.file)
        with patch.object(check, "spot", lambda path: dict(SPOT)):
            other.add({"folder": "/b", "backup": "/b.zip", "digest": "1" * 64, "content": "2" * 64, "made": 1})
        self.assertEqual(len(self.rec.every()), 2)
        other.clear()
        self.assertEqual(self.rec.every(), [])

    def test_clearing_the_list(self):
        self.rec.clear()        # there is none yet
        self.note("/a", "/a.zip")
        self.rec.clear()
        self.assertEqual((self.rec.every(), self.file.exists()), ([], False))

    def test_only_the_newest_are_read(self):
        for n in range(20):
            self.note("/%d" % n, "/a.zip")
        with patch.object(records, "MAX_READ", 2000):
            found = list(self.rec.by_folder())
        self.assertTrue(1 <= len(found) <= 5 and found[-1] == "/19", found)

    def test_a_file_that_cannot_be_written_still_counts_until_the_end(self):
        self.file.parent.write_text("a file in its place")
        self.note("/a", "/a.zip")
        self.assertEqual(list(self.rec.by_folder()), ["/a"])

    def test_a_link_in_its_place_is_not_followed(self):
        self.file.parent.mkdir()
        victim = self.tmp / "letter"
        victim.write_text("mine")
        os.symlink(victim, self.file)
        self.note("/a", "/a.zip")
        self.assertEqual((victim.read_text(), list(self.rec.by_folder())), ("mine", ["/a"]))

    def test_where_it_is(self):
        with patch.dict(os.environ, {"HOME": "/home/x"}):
            os.environ.pop("ARIADNE_RECORDS")
            os.environ.pop("XDG_STATE_HOME", None)
            self.assertEqual(str(records.place()), "/home/x/Library/Application Support/Ariadne/backups.jsonl"
                         if MAC else "/home/x/.local/state/ariadne/backups.jsonl")


class Still(Base):
    def test_what_each_loss_is_called(self):
        done = check.make_backup(self.root, self.place)
        self.assertEqual(check.still(done)["state"], "same")
        self.assertEqual(check.still(dict(done, content="0" * 64))["state"], "changed")
        self.assertEqual(check.still(dict(done, digest="0" * 64))["state"], "damaged")
        self.assertEqual(check.still(dict(done, backup=str(self.tmp / "gone.zip")))["state"], "gone")
        self.assertEqual(check.still(dict(done, folder=str(self.tmp / "gone")))["state"], "away")
        with patch.object(check, "open_regular", side_effect=OSError(5, "x")):
            self.assertEqual(check.still(done)["state"], "unread")
        os.mkfifo(self.root / "pipe")       # what cannot be in a backup is not in this one
        self.assertEqual(check.still(done)["state"], "changed")

    def test_what_opening_a_folder_leaves_is_no_change(self):
        done = check.make_backup(self.root, self.place)
        (self.root / "sub/.DS_Store").write_bytes(BUD)
        (self.root / "sub/.localized").touch()
        if MAC:
            meta._set_xattr(str(self.root / "novel.txt"), "com.apple.lastuseddate#PS", b"\1" * 16)
        self.assertEqual(check.still(done)["state"], "same")
        os.link(self.root / "sub/.DS_Store", self.root / "DS_Store")
        self.assertEqual(check.still(done)["state"], "changed")
        (self.root / "DS_Store").unlink()
        self.assertEqual(check.still(done)["state"], "same")
        os.utime(self.root / "sub/data.bin", (1, 1))
        self.assertEqual(check.still(done)["state"], "changed")

    def test_a_file_of_somebody_with_a_name_of_the_finder(self):
        """Added, changed, or in the place of a real one: like any other file. And the real ones come back too."""
        mine, view, mark = self.root / "sub/.DS_Store", self.root / ".DS_Store", self.root / ".localized"
        mine.write_bytes(b"my list")
        view.write_bytes(BUD)
        mark.touch()
        done = check.make_backup(self.root, self.place)
        state = lambda: check.still(done)["state"]
        self.assertEqual((state(), bring.test_again(Path(done["backup"]))["content"]), ("same", done["content"]))
        back = Path(bring.bring_back(Path(done["backup"]), self.tmp)["folder"])
        self.assertEqual([(back / p.relative_to(self.root)).read_bytes() for p in (mine, view, mark)], [b"my list", BUD, b""])
        view.write_bytes(BUD + b"another view")
        self.assertEqual(state(), "same")
        for path, raw, good in ((mine, b"my longer list", b"my list"), (view, b"notes", BUD), (mark, b"notes", b"")):
            old = path.stat()
            path.write_bytes(raw)
            self.assertEqual(state(), "changed", str(path))
            path.write_bytes(good)
            os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
            self.assertEqual(state(), "same", str(path))
        new = self.root / "sub/.localized"
        new.write_bytes(b"new here")
        self.assertEqual(state(), "changed")
        new.write_bytes(b"")
        self.assertEqual(state(), "same")

    def test_a_tag_is_a_change(self):
        done = check.make_backup(self.root, self.place)
        meta._set_xattr(str(self.root / "novel.txt"), "user.mine", b"1")
        self.assertEqual(check.still(done)["state"], "changed")

    def test_a_stop_is_a_stop(self):
        done = check.make_backup(self.root, self.place)
        with patch.object(check, "scan_tree", side_effect=AriadneError("cancelled", "Stopped.")), self.assertRaises(AriadneError):
            check.still(done)

    def test_a_link_in_place_of_the_folder_is_not_the_folder(self):
        done = check.make_backup(self.root, self.place)
        self.root.rename(self.tmp / "moved")
        os.symlink(self.tmp / "moved", self.root)
        self.assertEqual(check.still(done)["state"], "away")

    def test_only_reads(self):
        done = check.make_backup(self.root, self.place)
        before = check.as_it_stands(self.root), check.as_it_stands(self.place)
        check.still(done)
        self.assertEqual((check.as_it_stands(self.root), check.as_it_stands(self.place)), before)
        self.assertEqual(set(archive.KINDS) - set(check.same_folder(str(self.root), "")[1]), set())
