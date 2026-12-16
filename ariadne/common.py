"""Shared helpers: paths, atomic JSON files, digests, the event log and fault injection."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

MIB = 1024 * 1024
_EVENT_LOCK = threading.Lock()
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


class Layout:
    """Folder layout of one demo base folder.

    base/
      workspace/            sample workspace quota root (logical file sizes)
        projects/shop-app   the registered project
        fixed/              other fixed files (not managed)
        archives/ receipts/ preview/ render-cache/ staging/
        .ariadne/           state, registry, events (counted in the quota)
      scratch/              isolated trial-restore space (outside the quota)
      remote/               simulated remote copy, fetched during setup
      not-scanned/          fake secret folder outside the scan root
    """

    def __init__(self, base: os.PathLike) -> None:
        self.base = Path(base).resolve()
        self.workspace = self.base / "workspace"
        self.projects = self.workspace / "projects"
        self.fixed = self.workspace / "fixed"
        self.archives = self.workspace / "archives"
        self.receipts = self.workspace / "receipts"
        self.preview = self.workspace / "preview"
        self.render_cache = self.workspace / "render-cache"
        self.staging = self.workspace / "staging"
        self.control = self.workspace / ".ariadne"
        self.scratch = self.base / "scratch"
        self.remote = self.base / "remote"
        self.not_scanned = self.base / "not-scanned"
        self.pristine = self.base / "pristine"

    @property
    def state_file(self) -> Path:
        return self.control / "state.json"

    @property
    def registry_file(self) -> Path:
        return self.control / "registry.json"

    @property
    def events_file(self) -> Path:
        return self.control / "events.jsonl"

    @property
    def opens_file(self) -> Path:
        return self.control / "opens.jsonl"

    @property
    def model_log(self) -> Path:
        return self.control / "model-requests.jsonl"

    @property
    def lock_file(self) -> Path:
        return self.control / "exec.lock"

    def project_dir(self, rel: str) -> Path:
        return self.workspace / rel


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def new_id(prefix: str) -> str:
    return "%s-%s" % (prefix, uuid.uuid4().hex[:10])


def fsync_dir(path: Path) -> None:
    try:
        fd = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(".%s.tmp-%d" % (path.name, os.getpid()))
    payload = json.dumps(data, indent=1, sort_keys=True).encode("utf-8")
    with open(tmp, "wb") as fh:
        fh.write(payload)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    fsync_dir(path.parent)


def read_json(path: Path, default: Any = None) -> Any:
    try:
        with open(path, "rb") as fh:
            return json.loads(fh.read().decode("utf-8"))
    except FileNotFoundError:
        return default


def canonical_digest(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def file_digest(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(CHUNK)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def event_hash(prev: str, event: Dict[str, Any]) -> str:
    body = {k: v for k, v in event.items() if k != "h"}
    raw = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(prev.encode("ascii") + raw).hexdigest()


def append_event(layout: Layout, kind: str, **data: Any) -> Dict[str, Any]:
    """Append one time-ordered event. Events are the source for the replay.

    Each event carries h = sha256(previous h + event), so a removed or edited line is
    found by the replay check."""
    layout.control.mkdir(parents=True, exist_ok=True)
    with _EVENT_LOCK:
        return _append_locked(layout, kind, data)


def _append_locked(layout: Layout, kind: str, data: Dict[str, Any]) -> Dict[str, Any]:
    seq, prev = 1, "0" * 64
    last = _last_line(layout.events_file)
    if last:
        try:
            ev = json.loads(last)
            seq, prev = int(ev["seq"]) + 1, ev["h"]
        except (ValueError, KeyError):
            pass
    event = {"seq": seq, "t": round(time.time(), 3), "at": now_iso(), "kind": kind}
    event.update(data)
    event["h"] = event_hash(prev, event)
    with open(layout.events_file, "ab") as fh:
        fh.write((json.dumps(event, sort_keys=True) + "\n").encode("utf-8"))
        fh.flush()
        os.fsync(fh.fileno())
    return event


def _last_line(path: Path) -> Optional[str]:
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            back = min(size, 65536)
            fh.seek(size - back)
            lines = [x for x in fh.read().split(b"\n") if x.strip()]
            return lines[-1].decode("utf-8") if lines else None
    except FileNotFoundError:
        return None


def read_events(path: Path) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    try:
        with open(path, "rb") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    out.append(json.loads(line.decode("utf-8")))
    except FileNotFoundError:
        pass
    return out


def crash_point(name: str) -> None:
    """Fault injection for the rehearsal table: kill the process at a named point.

    Only active when ARIADNE_CRASH_AT names this point. Used by tests/test_faults.py.
    """
    if os.environ.get("ARIADNE_CRASH_AT") == name:
        os._exit(137)


def walk_files(root: Path) -> Iterator[Path]:
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            yield Path(dirpath) / name


def logical_size(root: Path, exclude: Optional[Path] = None) -> int:
    """Sum of logical file sizes under root (symlinks not followed)."""
    total = 0
    if not root.exists():
        return 0
    for dirpath, dirs, files in os.walk(root):
        if exclude is not None and Path(dirpath) == exclude:
            dirs[:] = []
            continue
        for name in files:
            try:
                st = os.lstat(os.path.join(dirpath, name))
            except FileNotFoundError:
                continue
            total += st.st_size
    return total


def mib(n: int) -> float:
    return round(n / MIB, 1)
