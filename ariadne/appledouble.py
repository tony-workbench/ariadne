"""Apple's own side file for extra data (AppleDouble, as in the __MACOSX folder of a zip).

Finder, Archive Utility and ditto read it, so Finder tags, resource forks, quarantine marks and
access lists come back even when a backup is opened without Ariadne. This module only packs a
set of named byte strings into that format and reads them again; it touches no files.
"""

from __future__ import annotations

import struct
from typing import Dict, Set

FINDER_INFO = "com.apple.FinderInfo"
RESOURCE_FORK = "com.apple.ResourceFork"
ACL_TEXT = "com.apple.acl.text"     # the name macOS itself uses for an access list in this format
QUARANTINE = "com.apple.quarantine"  # macOS writes this one as q/<value><zero> in this format
_MAGIC, _VERSION, _ATTR = 0x00051607, 0x00020000, 0x41545452
_HEAD = struct.Struct(">II16xH")            # magic, version, filler, number of entries
_ENTRY = struct.Struct(">III")              # type, offset, length
_ATTRS = struct.Struct(">IIIII12xHH")       # magic, tag, total size, data start, data length, flags, count
_ONE = struct.Struct(">IIHB")               # offset, length, flags, length of the name with its zero
_INFO_AT = _HEAD.size + 2 * _ENTRY.size
_ATTRS_AT = _INFO_AT + 32 + 2


def _name_room(name: bytes) -> int:
    return (_ONE.size + len(name) + 1 + 3) & ~3


def pack(values: Dict[str, bytes]) -> bytes:
    info = values.get(FINDER_INFO, b"")
    if len(info) not in (0, 32):
        raise ValueError("Finder info must be 32 bytes")
    fork = values.get(RESOURCE_FORK, b"")
    rest = [(k.encode("utf-8"), b"q/" + v + b"\0" if k == QUARANTINE else v) for k, v in sorted(values.items()) if k not in (FINDER_INFO, RESOURCE_FORK)]
    if any(not k or len(k) > 127 or b"\0" in k for k, _ in rest):
        raise ValueError("an attribute name does not fit the format")
    start = _ATTRS_AT + _ATTRS.size + sum(_name_room(k) for k, _ in rest)
    table, data = b"", b""
    for name, value in rest:
        one = _ONE.pack(start + len(data), len(value), 0, len(name) + 1) + name + b"\0"
        table += one.ljust(_name_room(name), b"\0")
        data += value
    end = start + len(data)
    return (_HEAD.pack(_MAGIC, _VERSION, 2) + _ENTRY.pack(9, _INFO_AT, end - _INFO_AT)
            + _ENTRY.pack(2, end, len(fork)) + info.ljust(32, b"\0") + b"\0\0"
            + _ATTRS.pack(_ATTR, 0, end, start, len(data), 0, len(rest)) + table + data + fork)


def names(raw: bytes) -> Set[str]:
    """What a side file holds, whoever wrote it. Raises for anything else."""
    try:
        magic, _, count = _HEAD.unpack_from(raw, 0)
        kinds = {kind: size for kind, _, size in (_ENTRY.unpack_from(raw, _HEAD.size + n * _ENTRY.size) for n in range(count))}
        if magic != _MAGIC or count != 2 or set(kinds) != {9, 2}:
            raise ValueError("not a side file")
        out = {FINDER_INFO} if any(raw[_INFO_AT:_INFO_AT + 32]) else set()
        if kinds[2]:
            out.add(RESOURCE_FORK)
        if kinds[9] > 32:
            told, pos = _ATTRS.unpack_from(raw, _ATTRS_AT), _ATTRS_AT + _ATTRS.size
            if told[0] != _ATTR:
                raise ValueError("not a side file")
            for _ in range(told[-1]):
                *_, length = _ONE.unpack_from(raw, pos)
                name = raw[pos + _ONE.size:pos + _ONE.size + length]
                if name[-1:] != b"\0":
                    raise ValueError("the side file points outside itself")
                out.add(name[:-1].decode("utf-8"))
                pos += _name_room(name[:-1])
        return out
    except struct.error as exc:
        raise ValueError("the side file is cut off") from exc


def unpack(raw: bytes) -> Dict[str, bytes]:
    """Raises ValueError for anything that is not exactly what pack() writes."""
    try:
        magic, version, count = _HEAD.unpack_from(raw, 0)
        kind, at, size = _ENTRY.unpack_from(raw, _HEAD.size)
        fork_kind, fork_at, fork_size = _ENTRY.unpack_from(raw, _HEAD.size + _ENTRY.size)
        attr_magic, _, end, start, length, _, n = _ATTRS.unpack_from(raw, _ATTRS_AT)
        if (magic, version, count, kind, at, fork_kind, attr_magic) != (_MAGIC, _VERSION, 2, 9, _INFO_AT, 2, _ATTR):
            raise ValueError("not a side file")
        if end != start + length or at + size != end or fork_at != end or fork_at + fork_size != len(raw):
            raise ValueError("the side file has the wrong length")
        out: Dict[str, bytes] = {}
        pos = _ATTRS_AT + _ATTRS.size
        for _ in range(n):
            off, size, _, name_len = _ONE.unpack_from(raw, pos)
            name = raw[pos + _ONE.size:pos + _ONE.size + name_len]
            if off < start or off + size > end or not name.endswith(b"\0"):
                raise ValueError("the side file points outside itself")
            out[name[:-1].decode("utf-8")] = raw[off:off + size]
            pos += _name_room(name[:-1])
        if QUARANTINE in out:
            out[QUARANTINE] = out[QUARANTINE][2:-1]
        info = raw[_INFO_AT:_INFO_AT + 32]
        if any(info):
            out[FINDER_INFO] = info
        if fork_size:
            out[RESOURCE_FORK] = raw[fork_at:]
        if pos != start or pack(out) != raw:
            raise ValueError("the side file is not in the expected form")
        return out
    except struct.error as exc:
        raise ValueError("the side file is cut off") from exc
