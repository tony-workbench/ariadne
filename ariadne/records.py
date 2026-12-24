"""Which backups were made of which folders, over a restart of Ariadne.

One line of JSON for each, in a file of this account. A line is only a hint where to look: whoever
shows one has to compare the folder and the backup again first (check.still).
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import check
from .common import canonical_digest

MAX_READ = 4_000_000        # the newest lines count
DIGEST = re.compile("[0-9a-f]{64}")


def place() -> Path:
    told = os.environ.get("ARIADNE_RECORDS")
    if told:
        return Path(told)
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Ariadne/backups.jsonl"
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "ariadne/backups.jsonl"


def _good(rec: Any) -> bool:
    return isinstance(rec, dict) and all(isinstance(rec.get(k), str) for k in ("folder", "backup", "digest", "content")) \
        and all(os.path.isabs(rec[k]) and _usable(rec[k]) for k in ("folder", "backup")) \
        and bool(DIGEST.fullmatch(rec["digest"]) and DIGEST.fullmatch(rec["content"]) and _number(rec.get("made"))) \
        and type(rec.get("from_disk")) is bool and all(_good_spot(rec.get(k)) for k in ("folder_spot", "backup_spot"))


def _usable(path: str) -> bool:
    """A name that no system would take could stop whoever asks for it."""
    try:
        return b"\0" not in os.fsencode(path)
    except UnicodeEncodeError:
        return False


def _number(n: Any) -> bool:
    return type(n) is int and 0 <= n < 2 ** 64


def _good_spot(spot: Any) -> bool:
    return isinstance(spot, dict) and isinstance(spot.get("mount"), str) and os.path.isabs(spot["mount"]) and _usable(spot["mount"]) \
        and all(_number(spot.get(k)) for k in ("disk", "number", "born", "size", "written"))


def number(rec: Dict[str, Any]) -> str:
    return canonical_digest([rec["folder"], rec["backup"], rec["digest"]])


class Records:
    def __init__(self, file: Optional[Path] = None) -> None:
        self.file = file or place()
        self.own: List[Dict[str, Any]] = []     # what could not be written still counts until the end
        self.read: Tuple[Any, List[Dict[str, Any]]] = None, []       # the lines, and the state of the file they are from

    @staticmethod
    def note(made: Dict[str, Any]) -> Dict[str, Any]:
        """What is known of a backup right now. Every value is from made or looked up here, none from an older note."""
        rec = {k: made[k] for k in ("folder", "backup", "digest", "content", "made")}
        rec["from_disk"] = bool(made.get("from_disk"))      # else it may only have been right in memory
        rec.update(folder_spot=check.spot(made["folder"]), backup_spot=check.spot(made["backup"]))
        return rec

    def add(self, made: Dict[str, Any]) -> Dict[str, Any]:
        """Notes a backup of a folder that is there, and returns the note."""
        return self._write(self.note(made))

    def tested(self, done: Dict[str, Any]) -> None:
        """The last test of a backup counts, also when it says less than the one before and the original was not compared."""
        for rec in self.by_folder().values():
            if (rec["backup"], rec["digest"]) == (done["backup"], done["digest"]) and rec["from_disk"] != done["from_disk"]:
                self._write(dict(rec, from_disk=done["from_disk"]))

    def _write(self, rec: Dict[str, Any]) -> Dict[str, Any]:
        try:
            self.file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            # one short write at the end, so two windows do not mix; a line cut short by a power cut ends here
            fd = os.open(self.file, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
            try:
                os.write(fd, ("\n" + json.dumps(rec) + "\n").encode("ascii"))
            finally:
                os.close(fd)
        except OSError:
            self.own.append(rec)
        return rec

    def clear(self) -> None:
        """Forgets all of them. The backups stay where they are."""
        self.own, self.read = [], (None, [])
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self.file)

    def every(self) -> List[Dict[str, Any]]:
        """Oldest first. The file is read again only when it has changed."""
        try:
            with open(os.open(self.file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
                st = os.fstat(f.fileno())
                state = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns, MAX_READ)
                if state == self.read[0]:
                    return self.read[1] + self.own
                f.seek(max(0, os.fstat(f.fileno()).st_size - MAX_READ))
                lines = f.read(MAX_READ).split(b"\n")
        except OSError:
            state, lines = None, []
        out = []
        for line in lines:
            try:
                rec = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if _good(rec):
                out.append(rec)
        self.read = state, out
        return out + self.own

    def by_folder(self) -> Dict[str, Dict[str, Any]]:
        """The newest backup of each folder."""
        return {r["folder"]: r for r in self.every()}

    def newest_first(self) -> List[Dict[str, Any]]:
        """Each backup of each folder once. A new backup can have the name of an older one, which has another name now."""
        return list({number(r): r for r in self.every()}.values())[::-1]

    def of(self, digest: str) -> Optional[Dict[str, Any]]:
        """Where a backup with this very content came from. A copy of it has the same."""
        return next((r for r in reversed(self.every()) if r["digest"] == digest), None)
