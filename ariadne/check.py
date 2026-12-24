"""The check of a real folder: list it, pack it somewhere else, and prove the backup by a trial
restore. The folder is only ever read: contents, names, dates of change, permissions and tags
stay as they are. macOS itself may note when files were last read.

There is no way to delete, move or change the chosen folder here, and no switch that adds one.
This module imports nothing that can: tests/test_check.py goes through every call it can reach.
"""

from __future__ import annotations

import contextlib
import errno
import fcntl
import functools
import hashlib
import math
import os
import re
import shutil
import stat
import tempfile
import time
import uuid
import zlib
from pathlib import Path
from typing import Any, BinaryIO, Callable, Dict, List, Optional, Set, Tuple

from . import archive, disk, meta
from .common import AriadneError, canonical_digest, disk_free, file_digest, full_sync, full_sync_file, in_words, open_regular, rest, tick
from .scan import manifest_digest, scan_tree

# ---------------------------------------------------------------- the two things Ariadne makes, and clears

# Hidden names, so that nobody takes them for a backup. The first part of the id is this computer's.
HERE = hashlib.sha256(meta.this_computer().encode()).hexdigest()[:6]
OWN = re.compile(r"\.ariadne-(?:trial-%s[0-9a-f]{10}|not-tested-%s[0-9a-f]{10}\.zip)" % (HERE, HERE))
TWO_DAYS = 2 * 86400
MEANWHILE = "Something in the folder changed meanwhile. Try again."
TOUCHED = "Another program changed the backup while it was tested."
PIECE = 65536


class _Own:
    """Something Ariadne made. It stays locked while in use, and only this very thing is ever removed."""

    def __init__(self, on: Path, name: str) -> None:
        while True:
            self.path = on / (name % (HERE + uuid.uuid4().hex[:10]))
            made = self._make()
            if made is None:
                continue
            self.fd = made
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:     # taken for a leftover in the moment before the lock: make another
                os.close(self.fd)
                continue
            except OSError:
                pass                    # a disk without locks
            if self.is_mine(self.path):
                return
            os.close(self.fd)

    def _make(self) -> Optional[int]:
        """Opened, or None when it was cleared as a leftover before that."""
        raise NotImplementedError

    def is_mine(self, path: Path) -> bool:
        try:
            return os.path.samestat(os.lstat(path), os.fstat(self.fd))
        except FileNotFoundError:
            return False


class OwnTemp(_Own):
    """The temporary folder for the test copy."""

    def __init__(self, on: Path) -> None:
        super().__init__(on, ".ariadne-trial-%s")

    def _make(self) -> Optional[int]:
        os.mkdir(self.path, 0o700)
        try:
            return os.open(self.path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return None

    def __enter__(self) -> Path:
        return self.path

    def __exit__(self, *exc) -> None:
        try:
            if self.is_mine(self.path):
                _clear_folder(self.path)
        finally:
            os.close(self.fd)


class OwnFile(_Own):
    """The backup while it is not tested. Only this account can read it, as the folder may be private."""

    def __init__(self, on: Path) -> None:
        super().__init__(on, ".ariadne-not-tested-%s.zip")
        self.raw: BinaryIO = os.fdopen(self.fd, "w+b")

    def _make(self) -> int:
        return os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)

    def __enter__(self) -> OwnFile:
        return self

    def digest(self) -> str:
        """Read back through the open file, so it is this one whatever happened to the name."""
        return file_digest(self.raw)

    def name_it(self, place: Path, name: str) -> Path:
        """Give it its real name, or the next one when something has that already."""
        while True:
            dest = _free_name(place, name)
            try:
                meta.rename_new(self.path, dest)
            except FileExistsError:
                continue
            self.path = dest
            return dest

    def __exit__(self, kind, *exc) -> None:
        try:
            if kind and self.is_mine(self.path):
                os.unlink(self.path)    # an unproven file must not be mistaken for a backup
        finally:
            self.raw.close()


def _clear_folder(path: Path) -> None:
    """On ExFAT and FAT32 macOS keeps marks in a second file, `._name`, that goes together with the first. So a file that was
    just listed can be gone already. That is passed over; each further try finds fewer files."""
    for _ in range(1000):
        try:
            meta.unlock(path)
            shutil.rmtree(path)
        except FileNotFoundError:
            if os.path.lexists(path):
                continue
        return
    raise OSError(errno.EIO, "cannot be cleared", str(path))


def _holds_a_name(path: Path) -> bool:
    """The small file that takes a name on a disk without a better way. Nothing else has these very words in it."""
    try:
        if os.lstat(path).st_size != len(meta.HOLDS_THE_NAME):
            return False
        with open_regular(path) as f:
            return f.read(len(meta.HOLDS_THE_NAME) + 1) == meta.HOLDS_THE_NAME
    except OSError:
        return False


def clear_leftovers(folder: Path) -> int:
    """After a power cut or a forced end, what Ariadne made is still there. A lock shows what is in use."""
    cleared = 0
    try:
        found = os.listdir(folder)
    except OSError:
        return 0
    names = [n for n in found if OWN.fullmatch(n) or n.endswith(".zip") and _holds_a_name(Path(folder) / n)]
    for name in names:
        path = Path(folder) / name
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            continue
        try:
            st = os.fstat(fd)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue
            except OSError:
                if time.time() - st.st_mtime < TWO_DAYS:
                    continue
            if st.st_uid == os.geteuid() and os.path.samestat(os.lstat(path), st):
                if name.endswith(".zip"):
                    os.unlink(path)
                else:
                    _clear_folder(path)
                cleared += 1
        except OSError:
            continue
        finally:
            os.close(fd)
    return cleared


# ---------------------------------------------------------------- before packing

def real_folder(path: os.PathLike) -> Path:
    root = Path(os.path.realpath(path))
    if not root.is_dir():
        raise AriadneError("missing", "That folder is not there.")
    if root == Path(root.anchor):
        raise AriadneError("too_large", "That is the whole disk. Choose a folder on it.")
    return root


def says_when_a_disk_goes(work: Callable[..., Dict[str, Any]]) -> Callable[..., Dict[str, Any]]:
    """Whatever goes wrong because a disk was pulled out is told as that, by its name."""
    @functools.wraps(work)
    def run(*args: Any, **more: Any) -> Dict[str, Any]:
        there = {}
        for path in [p for p in (*args, *more.values()) if isinstance(p, Path)]:
            with contextlib.suppress(OSError):
                mount = Path(os.path.realpath(path))
                while not os.path.ismount(mount):
                    mount = mount.parent
                there[mount] = os.stat(mount).st_dev
        try:
            return work(*args, **more)
        except Exception as exc:
            tries = 10 if in_words(exc).code in ("disk_error", "missing") else 1      # the system may take a moment to notice
            for n in range(tries):
                for mount, dev in there.items():
                    if not _still_there(mount, dev):
                        told = AriadneError("disk_gone", "The disk \u201c%s\u201d was disconnected. Connect it again, then try again." % mount.name)
                        told.left = True        # type: ignore[attr-defined]
                        raise told from exc
                time.sleep(.1 if n + 1 < tries else 0)
            raise
    return run


def _still_there(mount: Path, dev: int) -> bool:
    try:
        return os.stat(mount).st_dev == dev
    except OSError:
        return False


@says_when_a_disk_goes
def look(root: Path) -> Dict[str, Any]:
    """Everything in the folder, and every reason why it could not be given back."""
    refused: List[AriadneError] = []
    manifest = scan_tree(real_folder(root), with_digests=False, refused=refused)
    return {"manifest": manifest, "refused": [e.as_dict() for e in refused]}


def grouped(refused: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Each reason once, with how many it is about and the first few of them."""
    out: Dict[str, Dict[str, Any]] = {}
    for r in refused:
        row = out.setdefault(r["message"], {"message": r["message"], "count": 0, "where": []})
        row["count"] += 1
        if len(row["where"]) < 3:
            row["where"].append(r.get("rel_path", ""))
    return sorted(out.values(), key=lambda row: -row["count"])


def check_place(root: Path, place: Path, what: str = "backup") -> Path:
    """The backup goes outside the folder, also when a link or another spelling leads back in."""
    root, place = real_folder(root), real_folder(place)
    if any(os.path.samefile(root, p) for p in [place, *place.parents]):
        raise AriadneError("inside", "The %s cannot go inside the folder it protects. Choose another place." % what)
    if not os.access(place, os.W_OK):
        raise AriadneError("no_access", "Ariadne may not write there. Choose another place.")
    return place


def _free_name(place: Path, name: str) -> Path:
    n = 1
    while len(os.fsencode(name)) > 170:     # room for what is added; 255 is the most a disk takes
        name = name[:-1]
    while True:
        dest = place / ("%s backup%s.zip" % (name, "" if n == 1 else " %d" % n))
        if not os.path.lexists(dest):
            return dest
        n += 1


def _places(root: Path, place: Path, trial: Optional[Path]):
    place = check_place(root, place)
    if trial and not trial.is_dir():
        raise AriadneError("missing", "The disk for the test is not there any more. Connect it again, or choose another one.", what="test")
    trial = check_place(root, trial or Path(tempfile.gettempdir()), "test")
    for folder in {place, trial}:
        clear_leftovers(folder)
    return place, trial


@says_when_a_disk_goes
def plan(root: Path, place: Path, trial: Optional[Path] = None) -> Dict[str, Any]:
    """Before anything is packed: how much room is needed where, and whether it is there."""
    root, chosen = real_folder(root), bool(trial)
    place, trial = _places(root, place, trial)
    if chosen:          # said as soon as the disk is chosen
        with OwnTemp(trial) as temp:
            try_out(temp, DISK_FOR_THE_TEST)
    manifest = scan_tree(root, with_digests=False)
    rows, same = rooms(manifest, place, trial), meta.same_disk(place, root)
    freed, shared = manifest["private_bytes"], manifest["shared_bytes"]
    alone, test = archive.room(manifest, _block(trial))       # on a stick there is only the backup, and the test runs here
    size = guess(root, manifest) if same else 0
    about, most = max(0, freed - size), max(0, freed + shared - size)
    short = largest_file_short(manifest, place)
    return {"reads": archive.work_of(manifest)["read"],
            "rooms": rows, "backup_needs": alone + alone // 100, "test_fits": disk_free(trial) >= test + test // 100, "test_disk": disk.name(trial),
            "file_limit": short, "versions": manifest["versions"], "partly": manifest["partly"],
            "enough": not short and all(row["free"] >= row["need"] for row in rows), "same_disk": same,
            "frees_elsewhere": freed, "elsewhere_more": shared, "frees_about": about, "frees_more": most - about}


def largest_file_short(manifest: Dict[str, Any], place: Path) -> str:
    """Said before anything is packed: the backup is one file, and not every disk can hold a large one."""
    most, need = disk.largest_file(place), archive.room(manifest)[0]
    if need <= most:
        return ""
    return ("The disk \u201c%s\u201d holds no file of %s or more, and the backup is one file of up to %s. Choose another disk, or format this one as ExFAT "
            "in Disk Utility, which deletes everything on it." % (disk.name(place), _mb(most), _mb(need)))


def _block(on: Path) -> int:
    return max(4096, os.statvfs(on).f_frsize)


def guess(root: Path, manifest: Dict[str, Any]) -> int:
    """About how large the backup will be: 64 pieces, spread evenly over all contents, are packed on trial."""
    files = [f for f in manifest["files"] if f["size"]]
    total = sum(f["size"] for f in files)
    raw = packed = before = 0
    wanted = [total * (2 * n + 1) // 128 for n in range(64)]
    for f in files:
        here = [max(0, w - before) for w in wanted if w < before + f["size"]]
        wanted = wanted[len(here):]
        before += f["size"]
        if here:
            tick()
            try:
                with open_regular(root / f["path"]) as file:
                    for at in here:
                        file.seek(max(0, min(at, f["size"] - PIECE)))
                        piece = file.read(PIECE)
                        raw, packed = raw + len(piece), packed + min(len(piece), len(zlib.compress(piece, archive.COMPRESS_LEVEL)))
            except OSError:
                continue        # said later, when all of it is read
        if not wanted:
            break
    extra = sum(r.get("extra_bytes", 0) for kind in archive.KINDS for r in manifest[kind])
    return (total * packed // raw if raw else total) + extra + 300 * sum(len(manifest[kind]) for kind in archive.KINDS)


def rooms(manifest: Dict[str, Any], place: Path, trial: Path) -> List[Dict[str, Any]]:
    """The spare room both steps need at most, and what is there. Volumes that share their free space count once."""
    rows: Dict[str, Dict[str, Any]] = {}
    pools = {os.stat(p).st_dev: p for p in (place, trial)}
    names = {dev: meta.pool(p) for dev, p in pools.items()}
    zipped, unpacked = archive.room(manifest, _block(trial))
    for where, what, need in ((place, "backup", zipped), (trial, "test", unpacked)):
        row = rows.setdefault(names[os.stat(where).st_dev], {"need": 0, "free": disk_free(where), "for": [], "disk": disk.name(where)})
        row["need"] += need + need // 100
        row["for"].append(what)
    return list(rows.values())


NEEDS_APFS = "Most USB sticks cannot. The disk inside your Mac can, and any other in the newer Mac format, APFS."

DISK_FOR_THE_TEST = "The disk for the test"


def try_out(temp: Path, what: str) -> None:
    if not _holds_it_all(temp):
        raise AriadneError("trial_disk", "%s cannot hold all that a Mac keeps with a file. %s" % (what, NEEDS_APFS))


def _holds_it_all(temp: Path) -> bool:
    """A trial restore needs a disk that can hold what a Mac keeps with a file."""
    probe = temp / "probe"
    try:
        probe.write_text("x")
        os.symlink("probe", temp / "link")
        os.link(probe, temp / "second")
        rec = {"mode": 0o640, "mtime_ns": 1500000000123456789, "gid": os.getegid()}
        extra = {"user.ariadne": b"1"} if meta.MAC else {}
        meta.apply(str(probe), rec, extra)
        got = meta.describe(str(probe), os.lstat(probe), "probe")
        return all(got[k] == v for k, v in rec.items()) and got.get("extra", {}) == meta.digests(extra)
    except (OSError, AriadneError):
        return False


@says_when_a_disk_goes
def make_backup(root: Path, place: Path, trial: Optional[Path] = None,
                told: Callable[[str], None] = lambda step: None) -> Dict[str, Any]:
    """Pack root into place and prove the result with a trial restore on the disk of trial. "looked" is the time of the last look at both.
    Raises, and leaves no file, when it is not proven."""
    from . import bring  # which uses this module: the test is the same way back that it offers
    t0 = time.time()
    root = real_folder(root)
    place, trial = _places(root, place, trial)
    told("reading")
    manifest = scan_tree(root)
    bring.check_length(manifest)
    _quiet(root)
    work = archive.work_of(manifest)
    short = largest_file_short(manifest, place)
    if short:
        raise AriadneError("file_limit", short)
    for row in rooms(manifest, place, trial):
        if row["free"] < row["need"]:
            raise AriadneError("no_disk_space", "Not enough spare room for the %s: up to %s needed, %s free. "
                               "Choose another disk." % (" and the ".join(row["for"]), _mb(row["need"]), _mb(row["free"])))
    with OwnTemp(trial) as temp:
        try_out(temp, DISK_FOR_THE_TEST)
    with OwnFile(place) as made:
        told("packing")
        rest(work["pack"] + 2 * guess(root, manifest))      # read back twice, and it is about so long
        when = archive.write(made.raw, root, manifest)
        made.raw.flush()
        full_sync(made.fd)
        digest, packed = made.digest(), os.fstat(made.fd).st_size
        told("testing")
        rest(2 * packed - 64 + work["unpack"])
        try:
            with open_regular(made.path) as raw:
                from_disk = disk.forget(raw)
                if file_digest(raw) != digest:
                    raise AriadneError("archive_changed", "The disk does not hold what was written to it, or another program changed it. "
                                                          "Try again, or choose another disk.")
                told_inside, _ = bring.restore(raw, trial, *bring.TEST, from_disk=from_disk)
            if manifest_digest(told_inside) != manifest_digest(manifest) or told_inside["name"] != manifest["name"]:
                raise AriadneError("manifest_mismatch", "The list inside the backup is not the one of the folder.")
        except AriadneError as exc:
            exc.detail["failed_test"] = exc.code not in ("cancelled", "no_disk_space", "trial_disk")
            raise
        told("comparing")
        rest(packed + work["read"])
        noted = _state_of(str(made.path))
        if not made.is_mine(made.path) or made.digest() != digest:
            raise AriadneError("archive_changed", TOUCHED, failed_test=True)
        same_disk, snapshots = meta.same_disk(place, root), meta.has_snapshots(root)
        stands = as_it_stands(root)
        if manifest_digest(scan_tree(root)) != manifest_digest(manifest):
            raise AriadneError("changed", MEANWHILE)
        _quiet(root)        # and what a program that has let go since wrote through memory shows only now
        if as_it_stands(root) != stands:
            raise AriadneError("changed", MEANWHILE)
        if not made.is_mine(made.path) or _state_of(str(made.path)) != noted:       # as it was before it was read, however long ago that is
            raise AriadneError("archive_changed", TOUCHED, failed_test=True)
        looked = time.time()
        dest = made.name_it(place, manifest["name"])    # only now is it called a backup, and no stop comes after this
        full_sync_file(place)
        if not made.is_mine(dest):
            raise AriadneError("archive_changed", "Another program took the backup away.", failed_test=True)
    return {"name": manifest["name"], "backup": str(dest), "backup_bytes": packed,
            "digest": digest, "content": content(manifest, told_inside["view"]), "folder": str(root), "made": when, "files": manifest["file_count"],
            "folder_bytes": manifest["total_bytes"], "reads": work["read"], "looked": looked,
            **_freed(manifest, packed if same_disk else 0),
            "snapshots": snapshots, "back": archive.groups(manifest),
            "links_outside": sum(n["note"] == "link_outside" for n in manifest["notes"]),
            "same_disk": same_disk, "from_disk": from_disk, "grows": manifest["grows"], "versions": manifest["versions"], "partly": manifest["partly"],
            "seconds": round(time.time() - t0, 1)}


# ---------------------------------------------------------------- after the backup: does it still fit?

def spot(path: str) -> Dict[str, Any]:
    """What is needed to know it again later, also at another place: its disk and its number there.
    Of a file also its size and date, to see at once that something wrote into it."""
    mount, st = meta.mount_of(path), os.lstat(path)
    return {"mount": mount, "disk": meta.disk_number(mount), "number": st.st_ino, "born": meta.born(path), **_written(st)}


def _written(st: os.stat_result) -> Dict[str, int]:
    return {"size": st.st_size, "written": st.st_mtime_ns} if stat.S_ISREG(st.st_mode) else {"size": 0, "written": 0}


def touched(path: str, then: Dict[str, Any]) -> bool:
    """Whether a file has another size or date than when it was tested. Its bytes are compared when it is used."""
    try:
        return any(then[k] != v for k, v in _written(os.lstat(path)).items())
    except OSError:
        return False


def _is_it(st: os.stat_result, then: Dict[str, Any]) -> bool:
    """Setting an old date also moves the birth time back, but something made later is never older."""
    return st.st_ino == then["number"] and int(getattr(st, "st_birthtime", 0)) <= then["born"]


def whereabouts(path: str, then: Dict[str, Any]) -> Dict[str, str]:
    """What a look at the disk can tell about something that was at path. Nothing is said about why it is not there:
    it could be on another disk. "here" is the same folder or file, but says nothing about what is in it."""
    other = False
    try:
        st = os.lstat(path)
        other = not _is_it(st, then)
    except (FileNotFoundError, NotADirectoryError):
        pass
    except OSError:
        return {"state": "unread", "path": path}
    mount = then["mount"]
    disk = os.path.basename(mount) if mount != "/" and os.path.dirname(mount) == "/Volumes" else ""
    try:
        connected = mount == "/" or os.path.ismount(mount) and meta.disk_number(mount) == then["disk"]
        if not connected:
            return {"state": "offline", "path": path, "disk": os.path.basename(mount)}
        if not other and os.path.lexists(path):
            return {"state": "here", "path": path}
        found = meta.find_moved(mount, then["number"], then["born"])
        found = found or _renamed(path, then) or found
        whole = found is None and meta.can_find(mount)
    except OSError:
        return {"state": "unread", "path": path}
    if found is not None:
        return {"state": "trash" if "/.Trash/" in found or "/.Trashes/" in found else "moved", "path": found}
    if other:
        return {"state": "other", "path": path}
    if whole:
        return {"state": "missing", "path": path, "disk": disk}
    above = os.path.dirname(path)
    if not os.path.isdir(above):
        while not os.path.isdir(os.path.dirname(above)):
            above = os.path.dirname(above)
        return {"state": "around", "path": path, "missing": above}
    return {"state": "absent", "path": path}       # only this place was looked at


def _renamed(path: str, then: Dict[str, Any]) -> Optional[str]:
    """Not every disk can be asked for a number, but the folder that it was in can be looked through."""
    above = os.path.dirname(path)
    if then["born"] and os.path.isdir(above):
        with os.scandir(above) as inside:
            for e in inside:
                tick()
                if e.inode() == then["number"] and _is_it(e.stat(follow_symlinks=False), then):
                    return e.path
    return None


def as_it_stands(root: Path) -> str:
    """Changes with any change at all, as the system notes a time with each that no program can set back."""
    return canonical_digest(sorted([os.fsencode(p).hex(), st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns]
                                   for p, st in meta.tree(root)))


def finders(root: Path, manifest: Dict[str, Any]) -> Set[str]:
    return {r["path"] for r in manifest["files"] if meta.finders_own(str(root / r["path"]))}


def content(manifest: Dict[str, Any], view: Set[str]) -> str:
    """One digest of all that is somebody's. Opening a folder or a file makes macOS write notes of its own, and
    those change the date of the folder: that must not look like a change, or nobody believes a real one."""
    def of(rec: Dict[str, Any], folder: bool) -> Dict[str, Any]:
        extra = {k: v for k, v in rec.get("extra", {}).items() if k not in meta.SYSTEM_MARKS}
        out = {k: v for k, v in rec.items() if k not in ("extra", "extra_bytes") and not (folder and k == "mtime_ns")}
        return dict(out, extra=extra) if extra else out
    return canonical_digest({kind: [of(r, kind == "folders") for r in manifest[kind] if r["path"] not in view]
                             for kind in archive.KINDS})


def same_folder(folder: str, wanted: str) -> Tuple[str, Dict[str, Any]]:
    """Reads the folder again. "same" when all of it is as the backup lists it.
    "stands" is how it was just before, so that the caller can see a change that came meanwhile."""
    if not os.path.isdir(folder) or os.path.islink(folder):
        return "away", {}
    root = Path(folder)
    try:
        before = as_it_stands(root)
        manifest = scan_tree(root)
        return "same" if content(manifest, finders(root, manifest)) == wanted else "changed", dict(manifest, stands=before)
    except (AriadneError, OSError) as exc:
        if getattr(exc, "code", "") == "cancelled":
            raise
        return "changed" if os.path.isdir(folder) else "away", {}


def same_file(backup: str, digest: str) -> str:
    """Reads the backup again."""
    try:
        with open_regular(backup) as raw:
            before = os.fstat(raw.fileno())
            if file_digest(raw) != digest:
                return "damaged"
            now = os.lstat(backup)
            return "same" if os.path.samestat(before, now) and (before.st_size, before.st_ctime_ns) == (now.st_size, now.st_ctime_ns) else "damaged"
    except (FileNotFoundError, NotADirectoryError):
        return "gone"
    except OSError:
        return "unread"


def _state_of(path: str) -> Tuple[int, ...]:
    """Another one after any change."""
    try:
        st = os.lstat(path)
        return st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns
    except OSError:
        return ()


def still(made: Dict[str, Any], first: Callable[[Dict[str, Any]], Dict[str, Any]] = lambda now: {}) -> Dict[str, Any]:
    """Whether a folder and its backup are both as they were when the backup was tested. All of both is read again.
    Nothing may call a folder backed up before this has said "same". What it says is about the moment in which it returns: whatever else the
    caller needs to say so goes into first, which is called before the last look at both, as macOS can take minutes for an answer."""
    at = whereabouts(made["backup"], made["backup_spot"]) if "backup_spot" in made else {"state": "here"}
    if not os.path.lexists(made["backup"]):
        return {"state": "offline", "disk": at["disk"]} if at["state"] == "offline" else {"state": "gone"}
    state, manifest = same_folder(made["folder"], made["content"])
    if state == "changed" and "folder_spot" in made and whereabouts(made["folder"], made["folder_spot"])["state"] != "here":
        return {"state": "other"}       # not the folder that was backed up, so nothing is known about that one
    backup = _state_of(made["backup"])
    if state == "same":
        state = same_file(made["backup"], made["digest"])
    more: Dict[str, Any] = {}
    asked = state != "same"
    if state == "same":
        with contextlib.suppress(OSError):      # then one of the two is not there, which the last look says
            more, asked = first(manifest), True
        try:        # while the backup was read
            if meta.written(Path(made["folder"]), made["backup"]):
                state = "open"
            elif as_it_stands(Path(made["folder"])) != manifest["stands"]:
                state = "changed"
            elif _state_of(made["backup"]) != backup:       # a change through memory, right after it was read
                state = "damaged" if os.path.lexists(made["backup"]) else "gone"
        except (AriadneError, OSError) as exc:
            if getattr(exc, "code", "") == "cancelled":
                raise
            state = "open" if isinstance(exc, AriadneError) else "changed"
    return {"state": state if asked or state != "same" else "unread", "private_bytes": manifest.get("private_bytes", 0),
            "shared_bytes": manifest.get("shared_bytes", 0), "grows": manifest.get("grows"), "versions": manifest.get("versions", 0),
            "partly": manifest.get("partly", []),
            "files": manifest.get("file_count", 0), **more}


def _freed(manifest: Dict[str, Any], stays: int) -> Dict[str, int]:
    """What is sure, and what comes on top unless a changed duplicate elsewhere still uses it."""
    least = max(0, manifest["private_bytes"] - stays)
    return {"frees_at_least": least, "frees_more": max(0, manifest["private_bytes"] + manifest["shared_bytes"] - stays) - least}


def frees(made: Dict[str, Any], now: Dict[str, Any]) -> Dict[str, Any]:
    """What deleting the folder gives back, with the backup where it is."""
    folder, backup = Path(made["folder"]), Path(made["backup"])
    same = meta.same_disk(backup.parent, folder)
    return {"same_disk": same, "snapshots": meta.has_snapshots(folder), **_freed(now, os.lstat(backup).st_size if same else 0)}


def _mb(n: int) -> str:
    """Rounded up, in the way the page rounds."""
    return "%.1f GB" % (n / 1e9) if n >= 1e9 else "%.1f MB" % (max(1, math.ceil(n / 1e5)) / 10) if n < 9.95e6 else "%.0f MB" % math.ceil(n / 1e6)


def _quiet(root: Path) -> None:
    if meta.in_use(root):
        raise AriadneError("still_open", "A program still has something in this folder open for writing. "
                                         "Close it, then try again.")
