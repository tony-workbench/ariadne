"""Libraries that hold only a part of what they show. All are made up here, as the public descriptions of them say; no real one is opened."""

import contextlib
import io
import json
import os
import shutil
import sqlite3
import unittest
from unittest.mock import patch

from ariadne import __main__, check, page, partly, scan
from ariadne.common import AriadneError
from tests.helpers import Workspace, tree_state

ASK = "Download Originals to this Mac"


def library(at, there=3, small=0, listed=None, table="ZASSET", waiting=b""):
    """A photo library with so many originals, small versions of these and of more, and its own list of listed of them."""
    name = lambda n: "%X0000000-0000-4000-8000-%012d" % (n % 16, n)
    for n in range(there + small):
        for path in ["originals/%X/%s.heic" % (n % 16, name(n))] * (n < there) + ["resources/derivatives/%X/%s_1_105_c.jpeg" % (n % 16, name(n))]:
            (at / path).parent.mkdir(parents=True, exist_ok=True)
            (at / path).write_bytes(os.urandom(200))
    (at / "database").mkdir(parents=True, exist_ok=True)
    if listed is not None:
        with contextlib.closing(sqlite3.connect(at / "database/Photos.sqlite")) as base:
            base.execute("CREATE TABLE %s (Z_PK INTEGER, ZDIRECTORY VARCHAR, ZFILENAME VARCHAR, ZTITLE VARCHAR)" % table)
            base.executemany("INSERT INTO %s VALUES (?, ?, ?, 'secret')" % table, [(n, "%X" % (n % 16), name(n) + ".heic") for n in range(listed)])
            base.commit()
    if waiting:
        (at / "database/Photos.sqlite-wal").write_bytes(waiting)
    return at


class Partly(Workspace):
    def said(self, root):
        before = tree_state(self.root)
        told = scan.scan_tree(root, with_digests=False)["partly"]
        self.assertEqual(tree_state(self.root), before)      # nothing is written, also not beside the list
        self.assertEqual(page.glance(root)["partly"], told)     # the list of folders says the same
        self.assertNotIn("secret", json.dumps(told))
        self.assertNotIn("-4000-8000-", json.dumps(told))
        return told

    def test_photos(self):
        lib = self.root / "Pictures/Family.photoslibrary"
        for how, text, hold in (
                ({"there": 3, "listed": 3}, "All 3 originals that ", False),
                ({"there": 3, "listed": 5}, "At least 2 photos and videos", True), ({"there": 3, "listed": 4}, "At least 1 photo or video", True),
                ({"there": 3, "listed": 5, "table": "ZGENERICASSET"}, "At least 2 photos", True), ({"there": 3, "small": 4}, "At least 4 photos", True),
                ({"there": 3, "small": 4, "listed": 3}, "At least 4 photos", True), ({"there": 3, "listed": 5, "waiting": b"new"}, "At least 2 photos", True),
                ({"there": 3, "listed": 3, "waiting": b"new"}, "Ariadne cannot tell.", True), ({"there": 3}, "Ariadne cannot tell.", True),
                ({"there": 3, "listed": 0}, "Ariadne cannot tell.", True), ({"there": 0}, "Ariadne cannot tell.", True)):
            with self.subTest(how):
                self.addCleanup(shutil.rmtree, lib, True)
                shutil.rmtree(lib, True)
                library(lib, **how)
                for root in (self.root, lib):
                    told, = self.said(root)
                    self.assertIn(text, told["text"])
                    self.assertEqual("\u201cFamily.photoslibrary\u201d" in told["text"], root != lib)     # its own name stands above already
                    self.assertNotIn("  ", told["text"])
                    self.assertEqual((told["hold"], ASK in told.get("how", "")), (hold, hold))
                self.assertIn("cannot tell", self.said(lib / "database")[0]["text"])       # a folder out of the middle of it

    def test_a_list_that_cannot_be_read(self):
        lib = library(self.root / "Family.photoslibrary", listed=3)
        base = lib / "database/Photos.sqlite"
        whole = base.read_bytes()
        for raw in (b"", b"no list", whole[:3000], whole[:100] + b"\xff" * (len(whole) - 100)):
            base.write_bytes(raw)
            self.assertIn("cannot tell", self.said(self.root)[0]["text"])
        with contextlib.closing(sqlite3.connect(str(base) + "2")) as other:
            other.execute("CREATE TABLE ZASSET (Z_PK INTEGER)")
            other.commit()
        os.replace(str(base) + "2", base)
        self.assertIn("cannot tell", self.said(self.root)[0]["text"])

    def test_others(self):
        for name, folder, word in (("Music Library.musiclibrary", True, "list of your music"), ("TV.tvlibrary", True, "list of your films"),
                                   ("iTunes Library.itl", False, "list of your music"), ("Trip.fcpbundle", True, "Consolidate"), ("Old.aplibrary", True,
                                   "point to"),
                                   ("Photos.lrcat", False, "catalogue"), ("Cloud.lrlibrary", True, "Adobe"), ("Old.photolibrary", True, "point to"),
                                   ("MailData", True, "on the server"), ("chat.db", False, "in iCloud")):
            path = self.root / "deep" / name
            path.parent.mkdir(exist_ok=True)
            path.mkdir() if folder else path.write_bytes(b"x")
            told, = self.said(self.root)
            self.assertIn(word, told["text"])
            self.assertTrue(told["hold"])
            path.rmdir() if folder else path.unlink()
        self.assertEqual(self.said(self.root), [])
        for n, words in ((1, "1 file here is only a link"), (2, "2 files here are only links")):
            (self.root / ("plan %d.gdoc" % n)).write_text("{}")
            told, = self.said(self.root)
            self.assertIn(words, told["text"])
            self.assertFalse(told["hold"])

    def test_a_file_that_stands_for_one_in_icloud(self):
        """As iCloud Drive leaves them up to macOS 13."""
        stub = self.root / ".letter.pages.icloud"
        stub.write_bytes(b"bplist00" + b"x" * 150)
        with self.assertRaises(AriadneError) as stopped:
            scan.scan_tree(self.root)
        self.assertEqual((stopped.exception.code, stopped.exception.detail["rel_path"]), ("placeholder", "letter.pages"))
        (self.root / "in it").mkdir()
        (self.root / "in it/.First dance.mov.icloud").write_bytes(stub.read_bytes())
        self.assertEqual([r["where"] for r in check.grouped(check.look(self.root)["refused"])], [["letter.pages", "in it/First dance.mov"]])
        out = io.StringIO()
        with patch.object(__main__, "say", lambda text: out.write(text + "\n")):
            self.assertEqual(__main__.main(["back-up", str(self.root), str(self.place)]), 1)
        self.assertIn("letter.pages, in it/First dance.mov", out.getvalue())
        self.assertNotIn("icloud", out.getvalue())
        shutil.rmtree(self.root / "in it")
        stub.write_bytes(b"my own notes on a file")
        scan.scan_tree(self.root)

    def test_said_at_every_step(self):
        library(self.root / "Family.photoslibrary", listed=5)
        told = check.look(self.root)["manifest"]["partly"]
        self.assertEqual(len(told), 1)
        self.assertEqual(check.plan(self.root, self.place)["partly"], told)
        done = check.make_backup(self.root, self.place)
        self.assertEqual(done["partly"], told)
        self.assertEqual(check.still(done)["partly"], told)
        out = io.StringIO()
        with patch.object(__main__, "say", lambda text: out.write(text + "\n")), contextlib.redirect_stdout(io.StringIO()):
            __main__.main(["back-up", str(self.root), str(self.place)])
        self.assertIn(ASK, out.getvalue())

    def test_the_list_is_opened_as_one_that_never_changes(self):
        lib, asked = library(self.root / "A 100%? #1.photoslibrary", listed=3), []
        real = sqlite3.connect

        def connect(name, **how):
            asked.append(name)
            return real(name, **how)
        with patch.object(partly.sqlite3, "connect", connect):
            self.assertIn("All 3", self.said(lib)[0]["text"])
        self.assertTrue(asked and all(name.endswith("?mode=ro&immutable=1") for name in asked))


if __name__ == "__main__":
    unittest.main()
