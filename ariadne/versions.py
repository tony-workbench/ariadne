"""The older versions of a document, as File > Revert To > Browse All Versions shows them in TextEdit, Pages or Preview.

macOS keeps them in a place of its own on the same disk, not in the file. A copy of the file has none, and they go
with the original. Ariadne can only say so. It asks macOS in the public way, NSFileVersion, and changes nothing.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import threading
import time
from pathlib import Path
from typing import Any, List, Optional

from . import meta
from .common import tick

TRACKED = 0x40      # UF_TRACKED: macOS sets it on every file that has older versions, and reports none without it
PATIENCE = 60.      # seconds for one document; nothing shows whether the other program is at work
PAUSE = 600.        # seconds in which it is not asked again after that
_silent: List[float] = []
_objc: Optional[Any] = None


class Count:
    """How many documents have older versions. A document can also be a folder that looks like a file."""

    def __init__(self) -> None:
        self.some, self.unsure = 0, False

    def add(self, path: Path, st: os.stat_result) -> None:
        if not meta.MAC or not getattr(st, "st_flags", 0) & TRACKED:
            return
        found = -1 if self.unsure else _asked(os.fsencode(path))
        self.some += found > 0
        self.unsure = found < 0

    def told(self) -> int:
        """The number, or -1 when macOS did not answer. Then the page says in general that older versions are not kept."""
        return -1 if self.unsure else self.some


def _asked(path: bytes) -> int:
    """macOS asks another of its programs, so no answer is waited for for ever."""
    if _silent and time.monotonic() - _silent[0] < PAUSE:
        return -1
    answer = [-1]

    def ask() -> None:
        with contextlib.suppress(OSError, AttributeError):
            answer[0] = _count(path)
    asking = threading.Thread(target=ask, daemon=True)
    asking.start()
    end = time.monotonic() + PATIENCE
    while asking.is_alive() and time.monotonic() < end:
        tick()
        asking.join(min(.2, PATIENCE))
    _silent[:] = [time.monotonic()] * asking.is_alive()
    return answer[0]


def _count(path: bytes) -> int:
    """How many, or -1 for no answer."""
    global _objc    # noqa: PLW0603 (loaded once)
    if _objc is None:
        ctypes.CDLL("/System/Library/Frameworks/Foundation.framework/Foundation")
        lib = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        for find in (lib.objc_getClass, lib.sel_registerName):
            find.restype, find.argtypes = ctypes.c_void_p, [ctypes.c_char_p]
        _objc = lib
    pool = _send(_objc.objc_getClass(b"NSAutoreleasePool"), b"new")
    try:
        name = _send(_objc.objc_getClass(b"NSString"), b"stringWithUTF8String:", path, kinds=[ctypes.c_char_p])
        url = _send(_objc.objc_getClass(b"NSURL"), b"fileURLWithPath:", name, kinds=[ctypes.c_void_p]) if name else None
        found = _send(_objc.objc_getClass(b"NSFileVersion"), b"otherVersionsOfItemAtURL:", url, kinds=[ctypes.c_void_p]) if url else None
        return _send(found, b"count", gives=ctypes.c_ulong) if found else -1
    finally:
        _send(pool, b"drain", gives=None)


def _send(to: Any, what: bytes, *args: Any, kinds: Optional[List[Any]] = None, gives: Any = ctypes.c_void_p) -> Any:
    lib: Any = _objc
    call = ctypes.CFUNCTYPE(gives, ctypes.c_void_p, ctypes.c_void_p, *(kinds or []))(("objc_msgSend", lib))
    return call(to, lib.sel_registerName(what), *args)
