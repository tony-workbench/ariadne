"""Folders that look whole and may not be: the rest is on a server, or in another folder.

Photos can keep small versions on the Mac and the full-size originals only in iCloud. The library then opens and
shows every photo, and a backup of it holds the small ones. Each file in it is packed exactly, so no comparison
finds this. Ariadne says it wherever somebody decides about deleting. It knows such a library by its name or by a
file in it, and only names and numbers of files are looked at.
"""

from __future__ import annotations

import os
import re
import sqlite3
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Set

from . import disk

PHOTOS = ".photoslibrary"
# The end of a name: what to say about it.
LIBRARIES = {
    ".photolibrary": "\u201c%s\u201d may only point to photos that lie in other folders.",
    ".aplibrary": "\u201c%s\u201d may only point to photos that lie in other folders.",
    ".musiclibrary": "\u201c%s\u201d is the list of your music, not the music itself. That lies in another folder, or only with Apple until you download it.",
    ".tvlibrary": "\u201c%s\u201d is the list of your films, not the films themselves. They lie in another folder, or only with Apple until you download them.",
    ".itl": "\u201c%s\u201d is the list of your music, not the music itself. That lies in another folder, or only with Apple until you download it.",
    ".fcpbundle": "\u201c%s\u201d may use films from other folders. In Final Cut Pro, choose File > Consolidate Library Media first.",
    ".lrcat": "\u201c%s\u201d is only Lightroom\u2019s catalogue. The photos themselves lie in other folders. Keep those too.",
    ".lrlibrary": "Full-size photos of \u201c%s\u201d may be only with Adobe. In Lightroom, let it keep a copy of all originals on this Mac first."}
MAIL = "Mail may keep some letters and attachments only on the server. In Mail, choose Settings > Accounts, and set Download Attachments to All first."
MESSAGES = "Messages may keep older ones and their pictures only in iCloud. What it has not loaded is not here."
HOW = " Open Photos, choose Settings > iCloud > Download Originals to this Mac, and wait until it is done."
# Files that only lead to a document on the web.
LINKS = (".gdoc", ".gsheet", ".gslides", ".gdraw", ".gform", ".gjam", ".gsite", ".gmap", ".gscript")
SMALL = re.compile(r"resources/derivatives/(?:masters/)?[0-9A-F]/([0-9A-F-]{36})_", re.I)
FULL = re.compile(r"(?:originals|Masters)/(?:.*/)?([^/]+)\.[^./]+", re.I)


def _same(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def of(root: Path, paths: Iterable[str]) -> List[Dict[str, Any]]:
    """What to say, some with how to settle it, and each with hold: whether the original should stay until that is settled.
    Paths are those of all files and folders in root."""
    out: List[Dict[str, Any]] = []
    libraries: Dict[str, Set[str]] = {}
    web = 0
    for above in root.parents:         # somebody may have chosen a folder inside a library
        if above.suffix.lower() == PHOTOS:
            libraries["."] = set()
    said = {}
    for path in ("", *sorted(paths)):
        name = path.rpartition("/")[2] if path else root.name
        end = os.path.splitext(name)[1].lower()
        if end == PHOTOS and "." not in libraries:
            libraries[path] = set()
        elif end in LIBRARIES:
            said[LIBRARIES[end] % name] = True
        elif name == "MailData":
            said[MAIL] = True
        elif name == "chat.db":
            said[MESSAGES] = True
        web += end in LINKS
        at = path.lower().find(PHOTOS + "/")
        inside = path[:at + len(PHOTOS)] if at >= 0 else "" if "" in libraries else "."
        if inside in libraries:
            libraries[inside].add(path[len(inside) + 1:] if at >= 0 else path)
    for lib, files in libraries.items():
        out.append(_photos(root if lib in ("", ".") else root / lib, files, lib != ".", lib in ("", ".")))
    out += [{"text": text, "hold": True} for text in said]
    if web:
        out.append({"text": ("1 file here is only a link to a document" if web == 1 else "%s files here are only links to documents" % format(web, ","))
                    + " on the web. To keep the text, open it there and choose File > Download.", "hold": False})
    return out


def _photos(library: Path, files: Set[str], whole: bool, chosen: bool) -> Dict[str, Any]:
    """How many originals are missing, going by what lies in the library and by its own list. Both can only show that some are.
    With chosen its name stands above already."""
    here = "" if chosen else "\u201c%s\u201d" % library.name
    full = {_same(m[1]) for m in map(FULL.fullmatch, files) if m}
    small = {_same(m[1]) for m in map(SMALL.match, files) if m}
    missing, listed, sure = len(small - full), 0, False
    if whole:
        listed, unfound, sure = _by_its_list(library, {_same(f) for f in files})
        missing = max(missing, unfound)
    if missing:
        return {"text": "At least %s%s not here at full size, probably only in iCloud."
                % ("1 photo or video" if missing == 1 else format(missing, ",") + " photos and videos",
                   (" in " + here if here else "") + (" is" if missing == 1 else " are")), "how": HOW, "hold": True}
    if sure and listed:
        return {"text": "All %s originals that %s lists are here." % (format(listed, ","), here or "it"), "hold": False, "fine": True}
    return {"text": "Full-size photos%s may be only in iCloud. Ariadne cannot tell." % (here and " of " + here), "how": HOW, "hold": True}


def _by_its_list(library: Path, files: Set[str]) -> tuple:
    """Of the list that Photos keeps: how many it names, how many of these are not there, and whether that is all. The list is
    opened as a file that never changes, so nothing is written beside it. Entries that Photos has not put in yet lie in a second file."""
    path = library / "database/Photos.sqlite"
    listed = missing = 0
    try:
        base = sqlite3.connect("file:%s?mode=ro&immutable=1" % "".join("%%%02X" % b for b in os.fsencode(str(path))), uri=True)
        try:
            tables = {row[0] for row in base.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            table = "ZASSET" if "ZASSET" in tables else "ZGENERICASSET"
            for folder, name in base.execute("SELECT ZDIRECTORY, ZFILENAME FROM " + table):       # noqa: S608 (one of two words)
                listed += 1
                missing += not name or _same("originals/%s/%s" % (folder, name)) not in files
        finally:
            base.close()
        waiting = str(path) + "-wal"
        return listed, missing, not (os.path.lexists(waiting) and os.lstat(waiting).st_size)
    except (sqlite3.Error, OSError, UnicodeError):
        return 0, 0, False


def of_the_disk(root: Path) -> List[Dict[str, Any]]:
    """A folder can be backed up from any disk, but brought back only to one that holds all that a Mac keeps with a file."""
    kind, where = disk.kind(root), disk.name(root)
    if kind == "apfs" or not disk.MAC:
        return []
    return [{"text": "Ariadne can bring this folder back to your Mac, but %s to \u201c%s\u201d: %s all that a Mac keeps with a file."
                     % (("not", where, "that disk cannot hold") if kind in ("exfat", "msdos", "hfs") else ("maybe not", where, "that disk may not hold")),
             "hold": False}]
