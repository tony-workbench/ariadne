"""Lossless archive: an ordinary zip, and unpacking it again with full checks.

    <folder>/...                    every file, folder and link under its own name
    __MACOSX/<folder>/.../._<name>  Finder tags, resource forks, access lists: Apple's own layout
    ariadne-manifest.json           size, SHA-256, exact times, flags and hard links of every entry

"ditto -x -k backup.zip place", which is part of macOS, brings back both parts. Common unzip programs
bring back names, contents, dates, permissions and links; simple ones, such as Python's zipfile, only
names and contents. What a zip has no place for is lost in all of them: hidden and locked marks,
creation times, parts of a second in times, and hard links, which become separate files. The
manifest lists those, and Ariadne puts them back.
"""

from __future__ import annotations

import calendar
import contextlib
import errno
import hashlib
import io
import json
import os
import stat
import struct
import time
import zipfile
import zlib
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO, Dict, Iterator, List, Optional, Tuple

from . import appledouble, disk, meta, ziphead
from .common import CHUNK, EACH, AriadneError, full_sync_file, open_regular, rest, tick
from .scan import manifest_digest, scan_tree

COMPRESS_LEVEL = 6
SAMPLE = 64 * 1024
PACKING = 8         # a byte that is packed and written takes about as long as so many that are read
FORMAT = "ariadne-2"
MANIFEST_NAME = "ariadne-manifest.json"
SIDE = "__MACOSX"
KINDS = ("files", "folders", "links")
TAIL = "-folder"
SEAL = b"Ariadne backup, sha256 of all before: "      # and 64 digits, at the very end of the zip


def _set_level(info: zipfile.ZipInfo) -> None:
    """Python 3.13+ names the slot compress_level; 3.9 - 3.12 name it _compresslevel."""
    for attr in ("compress_level", "_compresslevel"):
        try:
            setattr(info, attr, COMPRESS_LEVEL)
            return
        except AttributeError:
            continue
    raise AriadneError("archive_bad", "This Python cannot set the zip compression level.")


# ---------------------------------------------------------------- layout inside the zip

def _taken(name: str) -> bool:
    """A name that stands for something else in the zip, also in capitals, or one made from it by _top."""
    while name.endswith(TAIL):
        name = name[:-len(TAIL)]
    return name.casefold() in ("", SIDE.casefold(), MANIFEST_NAME)


def _top(manifest: Dict[str, Any]) -> str:
    return manifest["name"] + TAIL if _taken(manifest["name"]) else manifest["name"]


def name_of(top: str) -> Optional[str]:
    """The other way round. None for a name that _top does not make."""
    if not _taken(top):
        return top
    return top[:-len(TAIL)] if top.endswith(TAIL) else None


def _member(top: str, rel: str) -> str:
    return top if rel == "." else "%s/%s" % (top, rel)


def _side_member(top: str, rel: str) -> str:
    path = PurePosixPath(_member(top, rel))
    return (PurePosixPath(SIDE) / path.parent / ("._" + path.name)).as_posix()


def _info(name: str, mode: int, mtime_ns: int) -> zipfile.ZipInfo:
    """Whole seconds in the zip, so other tools show the right date; the manifest is exact."""
    seconds = mtime_ns // 10 ** 9
    # zip keeps local time and knows the years 1980 to 2107 only
    when = time.localtime(min(max(seconds, 315619200), 4354732800))[:6]
    info = zipfile.ZipInfo(name, date_time=when)
    info.create_system = 3
    info.external_attr = mode << 16
    if stat.S_ISDIR(mode):
        info.external_attr |= 0x10
    else:
        info.compress_type = zipfile.ZIP_DEFLATED
        _set_level(info)    # a hand-made ZipInfo ignores ZipFile(compresslevel=...)
    if -2 ** 31 <= seconds < 2 ** 31:
        # the same moment twice, in universal time: UT for most tools, UX because ditto reads only that
        info.extra = struct.pack("<HHBi", 0x5455, 5, 1, seconds) + struct.pack("<HHii", 0x5855, 8, seconds, seconds)
    return info


def _next(zf: zipfile.ZipFile, name: str, mode: int, mtime_ns: int) -> zipfile.ZipInfo:
    """For the entry written now. Behind the first 2 GB Python asks for the large form in the index only, and a header that says
    something else than the index counts as damage. So the header says it too."""
    info = _info(name, mode, mtime_ns)
    if zf.start_dir > zipfile.ZIP64_LIMIT:
        info.extract_version = zipfile.ZIP64_VERSION
    return info


def _document(manifest: Dict[str, Any]) -> bytes:
    body = {k: manifest[k] for k in KINDS + ("notes",)}
    return json.dumps(dict(body, format=FORMAT, folder=_top(manifest)), indent=1, sort_keys=True).encode("utf-8")


# ---------------------------------------------------------------- write

def write(raw: BinaryIO, root: Path, manifest: Dict[str, Any]) -> int:
    """Write everything the manifest lists into raw. Every byte is hashed again while it is packed. Returns when that was."""
    top = _top(manifest)
    with zipfile.ZipFile(raw, "w", allowZip64=True) as zf:
        zf.comment = SEAL + b"0" * 64
        for rec in manifest["folders"]:
            zf.writestr(_next(zf, _member(top, rec["path"]) + "/", stat.S_IFDIR | rec["mode"], rec["mtime_ns"]), b"")
        for rec in manifest["files"]:
            _pack_file(zf, root / rec["path"], _member(top, rec["path"]), rec)
        for rec in manifest["links"]:
            if os.readlink(root / rec["path"]) != rec["target"]:
                raise _changed()
            zf.writestr(_next(zf, _member(top, rec["path"]), stat.S_IFLNK | 0o777, rec["mtime_ns"]),
                        rec["target"].encode("utf-8"))
        for rec in [r for kind in KINDS for r in manifest[kind] if r.get("extra")]:
            extra = meta.read_extra(str(root / rec["path"]))
            if meta.digests(extra) != rec["extra"]:
                raise _changed()
            zf.writestr(_next(zf, _side_member(top, rec["path"]), stat.S_IFREG | 0o644, rec["mtime_ns"]),
                        appledouble.pack(extra))
        now = int(time.time())      # the date of the list is the date of the backup, wherever it is copied to
        zf.writestr(_next(zf, MANIFEST_NAME, stat.S_IFREG | 0o644, now * 10 ** 9), _document(manifest))
    raw.flush()
    rest(2 * raw.seek(0, os.SEEK_END) - 64)     # all before the seal here, and all once more by whoever asked for it
    digest = _all_before(raw)
    raw.seek(-64, os.SEEK_END)
    raw.write(digest)
    return now


def _all_before(raw: BinaryIO) -> bytes:
    h, left = hashlib.sha256(), raw.seek(0, os.SEEK_END) - 64
    raw.seek(0)
    while left > 0:
        block = raw.read(min(CHUNK, left))
        if not block:
            raise OSError(errno.EIO, "the file ends too early")
        tick(bytes_=len(block))
        h.update(block)
        left -= len(block)
    return h.hexdigest().encode("ascii")


def check_seal(raw: BinaryIO) -> bool:
    """Whether not one byte of the file has changed since it was made. The content is compared too, but a zip also holds
    dates and permissions for other programs, which a comparison of the content does not see.
    False for a backup of an earlier version, which has no seal."""
    end = ziphead.end_of(raw)
    if end is not None and not end.comment:
        return False
    if end is None or end.comment != SEAL + _all_before(raw):
        raise AriadneError("archive_bad", "This backup has changed since it was made.")
    return True


def made_at(info: zipfile.ZipInfo) -> int:
    """When the backup was made, from the entry of its list."""
    told = (ziphead.times_of(info.extra) or {}).get(0x5455, b"")        # behind the first 2 GB something else stands before it
    return struct.unpack("<i", told[1:])[0] if len(told) == 5 and told[0] == 1 else 0


def work_of(manifest: Dict[str, Any]) -> Dict[str, int]:
    """How much there is to do, as tick counts it. A file with two names is read, packed and unpacked under each."""
    size, files = sum(f["size"] for f in manifest["files"]), len(manifest["files"])
    read = size + EACH * (sum(len(manifest[kind]) for kind in KINDS) - 1)       # all but the folder itself
    return {"read": read, "pack": PACKING * size + EACH * files, "unpack": size + EACH * files + read}


def index_size(manifest: Dict[str, Any]) -> int:
    """How long the index of the backup will be, or a little less when the zip is larger than 2 GB. Never more."""
    top, total = _top(manifest), 0

    def entry(name: str, mtime_ns: int) -> int:
        return 46 + len(name.encode("utf-8")) + len(_info(name, 0, mtime_ns).extra)
    for kind in KINDS:
        for rec in manifest[kind]:
            total += entry(_member(top, rec["path"]) + "/" * (kind == "folders"), rec["mtime_ns"])
            if rec.get("extra"):
                total += entry(_side_member(top, rec["path"]), rec["mtime_ns"])
    return total + entry(MANIFEST_NAME, int(time.time()) * 10 ** 9)


def room(manifest: Dict[str, Any], block: int = 4096) -> Tuple[int, int]:
    """The most a backup of the listed entries can take, and the most its trial restore can take on a
    disk that hands out space in blocks. Contents that do not shrink are stored about as they are."""
    top, zipped, unpacked = _top(manifest), 0, 0
    for kind in KINDS:
        for rec in manifest[kind]:
            name = len(os.fsencode(_member(top, rec["path"])))
            size, extra = rec.get("size", 0), rec.get("extra_bytes", 0)
            # the name stands in the zip twice, with about 200 bytes around it; the list needs some 400 more
            zipped += size + size // 1000 + 600 + 5 * name + 100 * len(rec.get("extra", {}))
            if extra:
                zipped += extra + extra // 1000 + 600 + 2 * name
            unpacked += sum(-(-n // block) * block for n in (size, extra)) + 1024
            if kind == "folders":
                unpacked += block
    return zipped + 65536, unpacked + 2 * 1024 * 1024


def _changed() -> AriadneError:
    return AriadneError("changed_during_archive", "A file changed while it was packed. The original is kept.")


def _as_it_is(fin: BinaryIO, size: int) -> bool:
    """Photos, films and music are packed already. Packing them again takes most of the time and saves nothing. So the start, the middle
    and the end are packed on trial, of a small file all of it, and when each of them saves less than 2 percent the file goes in as it is.
    This only chooses the form: what goes in is read and hashed from the start afterwards."""
    places = [0, (size - SAMPLE) // 2, size - SAMPLE] if size > 3 * SAMPLE else range(0, max(size, 1), SAMPLE)
    for at in places:
        fin.seek(at)
        piece = fin.read(SAMPLE)
        if len(zlib.compress(piece, COMPRESS_LEVEL)) <= .98 * len(piece):
            return False
    return True


def _pack_file(zf: zipfile.ZipFile, src: Path, name: str, rec: Dict[str, Any]) -> None:
    """A hard link is packed with its content too, so another unzip tool shows it whole."""
    h, n = hashlib.sha256(), 0
    tick(files=1)
    info = _next(zf, name, stat.S_IFREG | rec["mode"], rec["mtime_ns"])
    with open_regular(src) as fin:
        if _as_it_is(fin, rec["size"]):
            info.compress_type = zipfile.ZIP_STORED
        fin.seek(0)
        with zf.open(info, "w", force_zip64=True) as fout:
            for block in iter(lambda: fin.read(CHUNK), b""):
                n += len(block)
                tick(bytes_=len(block), weight=PACKING)
                h.update(block)
                fout.write(block)
    if n != rec["size"] or h.hexdigest() != rec["sha256"]:
        raise _changed()


# ---------------------------------------------------------------- unpack

def _expected(manifest: Dict[str, Any]) -> Dict[str, Tuple[str, Dict[str, Any]]]:
    """Member name -> what it is and its record. Refuses names that could leave the folder."""
    top = _top(manifest)
    links = {r["path"] for r in manifest["links"]}
    want: Dict[str, Tuple[str, Dict[str, Any]]] = {MANIFEST_NAME: ("manifest", {})}
    for kind in KINDS:
        for rec in manifest[kind]:
            tick()
            path = PurePosixPath(rec["path"])
            if rec["path"] != "." and (not _safe(rec["path"]) or any(p.as_posix() in links for p in path.parents)):
                raise AriadneError("archive_bad", "The backup has an unsafe entry.")
            name = _member(top, rec["path"]) + ("/" if kind == "folders" else "")
            for key, what in ((name, kind),) + (((_side_member(top, rec["path"]), "side"),) if rec.get("extra") else ()):
                if key in want:
                    raise AriadneError("archive_bad", "The backup lists an entry twice.")
                want[key] = (what, rec)
    return want


def _safe(name: str) -> bool:
    return (bool(name) and "\\" not in name and "\0" not in name
            and all(part not in ("", ".", "..") for part in name.split("/")))


_TYPES = {"files": stat.S_IFREG, "folders": stat.S_IFDIR, "links": stat.S_IFLNK,
          "side": stat.S_IFREG, "manifest": stat.S_IFREG}


class _Backup:
    """The zip file as zipfile reads it. A damaged one names places that are not in it; for the system those
    are errors like any other of a disk, so they are told apart here."""

    def __init__(self, raw: BinaryIO) -> None:
        self.raw, self.size = raw, os.fstat(raw.fileno()).st_size
        self.failed: Optional[OSError] = None       # zipfile hides some errors of the disk

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.raw.tell()

    def seek(self, to: int, whence: int = os.SEEK_SET) -> int:
        to += {os.SEEK_SET: 0, os.SEEK_CUR: self.raw.tell(), os.SEEK_END: self.size}[whence]
        if not 0 <= to <= self.size:
            raise zipfile.BadZipFile("points outside the file")
        return self.raw.seek(to)

    def read(self, size: int = -1) -> bytes:
        try:
            return self.raw.read(self.size if size < 0 else min(size, self.size))
        except OSError as exc:
            self.failed = exc
            raise


DAMAGED = "The backup is damaged and cannot be unpacked."


class Entries:
    """What is in the zip, read only where its headers and its index say the same, as other programs go by one of them."""

    def __init__(self, raw: BinaryIO, zf: zipfile.ZipFile) -> None:
        self.raw, self.infos = raw, {i.filename: i for i in zf.infolist()}
        self.starts = ziphead.fits(raw, zf, readable=False)
        if not self.starts:
            raise AriadneError("archive_bad", DAMAGED)

    def blocks(self, name: str) -> Iterator[bytes]:
        return ziphead.contents(self.raw, self.starts[name], self.infos[name])

    def small(self, name: str, limit: int) -> bytes:
        if self.infos[name].file_size > limit:
            raise AriadneError("archive_bad", "The backup expands beyond the listed size.")
        out = io.BytesIO()          # one copy in memory, however long it is
        out.writelines(self.blocks(name))
        return out.getvalue()

    def check(self, name: str, mode: int, mtime_ns: int) -> None:
        """Date and permissions, which unzip and ditto take from here and not from the list."""
        i, want = self.infos[name], _info(name, mode, mtime_ns)
        shift = calendar.timegm(i.date_time + (0, 0, 0)) - calendar.timegm(want.date_time + (0, 0, 0))
        if i.external_attr != want.external_attr or i.create_version not in (20, 45) or i.internal_attr or abs(shift) > 26 * 3600 \
                or any(told != ziphead.times_of(want.extra) for told in ziphead.times(self.raw, i)):      # local time, maybe of another place
            raise AriadneError("archive_bad", DAMAGED)


@contextlib.contextmanager
def reading(raw: BinaryIO) -> Iterator[zipfile.ZipFile]:
    """The backup as a zip. Whatever damage leads to is told as damage; a disk that is full or gone says so itself."""
    backup = _Backup(raw)
    try:
        raw.seek(0)
        with zipfile.ZipFile(backup) as zf:       # type: ignore[arg-type]
            yield zf
    except (AriadneError, OSError):
        raise
    except Exception:       # there is no list of all that damage can lead to
        if backup.failed:
            raise backup.failed from None
        raise AriadneError("archive_bad", DAMAGED) from None


def unpack_open(raw: BinaryIO, manifest: Dict[str, Any], target: Path, mark: Optional[bytes] = None, stays: bool = False) -> Dict[str, Any]:
    """Unpack into a folder that must not exist yet, then read the result again and compare all of it.

    The entries must be exactly those of the manifest, each of the listed kind and size. Links
    are made last, so nothing is ever written through one. The final comparison is a new scan of
    the unpacked folder: content, names, times, modes, tags, forks, access lists, flags, links.
    mark is macOS' note that the backup itself was downloaded: every file without one gets it too,
    as from any program that unpacks. A copy that stays is read back from the disk itself, as far as that can be done.
    """
    if os.path.lexists(target):
        raise AriadneError("target_exists", "The unpack folder already exists.")
    target.mkdir(parents=True)
    with reading(raw) as zf:
        total = _unpack(raw, zf, manifest, target, mark)
    from_disk = stays and _from_disk(target, manifest)
    _compare(target, _marked(manifest, mark) if mark else manifest)
    return {"from_disk": from_disk, "checked": len(manifest["files"]), "bytes": total}


def _from_disk(target: Path, manifest: Dict[str, Any]) -> bool:
    full_sync_file(target)
    done = True
    for rec in manifest["files"]:
        tick()
        done = disk.forget_file(target / rec["path"]) and done
    for rec in [r for kind in KINDS for r in manifest[kind] if r.get("extra")]:
        tick()
        done = disk.forget_extra(target / rec["path"], rec["extra_bytes"]) and done
    return done


def _marked(manifest: Dict[str, Any], mark: bytes) -> Dict[str, Any]:
    files = [rec if appledouble.QUARANTINE in rec.get("extra", {}) else
             dict(rec, extra=dict(rec.get("extra", {}), **meta.digests({appledouble.QUARANTINE: mark})), extra_bytes=rec.get("extra_bytes", 0) + len(mark))
             for rec in manifest["files"]]
    return dict(manifest, files=files)


def _unpack(raw: BinaryIO, zf: zipfile.ZipFile, manifest: Dict[str, Any], target: Path, mark: Optional[bytes] = None) -> int:
    want = _expected(manifest)
    infos = {i.filename: i for i in zf.infolist()}
    if len(infos) != len(zf.infolist()) or set(infos) != set(want):
        raise AriadneError("manifest_mismatch", "The backup does not hold exactly the listed files.")
    for name, info in infos.items():
        if stat.S_IFMT(info.external_attr >> 16) != _TYPES[want[name][0]]:
            raise AriadneError("archive_bad", "The backup has an entry of another kind than listed.")
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise AriadneError("archive_bad", DAMAGED)
    entries = Entries(raw, zf)
    for name, (what, rec) in want.items():
        tick()
        mode = {"links": 0o777, "side": 0o644, "manifest": 0o644}.get(what) or rec["mode"]
        entries.check(name, _TYPES[what] | mode, made_at(infos[name]) * 10 ** 9 if what == "manifest" else rec["mtime_ns"])
    document = _document(manifest)
    if entries.small(MANIFEST_NAME, len(document)) != document:
        raise AriadneError("manifest_mismatch", "The list inside the backup is not the one that was approved.")
    for rec in sorted(manifest["folders"], key=_depth):
        if rec["path"] != ".":
            (target / rec["path"]).mkdir()
    top, total = _top(manifest), 0
    for rec in manifest["files"]:
        total += _unpack_file(entries, _member(top, rec["path"]), target / rec["path"], rec)
    for rec in manifest["links"]:
        limit = len(rec["target"].encode("utf-8"))
        if entries.small(_member(top, rec["path"]), limit).decode("utf-8") != rec["target"]:
            raise AriadneError("digest_mismatch", "A link does not point where it did.")
        os.symlink(rec["target"], target / rec["path"])
    for rec in manifest["files"]:   # second names, once every content has been checked
        if "same_as" in rec:
            (target / rec["path"]).unlink()
            os.link(target / rec["same_as"], target / rec["path"])
    ordered = manifest["files"] + manifest["links"] + sorted(manifest["folders"], key=_depth, reverse=True)
    for rec in ordered:
        if "same_as" not in rec:
            _put_back(entries, _side_member(top, rec["path"]), target / rec["path"], rec, mark if "size" in rec else None)
    return total


def _depth(rec: Dict[str, Any]) -> int:
    return 0 if rec["path"] == "." else 1 + rec["path"].count("/")


def _unpack_file(entries: Entries, name: str, out: Path, rec: Dict[str, Any]) -> int:
    if entries.infos[name].file_size != rec["size"]:
        raise AriadneError("manifest_mismatch", "A packed file has the wrong size.")
    h, n = hashlib.sha256(), 0
    tick(files=1)
    with open(out, "xb") as fout:
        for block in entries.blocks(name):
            n += len(block)
            tick(bytes_=len(block))
            if n > rec["size"]:
                raise AriadneError("archive_bad", "The backup expands beyond the listed size.")
            h.update(block)
            fout.write(block)
        fout.flush()
        os.fsync(fout.fileno())
    if n != rec["size"] or h.hexdigest() != rec["sha256"]:
        raise AriadneError("digest_mismatch", "An unpacked file does not match its digest.")
    return n


def _put_back(entries: Entries, side: str, path: Path, rec: Dict[str, Any], mark: Optional[bytes]) -> None:
    tick()
    extra: Dict[str, bytes] = {}
    if rec.get("extra"):
        try:
            extra = appledouble.unpack(entries.small(side, 2 * meta.MAX_EXTRA))
        except ValueError:
            raise AriadneError("archive_bad", "The extra data of a file is damaged.") from None
        if meta.digests(extra) != rec["extra"]:
            raise AriadneError("digest_mismatch", "The extra data of a file does not match its digest.")
    if mark:
        extra.setdefault(appledouble.QUARANTINE, mark)
    try:
        meta.apply(str(path), rec, extra)
    except OSError as exc:
        if exc.errno in (errno.ENOSPC, errno.EDQUOT, errno.ENOENT, errno.EIO, errno.ENXIO, errno.ENODEV):       # the disk is full or gone
            raise
        raise AriadneError("metadata_mismatch", "A tag, permission, time or lock could not be put back.",
                           errno=exc.errno, rel_path=rec["path"]) from exc


def groups(manifest: Dict[str, Any]) -> List[Dict[str, Any]]:
    """What a proven trial restore brought back, counted per kind, for the result page. "needs" says what
    brings it back later: any zip program, only macOS with ditto, or only Ariadne."""
    every = [r for kind in KINDS for r in manifest[kind]]
    names = [n for r in every for n in r.get("extra", {})]
    tags = names.count("com.apple.metadata:_kMDItemUserTags")
    acls = names.count(appledouble.ACL_TEXT) + sum(n.startswith("system.posix_acl") for n in names)
    forks = names.count(appledouble.RESOURCE_FORK)
    used = {os.path.dirname(r["path"]) or "." for r in every if r["path"] != "."}
    rows = [("File contents, compared byte for byte", len(manifest["files"]), "any"),
            ("Dates and permissions", len(every), "any"),
            ("Empty folders", sum(f["path"] not in used for f in manifest["folders"]), "any"),
            ("Links", len(manifest["links"]), "any"),
            ("Files with two names", sum("same_as" in f for f in manifest["files"]), "Ariadne"),
            ("Finder tags", tags, "ditto"), ("Resource forks", forks, "ditto"), ("Access lists", acls, "ditto"),
            ("Hidden or locked marks", sum(bool(r.get("flags", 0) & 0x8006) for r in every), "Ariadne"),
            ("Other extra data", len(names) - tags - acls - forks, "ditto")]
    return [{"what": what, "count": count, "needs": needs} for what, count, needs in rows if count]


def differences(want: Dict[str, Any], got: Dict[str, Any]) -> List[str]:
    """Paths whose record differs, or that exist on one side only."""
    out = set()
    for kind in KINDS:
        a, b = ({r["path"]: r for r in m[kind]} for m in (want, got))
        out |= {p for p in set(a) | set(b) if a.get(p) != b.get(p)}
    return sorted(out)


def _compare(target: Path, manifest: Dict[str, Any]) -> None:
    got = scan_tree(target)
    if manifest_digest(got) == manifest_digest(manifest):
        return
    names = [{(k, r["path"]) for k in KINDS for r in m[k]} for m in (manifest, got)]
    if names[0] != names[1]:
        raise AriadneError("manifest_mismatch", "The unpacked folder does not match the list.")
    raise AriadneError("metadata_mismatch", "A tag, permission, time or lock did not come back.",
                       rel_path=differences(manifest, got)[0])
