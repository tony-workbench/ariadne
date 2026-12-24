"""Folders of odd shapes, made by chance: what gets the name of a backup has to pass the test again and has to come back.
A limit that only one of the three knows would call a good backup damaged, after the original is gone."""

import os
import random
import unittest
from pathlib import Path

from ariadne import bring, check, meta
from ariadne.scan import manifest_digest, scan_tree
from tests.helpers import Workspace

LETTERS = ("a", "Z", " ", ".", "_", "-", "'", '"', "$", "%", "\x01", "\n", "\u00e9", "\u0915", "\U0001f600", "\u202e", "\u200d")
MANY = int(os.environ.get("ARIADNE_MANY", "2000"))


class Shapes(Workspace):
    def setUp(self):
        super().setUp()
        self.shape = self.tmp / "shape"

    def there_again(self):
        """Raises when any of the three says no, or when something else came back."""
        done = check.make_backup(self.shape, self.place, self.tmp)
        again = bring.test_again(Path(done["backup"]), self.tmp)
        self.assertEqual({k: again[k] for k in ("digest", "content", "files", "name")}, {k: done[k] for k in ("digest", "content", "files", "name")})
        back = bring.bring_back(Path(done["backup"]), self.place)
        self.assertEqual(manifest_digest(scan_tree(Path(back["folder"]))), manifest_digest(scan_tree(self.shape)))
        return done

    def many(self, count, content, deep=""):
        folder = self.shape / deep
        folder.mkdir(parents=True)
        for n in range(count):
            (folder / ("placeholder-%06d.txt" % n)).write_bytes(content)
            os.utime(folder / ("placeholder-%06d.txt" % n), (1500000000, 1500000000))

    def test_many_empty_files(self):
        self.many(3000, b"")
        self.there_again()

    def test_many_equal_files_below_long_names(self):
        self.many(3000, b"same\n", "/".join(["A long name that stands in every line of the list"] * 6))
        self.there_again()

    def test_many_second_names(self):
        deep = "/".join(["\u00e9" * 50] * 7)
        self.many(1, b"x", deep)
        first = next((self.shape / deep).iterdir())
        for n in range(1500):
            os.link(first, self.shape / ("\u0915%d" % n))      # sorts after the long one, so each line names that
        self.there_again()

    def test_many_links_and_empty_folders(self):
        self.shape.mkdir()
        for n in range(1000):
            (self.shape / ("d%d" % n)).mkdir()
            os.symlink("\x01" * 900, self.shape / ("in%d" % n))
            os.symlink("../" + "\u0915" * 80, self.shape / ("out%d" % n))
        self.assertEqual(self.there_again()["links_outside"], 1000)

    def test_very_deep(self):
        here = self.shape
        here.mkdir()
        while len(str(here)) + 5 < (900 if meta.MAC else 3500):
            here = here / "dddd"
            here.mkdir()
        (here / "end").write_text("x")
        self.there_again()

    def test_attributes_large_and_many(self):
        self.shape.mkdir()
        names = ["user.%d" % n for n in range(400)] if meta.MAC else ["user.%d" % n for n in range(20)]
        for n in range(3):
            file = self.shape / ("f%d" % n)
            file.write_text("x")
            extra = dict.fromkeys(names, b"")
            if meta.MAC:
                extra.update({"user.\x01" + "x" * 100: b"1", "user.big": os.urandom(6_000_000), "user.even": b"0" * 20_000_000})
            meta.apply(str(file), meta.describe(str(file), os.lstat(file), "f"), extra)
        self.there_again()

    def test_names_that_stand_for_something_else(self):
        for name in ("__MACOSX", "__macosx", "Ariadne-Manifest.json", "__MACOSX-folder", "-folder", "folder", "n" * 255, "\u0915" * 85, "a\nb"):
            with self.subTest(name=ascii(name)[:30]):
                self.shape = self.tmp / "of" / str(len(os.listdir(self.place))) / name
                self.shape.mkdir(parents=True)
                (self.shape / "a").write_text("x")
                done = self.there_again()
                self.assertEqual(done["name"], name)
                second = bring.bring_back(Path(done["backup"]), self.place)       # beside the first, which has the name
                self.assertNotEqual(second["name"], name)

    def test_by_chance(self):
        for seed in range(int(os.environ.get("ARIADNE_CHANCE", "12"))):
            with self.subTest(seed=seed):
                self.by_chance(random.Random(seed), self.tmp / ("chance %d" % seed))

    def by_chance(self, rng, root):
        self.shape = root
        root.mkdir()
        folders, files = [root], []
        for _ in range(rng.choice((0, 5, 60, 300))):
            name = "".join(rng.choice(LETTERS) for _ in range(rng.choice((1, 3, 12, 60))))
            path = rng.choice(folders) / name
            if name.strip(".") == "" or len(os.fsencode(name)) > 250 or len(os.fsencode(path)) > 800 or os.path.lexists(path):
                continue
            kind = rng.random()
            if kind < .25:
                path.mkdir()
                folders.append(path)
            elif kind < .35:
                os.symlink("".join(rng.choice(LETTERS) for _ in range(rng.choice((1, 30)))), path)
            elif kind < .45 and files:
                os.link(rng.choice(files), path)
            else:
                path.write_bytes(rng.choice((b"", b"x", b"line\n" * 5000, rng.getrandbits(80000).to_bytes(10000, "little"))))
                os.chmod(path, rng.choice((0o600, 0o644, 0o755, 0o444)))
                os.utime(path, ns=(0, rng.choice((0, 1, 10 ** 18 + 1, 4 * 10 ** 18, 1500000000 * 10 ** 9))))
                files.append(path)
        self.there_again()

    def test_many_folders_with_many_files(self):
        """With ARIADNE_MANY=100000 this takes minutes."""
        for n in range(100):
            self.many(MANY // 100, b"", "folder %02d" % n)
        self.assertEqual(self.there_again()["files"], MANY)


if __name__ == "__main__":
    unittest.main()
