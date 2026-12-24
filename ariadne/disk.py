"""What the disk itself holds, and not what memory remembers of it.

Whatever was just written is still in memory, and a program that reads it gets it from there. So a stick
that lost half of a backup would look fine until it is plugged in again. Before a backup is read as a test,
its pages are therefore taken out of memory, and the system is asked whether really none is left. From
then on every byte can only come from the disk. The memory inside a drive cannot be looked behind.
"""

from __future__ import annotations

import ctypes
import mmap
import os
import sys
import time
from pathlib import Path
from typing import Any, BinaryIO

from .common import open_regular, tick

MAC = sys.platform == "darwin"
SHARED, READ = 1, 1                         # the same numbers on macOS and Linux
WRITE_AND_FORGET = 0x10 | 0x02              # MS_SYNC and MS_INVALIDATE of macOS
PART = 2 ** 33                              # bytes looked at in one step
IN_THE_TABLE = 3804                         # bytes of an attribute that APFS keeps in its own checked tables
TRIES = 5                                   # another program may be reading the file right now


def _system() -> Any:
    libc = ctypes.CDLL(None, use_errno=True)
    place, size, num = ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int
    for name, back, args in (("mmap", place, [place, size, num, num, num, ctypes.c_longlong]), ("munmap", num, [place, size]),
                             ("msync", num, [place, size, num]), ("mincore", num, [place, size, ctypes.c_char_p])):
        call = getattr(libc, name)
        call.restype, call.argtypes = back, args
    return libc


EVEN = bytes(n & 1 for n in range(256))     # only the lowest bit says that a page is there


def largest_file(on: Path) -> int:
    """The most bytes that one file can have there. FAT32, the format of many USB sticks, ends just below 4 GB."""
    try:
        bits = os.pathconf(on, "PC_FILESIZEBITS") if MAC else 64       # elsewhere the answer is not to be relied on
    except (OSError, ValueError):
        bits = 64
    return 2 ** (max(bits, 33) - 1) - 1


def name(place: Path) -> str:
    place = Path(os.path.realpath(place))
    while not os.path.ismount(place):
        place = place.parent
    return place.name if place.parent.name == "Volumes" else "this Mac"


def kind(on: Path) -> str:
    """The format of the disk that holds a folder, such as apfs, exfat, msdos or hfs. Empty when macOS does not say."""
    if not MAC:
        return ""
    libc = ctypes.CDLL(None)
    call = getattr(libc, "statfs$INODE64", None) or libc.statfs         # on Intel the plain name fills an older, shorter form
    call.argtypes, call.restype = [ctypes.c_char_p, ctypes.c_char_p], ctypes.c_int
    told = ctypes.create_string_buffer(4096)
    return told.raw[72:88].split(b"\0")[0].decode("ascii", "replace") if call(os.fsencode(on), told) == 0 else ""


def in_memory(fd: int, forget: bool = False) -> int:
    """How many pages of an open file are in memory. With forget they are given up first, as far as the system does that."""
    size, libc, there = os.fstat(fd).st_size, _system(), 0
    if forget and not MAC:
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)      # type: ignore[attr-defined,unused-ignore]
    for start in range(0, size, PART):
        tick()
        part = min(PART, size - start)
        at = libc.mmap(None, part, READ, SHARED, fd, start)
        if at == ctypes.c_void_p(-1).value:
            raise OSError(ctypes.get_errno(), "cannot be mapped")
        try:
            if forget and MAC and libc.msync(at, part, WRITE_AND_FORGET):
                raise OSError(ctypes.get_errno(), "cannot be given up")
            pages = ctypes.create_string_buffer((part + mmap.PAGESIZE - 1) // mmap.PAGESIZE)
            if libc.mincore(at, part, pages):
                raise OSError(ctypes.get_errno(), "cannot be asked")
            there += pages.raw.translate(EVEN).count(1)
        finally:
            libc.munmap(at, part)
    return there


def forget(raw: BinaryIO) -> bool:
    """True when what is read next comes from the disk. False when the system cannot do that or cannot tell."""
    raw.seek(0, os.SEEK_END)        # this also empties the small memory that Python keeps for the file
    try:
        os.fsync(raw.fileno())
        for n in range(TRIES):
            if n:
                time.sleep(.05 * n)
            if not in_memory(raw.fileno(), forget=True):
                return True
    except (OSError, AttributeError, ValueError):
        pass
    finally:
        raw.seek(0)
    return False


def forget_file(path: Path) -> bool:
    with open_regular(path) as f:
        return forget(f)


def forget_extra(path: Path, size: int) -> bool:
    """The same for what hangs on a file or folder, size bytes in all. A resource fork is kept like a second content.
    Other attributes no program can take out of memory: small ones are in the tables of APFS, which it checks itself;
    for larger ones the answer is no."""
    fork = path / "..namedfork/rsrc"
    held = os.lstat(fork).st_size if MAC and not path.is_symlink() and path.is_file() and os.path.lexists(fork) else 0
    return size - held <= IN_THE_TABLE and (not held or forget_file(fork))
