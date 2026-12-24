"""The list of everything in a folder.

scan_tree reads any folder and changes nothing. It lists files, folders and links with all they
carry (ariadne/meta.py), and refuses what a restore could not bring back: special files, cloud
placeholders, nested mounts, hard links that lead outside the folder, and names that collide on
a case-insensitive or normalization-insensitive disk (macOS). A read failure refuses as well.
"""

from __future__ import annotations

import errno
import hashlib
import os
import stat
import unicodedata
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Tuple

from . import meta, partly, versions
from .common import CHUNK, WORDS, AriadneError, canonical_digest, open_regular, tick
from .meta import refuse
from .shared import Shared


def scan_tree(root: Path, with_digests: bool = True,
              refused: Optional[List[AriadneError]] = None) -> Dict[str, Any]:
    """Every file, folder and link under root (root included).

    The first thing that cannot be kept raises. Give a list as refused to collect all of them
    instead and go on; the manifest then lacks those entries and must not be archived."""
    scan = _Scan(Path(root), with_digests, refused)
    scan.run()
    return scan.manifest()


def manifest_digest(manifest: Dict[str, Any]) -> str:
    """One digest over the content and everything else of all files, folders and links."""
    return canonical_digest({k: manifest[k] for k in ("files", "folders", "links")})


def link_leaves(rel: str, target: str) -> bool:
    """True when a link points at something outside the folder it was found in."""
    if target.startswith("/"):
        return True
    depth = len(PurePosixPath(rel).parts) - 1
    for part in target.split("/"):
        depth += -1 if part == ".." else 0 if part in ("", ".") else 1
        if depth < 0:
            return True
    return False


def check_case_collision(folded: Dict[str, str], rel: str) -> None:
    """Refuse a path that differs from one already seen only by letter case, or by how an accent is stored.

    On a case-insensitive disk (default macOS APFS) two such names cannot both exist, so
    this only fires on case-sensitive disks; it is a separate function so it can be tested
    on any disk."""
    key = unicodedata.normalize("NFC", rel).casefold()
    if key in folded:
        raise refuse("case_collision", "Two names here differ only by capital letters or by how an accent is stored. Many disks cannot keep both.", rel)
    folded[key] = rel


class _Scan:
    def __init__(self, root: Path, with_digests: bool, refused: Optional[List[AriadneError]]) -> None:
        self.root, self.with_digests, self.refused = root, with_digests, refused
        self.files: List[Dict[str, Any]] = []
        self.folders: List[Dict[str, Any]] = []
        self.links: List[Dict[str, Any]] = []
        self.notes: List[Dict[str, str]] = []
        self.folded: Dict[str, str] = {}
        self.names: Dict[Tuple[int, int], List[Dict[str, Any]]] = {}   # files with a second name
        self.name_counts: Dict[Tuple[int, int], int] = {}
        self.versions = versions.Count()
        self.grows = {"empty": 0, "compressed": 0, "shared": 0, "bytes": 0}

    def run(self) -> None:
        st = os.lstat(self.root)
        self.dev, self.block = st.st_dev, max(512, os.statvfs(self.root).f_frsize)
        self.shared = Shared(self.block)
        meta.no_downloads()
        self._guard(lambda: self._name(self.root.name, ".", "The name of this folder"))
        self._guard(lambda: self.folders.append(meta.describe(str(self.root), st, ".")))
        self.versions.add(self.root, st)
        self.todo = [self.root]     # not one call inside another: folders can be nested hundreds deep
        while self.todo:
            here = self.todo.pop()
            self._guard(lambda here=here: self._folder(here))
        for key, recs in self.names.items():
            recs.sort(key=lambda r: r["path"])
            if len(recs) != self.name_counts[key]:
                self._guard(lambda recs=recs: self._raise(
                    "hard_link", "A file has a second name outside this folder (a hard link). "
                                 "A restore would split the two.", recs[0]["path"]))
            for rec in recs[1:]:
                rec["same_as"] = recs[0]["path"]

    def manifest(self) -> Dict[str, Any]:
        shared = self.shared.sums()
        grows = dict(self.grows, shared=shared["files"], bytes=self.grows["bytes"] + shared["saved"])
        for group in (self.files, self.folders, self.links, self.notes):
            group.sort(key=lambda r: r["path"])
        return {"name": self.root.name, "file_count": len(self.files),
                "total_bytes": sum(f["size"] for f in self.files if "same_as" not in f), "private_bytes": self.shared.private,
                "shared_bytes": shared["maybe"], "grows": grows, "versions": self.versions.told(),
                "partly": partly.of(self.root, [r["path"] for r in (*self.files, *self.folders) if r["path"] != "."]) + partly.of_the_disk(self.root),
                "files": self.files, "folders": self.folders, "links": self.links, "notes": self.notes}

    def _guard(self, step) -> None:
        try:
            step()
        except AriadneError as exc:
            if self.refused is None or exc.code == "cancelled":
                raise
            self.refused.append(exc)

    @staticmethod
    def _raise(code: str, message: str, rel: str) -> None:
        raise refuse(code, message, rel)

    @staticmethod
    def _name(name: str, rel: str, what: str) -> None:
        if "\\" in name or not _is_text(name):
            raise refuse("name", what + " has a character that could change on another disk. Rename it, then try again.", rel)

    def _folder(self, here: Path) -> None:
        rel = here.relative_to(self.root).as_posix()
        if meta.in_cloud(os.lstat(here)):
            raise refuse("placeholder", "This folder is still with a cloud service. Download it first.", rel)
        try:
            with os.scandir(here) as found:
                names = sorted(e.name for e in found)
        except OSError as exc:
            raise _unread("folder", exc, rel) from exc
        for name in names:
            self._guard(lambda name=name: self._entry(here / name))

    def _entry(self, path: Path) -> None:
        tick(files=1)
        rel, name = path.relative_to(self.root).as_posix(), path.name
        self._name(name, rel, "This name")
        check_case_collision(self.folded, rel)
        try:
            st = os.lstat(path)
            target = os.readlink(path) if stat.S_ISLNK(st.st_mode) else ""
        except OSError as exc:
            raise _unread("file", exc, rel) from exc
        if stat.S_ISLNK(st.st_mode):
            if not _is_text(target):
                raise refuse("name", "This link leads to a name with a character that could change on another disk. Make the link again, or delete it.", rel)
            self.links.append(dict(meta.describe(str(path), st, rel), target=target))
            if link_leaves(rel, target):
                self.notes.append({"path": rel, "note": "link_outside"})
        elif stat.S_ISDIR(st.st_mode):
            if st.st_dev != self.dev:
                raise refuse("nested_mount", "This folder is on another disk.", rel)
            self.folders.append(meta.describe(str(path), st, rel))
            self.versions.add(path, st)
            self.todo.append(path)
        elif not stat.S_ISREG(st.st_mode):
            raise refuse("special", "This is not a real file but a connection between programs, such as a pipe.", rel)
        else:
            self._file(path, st, rel)

    def _file(self, path: Path, st: os.stat_result, rel: str) -> None:
        if meta.in_cloud(st):
            raise refuse("placeholder", "This file is still with a cloud service. Download it first.", rel)
        if _stands_for_one(path, st):       # told by the name that the Finder shows
            raise refuse("placeholder", "This file is still with a cloud service. Download it first.", rel[:-len(path.name)] + path.name[1:-len(".icloud")])
        rec = dict(meta.describe(str(path), st, rel), size=st.st_size)
        if self.with_digests:
            rec["sha256"] = _digest_checked(str(path), st.st_size, rel)
        else:
            _may_be_read(path, rel)
        if (st.st_dev, st.st_ino) not in self.names:
            self._takes_less(st)
            self.shared.add(path, st)
            self.versions.add(path, st)
        self.files.append(rec)
        if getattr(st, "st_flags", 0) & meta.COMPRESSED_FLAG:
            self.notes.append({"path": rel, "note": "disk_compression"})
        if st.st_nlink > 1:
            key = (st.st_dev, st.st_ino)
            self.names.setdefault(key, []).append(rec)
            self.name_counts[key] = st.st_nlink

    def _takes_less(self, st: os.stat_result) -> None:
        """Files with empty stretches, or compressed by the disk, take less room than their size. Brought back they take all of it."""
        less = -(-st.st_size // self.block) * self.block - st.st_blocks * 512       # many small ones count too
        if less > 0:
            self.grows["compressed" if getattr(st, "st_flags", 0) & meta.COMPRESSED_FLAG else "empty"] += 1
            self.grows["bytes"] += less


def _unread(what: str, exc: OSError, rel: str) -> AriadneError:
    why = " " + WORDS[exc.errno][1] if exc.errno in (errno.EACCES, errno.EPERM) else ""
    return AriadneError("read_failed", "A %s could not be read, so it cannot be in a backup.%s" % (what, why),
                        errno=exc.errno, rel_path=rel)


def _stands_for_one(path: Path, st: os.stat_result) -> bool:
    """Up to macOS 13, iCloud Drive leaves a small file .name.icloud for one that is not on this Mac."""
    if not (path.name.startswith(".") and path.name.endswith(".icloud")) or st.st_size > 10_000:
        return False
    try:
        with open_regular(path) as f:
            return f.read(8) == b"bplist00"
    except OSError:
        return False


def _is_text(name: str) -> bool:
    try:
        name.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def _may_be_read(path: Path, rel: str) -> None:
    """Only opened. Attributes can often be read of a file whose content is closed to this account, so they do not tell."""
    try:
        open_regular(path).close()
    except OSError as exc:
        raise _unread("file", exc, rel) from exc


def _digest_checked(path: str, size: int, rel: str) -> str:
    h = hashlib.sha256()
    n = 0
    try:
        with open_regular(path) as fh:
            while True:
                block = fh.read(CHUNK)
                if not block:
                    break
                n += len(block)
                tick(bytes_=len(block))
                h.update(block)
    except OSError as exc:
        raise _unread("file", exc, rel) from exc
    if n != size:
        raise AriadneError("changed_during_scan", "A file changed while it was read.", rel_path=rel)
    return h.hexdigest()
