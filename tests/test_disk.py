"""The backup is read from the disk itself. Bytes are changed on a disk behind the back of the system's memory,
which is what a bad stick does: whoever reads from memory does not notice."""

import errno
import os
import shutil
import struct
import subprocess
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from ariadne import archive, bring, check, disk, meta, records
from ariadne.scan import scan_tree
from tests.helpers import tree_state
from tests.test_check import MAC, Base


class Memory(Base):
    def test_nothing_of_it_is_in_memory_afterwards(self):
        path = self.tmp / "large"
        path.write_bytes(os.urandom(5_000_001))
        with open(path, "rb") as f:
            f.read()
            self.assertGreater(disk.in_memory(f.fileno()), 0)
            if not disk.forget(f):
                self.skipTest("this place is in memory only, or cannot tell")
            self.assertEqual(disk.in_memory(f.fileno()), 0)
        (self.tmp / "empty").touch()
        self.assertTrue(disk.forget_file(self.tmp / "empty"))

    def test_python_keeps_nothing_of_it_either(self):
        path = self.tmp / "small"
        path.write_bytes(b"old" * 1000)
        with open(path, "rb") as f:
            self.assertEqual(f.read(3), b"old")
            path.write_bytes(b"new" * 1000)
            f.seek(0)
            self.assertEqual(f.read(3), b"old", "Python has kept it, or this proves nothing")
            disk.forget(f)
            self.assertEqual(f.read(3), b"new")

    def test_what_cannot_be_told_is_not_proven(self):
        for broken in ({"in_memory": lambda fd, forget=False: 1}, {"_system": object}):
            with patch.multiple(disk, TRIES=2, **broken):
                done = check.make_backup(self.root, self.place)
                self.assertFalse(done["from_disk"])
                self.assertFalse(bring.test_again(Path(done["backup"]))["from_disk"])
                to = self.tmp / "to"
                to.mkdir()
                self.assertFalse(bring.bring_back(Path(done["backup"]), to)["from_disk"])
                shutil.rmtree(to)
            rec = records.Records(self.tmp / "records.jsonl")
            self.assertFalse(rec.add(done)["from_disk"])
            os.unlink(done["backup"])

    def test_it_is_gone_from_memory_right_before_it_is_read(self):
        """Not only given up at some time: asked at the moment of the first look at the bytes."""
        real, seen = archive.check_seal, []

        def look(raw):
            seen.append(disk.in_memory(raw.fileno()))
            return real(raw)
        done = check.make_backup(self.root, self.place)
        if not done["from_disk"]:
            self.skipTest("this place is in memory only, or cannot tell")
        with patch.object(archive, "check_seal", look):
            bring.test_again(Path(done["backup"]))
            (self.tmp / "to").mkdir()
            self.assertTrue(bring.bring_back(Path(done["backup"]), self.tmp / "to")["from_disk"])
        self.assertEqual(seen, [0, 0])


class Room(Base):
    """What takes less room than its size comes back at full size, and that is said and counted."""

    def test_empty_stretches(self):
        with open(self.root / "disk.img", "wb") as f:
            f.write(os.urandom(10_000_000))
            f.truncate(50_000_000)
        done = check.make_backup(self.root, self.place)
        self.assertEqual((done["grows"]["empty"], done["grows"]["compressed"]), (1, 0))
        self.assertAlmostEqual(done["grows"]["bytes"], 40_000_000, delta=200_000)
        to = self.tmp / "to"
        to.mkdir()
        with patch.object(bring, "disk_free", return_value=30_000_000), self.assertRaises(check.AriadneError) as caught:
            bring.bring_back(Path(done["backup"]), to)
        self.assertEqual(caught.exception.code, "no_disk_space")
        self.assertIn("up to 5", caught.exception.message)
        back = bring.bring_back(Path(done["backup"]), to)
        self.assertGreaterEqual(os.stat(Path(back["folder"]) / "disk.img").st_blocks * 512, 49_900_000)

    @unittest.skipUnless(MAC, "macOS keeps files compressed")
    def test_compressed_by_macos(self):
        text, path = b"the same words again\n" * 2900, self.root / "plain.txt"
        path.touch()        # written as macOS does it: the content lies in an attribute, and a mark says so
        meta._set_xattr(str(path), "com.apple.decmpfs", b"fpmc" + struct.pack("<IQ", 3, len(text)) + zlib.compress(text))
        os.lchflags(path, meta.COMPRESSED_FLAG)
        self.assertEqual(path.read_bytes(), text)
        grows = check.make_backup(self.root, self.place)["grows"]
        self.assertEqual((grows["empty"], grows["compressed"]), (0, 1))
        self.assertGreater(grows["bytes"], 50_000)

    @unittest.skipUnless(MAC, "macOS keeps files compressed")
    def test_many_small_ones_add_up(self):
        """Each takes no block of its own now and a whole one afterwards. The same number as the disk says when they are back."""
        text = b"the same words again\n" * 138       # 2.9 KB
        for n in range(300):
            path = self.root / ("%d.txt" % n)
            path.touch()
            meta._set_xattr(str(path), "com.apple.decmpfs", b"fpmc" + struct.pack("<IQ", 3, len(text)) + zlib.compress(text))
            os.lchflags(path, meta.COMPRESSED_FLAG)
        done, to = check.make_backup(self.root, self.place), self.tmp / "to"
        to.mkdir()
        blocks = lambda top: sum(os.lstat(p).st_blocks * 512 for p in Path(top).glob("*.txt") if p.name != "novel.txt")
        before = blocks(self.root)
        after = blocks(bring.bring_back(Path(done["backup"]), to)["folder"])
        self.assertEqual((done["grows"]["compressed"], done["grows"]["bytes"]), (300, after - before))
        self.assertGreaterEqual(after - before, 300 * 4096)

    def test_an_ordinary_folder_says_nothing(self):
        self.assertEqual(check.make_backup(self.root, self.place)["grows"]["bytes"], 0)

    def test_a_stick_needs_room_for_the_backup_only(self):
        plan = check.plan(self.root, self.place)
        self.assertLess(plan["backup_needs"], sum(r["need"] for r in plan["rooms"]) * .6)
        self.assertGreater(plan["backup_needs"], os.stat(check.make_backup(self.root, self.place)["backup"]).st_size)


@unittest.skipUnless(MAC, "disk images are part of macOS")
class BadDisk(Base):
    """A disk image whose stored bytes are changed. The old way, from memory, is tried too: it has to be fooled, or this proves nothing."""

    def setUp(self):
        super().setUp()
        (self.root / "large.bin").write_bytes(os.urandom(3_000_000))

    def with_disk(self, kind):
        image, mount = self.tmp / (kind + ".dmg"), self.tmp / kind.replace("+", "")
        subprocess.run(["/usr/bin/hdiutil", "create", "-quiet", "-size", "60m", "-fs", kind, "-volname", "BAD", str(image)], check=True)
        subprocess.run(["/usr/bin/hdiutil", "attach", "-quiet", "-nobrowse", "-mountpoint", str(mount), str(image)], check=True)
        self.addCleanup(lambda: subprocess.run(["/usr/bin/hdiutil", "detach", "-quiet", "-force", str(mount)], check=False))
        return image, mount

    def spoil(self, image, path, at=1_000_000):
        """One bit of the file is changed where the disk keeps it. The file itself is not touched."""
        with open(path, "rb") as f:
            check.full_sync(f.fileno())
            f.seek(at)
            piece = f.read(64)
        with open(image, "r+b") as f:
            at = f.read().find(piece)
            self.assertGreater(at, 0)
            f.seek(at)
            f.write(bytes([piece[0] ^ 1]))

    def test_a_backup_that_the_disk_did_not_keep(self):
        for kind in ("APFS", "ExFAT"):
            image, mount = self.with_disk(kind)

            def lost(step, image=image, mount=mount):
                if step == "testing":
                    self.spoil(image, next(mount.glob(".ariadne-not-tested-*")))
            with self.subTest(kind):
                with patch.object(disk, "forget", lambda raw: True):
                    old = check.make_backup(self.root, mount, told=lost)
                self.assertTrue(old["from_disk"], "from memory it looks fine")
                os.unlink(old["backup"])
                with self.assertRaises(check.AriadneError) as caught:
                    check.make_backup(self.root, mount, told=lost)
                self.assertTrue(caught.exception.detail["failed_test"])
                self.assertIn("The disk does not hold what was written to it", caught.exception.message)
                self.assertEqual(list(mount.glob("*.zip")) + list(mount.glob(".ariadne*")), [])

    def test_a_disk_that_holds_no_large_file(self):
        """FAT32 for real: such a file cannot be made there. It is said before anything is packed."""
        image, mount = self.tmp / "fat", self.tmp / "STICK"
        subprocess.run(["/usr/bin/hdiutil", "create", "-quiet", "-type", "SPARSE", "-size", "8g", "-fs", "MS-DOS FAT32",
                        "-volname", "STICK", str(image)], check=True)
        subprocess.run(["/usr/bin/hdiutil", "attach", "-quiet", "-nobrowse", "-mountpoint", str(mount), str(image) + ".sparseimage"], check=True)
        self.addCleanup(lambda: subprocess.run(["/usr/bin/hdiutil", "detach", "-quiet", "-force", str(mount)], check=False))
        self.assertEqual(disk.largest_file(mount), 2 ** 32 - 1)
        self.assertGreater(disk.largest_file(self.place), 2 ** 50)
        with open(mount / "x", "wb") as f, self.assertRaises(OSError) as caught:
            os.pwrite(f.fileno(), b"x", 2 ** 32)
        self.assertEqual(caught.exception.errno, errno.EFBIG)
        os.unlink(mount / "x")
        self.assertEqual(check.plan(self.root, mount)["file_limit"], "")
        with patch.object(archive, "room", lambda m, block=0: (4_400_000_000, 1000)):
            plan = check.plan(self.root, mount)
            self.assertFalse(plan["enough"])
            for word in ("4.3 GB", "4.4 GB", "ExFAT"):
                self.assertIn(word, plan["file_limit"])
            self.assertEqual(check.plan(self.root, self.place)["file_limit"], "")
            steps = []
            with self.assertRaises(check.AriadneError) as stop:
                check.make_backup(self.root, mount, told=steps.append)
        self.assertEqual((stop.exception.code, stop.exception.message), ("file_limit", plan["file_limit"]))
        self.assertNotIn("packing", steps)
        self.assertTrue(os.path.exists(check.make_backup(self.root, mount)["backup"]))      # a small one fits

    def test_a_disk_pulled_out_in_the_middle(self):
        for step in ("packing", "testing"):
            for which in ("place", "trial"):
                image, mount = self.with_disk("APFS")
                tool = ["/usr/bin/hdiutil", "detach", "-quiet", "-force", str(mount)]
                pull = lambda at, step=step, tool=tool: at == step and subprocess.run(tool, check=True)
                with self.subTest(step=step, which=which), self.assertRaises(check.AriadneError) as caught:
                    check.make_backup(self.root, *((mount, self.place) if which == "place" else (self.place, mount)), told=pull)
                self.assertEqual((caught.exception.code, caught.exception.message),
                                 ("disk_gone", "The disk \u201cAPFS\u201d was disconnected. Connect it again, then try again."))
                self.assertEqual(list(self.place.iterdir()), [])
                os.unlink(image)
        back = check.make_backup(self.root, self.place)["backup"]
        with patch.object(bring, "restore", side_effect=OSError(errno.EIO, "x")), self.assertRaises(OSError):
            bring.bring_back(Path(back), self.tmp)      # every disk is there: the error stays what it is

    def test_later_on(self):
        """Test again and bring back, when all of the backup is still in memory."""
        for kind in ("APFS", "ExFAT"):
            image, mount = self.with_disk(kind)
            to = self.tmp / ("to " + kind)
            to.mkdir()
            for call in (bring.test_again, lambda path, to=to: bring.bring_back(path, to)):
                backup = Path(check.make_backup(self.root, mount)["backup"])
                backup.read_bytes()
                self.spoil(image, backup)
                with self.subTest(kind):
                    with patch.object(disk, "forget", lambda raw: True):
                        call(backup)
                    there = len(list(to.iterdir()))
                    with self.assertRaises(check.AriadneError) as caught:
                        call(backup)
                    self.assertEqual((caught.exception.code, len(list(to.iterdir()))), ("archive_bad", there))
                os.unlink(backup)

    def test_the_whole_way_with_a_disk_for_windows(self):
        """There and back: the folder lies on it, the backup does, or the test should run there. Nothing of Ariadne's own stays."""
        for kind in ("ExFAT", "MS-DOS FAT32", "HFS+"):
            with self.subTest(kind):
                _, mount = self.with_disk(kind)
                was = {p.name for p in mount.iterdir()}
                folder, to = mount / "Trip", self.tmp / ("to " + kind)
                (folder / "days").mkdir(parents=True)
                (folder / "days/one.txt").write_text("sun")
                meta._set_xattr(str(folder / "days/one.txt"), "com.apple.metadata:_kMDItemUserTags", b"red")
                to.mkdir()
                before = tree_state(folder)
                told, = check.look(folder)["manifest"]["partly"]
                self.assertRegex(told["text"], "back to your Mac, but not to .*that disk cannot hold")
                self.assertEqual(check.plan(folder, self.place)["partly"], [told])
                done = check.make_backup(folder, self.place)
                self.assertEqual((done["partly"], check.still(done)["partly"]), ([told], [told]))
                self.assertEqual(tree_state(folder), before)
                back = Path(bring.bring_back(Path(done["backup"]), to)["folder"])
                self.assertEqual(((back / "days/one.txt").read_text(), meta._get_xattr(str(back / "days/one.txt"), "com.apple.metadata:_kMDItemUserTags")),
                                 ("sun", b"red"))
                self.assertEqual(scan_tree(back)["partly"], [])
                away = Path(check.make_backup(back, mount)["backup"])       # a disk like this does for the backup itself
                self.assertEqual(bring.test_again(away)["name"], "Trip")
                for work in (lambda: bring.bring_back(away, mount),
                             lambda: bring.bring_back(Path(done["backup"]), mount, "Trip 2"), lambda: bring.test_again(away, mount),
                             lambda: check.plan(back, self.place, mount), lambda: check.make_backup(back, self.place, mount)):
                    with self.assertRaises(check.AriadneError) as caught:
                        work()
                    self.assertEqual(caught.exception.code, "trial_disk")
                    self.assertIn("the newer Mac format, APFS", caught.exception.message)
                self.assertEqual({p.name for p in mount.iterdir() if not p.name.startswith("._")} - was, {"Trip", away.name})
                self.assertEqual([p.name for p in mount.iterdir() if "ariadne" in p.name], [])

    def test_a_file_that_goes_together_with_another(self):
        """As `._name` does on such a disk, here on any."""
        folder = self.tmp / "own"
        folder.mkdir()
        for n in range(5):
            (folder / str(n)).write_text("x")
        real, asked = shutil.rmtree, []

        def meets(path):
            asked.append(path)
            if len(asked) < 4:
                os.unlink(folder / str(len(asked)))
                raise FileNotFoundError(errno.ENOENT, "gone already")
            real(path)
        with patch.object(check.shutil, "rmtree", meets):
            check._clear_folder(folder)
        self.assertEqual((len(asked), folder.exists()), (4, False))
        folder.mkdir()
        with patch.object(check.shutil, "rmtree", side_effect=FileNotFoundError), self.assertRaises(OSError):
            check._clear_folder(folder)

    def test_a_disk_that_cannot_be_asked(self):
        with patch.object(disk, "kind", return_value="smbfs"):
            self.assertIn("maybe not to", scan_tree(self.root)["partly"][0]["text"])
        self.assertEqual(disk.kind(self.root), "apfs" if meta.MAC else "")
        self.assertEqual(disk.kind(self.root / "gone"), "")

    def test_a_resource_fork_that_the_disk_did_not_keep(self):
        fork = os.urandom(50_000)
        meta._set_xattr(str(self.root / "large.bin"), "com.apple.ResourceFork", fork)
        backup, real = Path(check.make_backup(self.root, self.place)["backup"]), disk.forget_extra
        image, mount = self.with_disk("APFS")

        def lost(path, size):
            if path.name == "large.bin":
                self.spoil(image, path / "..namedfork/rsrc", 1000)
            return real(path, size)

        def fooled(path, size):
            lost(path, size)
            return True
        with patch.object(disk, "forget_extra", lost), self.assertRaises(check.AriadneError) as caught:
            bring.bring_back(backup, mount)
        self.assertEqual(caught.exception.code, "metadata_mismatch")
        with patch.object(disk, "forget_extra", fooled), patch.object(disk, "forget_file", lambda path: True):
            self.assertTrue(bring.bring_back(backup, mount)["from_disk"], "from memory it looks fine")

    def test_a_large_attribute_is_not_said_to_be_from_the_disk(self):
        """APFS keeps it as a content that no program can take out of memory."""
        for size, proven in ((3000, True), (50_000, False)):
            meta._set_xattr(str(self.root / "large.bin"), "org.example.note", os.urandom(size))
            to = self.tmp / ("to %d" % size)
            to.mkdir()
            self.assertEqual(bring.bring_back(Path(check.make_backup(self.root, self.place)["backup"]), to)["from_disk"], proven)

    def test_a_copy_that_the_disk_did_not_keep(self):
        image, mount = self.with_disk("APFS")
        backup, real = Path(check.make_backup(self.root, self.place)["backup"]), disk.forget_file

        def lost(path):
            if path.name == "large.bin":
                self.spoil(image, path)
            return real(path)
        with patch.object(disk, "forget_file", lost), self.assertRaises(check.AriadneError) as caught:
            bring.bring_back(backup, mount)
        self.assertEqual(caught.exception.code, "metadata_mismatch")
        self.assertEqual([p.name for p in mount.iterdir() if p.name[0] != "." or p.name.startswith(".ariadne")], [])


if __name__ == "__main__":
    unittest.main()
