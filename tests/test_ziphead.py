"""A zip proves something only when every unzip program would bring back the same from it."""

import io
import os
import random
import shutil
import struct
import subprocess
import zipfile
from unittest.mock import patch

from ariadne import archive, check, facts, ziphead
from ariadne.scan import scan_tree
from tests.helpers import unpack_and_check
from tests.test_check import Base

WANT = {"a.jpg": b"a line of text " * 20, "trip/b.jpg": bytes(range(60))}
TOOLS = [t for t in (["unzip", "-qq", "-o", "bad.zip", "-d", "out"], ["ditto", "-x", "-k", "bad.zip", "out"]) if shutil.which(t[0])]


def proven(raw):
    """As facts.py does: headers and index alike, then each content to its end."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            starts = ziphead.fits(io.BytesIO(raw), z)
            got = {i.filename: b"".join(ziphead.contents(io.BytesIO(raw), starts[i.filename], i)) for i in z.infolist() if i.filename in starts}
    except Exception:
        return False
    return {n[len("photos/"):]: v for n, v in got.items() if n.startswith("photos/") and not n.endswith("/")} == WANT


class Heads(Base):
    def setUp(self):
        super().setUp()
        self.photos = self.tmp / "photos"
        (self.photos / "trip").mkdir(parents=True)
        for name, content in WANT.items():
            (self.photos / name).write_bytes(content)

    def zips(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for name in WANT:
                z.write(self.photos / name, "photos/" + name)
        yield "python", out.getvalue()
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for name, content in WANT.items():      # as Ariadne packs; Python 3.9 and 3.15 write this differently
                with z.open(zipfile.ZipInfo("photos/" + name), "w", force_zip64=True) as f:
                    f.write(content)
        yield "with room for large sizes", out.getvalue()
        for name, command in (("zip", "zip -qr made.zip photos"), ("piped", "zip -qr - photos | cat > made.zip"),
                              ("ditto", "ditto -c -k --sequesterRsrc --keepParent photos made.zip")):
            if shutil.which(command.split()[0]):
                subprocess.run(command, shell=True, cwd=self.tmp, check=True)
                yield name, (self.tmp / "made.zip").read_bytes()
                (self.tmp / "made.zip").unlink()

    def unpacked(self, tool, raw):
        (self.tmp / "bad.zip").write_bytes(raw)
        subprocess.run(tool, cwd=self.tmp, capture_output=True, stdin=subprocess.DEVNULL)
        out = self.tmp / "out/photos"
        got = {p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file() and os.access(p, os.R_OK)} if out.exists() else {}
        shutil.rmtree(self.tmp / "out", ignore_errors=True)
        return got

    def test_every_bit_turned_over(self):
        """Refused, or unzip and ditto bring back everything all the same."""
        for name, raw in self.zips():
            self.assertTrue(proven(raw), name)
            taken = [k for k in range(len(raw) * 8) if proven(raw[:k // 8] + bytes([raw[k // 8] ^ 1 << k % 8]) + raw[k // 8 + 1:])]
            self.assertLess(len(taken), len(raw) * 8 // 2, name)
            for k in random.Random(3).sample(taken, min(60, len(taken))):
                bad = raw[:k // 8] + bytes([raw[k // 8] ^ 1 << k % 8]) + raw[k // 8 + 1:]
                (self.tmp / "photos.zip").write_bytes(bad)
                if not facts.describe(self.photos)["again"]:       # a link in place of a file, or other permissions
                    continue
                for tool in TOOLS:
                    self.assertEqual(self.unpacked(tool, bad), WANT, (name, tool[0], k))

    def test_a_header_that_says_something_else(self):
        """The index is whole each time, so Python reads all of it."""
        raw = next(self.zips())[1]
        second = raw.index(b"PK\3\4", 4)
        index = raw.index(b"PK\1\2")
        end = raw.index(b"PK\5\6")

        def later(by):
            """The same index for data that begins later."""
            out = bytearray(raw[index:])
            for at in (0, out.index(b"PK\1\2", 4)):
                struct.pack_into("<I", out, at + 42, struct.unpack_from("<I", out, at + 42)[0] + by)
            struct.pack_into("<I", out, end - index + 16, index + by)
            return bytes(out)
        cases = {"another name": raw.replace(b"photos/a.jpg", b"photos/x.jpg", 1), "no mark": b"XX" + raw[2:],
                 "another size": raw[:22] + b"\1" + raw[23:], "another way of packing": raw[:8] + b"\0\0" + raw[10:],
                 "second header gone": raw[:second] + b"\0\0\0\0" + raw[second + 4:],
                 "something before": b"more" + raw[:index] + later(4), "something between": raw[:index] + b"more" + raw[index:end + 16]
                 + struct.pack("<I", index + 4) + raw[end + 20:], "something behind": raw + b"more"}
        for name, bad in cases.items():
            with zipfile.ZipFile(io.BytesIO(bad)) as z:
                self.assertEqual(len(z.infolist()), 2, name)
            self.assertFalse(proven(bad), name)

    def test_the_folder_beside_such_a_zip_gets_no_verdict(self):
        raw = next(self.zips())[1]
        for bad, said in ((raw, True), (raw.replace(b"photos/a.jpg", b"photos/x.jpg", 1), False), (b"XX" + raw[2:], False)):
            (self.tmp / "photos.zip").write_bytes(bad)
            os.utime(self.tmp / "photos.zip")
            self.assertEqual(bool(facts.describe(self.photos)["again"]), said)

    def test_a_backup_with_a_damaged_header_fails(self):
        """In the date, which Python takes from the index only."""
        made = check.make_backup(self.photos, self.place)
        listed = scan_tree(self.photos)
        unpack_and_check(archive.Path(made["backup"]), listed, self.tmp / "good")
        with open(made["backup"], "r+b") as f:
            f.seek(10)
            f.write(b"XX")
        with zipfile.ZipFile(made["backup"]) as z:
            self.assertIsNone(z.testzip())
        with self.assertRaisesRegex(archive.AriadneError, "damaged"):
            unpack_and_check(archive.Path(made["backup"]), listed, self.tmp / "out")

    def test_the_large_form(self):
        """More files than the small form can count."""
        many = self.tmp / "many"
        many.mkdir()
        with patch.object(zipfile, "ZIP_FILECOUNT_LIMIT", 3):
            for n in range(6):
                (many / str(n)).write_text(str(n))
            made = check.make_backup(many, self.place)
        with open(made["backup"], "rb") as raw:
            end = ziphead.end_of(raw)
        self.assertTrue(end and end.large)
        self.assertEqual(check.still(made)["state"], "same")

    def test_a_file_with_two_names_counts_once(self):
        """In the list, on the next page and one folder up."""
        work = self.tmp / "top/work"
        work.mkdir(parents=True)
        (work / "a").write_bytes(b"x" * 4_000_000)
        os.link(work / "a", work / "b")
        self.assertEqual([facts.describe(work)["bytes"], facts.describe(work.parent)["bytes"], scan_tree(work)["total_bytes"]], [4_000_000] * 3)
