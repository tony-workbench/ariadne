"""What a folder gets back, and what is refused, on files, folders and the chosen folder itself. Each refusal is made on a
real file system. The full list of what an archive keeps is in tests/test_archive.py."""

import os
import stat
import subprocess
import sys
import unittest
from unittest.mock import patch

from ariadne import check, meta
from ariadne.common import AriadneError
from tests.helpers import Workspace

MAC = sys.platform == "darwin"


class Kept(Workspace):
    def test_modes_and_times_come_back(self):
        script, private = self.root / "budget.csv", self.root / "READ ME.txt"
        logs = self.root / "logs"
        script.chmod(0o755)
        private.chmod(0o400)
        logs.chmod(0o700)
        self.root.chmod(0o750)
        old = 1500000000123456789
        for p in (script, private, logs / "app-01.log", logs, self.root):
            os.utime(p, ns=(old, old))

        def look(root):
            return {p.relative_to(root).as_posix(): (stat.S_IMODE(p.stat().st_mode), p.stat().st_mtime_ns) for p in [root, *sorted(root.rglob("*"))]}
        before = look(self.root)
        self.assertEqual(look(self.there_and_back()), before)
        self.assertEqual(before["budget.csv"][0], 0o755)
        self.assertEqual(before["logs"][0], 0o700)
        self.assertEqual(before["."][0], 0o750)

    def test_a_restore_that_loses_a_mode_fails_the_proof(self):
        (self.root / "budget.csv").chmod(0o711)
        with patch.object(meta, "_set_mode", lambda *a: None), patch.object(check, "_holds_it_all", return_value=True), \
                self.assertRaises(AriadneError) as cm:
            check.make_backup(self.root, self.place)
        self.assertEqual((cm.exception.code, cm.exception.detail["failed_test"], list(self.place.iterdir())), ("metadata_mismatch", True, []))


class Refused(Workspace):
    def assertRefused(self, code, where=None):
        """Named at the first look, and no backup of it can be made either."""
        seen = check.look(self.root)["refused"]
        self.assertEqual({r["code"] for r in seen}, {code}, "%s: %s" % (where, seen))
        with self.assertRaises(AriadneError) as cm:
            check.make_backup(self.root, self.place)
        self.assertEqual((cm.exception.code, list(self.place.iterdir())), (code, []))
        return seen[0]["message"]

    def refuse_each(self, code, make, undo):
        for path in (self.root / "budget.csv", self.root / "logs", self.root):
            make(path)
            self.assertRefused(code, path)
            undo(path)
            self.assertEqual(check.look(self.root)["refused"], [])

    def test_a_system_flag_is_refused(self):
        real = os.lstat(self.root / "budget.csv")

        class Flagged:
            st_flags = 0x00100000   # needs no unlink: only the system can set it

            def __getattr__(self, name):
                return getattr(real, name)
        with self.assertRaises(AriadneError) as cm:
            meta.describe(str(self.root / "budget.csv"), Flagged(), "budget.csv")
        self.assertEqual(cm.exception.code, "flags")

    def test_a_second_name_outside_the_folder(self):
        os.link(self.root / "budget.csv", self.tmp / "second-name.json")
        self.assertRefused("hard_link")

    def test_special_permission_bits(self):
        for bit in (stat.S_ISVTX, stat.S_ISUID, stat.S_ISGID):
            self.refuse_each("special_mode", lambda p: p.chmod(p.stat().st_mode | bit),
                             lambda p: p.chmod(stat.S_IMODE(p.stat().st_mode) & ~bit))

    def test_a_group_this_account_is_not_in(self):
        """Told at the first look, with the reason, not by a backup that fails its test."""
        mine = os.lstat(self.root / "logs").st_gid
        with patch.object(meta.os, "geteuid", os.getuid), patch.object(meta, "may_set_group", lambda gid: gid != mine):
            self.assertIn("a group that your account is not in", self.assertRefused("group"))

    def test_which_groups_can_be_given(self):
        if os.geteuid():
            self.assertFalse(meta.may_set_group(12345678))
        for gid in {os.getegid(), *os.getgroups()}:
            self.assertTrue(meta.may_set_group(gid))

    def test_a_group_comes_back(self):
        """A copy is given the group it had, whatever group a new file gets there."""
        others = [g for g in os.getgroups() if g != os.lstat(self.root / "budget.csv").st_gid]
        if not others:
            self.skipTest("this account is in one group only")
        os.chown(self.root / "budget.csv", -1, others[0])
        self.assertEqual(os.lstat(self.there_and_back() / "budget.csv").st_gid, others[0])

    def test_other_owner(self):
        with patch.object(meta.os, "geteuid", lambda: os.getuid() + 1):
            self.assertRefused("owner")

    def test_attributes_that_cannot_be_read_refuse(self):
        def broken(_path):
            raise OSError(5, "input/output error")
        for name in ("list_xattrs", "get_acl"):
            with patch.object(meta, name, broken):
                self.assertIn("could not be read", self.assertRefused("read_failed"))

    def test_attributes_that_cannot_be_stored_refuse(self):
        """One that does not fit the place beside a file, and more of them than are read into memory."""
        with patch.object(meta, "read_extra", lambda p: {"com.apple.FinderInfo": b"short"}):
            self.assertIn("cannot hold", self.assertRefused("xattr"))
        meta._set_xattr(str(self.root / "note.txt"), "user.large", b"x" * 100)
        with patch.object(meta, "MAX_EXTRA", 50):
            self.assertRefused("read_failed")

    def test_files_and_folders_that_cannot_be_read_refuse(self):
        if not os.geteuid():
            self.skipTest("the administrator can read everything")
        for path in (self.root / "note.txt", self.root / "logs"):
            old = stat.S_IMODE(path.stat().st_mode)
            path.chmod(0)
            self.assertIn("could not be read", self.assertRefused("read_failed", path))
            path.chmod(old)

    @unittest.skipUnless(meta.MAC and os.geteuid(), "access lists of macOS, for an ordinary account")
    def test_a_file_that_only_its_access_list_closes(self):
        """Its attributes can be read, its content cannot."""
        path = self.root / "note.txt"
        subprocess.run(["/bin/chmod", "+a", "everyone deny read", str(path)], check=True)
        self.addCleanup(subprocess.run, ["/bin/chmod", "-N", str(path)], check=True)
        self.assertIn("could not be read", self.assertRefused("read_failed", path))

    def test_names_that_could_change(self):
        """A backslash is a folder in some zip programs. A name that is not text has no fixed form in a zip."""
        for name in (b"notes\\2024.txt", b"caf\xe9.txt"):
            path = os.path.join(os.fsencode(self.root), name)
            for make, undo in ((lambda: open(path, "wb").close(), os.unlink), (lambda: os.mkdir(path), os.rmdir),
                               (lambda: os.symlink(b"note.txt", path), os.unlink)):
                try:
                    make()
                except OSError:     # macOS keeps no name that is not text
                    continue
                self.assertIn("Rename it", self.assertRefused("name", name))
                undo(path)
        os.symlink(b"caf\xe9.txt", os.fsencode(self.root / "link"))
        self.assertIn("link again", self.assertRefused("name"))
