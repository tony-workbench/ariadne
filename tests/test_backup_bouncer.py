"""Cases from Backup Bouncer, a test suite for Mac backup tools, rewritten for this archive.

Copyright 2007 by Nathaniel Gray. The licence is in tests/BACKUP-BOUNCER-LICENSE.txt, the
original at https://github.com/n8gray/Backup-Bouncer. It has 15 active cases:

  11 are used here and must come back: 05 times, 10 links, 20 hard links, 30 resource forks,
     40 Finder flags, 45 Finder locks, 50 creation date, 60 BSD flags, 70 extended attributes,
     80 access lists, 99 combinations (without its change of owner)
   2 are used here and must be refused with a reason: 00 (its sticky file) and 90 pipe
   2 need an administrator password and are not used: 15 owner of links, 95 devices

Its Finder flags are written straight into the attribute that holds them, not with SetFile.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ariadne import check, meta
from ariadne.scan import scan_tree
from tests.helpers import pack, unpack_and_check


def sh(*args):
    return subprocess.run([str(a) for a in args], check=True, capture_output=True, text=True).stdout


def finder(path, flags, type_and_creator=b"\0" * 8):
    meta._set_xattr(str(path), "com.apple.FinderInfo", type_and_creator + flags.to_bytes(2, "big") + b"\0" * 22)


@unittest.skipUnless(sys.platform == "darwin", "these cases are about macOS")
class BackupBouncer(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ariadne-bouncer-"))
        self.addCleanup(lambda: (meta.unlock(self.tmp), shutil.rmtree(self.tmp)))
        self.a, self.b = self.tmp / "a", self.tmp / "b"
        self.a.mkdir()

    def copy(self):
        manifest = scan_tree(self.a)
        pack(self.a, manifest, self.tmp / "t.zip")
        unpack_and_check(self.tmp / "t.zip", manifest, self.b)

    def same(self, names, *command):
        """Ask one of the system's own tools about both copies."""
        for n in names:
            old, new = (sh(*command, root / n).replace(str(root), "") for root in (self.a, self.b))
            self.assertEqual(old, new, (n, command))

    def refused(self, code):
        self.assertEqual([r["code"] for r in check.look(self.a)["refused"]], [code])

    def test_00_basic_permissions(self):
        (self.a / "owned-by-me").touch()
        os.chmod(self.a / "owned-by-me", 0o1777)
        self.refused("special_mode")

    def test_05_timestamps(self):
        (self.a / "some-file").touch()
        (self.a / "some-dir").mkdir()
        os.link(self.a / "some-file", self.a / "some-hardlink")
        names = ("some-file", "some-dir", "some-hardlink")
        for n in names:
            sh("touch", "-m", "-t", "201001010101", self.a / n)
        self.copy()
        self.same(names, "stat", "-f", "%m")

    def test_10_symlinks(self):
        (self.a / "some-file").write_text("testing 1 2 3\n")
        links = {"symlink1": "./some-file", "symlink2": "./some-file", "symlink3": "./symlink1",
                 "broken_symlink": "./bogus_file", "link2broken_symlink": "./broken_symlink"}
        for n, to in links.items():
            os.symlink(to, self.a / n)
        self.copy()
        self.assertEqual({n: os.readlink(self.b / n) for n in links}, links)
        self.assertEqual((self.b / "symlink3").read_text(), "testing 1 2 3\n")

    def test_20_hardlinks(self):
        (self.a / "some-file").write_text("testing 1 2 3\n")
        for n, to in (("link1", "some-file"), ("link2", "some-file"), ("link3", "link1")):
            os.link(self.a / to, self.a / n)
        self.copy()
        self.assertEqual(len({os.stat(self.b / n).st_ino for n in ("some-file", "link1", "link2", "link3")}), 1)

    def test_30_resource_forks(self):
        (self.a / "some-file").write_text("testing 1 2 3\n")
        (self.a / "some-file/..namedfork/rsrc").write_text("Hello world\n")
        (self.a / "hl-rfork1").write_text("resource forks + hardlinks\n")
        os.link(self.a / "hl-rfork1", self.a / "hl-rfork2")
        (self.a / "hl-rfork1/..namedfork/rsrc").write_text("Let's see what happens...\n")
        self.copy()
        self.assertEqual((self.b / "some-file/..namedfork/rsrc").read_text(), "Hello world\n")
        self.assertEqual((self.b / "hl-rfork2/..namedfork/rsrc").read_text(), "Let's see what happens...\n")
        self.assertEqual(os.stat(self.b / "hl-rfork1").st_ino, os.stat(self.b / "hl-rfork2").st_ino)

    def test_40_finder_flags(self):
        for n in ("type-and-creator", "hidden-extension.txt", "system-file", "mucho-flags-file"):
            (self.a / n).touch()
        for n in ("bundle-dir", "invisible-dir", "mucho-flags-dir"):
            (self.a / n).mkdir()
        (self.a / "bundle-dir/stuff").touch()
        finder(self.a / "type-and-creator", 0, b"TEXTMSWD")
        for n, flags in (("bundle-dir", 0x2000), ("invisible-dir", 0x4000), ("hidden-extension.txt", 0x0010),
                         ("system-file", 0x1000), ("mucho-flags-file", 0xFDCE), ("mucho-flags-dir", 0x5DCE)):
            finder(self.a / n, flags)
        self.copy()
        self.same([p.name for p in self.a.iterdir()], "xattr", "-lx")

    def test_45_finder_locks(self):
        (self.a / "locked-file").touch()
        sh("chflags", "uchg", self.a / "locked-file")
        self.copy()
        self.assertIn("uchg", sh("ls", "-lO", self.b / "locked-file"))

    def test_50_creation_date(self):
        (self.a / "creation-date-test").touch()
        os.utime(self.a / "creation-date-test", (946600000, 946600000))      # moves the creation date back as well
        os.utime(self.a / "creation-date-test", (971000000, 971000000))
        self.copy()
        self.same(["creation-date-test"], "stat", "-f", "%B %m")
        self.assertEqual(sh("stat", "-f", "%B", self.b / "creation-date-test").strip(), "946600000")

    def test_60_bsd_flags(self):
        (self.a / "dir-with-flags").mkdir()
        (self.a / "file-with-flags").touch()
        for n in ("dir-with-flags", "file-with-flags"):
            sh("chflags", "uappnd,uchg,nodump,opaque", self.a / n)
        self.copy()
        self.same(["dir-with-flags", "file-with-flags"], "stat", "-f", "%f")
        self.assertIn("uappnd", sh("ls", "-lO", self.b / "file-with-flags"))

    def test_70_extended_attributes(self):
        (self.a / "xattr-test").touch()
        (self.a / "dir-with-xattrs").mkdir()
        os.symlink("./xattr-test", self.a / "symlink-with-xattrs")
        for n, name, value in (("xattr-test", "message", "hello world"), ("xattr-test", "this.that", "the other"),
                               ("dir-with-xattrs", "mamma.mia", "How about a nice pizza pie?"),
                               ("symlink-with-xattrs", "good.grief", "yes, you can put these on symlinks too")):
            sh("xattr", "-s", "-w", name, value, self.a / n)
        self.copy()
        self.same(["xattr-test", "dir-with-xattrs", "symlink-with-xattrs"], "xattr", "-s", "-l")

    def test_80_access_control_lists(self):
        (self.a / "acl-test").touch()
        (self.a / "acl-test-dir").mkdir()
        for n in ("acl-test", "acl-test-dir"):
            for rule in ("www allow read", "nobody allow read"):
                sh("chmod", "+a", rule, self.a / n)
        self.copy()
        for n in ("acl-test", "acl-test-dir"):
            old, new = (sh("ls", "-lde", root / n).splitlines()[1:] for root in (self.a, self.b))
            self.assertEqual((old, len(old)), (new, 2))

    def test_90_fifo(self):
        os.mkfifo(self.a / "some-fifo")
        self.refused("special")

    def test_99_combinations(self):
        (self.a / "xattr-with-rfork").touch()
        (self.a / "xattr-with-rfork/..namedfork/rsrc").write_text("I love pancakes so much\n")
        sh("xattr", "-w", "fairy.tale", "My friend Goldilocks", self.a / "xattr-with-rfork")
        many = self.a / "many-metadata"
        many.write_text("gotta boogie\n")
        for n in ("big.time", "big.time2", "big.time3"):
            sh("xattr", "-w", n, "so much larger than life", many)
        (many / "..namedfork/rsrc").write_text("Jack-knifed Juggernaut\n")
        many.chmod(0o604)
        finder(many, 0xFDCE)
        for rule in ("www allow read", "nobody allow read"):
            sh("chmod", "+a", rule, many)
        sh("chflags", "uappnd,nodump,uchg", many)
        self.copy()
        self.same(["xattr-with-rfork", "many-metadata"], "xattr", "-lx")
        self.same(["many-metadata"], "stat", "-f", "%g:%p:%f:%z")
        self.assertEqual((self.b / "many-metadata").read_text(), "gotta boogie\n")
        self.assertEqual(sh("ls", "-le", many).splitlines()[1:], sh("ls", "-le", self.b / "many-metadata").splitlines()[1:])


if __name__ == "__main__":
    unittest.main()
