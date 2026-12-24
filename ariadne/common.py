"""Shared helpers: refusals in words, digests, and work that can be followed and stopped."""

from __future__ import annotations

import contextlib
import ctypes
import errno
import fcntl
import hashlib
import json
import locale
import os
import re
import selectors
import shutil
import stat
import struct
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO, Callable, Dict, Iterator, List, Optional, Tuple, Union

CHUNK = 1024 * 1024


class AriadneError(Exception):
    """A refusal or failure with a short reason that is safe to show on screen."""

    def __init__(self, code: str, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail

    def as_dict(self) -> Dict[str, Any]:
        out = {"code": self.code, "message": self.message}
        out.update(self.detail)
        return out


def full_sync(fd: int) -> None:
    """Wait until the disk itself has stored everything written so far.

    On macOS plain fsync only hands the data to the drive, which may still hold it in its own
    cache; F_FULLFSYNC empties that cache too. Some network disks do not offer it."""
    for sync in (lambda: os.fsync(fd), lambda: hasattr(fcntl, "F_FULLFSYNC") and fcntl.fcntl(fd, fcntl.F_FULLFSYNC)):
        try:
            sync()
        except OSError as exc:
            if exc.errno not in (errno.ENOTSUP, errno.EINVAL, errno.ENOTTY):
                raise


def full_sync_file(path: Path) -> None:
    fd = os.open(str(path), os.O_RDONLY)
    try:
        full_sync(fd)
    finally:
        os.close(fd)


def canonical_digest(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def file_digest(file: BinaryIO) -> str:
    h = hashlib.sha256()
    file.seek(0)
    for block in iter(lambda: file.read(CHUNK), b""):
        tick(bytes_=len(block))
        h.update(block)
    return h.hexdigest()


def disk_free(path: Path) -> int:
    return shutil.disk_usage(str(path)).free


def open_regular(path: Union[str, Path]) -> BinaryIO:
    """Opens an ordinary file for reading, never a link or a pipe, which could wait for ever."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "not an ordinary file")
        return os.fdopen(fd, "rb")
    except BaseException:
        os.close(fd)
        raise


# ---------------------------------------------------------------- what goes wrong, in words

ACCESS = ("macOS does not let Ariadne in there. Open System Settings, Privacy & Security, Files and Folders, "
          "switch it on for the app that runs Ariadne, usually Terminal, and try again."
          if sys.platform == "darwin" else "This account may not do that there.")
OWN = ("Its own permissions keep your account out. To change them, select it in the Finder, choose File > Get Info and open Sharing & Permissions."
       if sys.platform == "darwin" else ACCESS)
WORDS = {errno.EACCES: ("no_access", OWN), errno.EPERM: ("no_access", ACCESS),
         errno.EROFS: ("no_access", "That disk is read-only."),
         errno.ENOSPC: ("no_disk_space", "The disk is full."), errno.EDQUOT: ("no_disk_space", "The disk is full."),
         errno.ENOENT: ("missing", "Something was moved or deleted meanwhile, or its disk was taken out."),
         errno.ENXIO: ("missing", "The disk was taken out."), errno.ENODEV: ("missing", "The disk was taken out."),
         errno.EFBIG: ("trial_disk", "That disk cannot hold a file this large."),
         errno.ENAMETOOLONG: ("name", "A name or a path is too long for that disk."),
         errno.EIO: ("disk_error", "The disk reported an error.")}


def in_words(exc: BaseException) -> AriadneError:
    """Any failure as something a person can act on."""
    if isinstance(exc, AriadneError):
        return exc
    code, said = WORDS.get(getattr(exc, "errno", None) or 0, ("internal", "Ariadne could not finish (%s)." % type(exc).__name__))
    where = getattr(exc, "filename", None)
    return AriadneError(code, said, rel_path=os.fsdecode(where) if isinstance(where, (str, bytes)) else "")


def plain(text: str) -> str:
    """Names may hold codes that a terminal would obey. Those are spelled out instead."""
    return re.sub("[\x00-\x1f\x7f-\x9f\u200e\u200f\u2028-\u202e\u2066-\u2069\ud800-\udfff]", lambda m: "\\u%04x" % ord(m.group()), text)


# ---------------------------------------------------------------- long work: followed, and stopped when asked

class Work:
    """One job. Setting stopped ends it at the next step, and whatever it wrote is cleared."""

    def __init__(self) -> None:
        self.stopped = False
        self.waits = ""         # what macOS has not said yet, when that takes long
        self.tell: Optional[Callable[[str], None]] = None
        self.step(0)

    def step(self, of: int) -> None:
        """A new one, from nothing."""
        self.files, self.bytes, self.done, self.of, self.most = 0, 0, 0, of, 0.0      # done and of count work, see EACH

    def share(self) -> float:
        """How far this step is, from 0 to 1. It never goes back, also when more is left than was thought."""
        if self.of:
            self.most = max(self.most, min(1.0, self.done / self.of))
        return self.most


_here = threading.local()


@contextmanager
def working(work: Work) -> Iterator[Work]:
    """The steps of this thread belong to work from here on."""
    before, _here.work = getattr(_here, "work", None), work
    try:
        yield work
    finally:
        _here.work = before


def begin(of: int = 0) -> None:
    work = getattr(_here, "work", None)
    if work:
        work.step(of)


EACH = 256 * 1024       # opening, checking and closing one file takes about as long as reading so many bytes


def rest(of: int) -> None:
    """So much is still to do in this step, whatever was done before: one for each byte that is read, and EACH for each file."""
    work = getattr(_here, "work", None)
    if work:
        work.of = work.done + of


def tick(files: int = 0, bytes_: int = 0, weight: int = 1) -> None:
    """Called at every file and every block that is read. With weight a byte takes as long as so many that are only read."""
    work: Optional[Work] = getattr(_here, "work", None)
    if work:
        if work.stopped:
            raise AriadneError("cancelled", "Stopped. Nothing was kept, and the folder is as it was.")
        work.files += files
        work.bytes += bytes_
        work.done += files * EACH + bytes_ * weight


STUCK = 120.        # seconds in which a program of the system neither used the processor, nor read from the disk, nor said anything
LAST = 1800.        # and the end for one that works on and on without an answer
SOON = 5.           # after so long the page says what it waits for


def _worked(pid: int) -> Tuple[int, ...]:
    """What a program has used so far: time on the processor, and what it had to fetch from the disk. Nothing when that cannot be told."""
    if sys.platform != "darwin":
        return ()
    try:
        used = ctypes.create_string_buffer(512)
        if ctypes.CDLL(None).proc_pid_rusage(ctypes.c_int(pid), ctypes.c_int(0), used):
            return ()
        user, system, _, _, fetched = struct.unpack_from("=16x5Q", used.raw)
        return user, system, fetched
    except (OSError, AttributeError):
        return ()


def watch(p: subprocess.Popen[Any], stuck: float) -> Callable[..., None]:
    """To be called again and again while p runs. An error when nothing about it moved for so many seconds, or it does not end at all."""
    began = moved = time.monotonic()
    before: Any = None

    def look(said: int = 0) -> None:
        nonlocal before, moved
        now, stands = time.monotonic(), (said, _worked(p.pid))
        if stands != before:
            before, moved = stands, now
        if now - moved >= stuck or now - began >= LAST:
            raise subprocess.TimeoutExpired(p.args, now - began)
    return look


def _waits(about: str) -> None:
    work: Optional[Work] = getattr(_here, "work", None)
    if work and work.waits != about:
        work.waits = about
        if about and work.tell:
            work.tell(about)


def ask(command: List[str], stuck: Optional[float] = None, about: str = "") -> subprocess.CompletedProcess[str]:
    """Runs a program of the system. Stopping the work ends it too. With stuck it is given up when for so many seconds nothing about it moves:
    a busy computer is slow, and that is no reason. An error then, never half an answer. about says what is waited for."""
    p = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    out, said, began, look = [], 0, time.monotonic(), watch(p, stuck) if stuck else None
    pipe: Any = p.stdout
    try:
        with selectors.DefaultSelector() as ready:
            ready.register(pipe, selectors.EVENT_READ)
            listening = True
            while listening or p.poll() is None:
                tick()
                if not listening:
                    with contextlib.suppress(subprocess.TimeoutExpired):
                        p.wait(.2)
                elif ready.select(.2):
                    piece = os.read(pipe.fileno(), 65536)
                    out.append(piece)
                    said += len(piece)
                    listening = bool(piece)
                    if not listening:
                        ready.unregister(pipe)
                if look and (listening or p.poll() is None):
                    look(said)
                _waits(about if time.monotonic() - began >= SOON else "")
        tick()      # Ctrl-C in a terminal ends the program too, and what it did not say then is no answer
    except BaseException:
        p.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.wait(5)       # one that hangs in the system itself does not even end then
        raise
    finally:
        pipe.close()
        _waits("")
    text = b"".join(out).decode(locale.getpreferredencoding(False), "replace")
    return subprocess.CompletedProcess(command, p.returncode, text.replace("\r\n", "\n").replace("\r", "\n"))
