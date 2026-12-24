"""Data that several files share: a duplicate made in the Finder takes no room until one of the two is changed.

Brought back, each file has its own data. And deleting a folder frees shared data only when nothing outside uses it.
macOS says how many whole duplicates there are, so those outside are known. A duplicate that was changed since
shares the rest with no word about it. What only seems to be shared inside is therefore told apart from what is sure.
"""

from __future__ import annotations

import bisect
import ctypes
import errno
import fcntl
import os
import struct
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import meta
from .common import open_regular, tick

CLONE, FLAGS, COUNT = 0x100, 0x200, 0x1000      # of getattrlist: which data, how it is kept, and how many files have the very same
MAY_SHARE = 0x1
WHERE = 65                                      # F_LOG2PHYS_EXT: from where on the disk, and how far without a break


def _told(path: Path) -> Optional[Tuple[int, int]]:
    """Which data the file has and how many files have the same, or nothing when it shares none."""
    request, buf = struct.pack("=HHIIIII", 5, 0, 0, 0, 0, 0, CLONE | FLAGS | COUNT), ctypes.create_string_buffer(24)
    if meta._darwin_libc().getattrlist(os.fsencode(path), request, buf, 24, 0x1 | 0x20):
        return None
    size, which, flags, count = struct.unpack("=IQQI", buf.raw)
    return (which, count) if size == 24 and flags & MAY_SHARE else None


def _places(path: Path, size: int, block: int) -> Optional[List[Tuple[int, int]]]:
    """Where on the disk its data lies, or nothing when that cannot be told, as with compressed files. Holes lie nowhere."""
    out, at, end = [], 0, 0
    try:
        with open_regular(path) as f:
            while at < size:
                tick()
                if at >= end:           # on to the next stretch that holds something
                    try:
                        at = os.lseek(f.fileno(), at, os.SEEK_DATA)
                    except OSError as exc:
                        if exc.errno == errno.ENXIO:
                            break       # only a hole is left
                        raise
                    end = min(size, os.lseek(f.fileno(), at, os.SEEK_HOLE))
                _, long, start = struct.unpack("=Iqq", fcntl.fcntl(f.fileno(), WHERE, struct.pack("=Iqq", 0, end - at, at)))
                if long <= 0:
                    return None
                if start >= 0:          # else set aside for the file and never written, so nobody shares it
                    out.append((start, start + -(-long // block) * block))
                at += long
    except OSError:
        return None
    return out


class Shared:
    """What deleting a set of files frees. The list, the plan and the result all ask here, so they cannot disagree."""

    def __init__(self, block: int) -> None:
        self.block, self.private = block, 0     # private: what these files share with nothing, so it is free for sure
        self.files: List[Tuple[Path, os.stat_result, int, int, int]] = []

    def add(self, path: Path, st: os.stat_result) -> None:
        private = meta.private_bytes(str(path), st)
        self.private += private
        told = _told(path) if meta.MAC and st.st_size else None
        if told:
            self.files.append((path, st, private, *told))

    def sums(self) -> Dict[str, int]:
        """files that share with another one here; saved, what they take less than each by itself; maybe, what is shared only
        here as far as can be told, so that deleting all of them frees it unless a changed duplicate elsewhere uses it."""
        inside: Dict[int, int] = {}
        for _, _, _, which, _ in self.files:
            inside[which] = inside.get(which, 0) + 1
        edges: List[Tuple[int, int, int]] = []
        places: List[List[Tuple[int, int]]] = []
        unsaid: Dict[int, int] = {}             # room set aside that lies at no place, once for each data
        twice: List[Tuple[int, int]] = []       # what lies in more than one file here, from where to where
        saved = maybe = blindly = 0
        blind: Dict[int, Tuple[int, int, int]] = {}
        mapped: List[Tuple[int, int, int, int]] = []
        for path, st, private, which, count in self.files:
            taken, others = _places(path, st.st_size, self.block), int(count > inside[which])
            if taken is None or sum(b - a for a, b in taken) > st.st_blocks * 512:
                blind[which] = st.st_blocks * 512 - private, others, inside[which]
                continue
            places.append(taken)
            mapped.append((which, others, st.st_blocks * 512 - private, st.st_blocks * 512 - sum(b - a for a, b in taken)))
            for a, b in taken:
                edges += [(a, 1, others), (b, -1, -others)]
        here = known = last = 0
        for at, one, other in sorted(edges):
            if here > 1 and at > last:
                twice.append((last, at))
                saved += (here - 1) * (at - last)
                maybe += 0 if known else at - last
            here, known, last = here + one, known + other, at
        for size, others, n in blind.values():
            saved += (n - 1) * size
            maybe += 0 if others else size      # also when nobody can tell with whom it is shared
            blindly += n if n > 1 else 0
        for taken, (which, others, shares, left) in zip(places, mapped):
            told = sum(_both(twice, a, b) for a, b in taken)
            unsaid[which] = max(unsaid.get(which, 0), 0 if others else min(left, max(0, shares - told)))
        maybe += sum(unsaid.values())
        files = blindly + sum(any(_both(twice, a, b) for a, b in taken) for taken in places)
        return {"files": files, "saved": saved, "maybe": maybe}


def _both(ranges: List[Tuple[int, int]], a: int, b: int) -> int:
    """How much of a to b lies in these ranges, which are in order and apart."""
    n, much = bisect.bisect_left(ranges, (b, 0)) - 1, 0
    while n >= 0 and ranges[n][1] > a:
        much += min(b, ranges[n][1]) - max(a, ranges[n][0])
        n -= 1
    return much
