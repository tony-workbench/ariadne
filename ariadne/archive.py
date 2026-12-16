"""Lossless archive: stream write, atomic rename, and safe unpack with full checks."""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import unicodedata
import zipfile
import zlib
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Optional

from .common import CHUNK, AriadneError, Layout, crash_point, file_digest, fsync_dir
from .quota import quota_bytes, used_bytes

COMPRESS_LEVEL = 1  # decision D-06: level 1 packs 192 MiB in about 1.3 s; level 6 takes about 3.7 s
_FIXED_TIME = (2026, 1, 1, 0, 0, 0)  # file times are not promised; fixed for byte-stable archives


def _set_level(info: zipfile.ZipInfo) -> None:
    """Python 3.13+ names the slot compress_level; 3.9 - 3.12 name it _compresslevel."""
    for attr in ("compress_level", "_compresslevel"):
        try:
            setattr(info, attr, COMPRESS_LEVEL)
            return
        except AttributeError:
            continue
    raise AriadneError("archive_bad", "This Python cannot set the zip compression level.")


def write_archive(layout: Layout, project_root: Path, manifest: Dict[str, Any],
                  dest: Path, run_id: str) -> Dict[str, Any]:
    """Stream the manifest's files into dest via a temp file in the same folder.

    Checks the demo quota and real disk while writing; on any problem the temp file is
    removed and the original project is untouched.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(".tmp-%s-%s" % (run_id, dest.name))
    quota = quota_bytes(layout)
    base_used = used_bytes(layout)
    written_files = 0
    try:
        with open(tmp, "wb") as raw:
            with zipfile.ZipFile(raw, "w", compression=zipfile.ZIP_DEFLATED,
                                 compresslevel=COMPRESS_LEVEL, allowZip64=True) as zf:
                for rec in manifest["files"]:
                    src = project_root / rec["path"]
                    info = zipfile.ZipInfo(rec["path"], date_time=_FIXED_TIME)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    # A hand-made ZipInfo ignores ZipFile(compresslevel=...); set it on the entry.
                    _set_level(info)
                    info.external_attr = (stat.S_IFREG | 0o644) << 16
                    h = hashlib.sha256()
                    n = 0
                    with open(src, "rb") as fin, zf.open(info, "w", force_zip64=True) as fout:
                        while True:
                            block = fin.read(CHUNK)
                            if not block:
                                break
                            n += len(block)
                            h.update(block)
                            fout.write(block)
                    if n != rec["size"] or h.hexdigest() != rec["sha256"]:
                        raise AriadneError("changed_during_archive",
                                           "A file changed while it was packed. The project is kept.")
                    written_files += 1
                    if written_files == 1:
                        crash_point("archive_midway")
                    size_now = raw.tell()
                    if base_used + size_now > quota:
                        raise AriadneError("no_space", "The archive does not fit in the demo quota.",
                                           short_bytes=base_used + size_now - quota)
            raw.flush()
            os.fsync(raw.fileno())
        os.replace(tmp, dest)
        fsync_dir(dest.parent)
    except BaseException:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        raise
    return {"path": dest, "bytes": dest.stat().st_size, "digest": file_digest(dest)}


def _safe_member_path(name: str) -> Optional[str]:
    if not name or name.startswith("/") or "\\" in name or ":" in name:
        return None
    p = PurePosixPath(name)
    if any(part in ("", ".", "..") for part in p.parts):
        return None
    if unicodedata.normalize("NFC", name) != name:
        return None
    return p.as_posix()


def unpack_and_check(archive: Path, manifest: Dict[str, Any], target: Path,
                     expected_digest: Optional[str] = None) -> Dict[str, Any]:
    """Unpack into a folder that must not exist yet and check every file.

    Limits: member names must be safe relative paths, exactly the manifest's file set,
    regular files only, each size equal to the manifest, total size capped by the
    manifest total. Then the unpacked tree is walked again so extra or missing files
    are caught. Raises on any difference.
    """
    if expected_digest is not None and file_digest(archive) != expected_digest:
        raise AriadneError("archive_changed", "The archive is not the one that was verified.")
    if target.exists():
        raise AriadneError("target_exists", "The unpack folder already exists.")
    want = {f["path"]: f for f in manifest["files"]}
    limit = manifest["total_bytes"]
    target.mkdir(parents=True)
    total = 0
    checked = 0
    try:
        zf = zipfile.ZipFile(archive, "r")
    except (zipfile.BadZipFile, OSError, EOFError):
        raise AriadneError("archive_bad", "The archive is damaged and cannot be opened.") from None
    with zf:
        infos = zf.infolist()
        names = []
        for info in infos:
            safe = _safe_member_path(info.filename)
            if safe is None or info.is_dir():
                raise AriadneError("archive_bad", "The archive has an unsafe entry.")
            mode = info.external_attr >> 16
            if mode and not stat.S_ISREG(mode):
                raise AriadneError("archive_bad", "The archive has an entry that is not a plain file.")
            names.append(safe)
        if sorted(names) != sorted(want) or len(names) != len(set(names)):
            raise AriadneError("manifest_mismatch", "The archive does not hold exactly the listed files.")
        for info in infos:
            rec = want[info.filename]
            if info.file_size != rec["size"]:
                raise AriadneError("manifest_mismatch", "A packed file has the wrong size.")
            out = target / info.filename
            out.parent.mkdir(parents=True, exist_ok=True)
            h = hashlib.sha256()
            n = 0
            try:
                with zf.open(info, "r") as fin, open(out, "xb") as fout:
                    while True:
                        block = fin.read(CHUNK)
                        if not block:
                            break
                        n += len(block)
                        total += len(block)
                        if n > rec["size"] or total > limit:
                            raise AriadneError("archive_bad", "The archive expands beyond the listed size.")
                        h.update(block)
                        fout.write(block)
                    fout.flush()
                    os.fsync(fout.fileno())
            except (zipfile.BadZipFile, EOFError, zlib.error):
                raise AriadneError("archive_bad", "The archive is damaged and cannot be unpacked.") from None
            if n != rec["size"] or h.hexdigest() != rec["sha256"]:
                raise AriadneError("digest_mismatch", "An unpacked file does not match its digest.")
            checked += 1
    if os.environ.get("ARIADNE_FAULT") == "drop_unpacked_file":  # fault injection (tests, 3-min demo)
        (target / manifest["files"][0]["path"]).unlink()
    # walk the unpacked tree again: nothing extra, nothing missing
    seen = {}
    for dirpath, _dirs, files in os.walk(target):
        for name in files:
            p = Path(dirpath) / name
            rel = p.relative_to(target).as_posix()
            seen[rel] = p.stat().st_size
    if set(seen) != set(want) or any(seen[k] != want[k]["size"] for k in want):
        raise AriadneError("manifest_mismatch", "The unpacked folder does not match the list.")
    return {"checked": checked, "bytes": total}


def remove_tree(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)
