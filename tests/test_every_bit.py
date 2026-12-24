"""Not one bit of a backup can change unseen: each is turned over in turn, in a small backup of each kind."""

import os
import random
import struct
import zlib
from pathlib import Path
from unittest.mock import patch

from ariadne import archive, bring, check, meta
from ariadne.common import AriadneError
from tests.test_check import MAC, Base

ACL = b"!#acl 1\ngroup:ABCDEFAB-CDEF-ABCD-EFAB-CDEF0000000C:everyone:12:deny:delete\n"


def fill(root: Path, kind: str) -> None:
    root.mkdir()
    note = root / "a.txt"
    note.write_text("hello")
    os.utime(note, (1700000001, 1700000001))
    if kind == "links":
        os.symlink("a.txt", root / "link")
        os.link(note, root / "second name")
    elif kind == "empty":
        (root / "nothing").touch()
        (root / "no files").mkdir()
    elif kind == "rights":
        note.chmod(0o640)
    elif kind == "tags":
        meta._set_xattr(str(note), "com.apple.metadata:_kMDItemUserTags", b"bplist00\xa1\x01VRed\n6")
    elif kind == "access list":
        meta._set_acl(str(note), ACL)


class EveryBit(Base):
    def flipped(self, raw: bytes, bits) -> list:
        bad, accepted = self.tmp / "bad.zip", []
        trial = self.tmp / "trial"
        trial.mkdir(exist_ok=True)
        # the disk is not asked again for each of ten thousand files that are gone at once
        with patch.object(os, "fsync", lambda fd: None), patch.object(check, "try_out", lambda *a: None):
            for bit in bits:
                changed = bytearray(raw)
                changed[bit // 8] ^= 1 << bit % 8
                bad.write_bytes(changed)
                try:
                    bring.test_again(bad, trial)
                    accepted.append(bit)
                except AriadneError:
                    pass
        self.assertEqual(list(trial.iterdir()), [])
        return accepted

    def backup(self, kind: str) -> bytes:
        root = self.tmp / kind
        fill(root, kind)
        raw = Path(check.make_backup(root, self.place)["backup"]).read_bytes()
        good = self.tmp / "good.zip"
        good.write_bytes(raw)
        self.assertTrue(bring.test_again(good, self.tmp)["sealed"])
        return raw

    def test_each_bit_of_a_small_backup(self):
        for kind in ("links", "empty", "rights") + (("tags", "access list") if MAC else ()):
            with self.subTest(kind=kind):
                raw = self.backup(kind)
                self.assertEqual(self.flipped(raw, range(8 * len(raw))), [])

    def test_a_backup_without_the_fingerprint(self):
        """Made by an earlier version. Then the headers are compared with the list, as unzip and ditto go by them."""
        raw = self.backup("links")
        end = raw.rindex(b"PK\5\6")
        old = raw[:end + 20] + struct.pack("<H", 0)
        path = self.tmp / "old.zip"
        path.write_bytes(old)
        self.assertFalse(bring.test_again(path, self.tmp)["sealed"])
        # what is left lies inside packed data and unpacks to the very same bytes: a bit that fills up the last byte, or one that
        # makes the packing copy the same letters from another place
        with open(path, "rb") as f, archive.reading(f) as zf:
            packed = [(start, start + zf.getinfo(name).compress_size) for name, start in archive.Entries(f, zf).starts.items()]
        for bit in self.flipped(old, range(8 * len(old))):
            start, stop = next(((a, b) for a, b in packed if a <= bit // 8 < b), (0, 0))
            changed = bytearray(old)
            changed[bit // 8] ^= 1 << bit % 8
            self.assertEqual(self.unpacks_to(bytes(changed[start:stop])), self.unpacks_to(old[start:stop]), bit)

    @staticmethod
    def unpacks_to(packed: bytes) -> bytes:
        """Asked of zlib itself. Outside packed data there is nothing to unpack, which ends the test."""
        whole = zlib.decompressobj(-15)
        out = whole.decompress(packed)
        assert whole.eof and not whole.unused_data
        return out

    def test_a_sample_of_a_larger_one(self):
        root = self.tmp / "large"
        fill(root, "links")
        chance = random.Random(5)
        for n in range(60):
            (root / ("%d.bin" % n)).write_bytes(chance.randbytes(20000) if n % 2 else b"text " * 4000)
        raw = Path(check.make_backup(root, self.place)["backup"]).read_bytes()
        self.assertEqual(self.flipped(raw, [chance.randrange(8 * len(raw)) for _ in range(int(os.environ.get("ARIADNE_BITS", "1500")))]), [])

    def test_the_seal_itself(self):
        raw = self.backup("links")
        self.assertIn(archive.SEAL, raw[-110:])
        for bad in (raw + b"x", raw[:-1], raw[:-64] + b"0" * 64):
            (self.tmp / "bad.zip").write_bytes(bad)
            with self.assertRaises(AriadneError):
                bring.test_again(self.tmp / "bad.zip", self.tmp)
