"""Everything that macOS keeps for a file or folder, read from an original and from what came back.
The table in docs/decisions.md says of each what becomes of it, and has to be right about every one."""

import ctypes
import os
import plistlib
import re
import shutil
import struct
import subprocess
import threading
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from ariadne import bring, check, meta, versions
from ariadne.page import Desk
from ariadne.scan import scan_tree
from tests.helpers import LONG, on_disk
from tests.test_check import BUD, HERE, MAC, Base

HEADER = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk/usr/include/sys/attr.h")
CMN = ["NAME", "DEVID", "FSID", "OBJTYPE", "OBJTAG", "OBJID", "OBJPERMANENTID", "PAROBJID", "SCRIPT", "CRTIME", "MODTIME", "CHGTIME", "ACCTIME",
       "BKUPTIME", "FNDRINFO", "OWNERID", "GRPID", "ACCESSMASK", "FLAGS", "GEN_COUNT", "DOCUMENT_ID", "USERACCESS", "EXTENDED_SECURITY", "UUID",
       "GRPUUID", "FILEID", "PARENTID", "FULLPATH", "ADDEDTIME", "", "DATA_PROTECT_FLAGS"]
DIR = ["LINKCOUNT", "ENTRYCOUNT", "MOUNTSTATUS", "ALLOCSIZE", "IOBLOCKSIZE", "DATALENGTH"]
FILE = ["LINKCOUNT", "TOTALSIZE", "ALLOCSIZE", "IOBLOCKSIZE", "CLUMPSIZE", "DEVTYPE", "FILETYPE", "FORKCOUNT", "FORKLIST", "DATALENGTH", "DATAALLOCSIZE",
        "DATAEXTENTS", "RSRCLENGTH", "RSRCALLOCSIZE", "RSRCEXTENTS"]
CMNEXT = ["", "", "RELPATH", "PRIVATESIZE", "LINKID", "NOFIRMLINKPATH", "REALDEVID", "REALFSID", "CLONEID", "EXT_FLAGS", "RECURSIVE_GENCOUNT",
          "ATTRIBUTION_TAG", "CLONE_REFCNT"]
ALL = {kind + "_" + name: 1 << n for kind, names in (("CMN", CMN), ("DIR", DIR), ("FILE", FILE), ("CMNEXT", CMNEXT), ("FORK", ["TOTALSIZE", "ALLOCSIZE"]))
       for n, name in enumerate(names) if name}
NO_ATTRIBUTES = {"VALIDMASK", "SETMASK", "VOLSETMASK", "RETURNED_ATTRS", "ERROR", "RESERVED", "NAMEDATTRCOUNT", "NAMEDATTRLIST"}     # of the call itself


def read(path, name):
    """The bytes of one attribute, or the number of the error."""
    kind, _, rest = name.partition("_")
    extended = kind == "CMNEXT" or rest in ("GEN_COUNT", "DOCUMENT_ID")
    asked = [ALL[name] if kind == k or k == "FORK" and kind == "CMNEXT" else 0 for k in ("CMN", "VOL", "DIR", "FILE", "FORK")]
    buf = ctypes.create_string_buffer(8192)
    if meta._darwin_libc().getattrlist(os.fsencode(path), struct.pack("=HHIIIII", 5, 0, *asked), buf, 8192, 1 | (0x20 if extended else 0)):
        return ctypes.get_errno()
    return buf.raw[4:struct.unpack_from("=I", buf.raw)[0]]


def table():
    """name: the word that says what becomes of it."""
    text = (HERE / "docs/decisions.md").read_text().split("## What can differ when a folder is back")[1].split("\n## ")[0]
    out = {}
    for row in re.findall(r"^\| (.*?) \| .*? \| \*\*(.*?)\*\*", text, re.M):
        for name in re.findall(r"`([A-Z_]+)`", row[0]):
            assert name not in out, name
            out[name] = row[1]
    return out, text


class Differs(Base):
    @unittest.skipUnless(MAC, "ditto is part of macOS")
    def test_what_ditto_leaves_out(self):
        """The README names it: a file named like the side file of another, and what hangs on a link itself."""
        root, out = self.tmp / "notes", {}
        root.mkdir()
        (root / "a.txt").write_text("a")
        meta._set_xattr(str(root / "a.txt"), "com.example.mine", b"mine")
        (root / "._a.txt").write_text("foreign")
        os.symlink("a.txt", root / "link")
        os.utime(root / "link", (1e9, 1e9), follow_symlinks=False)
        meta._set_xattr(str(root / "link"), "com.example.mine", b"mine")
        backup = Path(check.make_backup(root, self.place, self.tmp)["backup"])
        for name, call in (("ditto", ["/usr/bin/ditto", "-x", "-k", str(backup), str(self.tmp / "ditto")]),
                           ("unzip", ["/usr/bin/unzip", "-q", str(backup), "-d", str(self.tmp / "unzip")])):
            out[name] = subprocess.run(call, capture_output=True, text=True, check=False).stderr
        back = Path(bring.bring_back(backup, self.tmp)["folder"])
        by_ditto, by_unzip = self.tmp / "ditto/notes", self.tmp / "unzip/notes"
        self.assertIn("File exists", out["ditto"])
        self.assertEqual([(p / "._a.txt").is_file() for p in (by_ditto, by_unzip, back)], [False, True, True])
        self.assertEqual([meta.list_xattrs(str(p / "a.txt")).count("com.example.mine") for p in (by_ditto, back)], [1, 1])
        self.assertEqual([meta.list_xattrs(str(p / "link")).count("com.example.mine") for p in (by_ditto, back)], [0, 1])
        self.assertEqual([os.lstat(p / "link").st_mtime == 1e9 for p in (by_ditto, back)], [False, True])

    def test_the_table_is_whole(self):
        told, text = table()
        self.assertEqual(set(told), set(ALL))
        if HEADER.exists():
            real = {(k + "_" + n): int(v, 16) for k, n, v in re.findall(r"^#define ATTR_(CMNEXT|CMN|FILE|DIR|FORK)_(\w+)\s+(0x[0-9a-fA-F]+)",
                                                                         HEADER.read_text(), re.M) if n not in NO_ATTRIBUTES}
            self.assertEqual(real, ALL, "macOS has a new one: try it and name it")
        page = (HERE / "ariadne/pages/folder.js").read_text()
        for where in (text, page.replace("\\u201c", '"').replace("\\u201d", '"'), (HERE / "README.md").read_text()):
            self.assertIn('"Date Added"', where)
            self.assertIn("Browse All Versions", where)
            self.assertNotRegex(where, r'"Date Added"[^.]{0,20}"last opened"')       # that one is kept

    @unittest.skipUnless(MAC, "about macOS")
    def test_each_one_for_real(self):
        root, film = self.root, self.root / "film"
        film.write_bytes(os.urandom(4_000_000))
        meta._set_xattr(str(film), "com.apple.ResourceFork", os.urandom(9000))
        subprocess.run(["/bin/chmod", "+a", "everyone allow read", str(film)], check=True)
        subprocess.run(["/bin/cp", "-c", str(film), str(root / "film copy")], check=True)
        with open(root / "hole", "wb") as f:
            f.write(b"x" * 1_000_000)
            f.truncate(50_000_000)
        text = b"same words " * 900
        (root / "small").touch()
        meta._set_xattr(str(root / "small"), "com.apple.decmpfs", b"fpmc" + struct.pack("<IQ", 3, len(text)) + zlib.compress(text))
        os.lchflags(root / "small", meta.COMPRESSED_FLAG)
        meta._set_xattr(str(root / "sub"), "com.apple.FinderInfo", b"\0" * 8 + b"\4\0" + b"\0" * 22)
        subprocess.run(["/bin/chmod", "+a", "everyone allow read", str(root / "novel.txt")], check=True)
        subprocess.run(["/bin/chmod", "-a#", "0", str(root / "novel.txt")], check=True)      # leaves a list without entries
        os.lchflags(root / "film copy", 0x40)       # macOS gives such a document a number
        now = struct.pack("=qq", 10 ** 9, 0)
        meta._darwin_libc().setattrlist(os.fsencode(film), struct.pack("=HHIIIII", 5, 0, ALL["CMN_BKUPTIME"], 0, 0, 0, 0), now, 16, 1)
        on_disk(root)
        done, to = check.make_backup(root, self.place), self.tmp / "to"
        to.mkdir()
        names = [".", *sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))]
        first = {n: {a: read(root / n, a) for a in ALL} for n in names}
        back = Path(bring.bring_back(Path(done["backup"]), to)["folder"])
        on_disk(back)
        after = {n: {a: read(back / n, a) for a in ALL} for n in names}
        self.assertEqual(names, [".", *sorted(p.relative_to(back).as_posix() for p in back.rglob("*"))])
        told, _ = table()
        for a, word in told.items():
            differs = [n for n in names if first[n][a] != after[n][a]]
            with self.subTest(a, word=word):
                if word in ("Kept", "Of the disk", "Not in use"):
                    self.assertEqual(differs, [])
                elif word == "Kept, compression announced":
                    self.assertEqual(differs, ["small"])
                elif word == "Kept, unless empty":
                    self.assertEqual(differs, ["novel.txt", "sub/second name.txt"])     # one file with two names
                elif word == "Announced":
                    self.assertTrue(differs)
                    self.assertLessEqual(set(differs), {"film", "film copy", "hole", "small"})
                else:
                    self.assertIn(word, ("New, said on the page", "New by nature"))
                    self.assertTrue(differs)
                if word == "Not in use":
                    self.assertTrue(all(isinstance(v[a], int) or not any(v[a]) or a == "CMN_SCRIPT" for v in first.values()))
        for n in ("film", "sub", "."):
            self.assertNotEqual(first[n]["CMN_ADDEDTIME"], after[n]["CMN_ADDEDTIME"])
        grows = done["grows"]
        self.assertEqual((grows["empty"], grows["compressed"], grows["shared"]), (1, 1, 2))
        more = sum(os.lstat(back / n).st_blocks - os.lstat(root / n).st_blocks for n in ("hole", "small")) * 512
        whole = os.lstat(film).st_blocks * 512
        self.assertAlmostEqual(grows["bytes"], more + whole, delta=16_384)

    def send(self, to, what, *args, kinds=None, gives=ctypes.c_void_p):
        return versions._send(versions._objc.objc_getClass(to.encode()) if isinstance(to, str) else to, what.encode(), *args, kinds=kinds, gives=gives)

    def url(self, path):
        return self.send("NSURL", "fileURLWithPath:", self.send("NSString", "stringWithUTF8String:", os.fsencode(path), kinds=[ctypes.c_char_p]),
                         kinds=[ctypes.c_void_p])

    def give_versions(self, *paths):
        """What a program does that saves a document with versions, asked in the same public way."""
        (self.tmp / "older").write_text("an older version")
        versions._count(b"/")       # loads what is needed
        for path in paths:
            for _ in range(2):
                self.assertTrue(self.send("NSFileVersion", "addVersionOfItemAtURL:withContentsOfURL:options:error:", self.url(path),
                                          self.url(self.tmp / "older"),
                                          0, None, kinds=[ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]))

    def bring(self, done, to):
        to.mkdir(exist_ok=True)
        return Path(bring.bring_back(Path(done["backup"]), to)["folder"])

    @unittest.skipUnless(MAC, "about macOS")
    def test_older_versions_are_counted_and_do_not_come_back(self):
        self.assertEqual(check.look(self.root)["manifest"]["versions"], 0)
        letter, deep = self.root / "letter.txt", self.root / "sub/plan.txt"
        for path in (letter, deep):
            path.write_text("the newest")
        self.give_versions(letter, deep)
        subprocess.run(["/bin/cp", "-p", str(letter), str(self.root / "a copy")], check=True)       # has the mark, and no versions
        self.assertTrue(os.lstat(self.root / "a copy").st_flags & versions.TRACKED)
        before = os.lstat(letter)
        self.assertEqual(versions._count(os.fsencode(letter)), 2)
        self.assertEqual((os.lstat(letter).st_ctime_ns, os.lstat(letter).st_atime_ns), (before.st_ctime_ns, before.st_atime_ns))
        self.assertEqual(check.look(self.root)["manifest"]["versions"], 2)
        self.assertEqual(check.plan(self.root, self.place)["versions"], 2)
        done = check.make_backup(self.root, self.place)
        self.assertEqual((done["versions"], check.still(done)["versions"]), (2, 2))
        back = self.bring(done, self.tmp / "to")
        self.assertEqual((back / "letter.txt").read_text(), "the newest")
        self.assertEqual(versions._count(os.fsencode(back / "letter.txt")), 0)
        self.assertEqual(scan_tree(back)["versions"], 0)
        self.assertEqual({r["name"]: r["versions"] for r in Desk(records_in=self.tmp / "none")._gather(self.root.parent)["rows"]}, {"Old laptop": 2})
        with patch.object(versions, "_count", return_value=-1):      # no answer is no promise
            self.assertEqual(check.look(self.root)["manifest"]["versions"], -1)
        come = threading.Event()        # an answer that does not come until this test is over
        self.addCleanup(come.set)
        with patch.object(versions, "_count", side_effect=lambda path: come.wait(LONG)) as asked, patch.object(versions, "PATIENCE", .05):
            self.assertEqual(check.look(self.root)["manifest"]["versions"], -1)
            self.assertEqual(check.look(self.root)["manifest"]["versions"], -1)
            self.assertEqual(asked.call_count, 1, "it is not waited for again and again")
        versions._silent.clear()

    @unittest.skipUnless(MAC, "about macOS")
    def test_what_macos_keeps_outside_the_file(self):
        """The second table: what says "tried" there."""
        whole = lambda what: plistlib.dumps(what, fmt=plistlib.FMT_BINARY)
        extra = {"com.apple.metadata:_kMDItemUserTags": whole(["Red\n6"]), "com.apple.metadata:kMDItemFinderComment": whole("a comment"),
                 "com.apple.lastuseddate#PS": struct.pack("<qq", 1500000000, 0), "com.apple.LaunchServices.OpenWith": whole({"version": 1, "path": "/x"}),
                 "com.apple.metadata:com_apple_backup_excludeItem": whole("com.apple.backupd"), "com.apple.quarantine": b"0081;0;x;"}
        for path in (self.root, self.root / "novel.txt"):
            for name, value in extra.items():
                meta._set_xattr(str(path), name, value)
        (self.root / ".DS_Store").write_bytes(BUD)
        (self.root / "Icon\r").touch()
        meta._set_xattr(str(self.root / "Icon\r"), "com.apple.ResourceFork", os.urandom(3000))
        versions._count(b"/")
        marks = [self.send(self.send(self.url(p), "bookmarkDataWithOptions:includingResourceValuesForKeys:relativeToURL:error:", 0, None, None, None,
                                     kinds=[ctypes.c_ulong] + [ctypes.c_void_p] * 3), "retain") for p in (self.root, self.root / "novel.txt")]

        def leads_to(mark):
            url = self.send("NSURL", "URLByResolvingBookmarkData:options:relativeToURL:bookmarkDataIsStale:error:", mark, 0x300, None, None, None,
                            kinds=[ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_void_p] * 3)
            return url and self.send(self.send(url, "path"), "UTF8String", gives=ctypes.c_char_p).decode()
        self.assertEqual([leads_to(m) for m in marks], [str(self.root), str(self.root / "novel.txt")])
        done = check.make_backup(self.root, self.place)
        meta.unlock(self.root)
        shutil.rmtree(self.root)        # the test's own folder
        self.assertEqual([leads_to(m) for m in marks], [None, None])
        elsewhere = self.bring(done, self.tmp / "to")
        self.assertEqual([leads_to(m) for m in marks], [None, None])
        back = self.bring(done, self.root.parent)
        self.assertEqual([leads_to(m) for m in marks], [str(self.root), str(self.root / "novel.txt")])
        for top in (elsewhere, back):
            for path in (top, top / "novel.txt"):
                for name, value in extra.items():
                    if name != "com.apple.quarantine":
                        self.assertEqual(meta._get_xattr(str(path), name), value)
            self.assertEqual((top / ".DS_Store").read_bytes(), BUD)
            self.assertEqual(len(meta._get_xattr(str(top / "Icon\r"), "com.apple.ResourceFork")), 3000)


if __name__ == "__main__":
    unittest.main()
