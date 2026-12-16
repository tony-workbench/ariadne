"""Registry of generator-made items and the manifest scan.

The scan only accepts plain files inside a folder the demo generator registered.
It refuses links, special files, cloud placeholders, nested mounts, empty folders,
Git folders, user extended attributes, and names that collide on a case-insensitive
or normalization-insensitive disk (macOS). Any read failure refuses the item, so the
original always stays.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import hashlib
import os
import stat
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .common import CHUNK, AriadneError, Layout, canonical_digest, read_json, write_json_atomic

SF_DATALESS = 0x40000000  # macOS: file content lives in the cloud (placeholder)
SYSTEM_XATTR_PREFIXES = ("com.apple.", "security.", "system.")
RESTORE_CLASSES = ("byte-identical", "runs", "downloadable-today")


# ---------------------------------------------------------------- registry

def load_registry(layout: Layout) -> Dict[str, Any]:
    reg = read_json(layout.registry_file)
    if not reg:
        raise AriadneError("no_registry", "The demo workspace has no registry. Run the reset first.")
    return reg


def register_item(layout: Layout, item_id: str, rel: str, kind: str = "project",
                  restore_class: str = "byte-identical", base: bool = True,
                  quota_bytes: Optional[int] = None) -> Dict[str, Any]:
    reg = read_json(layout.registry_file, None) or {
        "created_by": "ariadne-demo-generator",
        "items": {},
    }
    if quota_bytes is not None:
        reg["quota_bytes"] = quota_bytes
    root = layout.project_dir(rel)
    st = os.lstat(root)
    reg["items"][item_id] = {
        "rel": rel,
        "kind": kind,
        "restore_class": restore_class,
        "base": base,
        "root_dev": st.st_dev,
        "root_ino": st.st_ino,
    }
    write_json_atomic(layout.registry_file, reg)
    return reg["items"][item_id]


def get_item(layout: Layout, item_id: str) -> Dict[str, Any]:
    reg = load_registry(layout)
    item = reg.get("items", {}).get(item_id)
    if item is None:
        raise AriadneError("unregistered", "This item was not registered by the demo generator.")
    rel = item["rel"]
    if rel.startswith("/") or ".." in Path(rel).parts or not rel.startswith("projects/"):
        raise AriadneError("unregistered", "The registered path is outside the demo projects folder.")
    return item


def refresh_root_identity(layout: Layout, item_id: str) -> None:
    reg = load_registry(layout)
    item = reg["items"][item_id]
    st = os.lstat(layout.project_dir(item["rel"]))
    item["root_dev"], item["root_ino"] = st.st_dev, st.st_ino
    write_json_atomic(layout.registry_file, reg)


# ---------------------------------------------------------------- checks

def _user_xattrs(path: str) -> List[str]:
    names: List[str] = []
    if hasattr(os, "listxattr"):
        try:
            names = os.listxattr(path, follow_symlinks=False)
        except OSError:
            names = []
    elif sys.platform == "darwin":
        names = _darwin_listxattr(path)
    return [n for n in names if not n.startswith(SYSTEM_XATTR_PREFIXES)]


def _darwin_listxattr(path: str) -> List[str]:
    libc_name = ctypes.util.find_library("c")
    if not libc_name:
        return []
    libc = ctypes.CDLL(libc_name, use_errno=True)
    fn = libc.listxattr
    fn.restype = ctypes.c_ssize_t
    fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_int]
    raw = path.encode("utf-8")
    size = fn(raw, None, 0, 1)  # XATTR_NOFOLLOW = 1
    if size <= 0:
        return []
    buf = ctypes.create_string_buffer(size)
    size = fn(raw, buf, size, 1)
    if size <= 0:
        return []
    return [n.decode("utf-8", "replace") for n in buf.raw[:size].split(b"\0") if n]


def _is_placeholder(st: os.stat_result) -> bool:
    flags = getattr(st, "st_flags", 0)
    if flags & SF_DATALESS:
        return True
    blocks = getattr(st, "st_blocks", None)
    return blocks is not None and st.st_size > 0 and blocks == 0


def _refuse(code: str, message: str, rel: str) -> AriadneError:
    return AriadneError(code, message, path_kind=code, rel_path=rel)


# ---------------------------------------------------------------- scan

def scan_project(layout: Layout, item_id: str, with_digests: bool = True) -> Dict[str, Any]:
    """Return the manifest of a registered project or raise a refusal."""
    item = get_item(layout, item_id)
    root = layout.project_dir(item["rel"])
    try:
        root_st = os.lstat(root)
    except FileNotFoundError:
        raise AriadneError("missing", "The project folder is not there.") from None
    if stat.S_ISLNK(root_st.st_mode):
        raise _refuse("link", "The project entry is a link. Links are refused.", ".")
    if not stat.S_ISDIR(root_st.st_mode):
        raise _refuse("special", "The project entry is not a folder.", ".")
    if (root_st.st_dev, root_st.st_ino) != (item["root_dev"], item["root_ino"]):
        raise AriadneError("root_changed", "The project folder is not the one that was registered.")
    if item.get("restore_class") != "byte-identical":
        raise AriadneError("restore_class", "Only byte-identical items may be cleaned up live.")

    files: List[Dict[str, Any]] = []
    folded: Dict[str, str] = {}
    _walk(root, root, root_st.st_dev, files, folded, with_digests)
    files.sort(key=lambda f: f["path"])
    total = sum(f["size"] for f in files)
    manifest = {
        "item_id": item_id,
        "rel": item["rel"],
        "file_count": len(files),
        "total_bytes": total,
        "files": files,
    }
    if with_digests:
        manifest["digest"] = canonical_digest(files)
    return manifest


def check_case_collision(folded: Dict[str, str], rel: str) -> None:
    """Refuse a path that differs from one already seen only by letter case.

    On a case-insensitive disk (default macOS APFS) two such names cannot both exist, so
    this only fires on case-sensitive disks; it is a separate function so it can be tested
    on any disk."""
    key = unicodedata.normalize("NFC", rel).casefold()
    if key in folded:
        raise _refuse("case_collision", "Two names differ only by letter case.", rel)
    folded[key] = rel


def _walk(root: Path, here: Path, dev: int, files: List[Dict[str, Any]],
          folded: Dict[str, str], with_digests: bool) -> None:
    try:
        entries = sorted(os.scandir(here), key=lambda e: e.name)
    except OSError as exc:
        raise AriadneError("read_failed", "A folder could not be read, so the project is kept.",
                           errno=exc.errno) from exc
    rel_here = here.relative_to(root).as_posix()
    if here != root and not entries:
        raise _refuse("empty_folder", "Empty folders are not kept by version 1.", rel_here)
    for entry in entries:
        rel = Path(entry.path).relative_to(root).as_posix()
        name = entry.name
        if name == ".git":
            raise _refuse("git_history", "Git history is not kept by version 1.", rel)
        if unicodedata.normalize("NFC", name) != name or "\\" in name:
            raise _refuse("name", "A file name could change on another disk.", rel)
        check_case_collision(folded, rel)
        try:
            st = os.lstat(entry.path)
        except OSError as exc:
            raise AriadneError("read_failed", "A file could not be read, so the project is kept.",
                               errno=exc.errno) from exc
        mode = st.st_mode
        if stat.S_ISLNK(mode):
            raise _refuse("link", "The project contains a link. Links are refused.", rel)
        if stat.S_ISDIR(mode):
            if st.st_dev != dev:
                raise _refuse("nested_mount", "A folder inside the project is another disk.", rel)
            _walk(root, Path(entry.path), dev, files, folded, with_digests)
            continue
        if not stat.S_ISREG(mode):
            raise _refuse("special", "The project contains a special file.", rel)
        if _is_placeholder(st):
            raise _refuse("placeholder", "A file is a cloud placeholder, not local bytes.", rel)
        if _user_xattrs(entry.path):
            raise _refuse("xattr", "A file has extended attributes that version 1 does not keep.", rel)
        rec: Dict[str, Any] = {"path": rel, "type": "file", "size": st.st_size}
        if with_digests:
            rec["sha256"] = _digest_checked(entry.path, st.st_size)
        files.append(rec)


def _digest_checked(path: str, size: int) -> str:
    h = hashlib.sha256()
    n = 0
    try:
        with open(path, "rb") as fh:
            while True:
                block = fh.read(CHUNK)
                if not block:
                    break
                n += len(block)
                h.update(block)
    except OSError as exc:
        raise AriadneError("read_failed", "A file could not be read, so the project is kept.",
                           errno=exc.errno) from exc
    if n != size:
        raise AriadneError("changed_during_scan", "A file changed while it was read.")
    return h.hexdigest()


def fingerprint(layout: Layout, item_id: str) -> Optional[Tuple]:
    """Cheap stat-only fingerprint to notice edits after verification."""
    item = get_item(layout, item_id)
    root = layout.project_dir(item["rel"])
    if not root.is_dir():
        return None
    out = []
    for dirpath, _dirs, names in os.walk(root):
        for name in names:
            p = os.path.join(dirpath, name)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            out.append((os.path.relpath(p, root), st.st_size, st.st_mtime_ns))
    return tuple(sorted(out))


def compare_manifests(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    """Compare two manifests by path set and per-file digest; returns counts only."""
    fa = {f["path"]: f.get("sha256") for f in a["files"]}
    fb = {f["path"]: f.get("sha256") for f in b["files"]}
    changed = sorted(p for p in fa if p in fb and fa[p] != fb[p])
    missing = sorted(p for p in fa if p not in fb)
    extra = sorted(p for p in fb if p not in fa)
    return {
        "match": not (changed or missing or extra),
        "changed": changed,
        "missing": missing,
        "extra": extra,
        "changed_files": len(changed) + len(missing) + len(extra),
    }
