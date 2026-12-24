"""The files Ariadne makes itself: never over something else, never left behind, never open to others."""

import errno
import fcntl
import hashlib
import json
import os
import plistlib
import signal
import stat
import subprocess
import sys
import threading
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ariadne import archive, check, common, meta
from ariadne.common import AriadneError, Work, working
from ariadne.scan import scan_tree
from tests.helpers import HELD, LONG, ends_with, on_disk, until_held
from tests.test_check import HERE, MAC, Base, everything

# One backup in a process of its own. Before some steps it waits for a sign of the other process.
CHILD = """if 1:
    import json, os, sys, time
    from pathlib import Path
    from ariadne import check
    root, place, signs, me, waits = sys.argv[1:4] + [sys.argv[4], json.loads(sys.argv[5])]
    def told(step):
        Path(signs, me + "-" + step).touch()
        until = time.time() + 900
        while step in waits and not os.path.exists(os.path.join(signs, waits[step])):
            assert time.time() < until, "waited too long"
            time.sleep(.01)
    print(json.dumps(check.make_backup(Path(root), Path(place), told=told)))
"""


def own(folder):
    return [p.name for p in Path(folder).iterdir() if p.name.startswith((".ariadne", ".tmp"))]


class NeverOver(Base):
    def test_two_programs_at_once_each_keep_their_own(self):
        """Two folders called Photos go to one place. The second one packs after the first one's test."""
        signs = self.tmp / "signs"
        signs.mkdir()
        roots = {}
        for me in "ab":
            roots[me] = self.tmp / me / "Photos"
            roots[me].mkdir(parents=True)
            (roots[me] / ("only in %s.txt" % me)).write_text(me * 5000)
        waits = {"a": {"packing": "b-packing", "comparing": "b-testing"}, "b": {"packing": "a-comparing"}}
        running = {me: subprocess.Popen([sys.executable, "-c", CHILD, str(roots[me]), str(self.place), str(signs), me, json.dumps(waits[me])],
                                        cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for me in "ab"}
        for p in running.values():
            ends_with(self, p)
        done = {}
        for me, p in running.items():
            out, err = p.communicate(timeout=LONG)
            self.assertEqual(p.returncode, 0, err)
            done[me] = json.loads(out)
        for me, result in done.items():
            backup = Path(result["backup"])
            self.assertEqual(hashlib.sha256(backup.read_bytes()).hexdigest(), result["digest"])
            with zipfile.ZipFile(backup) as z:
                self.assertIn("Photos/only in %s.txt" % me, z.namelist())
        self.assertEqual(sorted(p.name for p in self.place.iterdir()), ["Photos backup 2.zip", "Photos backup.zip"])

    def test_a_file_that_appears_at_the_name_is_kept(self):
        """It comes after the free name was found and before the backup gets it."""
        real, theirs = check._free_name, self.place / "Old laptop backup.zip"

        def late(place, name):
            dest = real(place, name)
            if not theirs.exists():
                theirs.write_text("somebody's own")
            return dest
        for atomic in (True, False):
            step = meta._rename_in_one_step if atomic else lambda *a: False
            with self.subTest(atomic=atomic), patch.object(check, "_free_name", late), patch.object(meta, "_rename_in_one_step", step):
                done = check.make_backup(self.root, self.place)
                self.assertEqual(theirs.read_text(), "somebody's own")
                self.assertNotEqual(done["backup"], str(theirs))
                self.assertTrue(zipfile.is_zipfile(done["backup"]))
                theirs.unlink()

    def test_a_rename_that_fails_leaves_no_empty_file(self):
        with patch.object(meta, "_rename_in_one_step", lambda *a: False), self.assertRaises(OSError):
            meta.rename_new(self.tmp / "not there", self.place / "new")
        self.assertEqual(list(self.place.iterdir()), [])

    def test_killed_while_it_holds_the_name(self):
        """On a disk that cannot rename in one step, the name is taken first. What is left then is cleared later."""
        code = """if 1:
            import os, sys
            from pathlib import Path
            from ariadne import check, meta
            meta._rename_in_one_step = lambda *a: False
            real = os.rename
            os.rename = lambda *a: os._exit(9) if str(a[1]).endswith('.zip') else real(*a)
            check.make_backup(Path(sys.argv[1]), Path(sys.argv[2]))
        """
        done = subprocess.run([sys.executable, "-c", code, str(self.root), str(self.place)], cwd=HERE)
        self.assertEqual(done.returncode, 9)
        name = check._free_name(self.place, self.root.name).name
        self.assertNotEqual(name, "Old laptop backup.zip", "the name is taken")
        others = {"empty backup.zip": b"", "x backup.zip": b"x" * len(meta.HOLDS_THE_NAME)}
        for other, raw in others.items():
            (self.place / other).write_bytes(raw)
        check.clear_leftovers(self.place)
        self.assertEqual({p.name: p.read_bytes() for p in self.place.iterdir()}, others)

    def test_a_name_that_somebody_is_finishing_is_kept(self):
        seen = []

        def rename(src, dst, real=os.rename):
            if Path(dst).parent == self.place:      # and not the test copy, which gets its name too
                check.clear_leftovers(self.place)
                seen.append(Path(dst).exists())
            real(src, dst)
        with patch.object(meta, "_rename_in_one_step", lambda *a: False), patch.object(meta.os, "rename", rename):
            check.make_backup(self.root, self.place)
        self.assertEqual(seen, [True])

    def test_a_backup_changed_or_swapped_during_the_test_is_not_accepted(self):
        def swap(path):
            path.rename(path.with_name("moved"))
            path.write_text("other")

        def write(path):
            with open(path, "ab") as f:
                f.write(b"x")
        for n, (change, left) in enumerate(((swap, 2), (write, 0))):
            def told(step):
                if step == "comparing":
                    change(next(self.place.glob(".ariadne-*")))
            self.assertTrue(self.stops("archive_changed", self.place, told=told).detail["failed_test"])
            # what is not its own file stays: the other program's, and the one that was moved away
            self.assertEqual(len(list(self.place.iterdir())), left)
            self.assertEqual([p.name for p in self.place.iterdir() if " backup" in p.name], [], "never named a backup")
            for p in self.place.iterdir():
                p.unlink()

    def test_a_folder_that_cannot_be_synced_leaves_nothing(self):
        with patch.object(check, "full_sync_file", side_effect=OSError(errno.EIO, "no")), self.assertRaises(OSError):
            check.make_backup(self.root, self.place)
        self.assertEqual(list(self.place.iterdir()), [])


class Private(Base):
    def test_nobody_else_can_read_the_backup(self):
        seen = []

        def told(step):
            if step == "testing":
                seen.extend(self.place.iterdir())
                seen.append(stat.S_IMODE(os.stat(seen[0]).st_mode))
        old = os.umask(0)
        try:
            done = check.make_backup(self.root, self.place, told=told)
        finally:
            os.umask(old)
        self.assertEqual(seen[-1], 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(done["backup"]).st_mode), 0o600)


class Stopped(Base):
    """Ends at any step, and nothing that Ariadne made is left."""

    def setUp(self):
        super().setUp()
        self.trial = self.tmp / "trial"
        self.trial.mkdir()

    def clean(self):
        self.assertEqual([list(self.place.iterdir()), list(self.trial.iterdir())], [[], []])

    def test_stopped_at_every_step(self):
        before = everything(self.root)
        for at in ("reading", "packing", "testing", "comparing"):
            work = Work()
            with self.subTest(at=at), working(work):
                self.stops("cancelled", self.place, self.trial, told=lambda step: setattr(work, "stopped", step == at))
                self.clean()
        work = Work()
        work.stopped = True
        with working(work), self.assertRaises(AriadneError) as caught:
            check.look(self.root)
        self.assertEqual(caught.exception.code, "cancelled")
        self.assertEqual(everything(self.root), before)

    def test_a_window_of_the_system_closes_too(self):
        work = Work()
        threading.Timer(.3, setattr, (work, "stopped", True)).start()
        t0 = time.time()
        with working(work), self.assertRaises(AriadneError):
            common.ask(["/bin/sleep", str(LONG)])
        self.assertLess(time.time() - t0, LONG)

    def test_closing_the_window_or_a_shutdown_clears_the_copies(self):
        (self.root / "large.bin").write_bytes(os.urandom(1000) * 60000)
        for sign, step in ((signal.SIGHUP, "packing"), (signal.SIGHUP, "testing"), (signal.SIGTERM, "testing"), (signal.SIGINT, "comparing")):
            with self.subTest(sign=sign, step=step):
                held = self.tmp / ("held %s %s" % (sign.name, step))
                p = subprocess.Popen([sys.executable, "-c", HELD, step, str(held), "back-up", str(self.root), str(self.place), "--test-on", str(self.trial)],
                                     cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                ends_with(self, p)
                until_held(self, p, held)
                self.assertTrue(own(self.trial if step == "testing" else self.place))
                p.send_signal(sign)
                _, said = p.communicate(timeout=LONG)
                self.assertEqual(p.returncode, 128 + sign, said)
                self.assertIn("Nothing was kept", said)
                self.clean()

    def test_left_after_a_forced_end_and_cleared_at_the_next_start(self):
        (self.root / "large.bin").write_bytes(os.urandom(1000) * 60000)
        what, held = ["back-up", str(self.root), str(self.place), "--test-on", str(self.trial)], self.tmp / "held"
        p = subprocess.Popen([sys.executable, "-c", HELD, "testing", str(held), *what], cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        ends_with(self, p)
        until_held(self, p, held)
        self.assertTrue(any(self.trial.glob("*/folder")))
        p.kill()
        p.communicate()
        self.assertTrue(own(self.place) and own(self.trial))
        self.assertTrue(all(n.startswith(".") for n in os.listdir(self.place)), "nobody takes it for a backup")
        mine = self.trial / ".ariadne-trial-somebody"        # looks alike, but is not Ariadne's
        mine.mkdir()
        done = subprocess.run([sys.executable, "-m", "ariadne", *what], cwd=HERE, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([p.name for p in self.place.iterdir()], ["Old laptop backup.zip"])
        self.assertEqual(list(self.trial.iterdir()), [mine])

    def test_the_mark_does_not_change_with_the_network(self):
        code = "import os; n = os.uname(); os.uname = lambda: type(n)((n.sysname, 'other-net', *tuple(n)[2:])); from ariadne import check; print(check.HERE)"
        done = subprocess.run([sys.executable, "-c", code], cwd=HERE, capture_output=True, text=True)
        self.assertEqual(done.stdout.strip(), check.HERE)
        if MAC:
            self.assertRegex(meta.this_computer(), "^[0-9a-f]{32}$")

    def test_a_folder_cleared_before_it_is_locked_is_made_again(self):
        real, cleared = os.open, []

        def late(path, *args, **more):
            if ".ariadne-trial-" in str(path) and not cleared:
                cleared.append(path)
                os.rmdir(path)      # another Ariadne took it for a leftover
            return real(path, *args, **more)
        with patch.object(check.os, "open", late), check.OwnTemp(self.place) as temp:
            self.assertTrue(temp.is_dir())
        self.assertEqual((len(cleared), list(self.place.iterdir())), (1, []))

    def test_what_is_in_use_or_not_its_own_stays(self):
        with check.OwnTemp(self.trial) as temp, check.OwnFile(self.place):
            self.assertEqual(check.clear_leftovers(self.trial) + check.clear_leftovers(self.place), 0)
            self.assertTrue(temp.is_dir())
            os.symlink(self.root, self.trial / temp.name.replace("trial-" + check.HERE, "trial-" + check.HERE[::-1]))
        link = self.trial / (".ariadne-trial-%s0123456789" % check.HERE)
        os.symlink(self.root, link)
        self.assertEqual(check.clear_leftovers(self.trial), 0)
        self.assertTrue(link.is_symlink() and self.root.is_dir())

    def test_a_disk_without_locks_waits_two_days(self):
        old = self.place / (".ariadne-not-tested-%s0123456789.zip" % check.HERE)
        old.write_text("x")
        with patch.object(fcntl, "flock", side_effect=OSError(errno.ENOTSUP, "no locks")):
            self.assertEqual(check.clear_leftovers(self.place), 0)
            os.utime(old, (1, 1))
            self.assertEqual(check.clear_leftovers(self.place), 1)


def in_a_virtual_machine():
    return subprocess.run(["/usr/sbin/sysctl", "-n", "kern.hv_vmm_present"], capture_output=True, text=True, timeout=LONG).stdout.strip() == "1"


class Disks(Base):
    """Another disk is one that does not break together with the first."""

    @unittest.skipUnless(MAC, "disk images are part of macOS")
    def test_a_disk_image_lies_on_the_same_disk(self):
        image, mount = self.tmp / "image.dmg", self.tmp / "mounted"
        subprocess.run(["/usr/bin/hdiutil", "create", "-quiet", "-size", "40m", "-fs", "APFS", "-volname", "Ariadne test", str(image)], check=True)
        subprocess.run(["/usr/bin/hdiutil", "attach", "-quiet", "-nobrowse", "-mountpoint", str(mount), str(image)], check=True)
        try:
            self.assertNotEqual(os.stat(mount).st_dev, os.stat(self.root).st_dev)
            self.assertTrue(meta.same_disk(mount, self.root))
            if not in_a_virtual_machine():      # there nobody can tell, and it may only be called the same
                self.assertIsNotNone(meta.whole_disks(mount), self.what_macos_says(mount))
                self.assertEqual(meta.whole_disks(mount), meta.whole_disks(self.root))
            self.assertNotEqual(meta.pool(mount), meta.pool(self.root))
            on_image = mount / "place"
            on_image.mkdir()
            plan = check.plan(self.root, on_image)
            self.assertEqual((plan["same_disk"], len(plan["rooms"])), (True, 2))
            # a folder on the image, inside a chosen folder that holds the mount: named as another disk
            os.rmdir(on_image)
            found = []
            seen = scan_tree(self.tmp, refused=found, with_digests=False)
            self.assertNotIn("mounted", [f["path"] for f in seen["folders"]])
            self.assertIn(("nested_mount", "mounted"), [(e.code, e.detail["rel_path"]) for e in found])
            # a trial on the image is really made there
            seen, real = [], archive.unpack_open
            with patch.object(archive, "unpack_open", lambda z, m, target, *a, **k: (
                    seen.append(os.stat(target.parent).st_dev), real(z, m, target, *a, **k))[1]):
                check.make_backup(self.root, self.place, mount)
            self.assertEqual(seen, [os.stat(mount).st_dev])
        finally:
            subprocess.run(["/usr/bin/hdiutil", "detach", "-quiet", "-force", str(mount)], check=True)

    def what_macos_says(self, mount):
        ask = lambda *command: subprocess.run(command, capture_output=True, text=True, timeout=LONG).stdout
        devices = [meta._device(str(mount)), meta._device(str(self.root))]
        return "\n".join([*devices, *(ask("/usr/sbin/diskutil", "info", d) for d in devices), ask("/usr/bin/hdiutil", "info")])

    def test_the_disk_of_an_image_by_what_macos_says(self):
        """The answers of macOS 27, and what some other version, or a virtual machine, may leave out. Then nobody knows, and it is no other disk."""
        store = lambda name: [{"APFSPhysicalStore": name}]
        whole = {"disk20s1": {"BusProtocol": "Disk Image", "APFSPhysicalStores": store("disk19s1"), "ParentWholeDisk": "disk20"},
                 "disk3s5": {"BusProtocol": "Apple Fabric", "APFSPhysicalStores": store("disk0s2"), "ParentWholeDisk": "disk3"},
                 "disk0s2": {"BusProtocol": "Apple Fabric", "ParentWholeDisk": "disk0"},
                 "disk7s1": {"BusProtocol": "USB", "ParentWholeDisk": "disk7"}}
        listed = ["/dev/disk19", "/dev/disk19s1", "/dev/disk20", "/dev/disk20s1"]
        no_bus = {**whole, "disk0s2": {"ParentWholeDisk": "disk0"}}
        for told, entries, where, disks in ((whole, listed, "disk3s5", {"disk0"}), (whole, listed, "disk7s1", {"disk7"}), (whole, listed[:2], "disk3s5", None),
                                            (whole, [], "disk3s5", None), (no_bus, listed, "disk3s5", None), (no_bus, listed, "disk7s1", {"disk7"})):
            def ask(command, *_, told=told, entries=entries, where=where):
                if command[0] == "/bin/df":
                    device = "disk20s1" if command[-1] == "/Volumes/It" else where
                    return SimpleNamespace(stdout="Filesystem 512-blocks Used Available Capacity Mounted on\n/dev/%s 9 9 9 9%% /x\n" % device)
                said = told[command[-1][5:]] if "diskutil" in command[0] else {
                    "images": [{"image-path": "/there/it.dmg", "system-entities": [{"dev-entry": e} for e in entries]}]}
                return SimpleNamespace(stdout=plistlib.dumps(said).decode())
            with self.subTest(entries=entries, where=where, disks=disks), patch.object(meta, "MAC", True), patch.object(meta, "ask", ask):
                self.assertEqual(meta.whole_disks(Path("/Volumes/It")), disks)

    def test_what_cannot_be_told_counts_as_the_same(self):
        here, there = self.root, self.place

        class Other:
            st_dev = -1
        real = os.stat
        with patch.object(meta.os, "stat", lambda p, *a, **k: Other() if p == there else real(p, *a, **k)):
            for a, b, same in ((None, {"disk1"}, True), ({"disk1"}, None, True), (None, None, True),
                                  ({"disk1"}, {"disk1", "disk2"}, True), ({"disk1"}, {"disk2"}, False)):
                with patch.object(meta, "whole_disks", lambda p: a and frozenset(a) if p == here else b and frozenset(b)):
                    self.assertEqual(meta.same_disk(here, there), same)

    def test_a_server_is_another_disk_but_not_this_mac(self):
        for address, known in (("//me@attic.local/share", True), ("nas:/volume1/files", True), ("//me@localhost/share", False), ("map auto_home", False),
                               ("//%s/share" % os.uname().nodename, False)):
            self.assertEqual(meta._whole_disks(address) is not None, known, address)

    def test_the_snapshot_answer_comes_from_the_system(self):
        for said, there in (("Snapshots for disk /:\ncom.apple.TimeMachine.2026-12-22-010101.local\n", True), ("Snapshots for disk /:\n", False)):
            with patch.object(meta, "MAC", True), patch.object(meta, "ask") as ask:
                ask.return_value.stdout = said
                self.assertEqual(meta.has_snapshots(self.root), there)

    def test_the_result_follows_the_disk(self):
        (self.root / "large.bin").write_bytes(os.urandom(4_000_000))
        on_disk(self.root)
        frees = {}
        for same in (True, False):
            with patch.object(meta, "same_disk", return_value=same):
                self.assertEqual(check.plan(self.root, self.place)["same_disk"], same)
                done = check.make_backup(self.root, self.place)
            self.assertEqual(done["same_disk"], same)
            frees[same] = done["frees_at_least"]
        self.assertGreaterEqual(frees[False], 4_000_000)
        self.assertEqual(frees[True], max(0, frees[False] - done["backup_bytes"]))

    def test_volumes_that_share_their_room_count_once(self):
        manifest = scan_tree(self.root, with_digests=False)
        real = os.stat

        class Other:
            st_dev = -1
        with patch.object(check.os, "stat", lambda p, *a, **k: Other() if p == self.tmp else real(p, *a, **k)):
            for pools, rows in ((["disk3", "disk3"], 1), (["disk3", "disk4"], 2)):
                with patch.object(meta, "pool", side_effect=pools):
                    self.assertEqual(len(check.rooms(manifest, self.place, self.tmp)), rows)

    @unittest.skipUnless(MAC, "volumes of one container are a thing of the Mac")
    def test_the_system_and_the_data_share_their_room(self):
        other = Path("/System/Volumes/Preboot")
        self.assertNotEqual(os.stat(other).st_dev, os.stat("/").st_dev)
        self.assertEqual(meta.pool(other), meta.pool(Path("/")))

    @unittest.skipUnless(MAC, "a resource fork is a thing of the Mac")
    def test_extra_data_needs_room_too(self):
        folder = self.tmp / "old"
        folder.mkdir()
        (folder / "font").write_bytes(b"")
        meta._set_xattr(str(folder / "font"), "com.apple.ResourceFork", os.urandom(3_000_000))
        done = check.make_backup(folder, self.place)
        backup, trial = archive.room(scan_tree(folder, with_digests=False))
        self.assertGreaterEqual(backup, done["backup_bytes"])
        self.assertGreaterEqual(trial, 3_000_000 + 2_000_000)

    def test_many_small_files_need_more_than_their_bytes(self):
        many = self.tmp / "many"
        for d in range(20):
            (many / str(d)).mkdir(parents=True)
            for n in range(100):
                (many / str(d) / ("file with a longer name %d.txt" % n)).write_bytes(b"x")
        taken = []
        real = archive._compare

        def measure(target, manifest):
            real(target, manifest)
            taken.append(sum(os.lstat(p).st_blocks * 512 for p in target.rglob("*")))
        with patch.object(archive, "_compare", measure):
            done = check.make_backup(many, self.place)
        backup, trial = archive.room(scan_tree(many, with_digests=False))
        self.assertGreaterEqual(backup, done["backup_bytes"])
        self.assertGreaterEqual(trial, taken[0])
        self.assertLess(backup, 4 * done["backup_bytes"])


if __name__ == "__main__":
    unittest.main()
