"""A backup from earlier: test it again, or bring its folder back.

Any zip file can be handed in here, also a damaged one or one that somebody made to do harm. So the
list inside is checked for its form before anything follows it, and names only lead into a new folder
that Ariadne makes itself. A folder is brought back in a hidden place first, compared there with the
list, and only then gets its name, which nothing else may have.
"""

from __future__ import annotations

import json
import os
import re
import stat
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any, BinaryIO, Callable, Dict, List, Optional, Tuple

from . import appledouble, archive, check, disk, meta
from .common import AriadneError, disk_free, file_digest, full_sync_file, open_regular, rest, tick
from .scan import check_case_collision, link_leaves
from .ziphead import end_of

MAX_INDEX = 300_000_000     # both are lists of files: a folder with a million has about half of that
MAX_LIST = 1_000_000_000
TOO_MANY = "That is more files than Ariadne can handle in one backup."
# One line of the list as Ariadne writes it. Anything else could be small in the file and huge in memory.
TEXT = rb'"[^"\\]*(?:\\.[^"\\]*)*"'
LINE = re.compile(rb' *(?:' + TEXT + rb': (?:' + TEXT + rb'|-?\d+|\[\]|\{\}|\[|\{)|\[|\]|\{|\}),?')
BIGGEST = 2 ** 63
WHOLE = {"path": str, "mode": int, "mtime_ns": int, "gid": int}
MAYBE = {"created_ns": int, "flags": int, "extra": dict, "extra_bytes": int}
MORE: Dict[str, Dict[str, type]] = {"files": {"size": int, "sha256": str}, "folders": {}, "links": {"target": str}}
HASH = re.compile("[0-9a-f]{64}")
TEST = ("test it", "The disk for the test")
KEEP = "The new folder could not be read back from the disk itself. Keep the backup."
FOREIGN = "This zip file was not made by Ariadne, so there is no list to compare it with."


def _bad(why: str = "") -> AriadneError:
    return AriadneError("archive_bad", "The list inside this backup is damaged.", why=why)


# ---------------------------------------------------------------- the list inside

def read_list(raw: BinaryIO) -> Dict[str, Any]:
    """The list of a backup, once every part of it has the form that Ariadne writes. "made" is when that was."""
    end = end_of(raw)
    if end is None:
        raise AriadneError("archive_bad", "This is not a whole zip file. It is damaged, or was not copied to its end.")
    if end.size > MAX_INDEX:
        raise AriadneError("too_large", TOO_MANY)
    with archive.reading(raw) as zf:
        found = [i for i in zf.infolist() if i.filename == archive.MANIFEST_NAME]
        if len(found) != 1:
            raise AriadneError("foreign", FOREIGN)
        info = found[0]
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) or info.file_size > _most(zf.infolist()):
            raise _bad("size")
        text = archive.Entries(raw, zf).small(archive.MANIFEST_NAME, info.file_size)
        _check_lines(text)
        told = json.loads(text.decode("ascii"))
        manifest = _checked(told)
        if archive._document(manifest) != text:
            raise _bad("form")
        archive._expected(manifest)
        manifest["made"] = archive.made_at(info)
    return manifest


def check_length(manifest: Dict[str, Any]) -> None:
    """Before anything is packed: whether the list and the index could be read again."""
    if archive.index_size(manifest) > MAX_INDEX or len(archive._document(manifest)) > MAX_LIST:
        raise AriadneError("too_large", TOO_MANY + " Choose the folders inside it one by one.")


def _most(infos: List[zipfile.ZipInfo]) -> int:
    """The longest that an honest list of these entries can be, so that a small file cannot fill the memory."""
    most, side, longest = 4096, 0, 0
    for i in infos:
        tick()
        name = len(json.dumps(i.filename))
        longest = max(longest, name)
        most += 900 + 3 * name              # its record, and up to two notes that name it again
        if i.filename.startswith(archive.SIDE + "/"):
            side += 8 * i.file_size         # an attribute takes at least 12 bytes there, and its line here at most 6 times its name and 80
        elif stat.S_ISLNK(i.external_attr >> 16):
            most += 6 * min(i.file_size, 65536)
    second = len(infos) - len({(i.CRC, i.file_size) for i in infos})        # as many can be second names, told with the first
    return min(MAX_LIST, most + second * longest + min(side, 64_000_000 + 2000 * len(infos)))


def _check_lines(text: bytes) -> None:
    at = 0
    while at < len(text):
        tick()
        end = text.find(b"\n", at)
        end = len(text) if end < 0 else end
        if not LINE.fullmatch(text, at, end):
            raise _bad("line") if b'"%s"' % archive.FORMAT.encode() in text else AriadneError("foreign", FOREIGN)
        at = end + 1


def _checked(told: Any) -> Dict[str, Any]:
    if type(told) is not dict or told.get("format") != archive.FORMAT or type(told.get("folder")) is not str:
        raise AriadneError("foreign", FOREIGN)
    if set(told) != {*archive.KINDS, "notes", "format", "folder"} or any(type(told[k]) is not list for k in (*archive.KINDS, "notes")):
        raise _bad("parts")
    top = told["folder"]
    name = archive.name_of(top)
    if "/" in top or not archive._safe(top) or not _is_text(top) or name is None:
        raise _bad("folder")
    folded: Dict[str, str] = {}
    for kind in archive.KINDS:
        for rec in told[kind]:
            tick()
            _check_record(kind, rec)
            if rec["path"] != ".":
                try:
                    check_case_collision(folded, rec["path"])
                except AriadneError:
                    raise _bad("two for one name") from None
    folders = {r["path"] for r in told["folders"]}
    if "." not in folders:
        raise _bad("top")
    for kind in archive.KINDS:
        if [r["path"] for r in told[kind]] != sorted({r["path"] for r in told[kind]}):
            raise _bad("order")
        if any(r["path"] != "." and (os.path.dirname(r["path"]) or ".") not in folders for r in told[kind]):
            raise _bad("inside")
    _check_second_names(told["files"])
    leads_out = {r["path"] for r in told["links"] if link_leaves(r["path"], r["target"])}
    for note in told["notes"]:
        if type(note) is not dict or set(note) != {"path", "note"} or type(note["path"]) is not str or note["note"] not in ("link_outside", "disk_compression"):
            raise _bad("note")
    if leads_out != {n["path"] for n in told["notes"] if n["note"] == "link_outside"}:
        raise _bad("note")
    return dict({k: told[k] for k in (*archive.KINDS, "notes")}, name=name, file_count=len(told["files"]),
                total_bytes=sum(f["size"] for f in told["files"] if "same_as" not in f))


def _check_record(kind: str, rec: Any) -> None:
    if type(rec) is not dict:
        raise _bad("record")
    must, may = {**WHOLE, **MORE[kind]}, dict(MAYBE, **({"same_as": str} if kind == "files" else {}))
    if not set(must) <= set(rec) or not set(rec) <= {*must, *may} or any(type(v) is not {**must, **may}[k] for k, v in rec.items()):
        raise _bad("record")
    path = rec["path"]
    if (path != "." or kind != "folders") and not archive._safe(path) or not all(_is_text(v) for v in rec.values() if type(v) is str):
        raise AriadneError("archive_bad", "The backup has an unsafe entry.")
    extra = rec.get("extra", {"x": "0" * 64})
    if not 0 <= rec["mode"] <= 0o777 or not 0 <= rec["gid"] < 2 ** 32 or rec.get("flags", meta.KEPT_FLAGS) & ~meta.KEPT_FLAGS \
            or any(not -BIGGEST <= rec.get(k, 0) < BIGGEST for k in ("mtime_ns", "created_ns")) or ("extra" in rec) != ("extra_bytes" in rec) \
            or not extra or not all(type(v) is str and HASH.fullmatch(v) and k and _is_text(k) and "\0" not in k for k, v in extra.items()) \
            or not 0 <= rec.get("extra_bytes", 0) <= meta.MAX_EXTRA:
        raise _bad("record")
    if kind == "files" and not (0 <= rec["size"] < BIGGEST and HASH.fullmatch(rec["sha256"])) \
            or kind == "links" and (not rec["target"] or "\0" in rec["target"]):
        raise _bad("record")


def _check_second_names(files: List[Dict[str, Any]]) -> None:
    """Two names of one file say the same about it, and the first is a file by itself."""
    first = {r["path"]: r for r in files if "same_as" not in r}
    for rec in files:
        if "same_as" in rec and {k: v for k, v in rec.items() if k != "same_as"} != dict(first.get(rec["same_as"], {}), path=rec["path"]):
            raise _bad("second name")


def _is_text(text: str) -> bool:
    try:
        text.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def _can_hold(manifest: Dict[str, Any]) -> None:
    """Said before the work, not as a failed comparison at its end."""
    every = [r for kind in archive.KINDS for r in manifest[kind]]
    if any(("created_ns" in r) != meta.MAC or not meta.MAC and (r.get("flags") or appledouble.ACL_TEXT in r.get("extra", {})) for r in every):
        raise AriadneError("other_system", "This backup was made on %s. Bring it back there, or open it with any zip program."
                           % ("another kind of computer" if meta.MAC else "a Mac"))
    if not all(meta.may_set_group(gid) for gid in {r["gid"] for r in every}):
        raise AriadneError("group", "Files in this backup belong to a group that your account is not part of. "
                                    "Open the backup with a double-click instead: that brings back everything but the group.")


def _room(manifest: Dict[str, Any], on: Path, what: str) -> None:
    need = archive.room(manifest, max(4096, os.statvfs(on).f_frsize))[1]
    need, free = need + need // 100, disk_free(on)
    if free < need:
        raise AriadneError("no_disk_space", "Not enough spare room to %s: up to %s needed, %s free." % (what, check._mb(need), check._mb(free)))


# ---------------------------------------------------------------- the one way back

def restore(raw: BinaryIO, on: Path, what: str, where: str, into: Optional[Path] = None, name: Optional[str] = None,
            mark: Optional[bytes] = None, from_disk: Optional[bool] = None, after: int = 0) -> Tuple[Dict[str, Any], Path]:
    """From a backup to a folder that was compared with its list. The test of a new backup, "Test again" and "Bring back"
    all go through here, so no limit and no check is in one of them only. Without into the folder is cleared again.
    from_disk says whether the caller has seen to it that the backup is read from the disk itself; else it is done here.
    after is what the caller still reads when this is over, which only counts for how far it is."""
    manifest = read_list(raw)
    if from_disk is None:       # the list is read once more after this, when all entries are compared with it
        from_disk = disk.forget(raw)
    size = os.fstat(raw.fileno()).st_size
    unpack = archive.work_of(manifest)["unpack"]
    rest(size - 64 + unpack + after)
    manifest["sealed"] = archive.check_seal(raw)
    rest(unpack + after)        # a backup of an earlier version has no seal that was read
    _can_hold(manifest)
    _room(manifest, on, what)
    was, temps = os.stat(on), []
    try:
        with check.OwnTemp(on) as temp:
            temps.append(temp)
            check.try_out(temp, where)
        with check.OwnTemp(on) as temp:
            temps.append(temp)
            manifest["from_disk"] = from_disk
            manifest["copy_from_disk"] = archive.unpack_open(raw, manifest, temp / "folder", mark, stays=into is not None)["from_disk"]
            manifest["view"] = check.finders(temp / "folder", manifest)
            dest = _name_it(temp / "folder", into or temp, name or manifest["name"], name is not None, next(f for f in manifest["folders"] if f["path"] == "."))
    except Exception as exc:
        exc.left = not _cleared(on, was, temps)     # type: ignore[attr-defined]
        raise
    return manifest, dest


def _cleared(on: Path, was: os.stat_result, temps: List[Path]) -> bool:
    """Looked at, not assumed: a disk that was taken out may still hold the unfinished copy."""
    try:
        return os.path.samestat(os.stat(on), was) and not any(os.path.lexists(t) for t in temps)
    except OSError:
        return False


# ---------------------------------------------------------------- test it again

@check.says_when_a_disk_goes
def test_again(backup: Path, trial: Optional[Path] = None, told: Callable[[str], None] = lambda step: None) -> Dict[str, Any]:
    """Unpacks a backup on the disk of trial and compares everything with the list inside it. Nothing is kept, and the backup is only read."""
    backup = _zip_file(backup)
    if trial and not trial.is_dir():
        raise AriadneError("missing", "The disk for the test is not there any more. Connect it again, or choose another one.", what="test")
    trial = check.real_folder(trial or Path(tempfile.gettempdir()))
    check.clear_leftovers(trial)
    with open_regular(backup) as raw:
        told("retesting")
        before = os.fstat(raw.fileno())
        manifest, _ = restore(raw, trial, *TEST, after=before.st_size)
        digest = file_digest(raw)
        _untouched(raw, backup, before)
    return {"name": manifest["name"], "backup": str(backup), "backup_bytes": before.st_size, "digest": digest, "made": manifest["made"],
            "content": check.content(manifest, manifest["view"]), "files": manifest["file_count"], "folder_bytes": manifest["total_bytes"],
            "reads": archive.work_of(manifest)["read"],
            "back": archive.groups(manifest), "sealed": manifest["sealed"], "from_disk": manifest["from_disk"], "links_outside": _leading_out(manifest)}


def _leading_out(manifest: Dict[str, Any]) -> int:
    return sum(n["note"] == "link_outside" for n in manifest["notes"])


def _zip_file(path: Path) -> Path:
    path = Path(os.path.realpath(path))
    if not os.path.lexists(path):
        raise AriadneError("missing", "That file is not there.")
    if not stat.S_ISREG(os.lstat(path).st_mode):
        raise AriadneError("foreign", "That is not a zip file.")
    if meta.in_cloud(os.lstat(path)):
        raise AriadneError("placeholder", "This backup is still with a cloud service. Download it first.")
    return path


def _untouched(raw: BinaryIO, path: Path, before: os.stat_result) -> None:
    now = os.lstat(path)
    if not os.path.samestat(now, before) or (now.st_size, now.st_mtime_ns, now.st_ctime_ns) != (before.st_size, before.st_mtime_ns, before.st_ctime_ns):
        raise AriadneError("archive_changed", "Another program changed the backup meanwhile. Try again.")


# ---------------------------------------------------------------- bring it back

@check.says_when_a_disk_goes
def bring_back(backup: Path, place: Path, name: Optional[str] = None, told: Callable[[str], None] = lambda step: None,
               stood: Tuple[int, ...] = ()) -> Dict[str, Any]:
    """The folder of a backup, as a new folder in place. Without a name it gets its old one, or the next one that is free.
    stood is how the file was when the caller looked what it is: it has to be that one still."""
    backup, place = _zip_file(backup), check.real_folder(place)
    if not os.access(place, os.W_OK):
        raise AriadneError("no_access", "Ariadne may not write there. Choose another place.")
    if name is not None and os.path.lexists(place / name):
        raise _taken(place / name)
    check.clear_leftovers(place)
    with open_regular(backup) as raw:
        if stood and check._state_of(str(backup)) != stood:
            raise AriadneError("archive_changed", "Another program changed the backup meanwhile. Try again.")
        told("bringing")
        mark = meta.download_mark(backup)
        manifest, dest = restore(raw, place, "bring it back", "That disk", place, name, mark)
    looked = time.time()
    full_sync_file(place)
    return {"name": dest.name, "folder": str(dest), "made": manifest["made"], "sealed": manifest["sealed"], "files": manifest["file_count"],
            "content": check.content(manifest, manifest["view"]), "looked": looked,
            "folder_bytes": manifest["total_bytes"], "downloaded": bool(mark), "from_disk": manifest["from_disk"] and manifest["copy_from_disk"],
            "links_outside": _leading_out(manifest)}


def _taken(path: Path) -> AriadneError:
    return AriadneError("target_exists", "There is something with that name already, and Ariadne never writes over anything. Choose a new name.",
                        rel_path=str(path))


def _name_it(made: Path, place: Path, name: str, only: bool, rec: Dict[str, Any]) -> Path:
    """From here on no stop. A folder that is locked cannot be renamed, so its own marks go on last."""
    extra, n = meta.read_extra(str(made)), 1
    meta.unlock_one(str(made), os.lstat(made))
    while True:
        end = "" if n == 1 else " %d" % n
        while len(os.fsencode(name + end)) > 255 >= len(os.fsencode(name)):       # the most a disk takes
            name = name[:-1]
        dest = place / (name + end)
        try:
            meta.rename_new_folder(made, dest)
            break
        except FileExistsError:
            if only:
                raise _taken(dest) from None
            n += 1
    try:
        meta.apply(str(dest), rec, extra)
        if meta.describe(str(dest), os.lstat(dest), ".") != rec:
            raise OSError("the folder's own marks did not come back")
    except (OSError, AriadneError) as exc:
        meta.unlock_one(str(dest), os.lstat(dest))
        meta.rename_new_folder(dest, made)      # back into the hidden place, which is cleared
        raise AriadneError("metadata_mismatch", "A tag, permission, time or lock of the folder could not be put back.") from exc
    return dest
