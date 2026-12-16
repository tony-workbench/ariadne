"""Plan p.7 (scope) and fault table rows: what the scanner refuses."""

import os
import unicodedata

from tests.helpers import Workspace
from ariadne import flow
from ariadne.common import AriadneError
from ariadne.scan import check_case_collision, scan_project


class ScanRefusals(Workspace):
    def assertRefused(self, code):
        with self.assertRaises(AriadneError) as cm:
            scan_project(self.L, "P1")
        self.assertEqual(cm.exception.code, code, cm.exception.as_dict())
        return cm.exception

    def test_clean_project_scans(self):
        m = scan_project(self.L, "P1")
        self.assertEqual(m["file_count"], 10)
        self.assertTrue(all(len(f["sha256"]) == 64 for f in m["files"]))

    def test_link_entry_is_refused_and_project_kept(self):
        os.symlink("../../fixed/protected/thesis-draft.txt", self.root / "notes-link.txt")
        self.assertRefused("link")
        receipt = self.prove()
        self.assertEqual(receipt["state"], "failed")
        self.assertTrue(self.root.is_dir())
        self.assertEqual(list(self.L.archives.glob("*.zip")), [])

    def test_special_file_refused(self):
        os.mkfifo(self.root / "pipe")
        self.assertRefused("special")

    def test_git_history_refused(self):
        (self.root / ".git").mkdir()
        (self.root / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
        self.assertRefused("git_history")

    def test_empty_folder_refused(self):
        (self.root / "empty").mkdir()
        self.assertRefused("empty_folder")

    def test_non_nfc_name_refused(self):
        name = unicodedata.normalize("NFD", "café.txt")
        (self.root / name).write_text("x")
        self.assertRefused("name")

    def test_case_collision_rule(self):
        # The rule itself, on any disk.
        folded = {}
        check_case_collision(folded, "sign.json")
        with self.assertRaises(AriadneError) as cm:
            check_case_collision(folded, "Sign.JSON")
        self.assertEqual(cm.exception.code, "case_collision")

    def test_case_collision_on_this_disk(self):
        (self.root / "Sign.JSON").write_text("{}")
        names = os.listdir(self.root)
        if "sign.json" in names and "Sign.JSON" in names:
            self.assertRefused("case_collision")   # case-sensitive disk: two files, refused
        else:
            # Case-insensitive disk (default macOS): the second name replaced the first, so
            # no collision can exist and the scan goes on.
            self.assertEqual(scan_project(self.L, "P1")["file_count"], 10)

    def test_user_xattr_refused(self):
        p = self.root / "products.json"
        try:
            os.setxattr(p, "user.ariadne_test", b"1")
        except (OSError, AttributeError):
            self.skipTest("this file system does not take user xattrs")
        self.assertRefused("xattr")

    def test_replaced_root_refused(self):
        os.rename(self.root, self.root.with_name("shop-app-old"))
        self.root.mkdir()
        (self.root / "index.html").write_text("x")
        self.assertRefused("root_changed")

    def test_unregistered_path_refused(self):
        with self.assertRaises(AriadneError) as cm:
            flow.prove_archive(self.L, "P9", 1)
        self.assertEqual(cm.exception.code, "unregistered")
