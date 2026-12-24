"""What the scanner refuses."""

import os
import unicodedata
from unittest.mock import patch

from ariadne import meta, scan
from ariadne.common import ACCESS, AriadneError
from ariadne.scan import check_case_collision, link_leaves, scan_tree
from tests.helpers import Workspace


class ScanRefusals(Workspace):
    def assertRefused(self, code):
        with self.assertRaises(AriadneError) as cm:
            scan_tree(self.root)
        self.assertEqual(cm.exception.code, code, cm.exception.as_dict())
        return cm.exception

    def test_the_name_of_the_folder_itself(self):
        """Said at the first look, not after everything was packed."""
        bad = self.tmp / "back\\slash"
        self.root.rename(bad)
        found = []
        scan_tree(bad, with_digests=False, refused=found)
        self.assertEqual([(e.code, e.detail["rel_path"]) for e in found], [("name", ".")])

    def test_clean_project_scans(self):
        m = scan_tree(self.root)
        self.assertEqual(m["file_count"], 4)
        self.assertTrue(all(len(f["sha256"]) == 64 for f in m["files"]))

    def test_special_file_refused(self):
        os.mkfifo(self.root / "pipe")
        self.assertRefused("special")

    def test_links_history_and_empty_folders_survive_the_real_thing(self):
        os.symlink("logs", self.root / "latest")
        (self.root / ".git" / "refs" / "tags").mkdir(parents=True)
        (self.root / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
        self.assertEqual(self.digest(self.there_and_back()), self.digest(self.root))

    def test_every_refusal_is_listed_when_asked(self):
        os.mkfifo(self.root / "pipe")
        os.link(self.root / "budget.csv", self.tmp / "outside.json")
        refused = []
        scan_tree(self.root, refused=refused)
        self.assertEqual([(e.code, e.detail["rel_path"]) for e in refused],
                         [("special", "pipe"), ("hard_link", "budget.csv")])

    def test_links_that_leave_the_folder(self):
        for rel, target, leaves in (("a", "b", False), ("x/a", "../b", False), ("x/a", "../../b", True),
                                    ("a", "..", True), ("a", "/etc", True), ("x/a", "y/../../b", False)):
            self.assertEqual(link_leaves(rel, target), leaves, (rel, target))

    def test_a_folder_on_another_disk_is_refused(self):
        real, ino = os.lstat, os.lstat(self.root / "logs").st_ino

        class There:
            def __init__(self, st):
                self.st, self.st_dev = st, st.st_dev + 1

            def __getattr__(self, name):
                return getattr(self.st, name)
        with patch.object(scan.os, "lstat", lambda p: There(real(p)) if real(p).st_ino == ino else real(p)):
            self.assertRefused("nested_mount")

    def test_one_file_that_is_with_a_cloud_service(self):
        ino = os.lstat(self.root / "budget.csv").st_ino
        with patch.object(meta, "in_cloud", lambda st: st.st_ino == ino):
            self.assertEqual(self.assertRefused("placeholder").detail["rel_path"], "budget.csv")

    def test_a_name_with_its_accent_stored_apart_comes_back(self):
        """The way many Mac programs write names. Names, folders and link targets are kept letter by letter."""
        name = unicodedata.normalize("NFD", "caf\u00e9")
        (self.root / name).mkdir()
        (self.root / name / (name + ".txt")).write_text("x")
        os.symlink(name + "/" + name + ".txt", self.root / ("to " + name))
        paths = [f["path"] for f in scan_tree(self.there_and_back())["files"]]
        self.assertIn(name + "/" + name + ".txt", paths)

    def test_case_collision_rule(self):
        # The rule itself, on any disk.
        folded = {}
        check_case_collision(folded, "budget.csv")
        with self.assertRaises(AriadneError) as cm:
            check_case_collision(folded, "BUDGET.csv")
        self.assertEqual(cm.exception.code, "case_collision")
        check_case_collision(folded, unicodedata.normalize("NFD", "caf\u00e9"))
        with self.assertRaises(AriadneError):
            check_case_collision(folded, unicodedata.normalize("NFC", "caf\u00e9"))

    def test_case_collision_on_this_disk(self):
        (self.root / "Budget.CSV").write_text("{}")
        names = os.listdir(self.root)
        if "note.txt" in names and "Budget.CSV" in names:
            self.assertRefused("case_collision")   # case-sensitive disk: two files, refused
        else:
            # Case-insensitive disk (default macOS): the second name replaced the first, so
            # no collision can exist and the scan goes on.
            self.assertEqual(scan_tree(self.root)["file_count"], 4)

    def test_a_folder_that_may_not_be_read_says_where_to_allow_it(self):
        with patch.object(scan.os, "scandir", side_effect=PermissionError(1, "Operation not permitted")):
            self.assertIn(ACCESS, self.assertRefused("read_failed").message)
