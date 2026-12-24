"""Whether a zip file can be read from the front as well as from its index.

A zip says everything twice: in a header before each file, and in the index at the end. Python goes by
the index, unzip by both, and ditto by the headers. Only when both say the same do all of them bring
back the same files, so a zip in which one does not fit the other proves nothing.
"""

from __future__ import annotations

import os
import stat
import struct
import unicodedata
import zipfile
import zlib
from typing import BinaryIO, Dict, Iterator, List, NamedTuple, Optional, Set

from .common import tick

HEAD, HEAD_SIZE = b"PK\3\4", 30
FLAGS = 0x2 | 0x4 | 0x8 | 0x800         # how hard it was packed, sizes behind the data, names in UTF-8
VERSIONS = (10, 20, 45)
SIZES = 0x0001                          # the extra field with sizes over 4 GB
TIMES = {0x5455, 0x5855, 0x7875, 0x000a}        # dates and account numbers, which change neither name nor content
NOT_HERE = 0xFFFFFFFF
PIECE = 1 << 16


class End(NamedTuple):
    files: int
    size: int       # of the index
    start: int
    large: bool     # the form for more than 65535 files or 4 GB
    comment: bytes


def end_of(raw: BinaryIO) -> Optional[End]:
    """The record at the end of the file, or None when it does not fit the file to the byte."""
    size = raw.seek(0, os.SEEK_END)
    raw.seek(max(0, size - 65557))
    tail = raw.read(65557)
    at = tail.rfind(b"PK\5\6")
    if at < 0 or len(tail) - at < 22:
        return None
    disk, first, here, count, length, start, comment = struct.unpack("<4H2IH", tail[at + 4:at + 22])
    stop, large = size - len(tail) + at, False
    if tail[max(0, at - 20):at][:4] == b"PK\6\7":
        no, where, disks = struct.unpack("<IQI", tail[at - 16:at])
        stop, large = stop - 76, True
        if no or disks != 1 or where != stop:
            return None
        raw.seek(where)
        told = struct.unpack("<4sQ2H2I4Q", raw.read(56))
        if told[:2] != (b"PK\6\6", 44) or told[4:6] != (0, 0) or told[6] != told[7]:
            return None
        if any(small not in (full, most) for small, full, most in ((here, told[6], 0xFFFF), (count, told[7], 0xFFFF),
                                                                  (length, told[8], NOT_HERE), (start, told[9], NOT_HERE))):
            return None
        here, count, length, start = told[6:]
    if disk or first or here != count or comment != len(tail) - at - 22 or start + length != stop:
        return None
    return End(count, length, start, large, tail[at + 22:])


def _fields(extra: bytes) -> Optional[Dict[int, bytes]]:
    out: Dict[int, bytes] = {}
    while extra:
        if len(extra) < 4:
            return None
        kind, size = struct.unpack_from("<HH", extra)
        if kind in out or kind not in TIMES | {SIZES} or len(extra) < 4 + size:
            return None     # some kinds give the file another name
        out[kind], extra = extra[4:4 + size], extra[4 + size:]
    return out


def _index_fits(raw: BinaryIO, end: End) -> bool:
    """The lengths in the index lead from one entry to the next and out at its end. Python passes over it when they do not."""
    raw.seek(end.start)
    index, at = raw.read(end.size), 0
    for _ in range(end.files):
        if index[at:at + 4] != b"PK\1\2" or len(index) < at + 46:
            return False
        at += 46 + sum(struct.unpack_from("<3H", index, at + 28))
    return at == end.size


def _names_fit(infos: List[zipfile.ZipInfo]) -> bool:
    """No two for one place on a disk, none that leads out, and nothing inside a file."""
    seen: Set[str] = set()
    folders: Set[str] = set()
    above: Set[str] = set()
    for i in infos:
        name = i.filename[:-1] if i.filename.endswith("/") else i.filename
        if i.filename != i.orig_filename or "\\" in name or any(p in ("", ".", "..") for p in name.split("/")):
            return False
        key = unicodedata.normalize("NFC", name).casefold()
        if key in seen:
            return False
        seen.add(key)
        if i.filename.endswith("/"):
            folders.add(key)
        while "/" in key:
            key = key.rpartition("/")[0]
            if key in above:
                break
            above.add(key)
    return not (above & seen) - folders


def _kind_fits(i: zipfile.ZipInfo, readable: bool) -> bool:
    """A file, folder or link and, when asked, one that whoever unpacks it can read."""
    folder, told = i.filename.endswith("/"), i.external_attr >> 16
    if i.create_system not in (0, 3) or folder and i.file_size or i.internal_attr not in (0, 1) \
            or i.external_attr & 0xFFFF not in (0, 0x4000, 0x10 if folder else 0x20):
        return False
    least = 0 if not readable else 0o700 if folder else 0o400
    return i.create_system == 0 or stat.S_IFMT(told) in ((0, stat.S_IFDIR) if folder else (0, stat.S_IFREG, stat.S_IFLNK)) \
        and told & least == least and not told & 0o7000


def _moment(i: zipfile.ZipInfo) -> bytes:
    y, mo, d, h, mi, s = i.date_time
    return struct.pack("<2H", h << 11 | mi << 5 | s // 2, (y - 1980) << 9 | mo << 5 | d)


def fits(raw: BinaryIO, z: zipfile.ZipFile, readable: bool = True, plain: bool = False) -> Dict[str, int]:
    """Where the data of each entry begins, when the headers say the same as the index and lie one after the
    other from the first byte to the index. Otherwise nothing. With plain, also nothing for the form for more than 4 GB."""
    end, infos = end_of(raw), sorted(z.infolist(), key=lambda i: i.header_offset)
    if end is None or end.files != len(infos) or not _index_fits(raw, end) or not _names_fit(infos):
        return {}
    at, starts = 0, {}
    for i in infos:
        tick()
        raw.seek(at)
        head = raw.read(HEAD_SIZE)
        if i.header_offset != at or len(head) != HEAD_SIZE or i.volume or i.reserved or not _kind_fits(i, readable):
            return {}
        mark, version, flags, method = struct.unpack_from("<4s3H", head)
        crc, packed, size, name_size, extra_size = struct.unpack_from("<3I2H", head, 14)
        name = i.orig_filename.encode("utf-8" if flags & 0x800 else "cp437")
        rest = raw.read(name_size + extra_size)
        inside, outside = _fields(rest[name_size:]), _fields(i.extra)
        if mark != HEAD or version not in VERSIONS or (version, flags, method) != (i.extract_version, i.flag_bits, i.compress_type) \
                or flags & ~FLAGS or method not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) or head[10:14] != _moment(i) \
                or len(rest) != name_size + extra_size or rest[:name_size] != name or inside is None or outside is None:
            return {}
        if plain and (SIZES in inside or SIZES in outside):
            return {}
        if SIZES in inside:
            if len(inside[SIZES]) != 16:
                return {}
            small, (size, packed) = (size, packed), struct.unpack("<QQ", inside[SIZES])
            if small not in ((NOT_HERE, NOT_HERE), (size, packed)):     # older Pythons write them in both places
                return {}
        behind = flags & 0x8
        if any(here != there and not (behind and here == 0) for here, there in ((crc, i.CRC), (packed, i.compress_size), (size, i.file_size))) \
                or method == zipfile.ZIP_STORED and i.compress_size != i.file_size:
            return {}
        starts[i.filename] = at + HEAD_SIZE + len(rest)
        at = starts[i.filename] + i.compress_size
        if behind:
            raw.seek(at)
            told = raw.read(24)
            form = next((f for f in ("<4sIII", "<4sIQQ") if len(told) >= struct.calcsize(f)
                         and struct.unpack_from(f, told) == (b"PK\7\x08", i.CRC, i.compress_size, i.file_size)), None)
            if form is None:
                return {}
            at += struct.calcsize(form)
    return starts if at == end.start else {}


def times(raw: BinaryIO, i: zipfile.ZipInfo) -> List[Optional[Dict[int, bytes]]]:
    """What the header and the index tell about dates and owners. Each program believes another of the two."""
    raw.seek(i.header_offset)
    name, extra = struct.unpack_from("<2H", raw.read(HEAD_SIZE), 26)
    return [times_of(raw.read(name + extra)[name:]), times_of(i.extra)]


def times_of(extra: bytes) -> Optional[Dict[int, bytes]]:
    told = _fields(extra)
    return None if told is None else {k: v for k, v in told.items() if k != SIZES}


def contents(raw: BinaryIO, start: int, i: zipfile.ZipInfo) -> Iterator[bytes]:
    """The content of one entry. Raises when it does not end exactly where and how the zip says."""
    unpack = zlib.decompressobj(-15) if i.compress_type == zipfile.ZIP_DEFLATED else None
    left, size, crc, waiting = i.compress_size, 0, 0, b""
    while left or waiting:
        if not waiting:
            raw.seek(start + i.compress_size - left)
            waiting = raw.read(min(PIECE, left))
            if not waiting:
                raise zipfile.BadZipFile("ends too early")
            left -= len(waiting)
        if unpack:
            piece, before = unpack.decompress(waiting, PIECE), len(waiting)
            waiting = unpack.unconsumed_tail
            if unpack.unused_data or not piece and len(waiting) == before:
                raise zipfile.BadZipFile("ends before its end")
        else:
            piece, waiting = waiting, b""
        size, crc = size + len(piece), zlib.crc32(piece, crc)
        if size > i.file_size:
            raise zipfile.BadZipFile("more than it says")
        yield piece
    while unpack and not unpack.eof:        # what is still held back
        piece = unpack.decompress(b"", PIECE)
        if not piece:
            raise zipfile.BadZipFile("ends too early")
        size, crc = size + len(piece), zlib.crc32(piece, crc)
        yield piece
    if (size, crc) != (i.file_size, i.CRC):
        raise zipfile.BadZipFile("not the content it says")
