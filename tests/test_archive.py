"""The archive itself: everything a folder can carry comes back, damage is always found, and
other tools can open it. Folders are made here; nothing of the person running it is read."""

import errno
import json
import os
import random
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from ariadne import appledouble, archive, meta
from ariadne.common import AriadneError
from ariadne.scan import manifest_digest, scan_tree
from tests import helpers
from tests.helpers import pack, unpack_and_check

MAC = sys.platform == "darwin"
TAGS = "com.apple.metadata:_kMDItemUserTags"
QUARANTINE = "com.apple.quarantine"


def run(*args):
    return subprocess.run([str(a) for a in args], check=True, capture_output=True, text=True).stdout


def make_folder(root: Path) -> None:
    """One of everything an ordinary account can make on this system."""
    (root / "notes" / "empty").mkdir(parents=True)
    (root / ".git" / "refs").mkdir(parents=True)
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (root / "letter.txt").write_text("Dear Grandma, two bay leaves.\n" * 200)
    (root / "photo.raw").write_bytes(random.Random(5).randbytes(70000))
    (root / "nothing.txt").write_bytes(b"")
    os.link(root / "letter.txt", root / "notes" / "same letter.txt")
    os.symlink("../letter.txt", root / "notes" / "inside")
    os.symlink("/etc/hosts", root / "outside")
    os.symlink("not-there", root / "broken")
    (root / "photo.raw").chmod(0o640)
    try:
        meta._set_xattr(str(root / "photo.raw"), "user.note", b"\0binary\xff")
        meta._set_xattr(str(root / "notes"), "user.empty", b"")
    except OSError:
        pass    # this disk holds no attributes
    if MAC:
        meta._set_xattr(str(root / "letter.txt"), TAGS, b"bplist00\xa1\x01VRed\n6")
        meta._set_xattr(str(root), TAGS, b"bplist00")
        meta._set_xattr(str(root / "photo.raw"), QUARANTINE, b"0083;65000000;Safari;ABC")
        meta._set_xattr(str(root / "photo.raw"), "com.apple.FinderInfo", b"8BPS8BIM" + b"\0" * 24)
        (root / "photo.raw" / "..namedfork" / "rsrc").write_bytes(b"fork" * 3000)
        run("/bin/chmod", "+a", "everyone deny delete", root / "photo.raw")
        run("/bin/chmod", "+a", "staff allow list,add_file,file_inherit", root / "notes")
        os.lchflags(root / "nothing.txt", stat.UF_HIDDEN)
        (root / "locked.txt").write_text("keep me")
        os.lchflags(root / "locked.txt", stat.UF_IMMUTABLE)
    (root / "notes" / "empty").chmod(0o555)
    for name, when in (("photo.raw", 1500000000123456789), ("notes/empty", 1400000000000000001)):
        os.utime(root / name, ns=(when, when))


class Archive(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ariadne-archive-"))
        self.addCleanup(self.clear)
        self.root = self.tmp / "My Work"
        make_folder(self.root)
        self.manifest = scan_tree(self.root)
        self.zip = self.tmp / "backup.zip"
        pack(self.root, self.manifest, self.zip)

    def clear(self):
        meta.unlock(self.tmp)
        shutil.rmtree(self.tmp)

    def unpack(self, manifest=None, path=None, name="out"):
        return unpack_and_check(path or self.zip, manifest or self.manifest, self.tmp / name)

    def assertStopped(self, codes, **kw):
        with self.assertRaises(AriadneError) as cm:
            self.unpack(**kw)
        self.assertIn(cm.exception.code, codes)

    def test_everything_comes_back(self):
        self.unpack()
        out = self.tmp / "out"
        self.assertEqual(archive.differences(self.manifest, scan_tree(out)), [])
        self.assertTrue((out / "notes" / "empty").is_dir())
        self.assertEqual(os.stat(out / "letter.txt").st_ino, os.stat(out / "notes" / "same letter.txt").st_ino)
        self.assertEqual(os.readlink(out / "outside"), "/etc/hosts")
        if MAC:     # asked with the system's own tools, not with the code under test
            self.assertEqual(run("/usr/bin/xattr", "-px", TAGS, out / "letter.txt"),
                             run("/usr/bin/xattr", "-px", TAGS, self.root / "letter.txt"))
            self.assertIn("Safari", run("/usr/bin/xattr", "-p", QUARANTINE, out / "photo.raw"))
            self.assertIn("deny delete", run("/bin/ls", "-le", out / "photo.raw"))
            self.assertIn("uchg", run("/bin/ls", "-lO", out / "locked.txt"))
            self.assertEqual((out / "photo.raw" / "..namedfork" / "rsrc").read_bytes(), b"fork" * 3000)
            self.assertEqual(os.stat(out / "photo.raw").st_birthtime, os.stat(self.root / "photo.raw").st_birthtime)

    def test_the_folder_is_only_read(self):
        self.assertEqual(manifest_digest(scan_tree(self.root)), manifest_digest(self.manifest))

    def test_a_link_that_leaves_is_named(self):
        self.assertEqual(self.manifest["notes"], [{"path": "outside", "note": "link_outside"}])

    def test_each_kind_of_loss_fails_the_proof(self):
        """Every step of putting things back is left out once; the comparison must notice each."""
        steps = ["_set_mode"]
        if any("extra" in r for r in self.manifest["files"]):
            steps.append("_set_xattr")
        if MAC:
            steps += ["_set_acl", "_set_created"]
        for step in steps:
            with patch.object(meta, step, lambda *a: None):
                self.assertStopped({"metadata_mismatch"}, name="without" + step)
        for name in ["utime"] + (["lchflags"] if MAC else []):
            with patch.object(meta.os, name, lambda *a, **k: None):
                self.assertStopped({"metadata_mismatch"}, name="without-" + name)
        with patch.object(archive.os, "link", shutil.copy2):
            self.assertStopped({"metadata_mismatch"}, name="without-link")

    def test_random_damage_is_always_found(self):
        """Turn one bit anywhere in the file: it is refused, or everything still comes back exactly."""
        rng, raw = random.Random(20261222), self.zip.read_bytes()
        bad, refused = self.tmp / "bad.zip", 0
        for n in range(200):
            damaged = bytearray(raw)
            damaged[rng.randrange(len(raw))] ^= 1 << rng.randrange(8)
            bad.write_bytes(damaged)
            out = self.tmp / ("d%d" % n)
            try:
                unpack_and_check(bad, self.manifest, out)
                self.assertEqual(archive.differences(self.manifest, scan_tree(out)), [])
            except AriadneError:
                refused += 1
            meta.unlock(out)
            shutil.rmtree(out)
        self.assertGreater(refused, 150)

    def test_damage_to_the_index_is_damage_too(self):
        """Turn every bit in the part of a zip that says where things are, and make every number in it as large as it can be.
        None of it may look like an error of the disk."""
        small = self.tmp / "small"
        small.mkdir()
        (small / "a.txt").write_text("a")
        manifest = scan_tree(small)
        pack(small, manifest, self.tmp / "small.zip")
        raw = (self.tmp / "small.zip").read_bytes()
        at = zipfile.ZipFile(self.tmp / "small.zip").start_dir
        changed = [raw[:n] + bytes([raw[n] ^ 1 << bit]) + raw[n + 1:] for n in range(at, len(raw)) for bit in range(8)]
        changed += [raw[:n] + fill * size + raw[n + size:] for n in range(at, len(raw) - 8) for size in (4, 8) for fill in (b"\xff", b"\x7f")]
        changed += [raw[:n] for n in range(0, len(raw), 7)]
        for n, damaged in enumerate(changed):
            (self.tmp / "bad.zip").write_bytes(damaged)
            out = self.tmp / "out"
            try:
                unpack_and_check(self.tmp / "bad.zip", manifest, out)
                self.assertEqual(archive.differences(manifest, scan_tree(out)), [])
            except AriadneError as exc:
                self.assertIn(exc.code, {"archive_bad", "manifest_mismatch", "digest_mismatch", "metadata_mismatch"}, n)
            shutil.rmtree(out)

    def test_a_disk_that_fails_is_not_called_damage(self):
        for number in (errno.ENOSPC, errno.EIO, errno.ENXIO):
            for where in ((archive.os, "fsync"), (helpers, "open_regular")):
                broken = OSError(number, "x")
                real = helpers.open_regular

                def opened(path, broken=broken, real=real):
                    file = real(path)
                    raw = MagicMock(wraps=file)
                    raw.__enter__.return_value = raw
                    raw.__exit__.side_effect = lambda *_: file.close()
                    raw.read.side_effect = broken
                    return raw
                with patch.object(*where, side_effect=opened if where[1] == "open_regular" else broken), self.assertRaises(OSError) as failed:
                    self.unpack(name="d%d %s" % (number, where[1]))
                self.assertEqual(failed.exception.errno, number)

    def rebuilt(self, change):
        """The same archive with its entries passed through change(info, data) -> data or None."""
        path = self.tmp / "changed.zip"
        with zipfile.ZipFile(self.zip) as old, zipfile.ZipFile(path, "w") as new:
            for info in old.infolist():
                data = change(info, old.read(info.filename))
                if data is not None:
                    new.writestr(info, data)
        return path

    def test_a_missing_or_swapped_entry_is_found(self):
        def lose(info, data):
            return None if info.filename.endswith("empty/") else data

        def swap(info, data):
            return b"x" + data[1:] if info.filename.endswith("letter.txt") and "__" not in info.filename else data

        def link_to_file(info, data):
            if info.filename.endswith("broken"):
                info.external_attr = (stat.S_IFREG | 0o644) << 16
            return data

        def other_list(info, data):
            return data.replace(b"ariadne-2", b"ariadne-9") if info.filename == archive.MANIFEST_NAME else data
        def other_packing(info, data):
            info.compress_type = zipfile.ZIP_BZIP2
            return data
        for n, (change, code) in enumerate(((other_packing, "archive_bad"), (lose, "manifest_mismatch"),
                                            (swap, "digest_mismatch"), (link_to_file, "archive_bad"),
                                            (other_list, "manifest_mismatch"))):
            self.assertStopped({code}, path=self.rebuilt(change), name="c%d" % n)

    def test_a_list_that_leads_outside_is_refused(self):
        for n, rel in enumerate(("../x", "/x", "a/../../x", "notes/inside/x", "a\\x", "")):
            bad = json.loads(json.dumps(self.manifest))
            bad["files"][0]["path"] = rel
            self.assertStopped({"archive_bad"}, manifest=bad, name="p%d" % n)
        self.assertFalse((self.tmp / "x").exists())

    def test_a_file_that_changes_while_it_is_packed(self):
        (self.root / "letter.txt").write_text("other")
        with self.assertRaises(AriadneError) as cm:
            pack(self.root, self.manifest, self.tmp / "late.zip")
        self.assertEqual(cm.exception.code, "changed_during_archive")

    def test_plain_python_zipfile_reads_it(self):
        with zipfile.ZipFile(self.zip) as zf:
            self.assertIsNone(zf.testzip())
            self.assertEqual(zf.read("My Work/letter.txt"), (self.root / "letter.txt").read_bytes())
            self.assertEqual(zf.read("My Work/notes/same letter.txt"), (self.root / "letter.txt").read_bytes())
            listed = json.loads(zf.read(archive.MANIFEST_NAME))
        self.assertEqual(listed["files"], self.manifest["files"])

    @unittest.skipUnless(MAC, "ditto is part of macOS")
    def test_macos_opens_it_without_ariadne(self):
        run("/usr/bin/ditto", "-x", "-k", self.zip, self.tmp / "plain")
        out = self.tmp / "plain" / "My Work"
        self.assertEqual((out / "letter.txt").read_bytes(), (self.root / "letter.txt").read_bytes())
        self.assertEqual(run("/usr/bin/xattr", "-px", TAGS, out / "letter.txt"),
                         run("/usr/bin/xattr", "-px", TAGS, self.root / "letter.txt"))
        self.assertEqual((out / "photo.raw" / "..namedfork" / "rsrc").read_bytes(), b"fork" * 3000)
        self.assertIn("deny delete", run("/bin/ls", "-le", out / "photo.raw"))
        self.assertEqual(os.readlink(out / "notes" / "inside"), "../letter.txt")
        self.assertTrue((out / "notes" / "empty").is_dir())


    @unittest.skipUnless(MAC, "ditto is part of macOS")
    def test_dates_are_right_in_other_tools(self):
        """Summer and winter, packed in one time zone and opened in another."""
        root = self.tmp / "dates"
        root.mkdir()
        times = {"summer": 1500000001, "winter": 1484500001, "old": 946684801}
        for name, when in times.items():
            (root / name).write_text(name)
            os.utime(root / name, (when, when))
        for n, (packed, opened) in enumerate((("America/Los_Angeles", "America/Los_Angeles"),
                                              ("America/Los_Angeles", "Asia/Shanghai"),
                                              ("Asia/Shanghai", "Europe/London"))):
            with patch.dict(os.environ, TZ=packed):
                time.tzset()
                pack(root, scan_tree(root), self.tmp / ("%d.zip" % n))
            for tool in (["/usr/bin/ditto", "-x", "-k"], ["/usr/bin/unzip", "-q"]):
                out = self.tmp / ("%d-%s" % (n, tool[0][9:]))
                where = [str(out)] if "ditto" in tool[0] else ["-d", str(out)]
                subprocess.run(tool + [str(self.tmp / ("%d.zip" % n))] + where, check=True, env=dict(os.environ, TZ=opened))
                self.assertEqual({p.name: int(p.stat().st_mtime) for p in (out / "dates").iterdir()}, times, (packed, opened, tool))
        time.tzset()


class SideFile(unittest.TestCase):
    VALUES = {"com.apple.FinderInfo": b"8BPS8BIM" + b"\0" * 24, "com.apple.ResourceFork": b"fork" * 9,
              QUARANTINE: b"0083;1;Safari;", "user.x": b"", "user.long-name": bytes(range(256))}

    def test_round_trip(self):
        for keys in ([], ["user.x"], [QUARANTINE], list(self.VALUES)):
            part = {k: self.VALUES[k] for k in keys}
            self.assertEqual(appledouble.unpack(appledouble.pack(part)), part)

    def test_any_cut_is_an_error(self):
        raw = appledouble.pack(self.VALUES)
        for end in range(len(raw)):
            with self.assertRaises(ValueError):
                appledouble.unpack(raw[:end])


if __name__ == "__main__":
    unittest.main()
