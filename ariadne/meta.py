"""Everything a file, folder or link carries besides its content: read it, put it back, compare.

Kept: permission bits, modified and created time, group, extended attributes (Finder tags,
resource forks and quarantine marks are stored there), access lists, and the flags a person can
set (locked, hidden). Refused before anything is packed: what this account could not put back,
such as another owner, set-id bits and system flags. A check that cannot be made refuses too.
"""

from __future__ import annotations

import contextlib
import ctypes
import ctypes.util
import errno
import fcntl
import functools
import hashlib
import os
import plistlib
import pwd
import re
import stat
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, FrozenSet, Iterable, Iterator, List, Optional, Set, Tuple

from . import appledouble
from .common import STUCK, AriadneError, ask, open_regular, tick

MAC = sys.platform == "darwin"
# Written by the system itself on every file, new or restored; nothing a person set.
SYSTEM_MANAGED_XATTRS = {"com.apple.provenance", "security.selinux"}
# Added by macOS itself when a file is downloaded, opened or moved. Any other mark, such as a Finder tag or a comment, is somebody's.
SYSTEM_MARKS = SYSTEM_MANAGED_XATTRS | {"com.apple.quarantine", "com.apple.macl", "com.apple.lastuseddate#PS", "com.apple.metadata:kMDItemWhereFroms"}
FINDER = (".DS_Store", ".localized")        # names of files that the Finder writes by itself
SPECIAL_BITS = stat.S_ISUID | stat.S_ISGID | stat.S_ISVTX
# no-dump, locked, append-only, opaque, tracked, hidden: the flags an ordinary account may set
KEPT_FLAGS = 0x1 | 0x2 | 0x4 | 0x8 | 0x40 | 0x8000
LOCK_FLAGS = 0x2 | 0x4
COMPRESSED_FLAG = 0x20          # how the disk stores the bytes, not what the bytes are
SYSTEM_FLAGS = COMPRESSED_FLAG | 0x40       # tracked: macOS follows a document by its number
MAX_EXTRA = 64 * 1024 * 1024    # extra data of one file is read into memory
ACL_TYPE_EXTENDED = 0x00000100
XATTR_NOFOLLOW = 0x0001
_ATTR_CREATED, _FSOPT_NOFOLLOW = 0x00000200, 0x1
UMASK = os.umask(0o022)         # can only be read by setting it; what a program of this account leaves out of a new file's permissions
os.umask(UMASK)
_libc = None
_linux: Any = os      # has functions for extended attributes that macOS lacks


def refuse(code: str, message: str, rel: str) -> AriadneError:
    return AriadneError(code, message, path_kind=code, rel_path=rel)


# ---------------------------------------------------------------- macOS calls Python has no name for

def _darwin_libc():
    global _libc    # noqa: PLW0603 (loaded once)
    if _libc is None:
        libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.dylib", use_errno=True)
        text, size, ptr, num = ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_int
        for name, result, args in (
                ("listxattr", ctypes.c_ssize_t, [text, text, size, num]),
                ("getxattr", ctypes.c_ssize_t, [text, text, text, size, ctypes.c_uint32, num]),
                ("setxattr", num, [text, text, text, size, ctypes.c_uint32, num]),
                ("removexattr", num, [text, text, num]),
                ("acl_get_link_np", ptr, [text, num]), ("acl_free", num, [ptr]),
                ("acl_to_text", ptr, [ptr, ptr]), ("acl_from_text", ptr, [text]),
                ("acl_init", ptr, [num]), ("acl_set_link_np", num, [text, num, ptr]),
                ("getattrlist", num, [text, text, text, size, ctypes.c_ulong]),
                ("setiopolicy_np", num, [num, num, num]), ("renamex_np", num, [text, text, ctypes.c_uint]),
                ("setattrlist", num, [text, text, text, size, ctypes.c_ulong])):
            fn = getattr(libc, name)
            fn.restype, fn.argtypes = result, args
        _libc = libc
    return _libc


def _fail(code: Optional[int] = None) -> OSError:
    code = code or ctypes.get_errno() or errno.EIO
    return OSError(code, os.strerror(code))


def list_xattrs(path: str) -> List[str]:
    """Names of all extended attributes. Raises OSError when they cannot be read."""
    if hasattr(os, "listxattr"):
        try:
            return list(_linux.listxattr(path, follow_symlinks=False))
        except OSError as exc:
            if exc.errno in (errno.ENOTSUP, errno.EOPNOTSUPP):
                return []   # this disk cannot store any
            raise
    if not MAC:
        raise OSError(errno.ENOTSUP, "extended attributes cannot be read here")
    libc, raw = _darwin_libc(), os.fsencode(path)
    for _ in range(3):   # the list may grow between the two calls
        size = libc.listxattr(raw, None, 0, XATTR_NOFOLLOW)
        if size == 0:
            return []
        if size > 0:
            buf = ctypes.create_string_buffer(size)
            size = libc.listxattr(raw, buf, size, XATTR_NOFOLLOW)
            if size >= 0:
                return [n.decode("utf-8") for n in buf.raw[:size].split(b"\0") if n]
        code = ctypes.get_errno()
        if code in (errno.ENOTSUP, errno.EPERM):
            return []       # this disk, or this kind of file, cannot hold any
        if code != errno.ERANGE:
            raise _fail(code)
    raise OSError(errno.EBUSY, "the extended attributes keep changing")


def _get_xattr(path: str, name: str) -> bytes:
    if hasattr(os, "getxattr"):
        return _linux.getxattr(path, name, follow_symlinks=False)
    libc, raw, key = _darwin_libc(), os.fsencode(path), name.encode("utf-8")
    size = libc.getxattr(raw, key, None, 0, 0, XATTR_NOFOLLOW)
    if size < 0:
        raise _fail()
    if size > MAX_EXTRA:
        raise OSError(errno.EFBIG, "too much extra data")
    buf = ctypes.create_string_buffer(size + 1)
    got = libc.getxattr(raw, key, buf, size + 1, 0, XATTR_NOFOLLOW)
    if got != size:
        raise _fail(errno.EBUSY if got >= 0 else None)
    return buf.raw[:size]


def _set_xattr(path: str, name: str, value: bytes) -> None:
    if hasattr(os, "setxattr"):
        _linux.setxattr(path, name, value, follow_symlinks=False)
    elif _darwin_libc().setxattr(os.fsencode(path), name.encode("utf-8"), value, len(value), 0, XATTR_NOFOLLOW):
        raise _fail()


def _remove_xattr(path: str, name: str) -> None:
    if hasattr(os, "removexattr"):
        _linux.removexattr(path, name, follow_symlinks=False)
    elif _darwin_libc().removexattr(os.fsencode(path), name.encode("utf-8"), XATTR_NOFOLLOW):
        raise _fail()


def get_acl(path: str) -> Optional[bytes]:
    """The macOS access list as text. On Linux an access list is an extended attribute."""
    if not MAC:
        return None
    libc = _darwin_libc()
    ctypes.set_errno(0)
    acl = libc.acl_get_link_np(os.fsencode(path), ACL_TYPE_EXTENDED)
    if not acl:
        code = ctypes.get_errno()
        if code in (0, errno.ENOENT, errno.ENOTSUP):
            return None
        raise _fail(code)
    try:
        text = libc.acl_to_text(acl, None)
        if not text:
            raise _fail()
        try:
            return ctypes.string_at(text)
        finally:
            libc.acl_free(text)
    finally:
        libc.acl_free(acl)


def hands_down(folder: Path) -> bool:
    """Whether an access list of this folder, or of one above it, has a rule for what is made in it later. True when that cannot be told."""
    try:
        return any(b"_inherit" in (get_acl(str(above)) or b"") for above in (folder, *folder.parents))
    except OSError:
        return True


def _set_acl(path: str, text: Optional[bytes]) -> None:
    libc = _darwin_libc()
    acl = libc.acl_from_text(text) if text else libc.acl_init(1)
    if not acl:
        raise _fail()
    try:
        if libc.acl_set_link_np(os.fsencode(path), ACL_TYPE_EXTENDED, acl):
            raise _fail()
    finally:
        libc.acl_free(acl)


def _created_request() -> bytes:
    return struct.pack("=HHIIIII", 5, 0, _ATTR_CREATED, 0, 0, 0, 0)


def _get_created(path: str) -> Optional[int]:
    if not MAC:
        return None
    buf = ctypes.create_string_buffer(20)
    if _darwin_libc().getattrlist(os.fsencode(path), _created_request(), buf, 20, _FSOPT_NOFOLLOW):
        raise _fail()
    seconds, nanos = struct.unpack_from("=qq", buf.raw, 4)
    return seconds * 10 ** 9 + nanos


def _set_created(path: str, value: int) -> None:
    if _darwin_libc().setattrlist(os.fsencode(path), _created_request(),
                                  struct.pack("=qq", *divmod(value, 10 ** 9)), 16, _FSOPT_NOFOLLOW):
        raise _fail()


# ---------------------------------------------------------------- cloud files, and room on the disk

SF_DATALESS = 0x40000000    # macOS: the content is with a cloud service, not on this disk


def in_cloud(st: os.stat_result) -> bool:
    return bool(getattr(st, "st_flags", 0) & SF_DATALESS)


def finders_own(path: str) -> bool:
    """Whether the Finder wrote this file: how it shows a folder, or the empty mark for a translated name.
    Any other file with one of these names is somebody's."""
    name = os.path.basename(path)
    if name not in FINDER:
        return False
    try:
        if in_cloud(os.lstat(path)):
            return False
        with open_regular(path) as f:
            st = os.fstat(f.fileno())
            return st.st_nlink == 1 and (f.read(8) == b"\0\0\0\1Bud1" if name == ".DS_Store" else st.st_size == 0)
    except OSError:
        return False        # what cannot be read counts like every file


def no_downloads() -> None:
    """From here on this process cannot make macOS fetch files from a cloud service (TN3150):
    opening one, or listing a folder that is not here yet, fails instead."""
    if MAC:
        _darwin_libc().setiopolicy_np(2, 0, 1)      # nor does reading a file change when it was last opened
    if MAC and _darwin_libc().setiopolicy_np(3, 0, 1) != 0:     # materialize dataless files, process, off
        raise AriadneError("cannot_block_downloads", "macOS did not let Ariadne switch off cloud downloads, "
                                                     "so it did not look.")


def private_bytes(path: str, st: os.stat_result) -> int:
    """What would be freed right away if only this file went: data shared with a clone does not
    count, nor do the holes of a sparse file."""
    if not MAC:
        return st.st_blocks * 512
    request = struct.pack("=HHIIIII", 5, 0, 0, 0, 0, 0, 0x8)    # the extended attribute "private size"
    buf = ctypes.create_string_buffer(12)
    if _darwin_libc().getattrlist(os.fsencode(path), request, buf, 12, _FSOPT_NOFOLLOW | 0x20):
        return 0        # this disk cannot tell: promise nothing
    return min(struct.unpack_from("=q", buf.raw, 4)[0], st.st_blocks * 512)


def has_snapshots(path: Path) -> bool:
    """Local Time Machine snapshots keep the data of deleted files for a while."""
    if not MAC:
        return False
    while not os.path.ismount(path):
        path = path.parent
    try:
        said = ask(["/usr/bin/tmutil", "listlocalsnapshots", str(path)], STUCK, "which snapshots it keeps")
        return "com.apple." in said.stdout
    except (OSError, subprocess.SubprocessError):
        return False


# ---------------------------------------------------------------- which disk

UNSURE = (OSError, subprocess.SubprocessError, ValueError, LookupError, TypeError, AttributeError)


def _device(path: str) -> str:
    """The device, or the address of the server, that the folder is on."""
    line = ask(["/bin/df", "-P", path], STUCK, "which disk this is").stdout.splitlines()[-1]
    return re.split(r"\s+\d+\s+\d+\s+-?\d+\s+\d+%\s", line)[0]


def _about(device: str) -> Dict[str, Any]:
    return plistlib.loads(ask(["/usr/sbin/diskutil", "info", "-plist", device], STUCK, "which disk this is").stdout.encode("utf-8"))


def pool(path: Path) -> str:
    """Volumes with the same answer share their free space."""
    if MAC:
        try:
            container = _about(_device(str(path))).get("APFSContainerReference")
            if container:
                return str(container)
        except UNSURE:
            pass
    return "volume %d" % os.stat(path).st_dev


def whole_disks(path: Path) -> Optional[FrozenSet[str]]:
    """The physical disks that hold path, or None when that cannot be told. Volumes of one disk give the
    same answer, and so does a disk image and the disk its file lies on."""
    if not MAC:
        return None
    try:
        return _whole_disks(_device(str(path)))
    except UNSURE:
        return None


def _whole_disks(device: str, depth: int = 0) -> Optional[FrozenSet[str]]:
    if depth > 6:
        return None
    if not device.startswith("/dev/"):
        host = re.match(r"(?:\w+:)?//(?:[^@/]*@)?([^:/]+)|([^:/ ]+):/", device)
        name = (host.group(1) or host.group(2)).lower().split(".")[0] if host else "localhost"
        # a server is another disk, unless it is this very Mac
        return None if name in ("localhost", "127", "[", os.uname().nodename.lower().split(".")[0]) else frozenset([device])
    about = _about(device)
    if about.get("BusProtocol") == "Disk Image":
        raw = ask(["/usr/bin/hdiutil", "info", "-plist"], STUCK, "which disk this is").stdout
        for image in plistlib.loads(raw.encode("utf-8"))["images"]:
            if device in [e.get("dev-entry") for e in image["system-entities"]]:
                return _whole_disks(_device(os.path.dirname(os.path.realpath(image["image-path"]))), depth + 1)
        return None
    stores = [_whole_disks("/dev/" + s["APFSPhysicalStore"], depth + 1) for s in about.get("APFSPhysicalStores", [])]
    if stores:
        known = [s for s in stores if s is not None]
        return frozenset().union(*known) if len(known) == len(stores) else None
    if not about.get("BusProtocol") or about.get("RAIDMaster") or any(k.startswith("CoreStorage") for k in about):
        return None
    return frozenset([about["ParentWholeDisk"]])


def born(path: str) -> int:
    """When a file, a folder or a whole disk was made: no other with the same name has the same."""
    return int(getattr(os.stat(path), "st_birthtime", 0))


def disk_number(mount: str) -> int:
    """Tells two disks with one name apart. A stick for Windows does not say when it was made, but how large it is."""
    st = os.statvfs(mount)
    return born(mount) or st.f_blocks * st.f_frsize


def mount_of(path: str) -> str:
    """The folder at which the disk of something begins."""
    path = os.path.realpath(path)
    dev = os.lstat(path).st_dev
    while path != "/" and os.lstat(os.path.dirname(path)).st_dev == dev:
        path = os.path.dirname(path)
    return path


def can_find(mount: str) -> bool:
    """Whether macOS finds something on this disk by its number. It cannot on a stick for Windows."""
    try:
        return MAC and os.path.samestat(os.stat(mount), os.stat("/.vol/%d/%d" % (os.stat(mount).st_dev, os.stat(mount).st_ino)))
    except OSError:
        return False


def find_moved(mount: str, number: int, when: int) -> Optional[str]:
    """Where something with this number on this disk is now. "" when it is there but macOS does not say where,
    None when it is gone."""
    if not MAC:
        return None
    path = "/.vol/%d/%d" % (os.stat(mount).st_dev, number)
    try:
        if born(path) != when:
            return None
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | 0x8000)       # only to ask where it is, which needs no right to read
        try:
            return os.fsdecode(fcntl.fcntl(fd, 50, b"\0" * 1024).split(b"\0")[0])
        finally:
            os.close(fd)
    except FileNotFoundError:
        return None
    except PermissionError:
        return ""


def same_disk(a: Path, b: Path) -> bool:
    """True when one broken disk could take both, and also when that cannot be ruled out."""
    if os.stat(a).st_dev == os.stat(b).st_dev:
        return True
    one, other = whole_disks(a), whole_disks(b)
    return one is None or other is None or bool(one & other)


# ---------------------------------------------------------------- groups

def may_set_group(gid: int) -> bool:
    """An account can give a file only to a group it is in; the administrator to any."""
    return os.geteuid() == 0 or gid in _own_groups()


@functools.cache
def _own_groups() -> FrozenSet[int]:
    own = {os.getegid(), *os.getgroups()}
    with contextlib.suppress(KeyError, OSError):    # macOS tells a process about 16 of them only
        own |= set(os.getgrouplist(pwd.getpwuid(os.geteuid()).pw_name, os.getegid()))
    return frozenset(own)


def this_computer() -> str:
    """The same on every network and after a restart, unlike the name of the computer."""
    with contextlib.suppress(OSError):
        if not MAC:
            return Path("/etc/machine-id").read_text().strip() or "unknown"
        found, wait = ctypes.create_string_buffer(16), (ctypes.c_long * 2)(5, 0)
        if _darwin_libc().gethostuuid(found, wait) == 0:
            return found.raw.hex()
    return "unknown"


# ---------------------------------------------------------------- a new name, never over something else

HOLDS_THE_NAME = b"Ariadne holds this name for a backup that is being finished. Without Ariadne running, this can go.\n"



def _rename_in_one_step(src: Path, dst: Path) -> bool:
    if not MAC:
        return False
    if _darwin_libc().renamex_np(os.fsencode(src), os.fsencode(dst), 0x4) == 0:     # RENAME_EXCL
        return True
    code = ctypes.get_errno()
    if code in (errno.ENOTSUP, errno.EINVAL):
        return False
    raise OSError(code, os.strerror(code), str(dst))    # FileExistsError when the name is taken


def rename_new(src: Path, dst: Path) -> None:
    """Rename, but raise FileExistsError when anything has the new name, however lately it came."""
    if _rename_in_one_step(src, dst):
        return
    # some disks cannot do that in one step: take the name with a small file first, which says whose it is
    fd = os.open(dst, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        now = os.lstat(dst)
        if not os.path.samestat(now, os.fstat(fd)) or now.st_size:
            raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(dst))
        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)      # so nobody clears it while it is needed
        os.write(fd, HOLDS_THE_NAME)
        try:
            os.rename(src, dst)
        except OSError:
            os.unlink(dst)      # the small file made above
            raise
    finally:
        os.close(fd)


def rename_new_folder(src: Path, dst: Path) -> None:
    """The same for a folder. Where one step cannot do it, an empty folder takes the name first: that is the
    only thing the second step ever replaces."""
    if _rename_in_one_step(src, dst):
        return
    os.mkdir(dst, 0o700)
    try:
        os.rename(src, dst)
    except OSError:
        with contextlib.suppress(OSError):
            os.rmdir(dst)
        raise


# ---------------------------------------------------------------- read

def read_extra(path: str) -> Dict[str, bytes]:
    """Attributes and access list of one entry, by name, ready for the side file."""
    out = {n: _get_xattr(path, n) for n in sorted(list_xattrs(path)) if n not in SYSTEM_MANAGED_XATTRS}
    acl = get_acl(path)
    if appledouble.ACL_TEXT in out:
        raise OSError(errno.EINVAL, "an attribute uses a reserved name")
    if acl is not None:
        out[appledouble.ACL_TEXT] = acl
    if sum(map(len, out.values())) > MAX_EXTRA:
        raise OSError(errno.EFBIG, "too much extra data")
    return out


def marked(path: str, st: os.stat_result, besides: Tuple[str, ...] = ()) -> bool:
    """Whether a file, folder or link carries a flag, an access list or an attribute that macOS did not add by itself."""
    return bool(getattr(st, "st_flags", 0) & ~SYSTEM_FLAGS) or get_acl(path) is not None or not set(list_xattrs(path)) <= SYSTEM_MARKS.union(besides)


def usual(st: os.stat_result, mode: int) -> bool:
    """Whether the permissions are those that a program gets when it asks for mode."""
    return stat.S_IMODE(st.st_mode) == mode & ~UMASK


def download_mark(path: Path) -> Optional[bytes]:
    """What macOS wrote on a file that came from the internet, or nothing."""
    return _get_xattr(str(path), appledouble.QUARANTINE) if MAC and appledouble.QUARANTINE in list_xattrs(str(path)) else None


def digests(extra: Dict[str, bytes]) -> Dict[str, str]:
    return {name: hashlib.sha256(value).hexdigest() for name, value in extra.items()}


def describe(path: str, st: os.stat_result, rel: str) -> Dict[str, Any]:
    """The record of one entry, or a refusal when it could not be put back."""
    what = "folder" if stat.S_ISDIR(st.st_mode) else "link" if stat.S_ISLNK(st.st_mode) else "file"
    flags = getattr(st, "st_flags", 0) & ~COMPRESSED_FLAG
    if flags & ~KEPT_FLAGS:
        raise refuse("flags", "macOS put a system flag on this. Only the system can put it back.", rel)
    if st.st_mode & SPECIAL_BITS:
        raise refuse("special_mode", "This has a special permission (set-id or sticky) that a copy may not carry.", rel)
    if st.st_uid != os.geteuid():
        raise refuse("owner", "This belongs to another account. Only that account can put it back.", rel)
    if not may_set_group(st.st_gid):
        raise refuse("group", "This belongs to a group that your account is not in, so a copy could not be the same. "
                              "Copy it into a new folder that you make yourself, and back up that one.", rel)
    try:
        extra = read_extra(path)
        if extra and appledouble.unpack(appledouble.pack(extra)) != extra:
            raise ValueError("the side file would differ")
        created = _get_created(path)
    except OSError as exc:
        raise AriadneError("read_failed", "The extra data of a %s could not be read, so it cannot be in a backup." % what,
                           errno=exc.errno, rel_path=rel) from exc
    except ValueError as exc:
        raise refuse("xattr", "A %s has extra data in a form the backup cannot hold." % what, rel) from exc
    rec: Dict[str, Any] = {"path": rel, "mode": stat.S_IMODE(st.st_mode), "mtime_ns": st.st_mtime_ns,
                           "gid": st.st_gid}
    if created is not None:
        rec["created_ns"] = created
    if flags:
        rec["flags"] = flags
    if extra:
        rec["extra"], rec["extra_bytes"] = digests(extra), sum(map(len, extra.values()))
    return rec


# ---------------------------------------------------------------- put back

def _set_mode(path: str, mode: int) -> None:
    if not os.path.islink(path):
        os.chmod(path, mode)
    elif os.chmod in os.supports_follow_symlinks:
        os.chmod(path, mode, follow_symlinks=False)


def apply(path: str, rec: Dict[str, Any], extra: Dict[str, bytes]) -> None:
    """Order matters: an access list or a lock may forbid the steps before it."""
    values = {k: v for k, v in extra.items() if k != appledouble.ACL_TEXT}
    for name in list_xattrs(path):
        if name not in values and name not in SYSTEM_MANAGED_XATTRS:
            _remove_xattr(path, name)
    for name, value in values.items():
        _set_xattr(path, name, value)
    if os.lstat(path).st_gid != rec["gid"]:
        os.lchown(path, -1, rec["gid"])
    _set_mode(path, rec["mode"])
    os.utime(path, ns=(rec["mtime_ns"], rec["mtime_ns"]), follow_symlinks=False)
    if "created_ns" in rec:
        _set_created(path, rec["created_ns"])
    acl = extra.get(appledouble.ACL_TEXT)
    if acl is not None or get_acl(path) is not None:
        _set_acl(path, acl)
    if rec.get("flags"):
        os.lchflags(path, rec["flags"])


def unlock(root: Path) -> None:
    """Take locks and access lists off a copy that Ariadne made itself, so it can be cleared."""
    for _ in tree(root, unlock_first=True):
        pass


def unlock_one(path: str, st: os.stat_result) -> None:
    if getattr(st, "st_flags", 0) & LOCK_FLAGS:
        os.lchflags(path, 0)
    if get_acl(path) is not None:
        _set_acl(path, None)
    if stat.S_ISDIR(st.st_mode) and st.st_mode & stat.S_IRWXU != stat.S_IRWXU:
        os.chmod(path, 0o700)


# ---------------------------------------------------------------- still in use?

def tree(root: Path, unlock_first: bool = False) -> Iterator[Tuple[str, os.stat_result]]:
    def fail(exc):
        raise exc

    def look(path):
        st = os.lstat(path)
        if unlock_first:
            unlock_one(path, st)
        return path, st
    yield look(str(root))
    for here, dirs, names in os.walk(root, onerror=fail):
        for name in dirs + names:
            yield look(os.path.join(here, name))


def in_use(root: Path) -> bool:
    """True when a program of this account can still write into the tree: a file open for
    writing or mapped into memory, or a folder held open. Raises when that cannot be told."""
    return _held(root, (), True, lambda: open_files(anyway=True))


Handles = List[Tuple[Tuple[int, int], bool]]


def written(root: Path, *also: str, handles: Optional[Handles] = None) -> bool:
    """The same for the files alone, in the tree and beside it. The system notes a change through memory only when the program
    lets go of the file. So this comes first, and then a look whether all stands as it did: a program that let go before shows there."""
    return _held(root, also, False, lambda: open_files() if handles is None else handles)


def _held(root: Path, also: Iterable[str], folders: bool, ask_for: Callable[[], Optional[Handles]]) -> bool:
    ids: Dict[Tuple[int, int], bool] = {}
    for _, st in tree(root):
        tick()
        folder = stat.S_ISDIR(st.st_mode)
        if folders or not folder:
            ids[(st.st_dev, st.st_ino)] = folder
    for path in also:
        try:
            st = os.stat(path)
        except OSError:
            continue        # not there, and that is noticed elsewhere
        if stat.S_ISREG(st.st_mode):
            ids[(st.st_dev, st.st_ino)] = False
    try:
        handles = ask_for()
        if handles is None:
            handles = _proc_handles(root, set(ids))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise AriadneError("cannot_check_open", "Ariadne could not tell whether a program still uses the folder.") from exc
    return any(key in ids and (writes or ids[key]) for key, writes in handles)


PAUSE = 60.     # seconds in which lsof is not asked again after it gave no answer, as each time can take minutes
_failed: List[float] = []


def open_files(anyway: bool = False) -> Optional[Handles]:
    """What the programs of this account hold, each with whether they can write into it. Nothing on Linux, where only one folder can be asked about.
    Raises when lsof gives no answer, and for a while after that at once. Then nobody knows, and nothing may be said. With anyway it is asked in
    any case: somebody clicked and waits for this one answer."""
    if not MAC:
        return None
    if _failed and not anyway and time.monotonic() - _failed[0] < PAUSE:
        raise ValueError("lsof gave no answer a moment ago")
    try:
        handles = _by_lsof()
    except (OSError, ValueError, subprocess.SubprocessError):
        _failed[:] = [time.monotonic()]
        raise
    _failed.clear()
    return handles


def _by_lsof() -> Handles:
    done = ask(["/usr/sbin/lsof", "-nP", "-w", "-a", "-u", str(os.geteuid()), "-F", "pfaDi"], STUCK, "which files are open")
    if done.returncode:     # what it listed until then may not be all. A healthy one ends with 0, also while programs begin and end
        raise ValueError("lsof ended with an error")
    out = done.stdout
    handles: Handles = []
    fd = access = ""
    dev = None
    seen_self = False
    for line in out.splitlines():
        key, value = line[:1], line[1:]
        if key == "p":
            seen_self = seen_self or value == str(os.getpid())
        elif key == "f":
            fd, access, dev = value, "", None
        elif key == "a":
            access = value.strip()
        elif key == "D":
            dev = int(value, 16)
        elif key == "i" and dev is not None:
            handles.append(((dev, int(value)), access in ("w", "u") or not fd.isdigit()))
    if not seen_self:   # lsof always lists the process that asked; without it the answer is not usable
        raise ValueError("lsof gave no usable answer")
    return handles


def _proc_handles(root: Path, ids: Set[Tuple[int, int]]) -> Handles:
    if not os.path.isdir("/proc/self/fd"):
        raise OSError(errno.ENOTSUP, "no /proc")
    handles: Handles = []
    for pid in filter(str.isdigit, os.listdir("/proc")):
        base = "/proc/" + pid
        try:
            if os.stat(base).st_uid != os.geteuid():
                continue
            fds = os.listdir(base + "/fd")
        except OSError:
            continue        # the process ended, or belongs to someone else
        for name in ["cwd", "root"] + ["fd/" + f for f in fds]:
            try:
                st = os.stat("%s/%s" % (base, name))
                if (st.st_dev, st.st_ino) not in ids:
                    continue
                writes = False
                if name.startswith("fd/"):
                    with open("%s/fdinfo/%s" % (base, name[3:])) as fh:
                        flags = next(int(x.split()[1], 8) for x in fh if x.startswith("flags:"))
                    writes = flags & os.O_ACCMODE != os.O_RDONLY
                handles.append(((st.st_dev, st.st_ino), writes))
            except (OSError, StopIteration):
                continue
        try:
            with open(base + "/maps") as fh:
                for line in fh:
                    part = line.split(None, 5)
                    if len(part) == 6 and part[4] != "0":
                        major, minor = (int(x, 16) for x in part[3].split(":"))
                        key = (os.makedev(major, minor), int(part[4]))
                        if key not in ids and part[5].startswith(str(root) + "/"):
                            key = next((k for k in ids if k[1] == key[1]), key)  # layered disks report another device
                        handles.append((key, True))
        except OSError:
            continue
    return handles
