"""What is packed already, such as photos and films, goes into the backup as it is. That saves most of the time and none of the checks."""

import os
import random
import shutil
import subprocess
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest.mock import patch

from ariadne import archive, bring, check, common, meta, ziphead
from ariadne.common import AriadneError
from ariadne.scan import manifest_digest, scan_tree
from tests.test_check import MAC, Base

S = archive.SAMPLE


def noise(n: int) -> bytes:
    return random.Random(n).randbytes(n)


class AsItIs(Base):
    def setUp(self):
        super().setUp()
        self.root, self.to = self.tmp / "Holiday", self.tmp / "to"
        self.root.mkdir()
        self.to.mkdir()

    def put(self, name: str, data: bytes) -> None:
        (self.root / name).write_bytes(data)

    def both_kinds(self) -> None:
        """Of each kind several, and which of them go in as they are."""
        nested = self.tmp / "nested.zip"
        with zipfile.ZipFile(nested, "w") as z:
            z.writestr("in it.txt", noise(300))
            z.comment = b"PK\5\6 is also in the comment"
        self.put("photo.jpg", noise(500_000))
        self.put("small.jpg", noise(700))
        self.put("small.zip", nested.read_bytes() + noise(9000))
        self.put("three.jpg", noise(3 * S))
        self.put("empty", b"")
        self.put("letter.txt", b"Dear Grandma, two bay leaves.\n" * 9000)
        self.put("head does not shrink.log", noise(2 * S) + b"the same line again\n" * 50_000)
        self.put("only the middle does.mov", noise(4 * S) + bytes(3 * S) + noise(4 * S))
        self.put("only the end does.mov", noise(9 * S) + bytes(S))
        self.put("one part of a small one does.bin", noise(S) + bytes(S) + noise(S // 2))
        os.link(self.root / "photo.jpg", self.root / "second name.jpg")
        os.symlink("photo.jpg", self.root / "link")

    AS_THEY_ARE = {"photo.jpg", "second name.jpg", "small.jpg", "small.zip", "three.jpg", "empty"}

    def forms(self, path: Path) -> dict:
        with zipfile.ZipFile(path) as z:
            self.assertIsNone(z.testzip())
            return {i.filename.split("/", 1)[1]: i.compress_type for i in z.infolist()
                    if i.filename.startswith("Holiday/") and not i.is_dir() and not i.filename.endswith("/link")}

    def test_both_forms_in_one_backup(self):
        self.both_kinds()
        made = check.make_backup(self.root, self.place)
        path = Path(made["backup"])
        forms = self.forms(path)
        self.assertEqual({n for n, form in forms.items() if form == zipfile.ZIP_STORED}, self.AS_THEY_ARE)
        self.assertEqual(set(forms.values()), {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
        self.assertEqual(bring.test_again(path)["content"], made["content"])
        back = Path(bring.bring_back(path, self.to)["folder"])
        self.assertEqual(manifest_digest(scan_tree(back)), manifest_digest(scan_tree(self.root)))
        want = {p.name: p.read_bytes() for p in self.root.iterdir()}
        with zipfile.ZipFile(path) as z:
            z.extractall(self.tmp / "python")
        opened = [self.tmp / "python"]
        for name, how in (("unzip", ["unzip", "-q", path, "-d"]), ("ditto", ["ditto", "-x", "-k", path])):
            if MAC or shutil.which(name):
                subprocess.run([*how, self.tmp / name], check=True, capture_output=True)
                opened.append(self.tmp / name)
        for place in opened:
            got = {p.name: p.read_bytes() for p in (place / "Holiday").iterdir() if p.name != "link"}
            self.assertEqual(got, {n: data for n, data in want.items() if n != "link"}, place.name)

    def test_a_backup_of_an_earlier_version(self):
        """Which packed every file. It is the same list and the same content."""
        self.both_kinds()
        with patch.object(archive, "_as_it_is", lambda *a: False):
            old = check.make_backup(self.root, self.place)
        self.assertEqual(set(self.forms(Path(old["backup"])).values()), {zipfile.ZIP_DEFLATED})
        new = check.make_backup(self.root, self.place)
        self.assertEqual(new["content"], old["content"])
        self.assertEqual(check.still(old)["state"], "same")
        self.assertEqual(bring.test_again(Path(old["backup"]))["content"], old["content"])
        self.assertEqual(manifest_digest(scan_tree(Path(bring.bring_back(Path(old["backup"]), self.to)["folder"]))), manifest_digest(scan_tree(self.root)))

    def test_the_room_told_before_is_enough(self):
        """Also when nothing shrinks, for one file and for many."""
        for n, sizes in enumerate([[0], [1], [40], [S], [3 * S + 1], [2_000_000], [0, 1, 2, 3] * 60, [500, 70_000, 200_000] * 5]):
            root = self.tmp / ("room %d" % n)
            root.mkdir()
            for k, size in enumerate(sizes):
                (root / ("%d " % k + "\u00e4" * 60)).write_bytes(noise(size))
            manifest = scan_tree(root)
            with open(self.tmp / ("%d.zip" % n), "x+b") as raw:
                archive.write(raw, root, manifest)
                self.assertLessEqual(raw.seek(0, os.SEEK_END), archive.room(manifest)[0], sizes[:4])

    def test_the_large_form(self):
        """For more than 2 GB in all. What comes behind that, as links, side files and the list always do, says so in its header and in the
        index alike. The limit is lowered, so that the test stays quick."""
        self.both_kinds()
        (self.root / "inside").mkdir()
        meta._set_xattr(str(self.root / "letter.txt"), "user.note", b"x")
        with patch.object(zipfile, "ZIP64_LIMIT", 100_000):
            made = check.make_backup(self.root, self.place)
        path = Path(made["backup"])
        with zipfile.ZipFile(path) as z:
            info = z.getinfo("Holiday/photo.jpg")
            self.assertEqual((info.compress_type, info.extract_version), (zipfile.ZIP_STORED, zipfile.ZIP64_VERSION))
        with open(path, "rb") as raw:
            self.assertTrue(ziphead.end_of(raw).large)
        again = bring.test_again(path)
        self.assertEqual((again["content"], again["made"]), (made["content"], made["made"]))
        self.assertGreater(made["made"], 0)
        back = Path(bring.bring_back(path, self.to)["folder"])
        self.assertEqual(manifest_digest(scan_tree(back)), manifest_digest(scan_tree(self.root)))
        for name, how in (("unzip", ["unzip", "-q", path, "-d"]), ("ditto", ["ditto", "-x", "-k", path])):
            if MAC or shutil.which(name):
                subprocess.run([*how, self.tmp / name], check=True, capture_output=True)
                self.assertEqual((self.tmp / name / "Holiday/photo.jpg").read_bytes(), noise(500_000), name)

    def test_how_far_the_packing_is(self):
        """Once all files are in, what is left is reading the zip back, which is quick. So the figure is near its end then, also when there
        are many small files, and does not jump."""
        fills = {"small": [noise(700)] * 300, "empty": [b""] * 300, "photos": [noise(3_000_000)] * 2, "text": [b"the same line again\n" * 100_000] * 3}
        for name, contents in fills.items():
            root, seen, real = self.tmp / name, [], archive._all_before
            root.mkdir()
            for n, data in enumerate(contents):
                (root / str(n)).write_bytes(data)
            with common.working(common.Work()) as work:
                def packed(raw, work=work, seen=seen):
                    seen.append(work.share())
                    return real(raw)
                with patch.object(archive, "_all_before", packed):
                    check.make_backup(root, self.place, None, lambda step, work=work: work.step(0))
            self.assertTrue(.75 < seen[0] < 1, (name, seen[0]))

    def test_too_many_files_are_refused_before_packing(self):
        """The index of the zip has a limit of its own, and reaches it before the list does. A folder that just fits is not refused."""
        self.both_kinds()
        (self.root / "inside" / "\u00e4 folder").mkdir(parents=True)
        os.utime(self.root / "empty", (2 ** 33, 2 ** 33))        # a date that the zip has no room for
        meta._set_xattr(str(self.root / "letter.txt"), "user.note", b"x")
        for limit in (zipfile.ZIP64_LIMIT, 100_000):
            with patch.object(zipfile, "ZIP64_LIMIT", limit):
                made = check.make_backup(self.root, self.place)
                with open(made["backup"], "rb") as raw:
                    size = ziphead.end_of(raw).size
                told = archive.index_size(scan_tree(self.root))
                if limit > 100_000:
                    self.assertEqual(told, size)
                self.assertTrue(.8 * size < told <= size, (told, size))
                with patch.object(bring, "MAX_INDEX", size):
                    check.make_backup(self.root, self.place)
        before = sorted(os.listdir(self.place))
        with patch.object(bring, "MAX_INDEX", archive.index_size(scan_tree(self.root)) - 1), \
                patch.object(archive, "write", side_effect=AssertionError("packed")), self.assertRaises(AriadneError) as cm:
            check.make_backup(self.root, self.place)
        self.assertEqual((cm.exception.code, sorted(os.listdir(self.place))), ("too_large", before))

    def test_a_file_that_changes_after_the_trial(self):
        """What is packed is hashed on the way, whatever the trial read before."""
        self.put("photo.jpg", noise(400_000))
        real, tried = archive._as_it_is, []

        def then_changes(fin, size):
            tried.append(real(fin, size))
            with open(self.root / "photo.jpg", "r+b") as f:
                f.seek(300_000)
                f.write(b"another")
            return tried[-1]
        with patch.object(archive, "_as_it_is", then_changes), self.assertRaises(AriadneError) as cm:
            check.make_backup(self.root, self.place)
        self.assertEqual((cm.exception.code, tried), ("changed_during_archive", [True]))
        self.assertEqual(list(self.place.iterdir()), [])

    def test_the_trial_reads_little(self):
        """Three short pieces, however long the file is, and nothing is taken from them: the file is read whole afterwards."""
        self.put("film.mov", noise(3_000_000))
        real, asked = zlib.compress, []
        manifest = scan_tree(self.root)
        with patch.object(archive.zlib, "compress", lambda data, level: asked.append(len(data)) or real(data, level)), \
                open(self.tmp / "a.zip", "x+b") as raw:
            archive.write(raw, self.root, manifest)
        self.assertEqual(asked, [S] * 3)

    def refused(self, path: Path) -> None:
        for work in (lambda: bring.test_again(path), lambda: bring.bring_back(path, self.to)):
            with self.assertRaises(AriadneError):
                work()
            self.assertEqual(list(self.to.iterdir()), [])

    def test_a_bit_turned_over(self):
        """In what went in as it is, in its header and in the seal: refused by the test after packing, by the later one and on the way back."""
        self.put("photo.jpg", noise(30_000))
        raw = Path(check.make_backup(self.root, self.place)["backup"]).read_bytes()
        with zipfile.ZipFile(self.place / os.listdir(self.place)[0]) as z:
            info, index = z.getinfo("Holiday/photo.jpg"), z.start_dir
        self.assertEqual(info.compress_type, zipfile.ZIP_STORED)
        start = raw.index(noise(30_000)[:40])
        chance, bad, real = random.Random(3), self.tmp / "bad.zip", archive.write
        header = [8 * n + chance.randrange(8) for n in range(info.header_offset, start)]
        inside = [8 * n + chance.randrange(8) for n in (start, start + 29_999, *(start + chance.randrange(30_000) for _ in range(12)))]
        around = [8 * chance.randrange(index, len(raw)) for _ in range(12)] + [8 * n + 1 for n in range(len(raw) - 100, len(raw), 7)]
        for bit in header + inside + around:
            changed = bytearray(raw)
            changed[bit // 8] ^= 1 << bit % 8
            bad.write_bytes(changed)
            with self.subTest(bit=bit):
                self.refused(bad)

        for bit in header[::9] + inside[:5] + around[::5]:
            def damaged(out, root, manifest, bit=bit):
                when = real(out, root, manifest)
                out.seek(bit // 8)
                byte = out.read(1)[0]
                out.seek(bit // 8)
                out.write(bytes([byte ^ 1 << bit % 8]))
                return when
            before = sorted(os.listdir(self.place))
            with self.subTest(made_with=bit), patch.object(archive, "write", damaged):
                with self.assertRaises(AriadneError):
                    check.make_backup(self.root, self.place)
                self.assertEqual(sorted(os.listdir(self.place)), before)


if __name__ == "__main__":
    unittest.main()
