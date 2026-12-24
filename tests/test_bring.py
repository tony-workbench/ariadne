"""Backups from earlier: tested again and brought back, whole. And everything a zip file could try."""

import errno
import json
import os
import random
import shutil
import subprocess
import sys
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from ariadne import archive, bring, check, common, meta, records
from ariadne.common import AriadneError
from ariadne.scan import manifest_digest, scan_tree
from tests.helpers import LONG
from tests.test_archive import make_folder
from tests.test_check import HERE, MAC, Base


class Old(Base):
    """A backup of a folder with one of everything, and a place to bring it back to."""

    def setUp(self):
        super().setUp()
        self.work = self.tmp / "My Work"
        make_folder(self.work)
        self.done = check.make_backup(self.work, self.place)
        self.zip = Path(self.done["backup"])
        self.to = self.tmp / "to"
        self.to.mkdir()
        self.trial = self.tmp / "trial"
        self.trial.mkdir()

    def refused(self, codes, call, *args, **more):
        with self.assertRaises(AriadneError) as caught:
            call(*args, **more)
        self.assertIn(caught.exception.code, codes, caught.exception.as_dict())
        self.assertEqual((list(self.to.iterdir()), list(self.trial.iterdir())), ([], []), "something was left behind")
        return caught.exception

    def both(self, codes, path):
        """Neither command takes this file, and neither leaves anything."""
        for call in ((lambda: bring.test_again(path, self.trial)), (lambda: bring.bring_back(path, self.to))):
            self.refused(codes, call)

    def forged(self, change, name="forged.zip"):
        """A zip like Ariadne's own, whose list was changed. change gets the list and the entries."""
        out = self.tmp / name
        with zipfile.ZipFile(self.zip) as z:
            entries = [(i, z.read(i)) for i in z.infolist()]
        told = json.loads(entries[-1][1])
        told = change(told, entries) or told
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for info, raw in entries[:-1]:
                z.writestr(info, raw)
            z.writestr(entries[-1][0] if entries[-1][0].filename == archive.MANIFEST_NAME else archive.MANIFEST_NAME,
                       told if isinstance(told, (bytes, str)) else json.dumps(told, indent=1, sort_keys=True))
        return out


class BringBack(Old):
    def test_everything_is_back(self):
        """Locks, hidden marks, created dates, two names of one file, tags, forks, lists of rights: the same as the original."""
        back = bring.bring_back(self.zip, self.to)
        new = Path(back["folder"])
        self.assertEqual(new, self.to / "My Work")
        self.assertEqual(archive.differences(scan_tree(self.work), scan_tree(new)), [])
        self.assertEqual(manifest_digest(scan_tree(self.work)), manifest_digest(scan_tree(new)))
        self.assertTrue(os.path.samefile(new / "letter.txt", new / "notes/same letter.txt"))
        if MAC:
            self.assertTrue(os.lstat(new / "locked.txt").st_flags & 0x2 and os.lstat(new / "nothing.txt").st_flags & 0x8000)
            self.assertEqual(os.lstat(new).st_birthtime, os.lstat(self.work).st_birthtime)
        self.assertEqual([p.name for p in self.to.iterdir()], ["My Work"])
        self.assertEqual((back["files"], back["downloaded"]), (self.done["files"], False))

    def test_a_disk_that_goes_while_dates_are_put_back(self):
        """Then nobody can say that nothing was left there, and it is not called a damaged backup."""
        for code in (errno.ENOENT, errno.EIO, errno.ENXIO):
            def gone(*args, code=code):
                self.to.rename(self.tmp / "taken out")
                raise OSError(code, "x")
            with patch.object(check, "try_out"), patch.object(meta, "apply", gone), self.assertRaises(OSError) as caught:
                bring.bring_back(self.zip, self.to)
            self.assertNotIsInstance(caught.exception, AriadneError)
            self.assertTrue(caught.exception.left)
            (self.tmp / "taken out").rename(self.to)
            check.clear_leftovers(self.to)
        with patch.object(archive, "_unpack_file", side_effect=AriadneError("digest_mismatch", "x")), self.assertRaises(AriadneError) as caught:
            bring.bring_back(self.zip, self.to)
        self.assertFalse(caught.exception.left)
        self.assertEqual(list(self.to.iterdir()), [])

    def test_a_folder_that_is_locked_itself(self):
        self.work.chmod(0o500)
        if MAC:
            os.lchflags(self.work, 0x2 | 0x8000)
        again = check.make_backup(self.work, self.place)
        new = Path(bring.bring_back(Path(again["backup"]), self.to)["folder"])
        self.assertEqual(manifest_digest(scan_tree(self.work)), manifest_digest(scan_tree(new)))

    def test_never_over_or_into_anything(self):
        for n, make in enumerate((Path.mkdir, lambda p: p.write_text("mine"), lambda p: os.symlink("/nowhere", p), lambda p: os.symlink(self.work, p))):
            taken = self.tmp / ("taken %d" % n)
            taken.mkdir()
            make(taken / "My Work")
            before = check.as_it_stands(taken)
            with self.assertRaises(AriadneError) as caught:
                bring.bring_back(self.zip, taken, "My Work")
            self.assertEqual((caught.exception.code, check.as_it_stands(taken)), ("target_exists", before))
            old = os.lstat(taken / "My Work")
            self.assertEqual(Path(bring.bring_back(self.zip, taken)["folder"]).name, "My Work 2")
            now = os.lstat(taken / "My Work")
            self.assertEqual((now.st_ino, now.st_ctime_ns), (old.st_ino, old.st_ctime_ns))

    def test_a_name_that_is_taken_meanwhile(self):
        """In both ways of giving a name: in one step, and where a disk cannot do that."""
        real = meta.read_extra

        def late(path):
            if path.endswith("/folder") and not os.path.exists(self.to / "My Work"):
                (self.to / "My Work").mkdir()
                (self.to / "My Work/mine.txt").write_text("mine")
            return real(path)
        for one_step in (meta._rename_in_one_step, lambda src, dst: False):
            with patch.object(meta, "_rename_in_one_step", one_step), patch.object(bring.meta, "read_extra", late), self.assertRaises(AriadneError) as caught:
                bring.bring_back(self.zip, self.to, "My Work")
            self.assertEqual(caught.exception.code, "target_exists")
            self.assertEqual([str(p.relative_to(self.to)) for p in self.to.rglob("*")], ["My Work", "My Work/mine.txt"])
            shutil.rmtree(self.to / "My Work")
        with patch.object(meta, "_rename_in_one_step", lambda src, dst: False):
            new = bring.bring_back(self.zip, self.to)["folder"]
        self.assertEqual(manifest_digest(scan_tree(self.work)), manifest_digest(scan_tree(Path(new))))

    def test_marks_of_the_folder_that_do_not_come_back(self):
        """The last step fails after the folder got its name: it goes away again."""
        real = meta.apply

        def fails(path, rec, extra):
            if path == str(self.to / "My Work"):
                raise OSError(1, "no")
            return real(path, rec, extra)
        def forgets(path, rec, extra):
            return None if path == str(self.to / "My Work") else real(path, rec, extra)
        self.work.chmod(0o500)      # taken off for the renaming, so it has to be put on again
        locked = Path(check.make_backup(self.work, self.place)["backup"])
        for broken in (fails, forgets):
            with patch.object(meta, "apply", broken):
                self.refused(["metadata_mismatch"], bring.bring_back, locked, self.to)

    def test_several_at_once(self):
        found, lock = [], threading.Lock()

        def one(name):
            try:
                said = bring.bring_back(self.zip, self.to, name)["folder"]
            except AriadneError as exc:
                said = exc.code
            with lock:
                found.append(said)
        for name, wanted in ((None, ["My Work", "My Work 2", "My Work 3", "My Work 4"]), ("one", ["one"] + ["target_exists"] * 3)):
            found.clear()
            jobs = [threading.Thread(target=one, args=(name,)) for _ in range(4)]
            for j in jobs:
                j.start()
            for j in jobs:
                j.join()
            self.assertEqual(sorted(os.path.basename(f) for f in found), wanted)
        want = manifest_digest(scan_tree(self.work))
        self.assertEqual({manifest_digest(scan_tree(p)) for p in self.to.iterdir()}, {want})
        self.assertEqual(len(list(self.to.iterdir())), 5)

    @unittest.skipUnless(MAC, "a mark of macOS")
    def test_a_backup_from_the_internet_marks_what_comes_out_of_it(self):
        """As every program that unpacks does. Without it a program in the backup would start without a question."""
        meta._set_xattr(str(self.zip), "com.apple.quarantine", b"0083;65000000;Safari;")
        back = bring.bring_back(self.zip, self.to)
        new = Path(back["folder"])
        self.assertTrue(back["downloaded"])
        marks = {p.name: meta._get_xattr(str(p), "com.apple.quarantine") for p in new.rglob("*") if p.is_file() and not p.is_symlink()}
        self.assertEqual(marks.pop("photo.raw"), b"0083;65000000;Safari;ABC")       # its own
        self.assertEqual(set(marks.values()), {b"0083;65000000;Safari;"})
        self.assertEqual(check.content(scan_tree(new), set()), check.content(scan_tree(self.work), set()))

    def test_a_place_that_does_not_work(self):
        self.refused(["missing"], bring.bring_back, self.zip, self.to / "gone")
        if os.geteuid():
            self.to.chmod(0o500)
            self.refused(["no_access"], bring.bring_back, self.zip, self.to)
            self.to.chmod(0o700)
        with patch.object(check, "_holds_it_all", return_value=False):
            self.refused(["trial_disk"], bring.bring_back, self.zip, self.to)


class TestAgain(Old):
    def test_any_copy_in_any_place(self):
        copy = self.tmp / "another name.zip"
        shutil.copyfile(self.zip, copy)
        again = bring.test_again(copy, self.trial)
        for key in ("digest", "content", "files", "name", "back"):
            self.assertEqual(again[key], self.done[key])
        self.assertEqual(list(self.trial.iterdir()), [])

    def test_a_link_to_a_backup_is_that_backup(self):
        os.symlink(self.zip, self.tmp / "link.zip")
        self.assertEqual(bring.test_again(self.tmp / "link.zip", self.trial)["backup"], str(self.zip))

    def test_a_backup_that_changes_meanwhile(self):
        real = archive.unpack_open

        def late(*args, **more):
            out = real(*args, **more)
            with open(self.zip, "ab") as f:
                f.write(b"x")
            return out
        with patch.object(archive, "unpack_open", late):
            self.refused(["archive_changed"], bring.test_again, self.zip, self.trial)

    def test_a_disk_for_the_test_that_is_gone(self):
        self.assertEqual(self.refused(["missing"], bring.test_again, self.zip, self.tmp / "gone").detail["what"], "test")


class Attacks(Old):
    def test_the_forger_can_write_a_good_one(self):
        """So what is refused below is refused for what was changed."""
        self.assertEqual(bring.test_again(self.forged(lambda m, e: None), self.trial)["content"], self.done["content"])

    def test_damage_anywhere_is_found(self):
        """Whatever bit is turned over: refused, or everything is there all the same, in Ariadne, unzip and ditto."""
        raw, rng = self.zip.read_bytes(), random.Random(7)
        with zipfile.ZipFile(self.zip) as z:
            index = z.start_dir
        want, bad, taken = manifest_digest(scan_tree(self.work)), self.tmp / "bad.zip", 0
        for n in range(90):
            at = rng.randrange(index, len(raw)) if n % 3 == 0 else rng.randrange(len(raw)) if n % 3 == 1 else rng.randrange(2000)
            bad.write_bytes(raw[:at] + bytes([raw[at] ^ 1 << rng.randrange(8)]) + raw[at + 1:])
            try:
                new = Path(bring.bring_back(bad, self.to)["folder"])
            except AriadneError as exc:
                self.assertIn(exc.code, ("archive_bad", "foreign", "digest_mismatch", "manifest_mismatch", "metadata_mismatch", "too_large", "group"))
                self.assertEqual(list(self.to.iterdir()), [], at)
                continue
            taken += 1
            self.assertEqual(manifest_digest(scan_tree(new)), want, at)
            meta.unlock(new)
            shutil.rmtree(new)
        self.assertLess(taken, 30)

    def test_any_cut(self):
        raw, bad = self.zip.read_bytes(), self.tmp / "bad.zip"
        for size in (0, 1, 21, 22, 100, len(raw) // 2, len(raw) - 22, len(raw) - 1):
            bad.write_bytes(raw[:size])
            self.both(["archive_bad"], bad)

    def test_files_of_others(self):
        foreign = self.tmp / "foreign.zip"
        with zipfile.ZipFile(foreign, "w") as z:
            z.writestr("a.txt", "a")
        self.both(["foreign"], foreign)
        for told in ("7", "[]", "null", '{"format": "ariadne-1"}'):
            self.both(["foreign"], self.forged(lambda m, e, told=told: told))
        for told in ('{"format": "ariadne-2", "folder": 7}', "{", "[" * 200000, "\xff", "NaN"):
            self.both(["archive_bad", "foreign"], self.forged(lambda m, e, told=told: told))
        (self.tmp / "text.zip").write_text("not a zip")
        self.both(["archive_bad"], self.tmp / "text.zip")
        self.both(["missing"], self.tmp / "gone.zip")
        os.mkfifo(self.tmp / "pipe.zip")
        self.both(["foreign"], self.tmp / "pipe.zip")
        self.both(["foreign"], self.work)

    def test_names_that_climb_out(self):
        """In the list and in the zip alike, so that both agree on the trap."""
        for name in ("../out.txt", "/tmp/out.txt", "a/../../out.txt", "./x", "a//b", "a\\b", "x\0y", "", ".", "\ud800", "broken/x", "outside/x"):
            def change(told, entries, name=name):
                rec = next(r for r in told["files"] if r["path"] == "photo.raw")
                rec["path"] = name
                told["files"].sort(key=lambda r: r["path"])
                for n, (info, raw) in enumerate(entries):
                    if info.filename == "My Work/photo.raw":
                        entries[n] = (zipfile.ZipInfo("My Work/" + name.replace("\ud800", "?").replace("\0", "?")), raw)
            self.both(["archive_bad"], self.forged(change))
        for top in ("..", ".", "", "a/b", "/etc", "../x", "a\\b", archive.SIDE, archive.MANIFEST_NAME, "\ud800"):
            self.both(["archive_bad"], self.forged(lambda m, e, top=top: dict(m, folder=top)))
        self.assertEqual({p.name for p in self.tmp.iterdir()}, {"My Work", "chosen", "place", "to", "trial", "forged.zip"})

    def test_lists_that_do_not_hold_together(self):
        def rec(kind, **more):
            return lambda m, e: m[kind][-1].update(more)
        wrong = [rec("files", size=-1), rec("files", size=1.5), rec("files", size=True), rec("files", size=2 ** 70),
                 rec("files", sha256="x"), rec("files", sha256=None),
                 rec("files", mode=0o4755), rec("files", mode=-1), rec("files", mtime_ns=2 ** 64), rec("files", gid=-1), rec("files", flags=0x20000),
                 rec("files", extra={}, extra_bytes=0), rec("files", extra={"a": "b"}, extra_bytes=1), rec("files", extra={"a\0": "0" * 64}, extra_bytes=1),
                 rec("files", more=1), rec("links", target=""), rec("links", target="a\0"), rec("links", target=7), rec("folders", path="x/y/z"),
                 rec("files", same_as="nowhere"), rec("files", same_as="letter.txt"), rec("folders", size=1),
                 lambda m, e: dict(m, files=m["files"] + m["files"][-1:]), lambda m, e: dict(m, files=m["files"][::-1]), lambda m, e: dict(m, folders=[]),
                 lambda m, e: dict(m, files={}), lambda m, e: dict(m, files=[7]), lambda m, e: dict(m, more=1), lambda m, e: dict(m, notes=[]),
                 lambda m, e: dict(m, notes=[{"path": 7, "note": "link_outside"}]),
                 lambda m, e: dict(m, links=[dict(m["links"][-1], path="LETTER.txt"), *m["links"]]),
                 lambda m, e: json.dumps(m), lambda m, e: json.dumps(m, indent=1, sort_keys=True).replace('"files": [', '"files": [],\n "files": [', 1)]
        for n, change in enumerate(wrong):
            with self.subTest(n):
                self.both(["archive_bad"], self.forged(change))

    def test_claims_that_are_not_true(self):
        """The form is right, but the zip holds something else."""
        def other_content(m, e):
            m["files"][-1]["sha256"] = "0" * 64

        def missing(m, e):
            del e[next(n for n, (i, _) in enumerate(e) if i.filename.endswith("photo.raw"))]

        def more(m, e):
            e.insert(0, (zipfile.ZipInfo("My Work/more.txt"), b"x"))
        for change in (other_content, missing, more):
            self.both(["archive_bad", "digest_mismatch", "manifest_mismatch", "metadata_mismatch"], self.forged(change))

    def test_a_small_file_that_claims_to_be_huge(self):
        """None of these may fill the memory or the disk."""
        def full(m, e):
            """As long as a list with so many entries may be, and nothing but empty lists."""
            e[:0] = [(zipfile.ZipInfo("My Work/%d" % n), b"") for n in range(20000)]
            return '["ariadne-2",' + "[]," * 6_000_000 + "[]]"
        huge = [lambda m, e: "[" + "{}," * 30_000_000 + "{}]", full, lambda m, e: m["files"][-1].update(size=2 ** 50)]
        for change, codes in zip(huge, (["archive_bad"], ["archive_bad"], ["no_disk_space"])):
            path = self.forged(change)
            code = ("import sys, resource; from pathlib import Path; from ariadne import bring; from ariadne.common import AriadneError\n"
                    "was = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss\n"
                    "for call in (bring.test_again, bring.bring_back):\n"
                    "    try: call(Path(sys.argv[1]), Path(sys.argv[2]))\n"
                    "    except AriadneError as exc: print(exc.code)\n"
                    "print((resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - was) // (1 if sys.platform != 'darwin' else 1024))")
            out = subprocess.run([sys.executable, "-c", code, str(path), str(self.to)], cwd=HERE, capture_output=True, text=True, timeout=LONG)
            said = out.stdout.split()
            self.assertEqual(said[:2], codes * 2, out.stderr)
            self.assertLess(int(said[2]), 90_000, "KB of memory")
            self.assertEqual(list(self.to.iterdir()), [])

    def test_a_claimed_index_is_not_read(self):
        """A file with a hole of a terabyte, and an end that calls all of it the index."""
        import struct
        path, size = self.tmp / "hole.zip", 2 ** 40
        with open(path, "wb") as f:
            f.truncate(size)
            f.seek(size)
            f.write(struct.pack("<4sQ2H2I4Q", b"PK\6\6", 44, 45, 45, 0, 0, 1, 1, size, 0) + struct.pack("<4sIQI", b"PK\6\7", 0, size, 1)
                    + struct.pack("<4s4H2IH", b"PK\5\6", 0, 0, 1, 1, 0xFFFFFFFF, 0, 0))
        began = time.process_time()       # of this program only, as others can take their time too
        self.both(["too_large"], path)
        self.assertLess(time.process_time() - began, 5)

    def test_content_that_expands_beyond_its_size(self):
        def change(m, e):
            for n, (info, _) in enumerate(e):
                if info.filename.endswith("photo.raw"):
                    e[n] = (info, b"\0" * 50_000_000)
        self.both(["manifest_mismatch"], self.forged(change))

    def test_a_disk_that_fills_up(self):
        with patch.object(bring, "disk_free", return_value=1000):
            self.both(["no_disk_space"], self.zip)

        def full(*args, **more):
            raise OSError(28, "No space left on device")
        with patch.object(archive, "_unpack_file", full):
            for call in ((lambda: bring.test_again(self.zip, self.trial)), (lambda: bring.bring_back(self.zip, self.to))):
                with self.assertRaises(OSError) as caught:
                    call()
                self.assertEqual(common.in_words(caught.exception).code, "no_disk_space")
        self.assertEqual((list(self.to.iterdir()), list(self.trial.iterdir())), ([], []))

    def test_a_stop_is_seen_in_every_long_step(self):
        """With 100,000 files each of these takes seconds."""
        with zipfile.ZipFile(self.zip) as z:
            text = z.read(archive.MANIFEST_NAME)
            infos = z.infolist()
        listed = scan_tree(self.work)
        steps = {"lines": lambda: bring._check_lines(text), "form": lambda: bring._checked(json.loads(text)), "names": lambda: archive._expected(listed),
                 "length": lambda: bring._most(infos), "marks": lambda: archive._put_back(None, "", self.work, {}, None)}
        for name, step in steps.items():
            work = common.Work()
            work.stopped = True
            with self.subTest(name), common.working(work), self.assertRaises(AriadneError) as caught:
                step()
            self.assertEqual(caught.exception.code, "cancelled")

    def test_a_stop_at_any_moment_leaves_nothing(self):
        class Late(common.Work):
            def __init__(self, after):
                super().__init__()
                self.after = after

            @property
            def stopped(self):
                self.after -= 1
                return self.after < 0

            @stopped.setter
            def stopped(self, value):
                pass
        for call in ((lambda: bring.test_again(self.zip, self.trial)), (lambda: bring.bring_back(self.zip, self.to))):
            work = Late(10 ** 9)
            with common.working(work):
                call()
            total = 10 ** 9 - work.after
            meta.unlock(self.to)
            shutil.rmtree(self.to)
            self.to.mkdir()
            for after in [0, 1, 2, *range(3, total, max(1, total // 12)), total - 1]:
                with common.working(Late(after)):
                    self.refused(["cancelled"], call)

    def test_backups_of_another_kind_of_computer(self):
        def change(m, e):
            for r in (r for k in archive.KINDS for r in m[k]):
                if MAC:
                    del r["created_ns"]
                else:
                    r["created_ns"] = 1
        self.both(["other_system"], self.forged(change))
        with patch.object(meta, "may_set_group", return_value=False):
            self.both(["group"], self.zip)


class Commands(Old):
    def run_it(self, *args):
        env = dict(os.environ, ARIADNE_RECORDS=str(self.tmp / "records.jsonl"))
        done = subprocess.run([sys.executable, "-m", "ariadne", *map(str, args)], cwd=HERE, env=env, capture_output=True, text=True, timeout=LONG)
        self.assertNotIn("Traceback", done.stderr)
        return done.returncode, json.loads(done.stdout) if done.stdout else {}, done.stderr

    def test_both(self):
        _, told, said = self.run_it("test-again", self.zip)
        self.assertEqual((told["original_is"], told["same_disk"], "same disk" in said), ("unknown", None, False))
        code, told, _ = self.run_it("back-up", self.work, self.place)
        self.assertEqual(code, 0)
        self.assertEqual([r["folder"] for r in records.Records(self.tmp / "records.jsonl").every()], [str(self.work)])
        copy = self.tmp / "copy.zip"
        shutil.copyfile(told["backup"], copy)
        _, told, said = self.run_it("test-again", copy)
        self.assertEqual((told["original_is"], told["same_disk"]), ("same", True))     # a copy is known by its content
        self.assertIn("The backup is on the same disk as the original. Copy it to another disk before you delete anything.", said)
        self.assertEqual(self.run_it("test-again", self.zip, "--original", self.work, "--test-on", self.trial)[1]["original_is"], "same")
        code, told, said = self.run_it("bring-back", copy, self.to / "new")
        self.assertRegex(said, r"It needs up to \d.* in %s\. .* is free there\.\n" % self.to)
        self.assertEqual((code, manifest_digest(scan_tree(Path(told["folder"])))), (0, manifest_digest(scan_tree(self.work))))
        code, _, said = self.run_it("bring-back", copy, self.to / "new")
        self.assertEqual((code, "never writes over anything" in said), (1, True))
        (self.work / "more.txt").write_text("x")
        code, told, _ = self.run_it("test-again", copy)
        self.assertEqual((code, told["original_is"]), (1, "changed"))
        self.zip.write_bytes(self.zip.read_bytes()[:-1])
        for args in (("test-again", self.zip), ("bring-back", self.zip, self.to / "other")):
            code, told, said = self.run_it(*args)
            self.assertEqual((code, told, bool(said)), (1, {}, True))
        self.assertEqual([p.name for p in self.to.iterdir()], ["new"])

    def test_the_trash_is_no_place_for_a_backup(self):
        """A script may delete the original when a command ends with 0. The Trash is a made-up one."""
        code, told, _ = self.run_it("back-up", self.work, self.place)
        backup = Path(told["backup"])
        for name in (".Trash", ".Trashes/501"):
            trash = self.tmp / name
            trash.mkdir(parents=True)
            code, told, said = self.run_it("back-up", self.work, trash)
            self.assertEqual((code, told, "Choose another place" in said, os.listdir(trash)), (1, {}, True, []))
            there = Path(shutil.move(backup, trash))
            for args in ((), ("--original", self.work)):
                code, told, said = self.run_it("test-again", there, *args)
                self.assertEqual((code, told["in_trash"], told["original_is"]), (1, True, "unknown"))
                self.assertIn("The backup is in the Trash. Put it back before you delete anything.", said)
            self.assertEqual({r["backup"] for r in records.Records(self.tmp / "records.jsonl").every()}, {str(backup)})
            shutil.move(there, backup)
            code, told, _ = self.run_it("test-again", backup)
            self.assertEqual((code, told["in_trash"], told["original_is"]), (0, False, "same"))

    def test_no_name(self):
        self.assertEqual(self.run_it("bring-back", self.zip, "/")[0], 1)
        self.assertEqual(self.run_it("bring-back", self.zip, str(self.to) + "/..")[0], 1)


if __name__ == "__main__":
    unittest.main()
