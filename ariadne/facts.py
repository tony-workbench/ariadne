"""What a person can check about a folder, and whether everything in it can be made again.

A folder "can come back" only when it is one of the forms in FORMS, every part of it is either compared
or named as lost (the table is in docs/decisions.md), and the tool has just made the same folder in a trial.
One part that is neither ends it. Nothing here guesses what a folder is or runs what it finds.
"""

from __future__ import annotations

import os
import stat
import subprocess
import time
import unicodedata
import zipfile
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, BinaryIO, Callable, Dict, Iterable, Iterator, List, NamedTuple, Optional, Set, Tuple, Union

from . import appledouble, meta, trial
from .common import AriadneError, open_regular, tick
from .npm import CannotTell, Entry, Watch, npm
from .trial import Made, by_ditto_and_unzip
from .ziphead import contents, end_of, fits

MAX_ENTRIES = 300000        # per folder; the rest is counted as "more"
MAX_INDEX = 20_000_000      # the index of a zip file larger than this is not read
MAX_OTHERS = 64_000_000     # nor is a zip that holds much more than the folder


class Seen(NamedTuple):
    entries: List[Entry]
    cloud: bool
    more: bool      # something was not looked at
    missed: Tuple[str, ...] = ()        # which folders; "" when it may be anywhere
    top: Tuple[int, ...] = ()           # the folder itself, see stand


def stand(st: os.stat_result) -> Tuple[int, ...]:
    """Changes with any change at all. The system notes the time of the last one, and no program can set that back."""
    return (st.st_dev, st.st_ino, st.st_mode, st.st_nlink, st.st_uid, st.st_gid, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _stands(path: Union[str, Path]) -> Tuple[int, ...]:
    try:
        return stand(os.lstat(path))
    except OSError:
        return ()


def walk(root: Path, again: bool = False) -> Seen:
    """Every entry below a folder. Follows no links and fetches nothing from a cloud service."""
    meta.no_downloads()
    top = _stands(root)
    entries: List[Entry] = []
    cloud, missed = False, []
    stack = [("", str(root))]
    while stack:
        above, here = stack.pop()
        try:
            if meta.in_cloud(os.lstat(here)):
                cloud = True
                missed.append(above)
                continue
            with os.scandir(here) as found:
                inside = [Entry(above + e.name, e.path, e.stat(follow_symlinks=False)) for e in found]
        except OSError:
            missed.append(above)
            continue
        for e in inside:
            if len(entries) >= MAX_ENTRIES:
                return Seen(entries, cloud, True, ("",), top)
            entries.append(e)
            tick(files=0 if again else 1)
            cloud = cloud or meta.in_cloud(e.st)
            if e.is_dir:
                stack.append((e.rel + "/", e.path))
    return Seen(entries, cloud, bool(missed), tuple(missed), top)


LOST = " Dates and download notes do not come back."
VIEW = " Dates, download notes and the Finder's view of this folder (%s) do not come back."


def finders_view(entries: List[Entry]) -> Set[str]:
    return {e.rel for e in entries if meta.finders_own(e.path)}


# ---------------------------------------------------------------- the forms
# view: files that need not be accounted for, as the sentence names them
# watch: to be called before anything outside the folder is looked at, so that a change until the end is noticed

def _of_zip(name: str) -> str:
    """The name of the folder that a zip file gives, in one spelling of its accents. Nothing for another file."""
    return unicodedata.normalize("NFC", name[:-4]) if name[-4:].lower() == ".zip" else ""


def unpacked(root: Path, entries: List[Entry], view: Set[str], watch: Watch) -> Optional[Made]:
    """Compared byte by byte with the zip file of the same name."""
    beside = [name for name in os.listdir(root.parent) if _of_zip(name) == _of_zip(root.name + ".zip")]
    if len(beside) != 1:
        return None
    archive = root.parent / beside[0]
    watch(archive)
    if not stat.S_ISREG(os.lstat(archive).st_mode) or meta.in_cloud(os.lstat(archive)):
        return None
    entries = [e for e in entries if e.rel not in view]
    files = [e for e in entries if not e.is_dir]
    if not all(stat.S_ISREG(e.st.st_mode) for e in files):
        return None
    with open_regular(archive) as raw:
        end = end_of(raw)
        if end is None or end.large or end.size > MAX_INDEX:    # a small file can claim an index that fills the memory
            return None
        raw.seek(0)
        return _same_as_zip(root, archive, entries, files, raw)


def _same_as_zip(root: Path, archive: Path, entries: List[Entry], files: List[Entry], raw: BinaryIO) -> Optional[Made]:
    with zipfile.ZipFile(raw) as z:
        starts = fits(raw, z, plain=True)
        if not starts or not _all_agree(z.infolist()):
            return None     # unzip or ditto would not bring back what the index lists
        packed = {i.filename: i for i in z.infolist() if not i.is_dir()}
        for above in (root.name + "/", ""):
            pairs = [(e, packed.get(above + e.rel)) for e in files]
            if not all(i is not None and i.file_size == e.st.st_size for e, i in pairs):
                continue
            if any(part.startswith("._") or part == "__MACOSX" for e in entries for part in e.rel.split("/")):
                return None     # ditto takes these for notes on other files, unzip does not
            if not {e.rel for e in entries if e.is_dir} <= _folders([i.filename[len(above):] for i in z.infolist() if i.filename.startswith(above)]):
                return None
            if not _permissions_fit(root, entries, above, z.infolist()) or not _nothing_hung(entries, above, starts, z.infolist(), raw):
                return None
            mine = {above + e.rel: e.path for e in files}
            others = [i for i in z.infolist() if i.filename not in mine]
            if sum(i.file_size for i in others) > MAX_OTHERS + sum(e.st.st_size for e in files):
                return None
            for i in others:        # damage in one of them stops ditto before the rest
                for _ in contents(raw, starts[i.filename], i):
                    tick()
            if not all(_same_content(path, contents(raw, starts[name], packed[name])) for name, path in mine.items()):
                return None
            return Made("All of it came out of \u201c%s\u201d again in a test. Keep that file." % archive.name,
                        by_ditto_and_unzip(archive, above[:-1], root.name), 2 * sum(i.file_size + 4096 for i in z.infolist()) + 1_000_000)
    return None


def _all_agree(packed: List[zipfile.ZipInfo]) -> bool:
    """Whether ditto and unzip make the same of each entry. Only ordinary files and folders, in the plain form, with names and dates both read alike."""
    begun: Set[str] = set()
    if packed != sorted(packed, key=lambda i: i.header_offset):
        return False        # unzip goes by the index, ditto by what lies first
    for i in packed:
        name, kind = i.filename, stat.S_IFMT(i.external_attr >> 16)
        if any(unicodedata.category(c) in ("Cc", "Cs") for c in name) or ";" in name or i.extract_version > 20 \
                or not name.isascii() and not i.flag_bits & 0x800:
            return False        # an old spelling, a number of a version, or more than 4 GB
        if name.rpartition("/")[2].startswith("._") and not name.startswith("__MACOSX/"):
            return False        # ditto takes it for notes on another file, unzip does not
        if i.create_system == 3 and kind != (stat.S_IFDIR if name.endswith("/") else stat.S_IFREG) or name.rstrip("/") in begun:
            return False        # ditto sets the permissions of a folder that comes after its files, unzip does not
        begun |= _folders([name.rstrip("/")])
        datetime(*i.date_time)      # an error when there is no such day
    return True


def _folders(names: List[str]) -> Set[str]:
    """The folders that come out of a zip: those it lists, and those its files lie in."""
    return {name[:at] for name in names for at, letter in enumerate(name) if letter == "/"}


def _same_content(path: str, theirs: Iterator[bytes]) -> bool:
    with open_regular(path) as mine:
        for piece in theirs:
            tick(bytes_=len(piece))
            if mine.read(len(piece)) != piece:
                return False
        return not mine.read(1)


def _permissions_fit(root: Path, entries: List[Entry], above: str, packed: List[zipfile.ZipInfo]) -> bool:
    """Exactly what the zip says of each file and folder, as unzip and ditto make them. Only where it says nothing, what a new one gets.
    That another program might have made something else is no reason: then nobody can tell its work from a change by the person."""
    if any(i.external_attr >> 16 for i in packed if i.create_system != 3):
        return False        # each program reads this in another way
    told = {i.filename.rstrip("/"): i.external_attr >> 16 & 0o777 for i in packed if i.create_system == 3}
    return all(stat.S_IMODE(st.st_mode) == told.get((above + rel).rstrip("/"), (0o777 if stat.S_ISDIR(st.st_mode) else 0o666) & ~meta.UMASK)
               for rel, st in [("", os.lstat(root)), *((e.rel, e.st) for e in entries)])


def _nothing_hung(entries: List[Entry], above: str, starts: Dict[str, int], packed: List[zipfile.ZipInfo], raw: BinaryIO) -> bool:
    """The zip can hold tags, comments and access lists in a side file, ._name. Nothing hangs on the files here, so none may be in there."""
    ours = {unicodedata.normalize("NFC", (above + rel).rstrip("/")) for rel in ("", *(e.rel for e in entries))}
    for i in packed:
        folder, _, name = i.filename.rpartition("/")
        whose = (folder + "/" + name[2:]).lstrip("/")
        if whose.startswith("__MACOSX/"):
            whose = whose[9:]
        if name.startswith("._") and unicodedata.normalize("NFC", whose) in ours and (
                i.file_size > meta.MAX_EXTRA or not appledouble.names(b"".join(contents(raw, starts[i.filename], i))) <= meta.SYSTEM_MARKS):
            return False
    return True


FORMS = (npm, unpacked)


def _nothing_added(root: Path, entries: List[Entry], view: Set[str]) -> bool:
    """Only the content is compared before. What a person hung on a file or folder does not come back with it."""
    top, above = os.lstat(root), os.lstat(root.parent)
    if top.st_uid != os.geteuid() or meta.MAC and top.st_gid != above.st_gid:       # macOS gives a new file the group of its folder
        return False
    for path, st, own in [(str(root), top, False), *((e.path, e.st, e.rel in view) for e in entries)]:
        tick()
        if (st.st_uid, st.st_gid) != (top.st_uid, top.st_gid) or meta.marked(path, st, ("com.apple.FinderInfo",) if own else ()):
            return False
    return True



class Known:
    """What was proven while this program runs, and how everything stood that was looked at for it. A trial is not made twice
    when not one of these has changed since; the system notes each change, see stand."""

    def __init__(self) -> None:
        self.of: Dict[str, Tuple[Seen, Dict[str, Tuple[int, ...]], Dict[str, str], str]] = {}
        self.shared = self.asked = False
        self.handles: Optional[meta.Handles] = None

    @contextmanager
    def one_answer(self) -> Iterator[None]:
        """For one pass over a list: macOS is asked once which files are open, and then each folder is looked at. On a busy Mac it can take minutes.
        The answer is for looks only: can_come_back throws it away before it proves anything anew, whatever that needs."""
        self.shared, self.asked = True, False
        try:
            yield
        finally:
            self.shared, self.handles = False, None

    def still(self, root: Path) -> str:
        """The sentence, when all is looked at once more and stands as it did."""
        if str(root) not in self.of:
            return ""
        seen, watched, env, said = self.of[str(root)]
        if env == dict(os.environ) and _unchanged(root, seen, watched, self._open_files):
            return said
        self.of.pop(str(root), None)
        return ""

    def _open_files(self) -> Optional[meta.Handles]:
        if not self.shared:
            return meta.open_files()
        if not self.asked:
            self.handles, self.asked = meta.open_files(), True
        return self.handles


def can_come_back(root: Path, seen: Seen, known: Optional[Known] = None) -> Tuple[str, str]:
    """What makes the folder again, or nothing when that is not proven for every file. Then why Ariadne cannot tell, if it knows."""
    if seen.more or seen.cloud:
        return "", ""
    before = known.still(root) if known else ""
    if before:
        return before, ""
    if known:
        known.asked = False     # what follows can take long, and the next folder needs an answer from after it
    view = finders_view(seen.entries)
    watched: Dict[str, Tuple[int, ...]] = {}
    said, why = _proven(root, seen.entries, set(), watched)
    lost = LOST
    if view and not said:
        said, why = _proven(root, seen.entries, view, watched)
        lost = VIEW % ", ".join(sorted({os.path.basename(rel) for rel in view}))
    if said and not _unchanged(root, seen, watched, meta.open_files):
        return "", ""
    if said and known:
        known.of[str(root)] = (seen, watched, dict(os.environ), said + lost)
    return said and said + lost, why


def _unchanged(root: Path, seen: Seen, watched: Dict[str, Tuple[int, ...]], opened: Callable[[], Optional[meta.Handles]]) -> bool:
    """Comparing takes a while, and somebody may work in the folder meanwhile. So all of it is looked at once more at the end.
    Last the folders above: an access list that hands its rules down gives them to all that a tool unpacks there."""
    if not _at_rest(root, watched, opened):
        return False
    now = walk(root, again=True)
    return not (now.more or now.cloud) and now.top == seen.top != () and all(_stands(path) == before for path, before in watched.items()) \
        and {e.rel: stand(e.st) for e in now.entries} == {e.rel: stand(e.st) for e in seen.entries} \
        and not meta.hands_down(root.parent)


def _at_rest(root: Path, watched: Iterable[str], opened: Callable[[], Optional[meta.Handles]]) -> bool:
    """Whether no program can write into the folder, or into what it is made from, without a trace."""
    try:
        return not meta.written(root, *watched, handles=opened())
    except (AriadneError, OSError, ValueError, subprocess.SubprocessError) as exc:
        if getattr(exc, "code", "") == "cancelled":
            raise
        return False


def _proven(root: Path, entries: List[Entry], view: Set[str], watched: Dict[str, Tuple[int, ...]]) -> Tuple[str, str]:
    kept = [e for e in entries if e.rel not in view]
    files = [e for e in kept if not e.is_dir]

    def watch(path: Union[str, Path]) -> None:
        watched.setdefault(str(path), _stands(path))
    if not files or any(e.st.st_nlink > 1 for e in files):
        return "", ""
    why = ""
    for form in FORMS:
        try:
            made = form(root, entries, view, watch)
            if made and _nothing_added(root, entries, view) and not meta.hands_down(root.parent) and _at_rest(root, watched, meta.open_files) \
                    and trial.holds(root, made, view):
                return made.said, ""
        except CannotTell as exc:
            why = str(exc)
        except AriadneError:
            raise       # stopped
        except Exception:       # noqa: S112 (whatever a damaged file leads to: what cannot be read is not proven)
            continue
    return "", why


def _size(files: List[Entry]) -> int:
    """A file with two names takes its room once."""
    return sum({(e.st.st_dev, e.st.st_ino): e.st.st_size for e in files}.values())


# ---------------------------------------------------------------- the same proof for folders further down

MOST_READ = 2_000_000_000       # bytes compared with archives for one list, so that a list does not take minutes


def _zips(seen: Seen) -> Set[str]:
    return {_of_zip(e.rel) for e in seen.entries} - {""}


def deeper(root: Path, seen: Seen, left: List[int], known: Optional[Known] = None) -> List[Dict[str, Any]]:
    """Folders below root for which the same proof holds. Only those whose name or neighbour makes one possible are tried."""
    names, zips = {e.rel for e in seen.entries}, _zips(seen)
    likely = [e.rel for e in seen.entries if e.is_dir
              and (os.path.basename(e.rel) == "node_modules" or _of_zip(e.rel + ".zip") in zips)]
    if not likely or "" in seen.missed:
        return []
    inside: Dict[str, List[Entry]] = {rel: [] for rel in likely}
    tops = {e.rel: stand(e.st) for e in seen.entries if e.rel in inside}
    for e in seen.entries:
        at = e.rel.find("/")
        while at > 0:
            if e.rel[:at] in inside:
                inside[e.rel[:at]].append(Entry(e.rel[at + 1:], e.path, e.st))
            at = e.rel.find("/", at + 1)
    rows: List[Dict[str, Any]] = []
    for rel in sorted(likely, key=lambda r: (r.count("/"), r)):
        if any(rel.startswith(r["path"] + "/") for r in rows):
            continue        # part of one that is named already
        entries = inside[rel]
        size = _size([e for e in entries if not e.is_dir])
        read = size if _of_zip(rel + ".zip") in zips or rel + "/.package-lock.json" in names else 0
        if read > left[0]:
            continue
        more = any((m + "/").startswith(rel + "/") for m in seen.missed)
        again, why = can_come_back(root / rel, Seen(entries, any(meta.in_cloud(e.st) for e in entries), more, (), tops[rel]), known)
        left[0] -= 0 if why else read       # without npm's archives nothing was read
        if again:
            rows.append({"path": rel, "bytes": size, "again": again})
    return rows


# ---------------------------------------------------------------- one row of the list

def look(root: Path) -> Tuple[Dict[str, Any], Seen]:
    """What can be seen at once, with nothing said yet about coming back."""
    seen = walk(root)
    view = finders_view(seen.entries)
    files = [e for e in seen.entries if stat.S_ISREG(e.st.st_mode) and e.rel not in view]
    ends = Counter(os.path.splitext(e.rel)[1].lower() for e in files)
    newest = sorted(files, key=lambda e: (-e.st.st_mtime_ns, e.rel))
    row = {"name": root.name, "bytes": _size(files), "files": len(files), "more": seen.more, "cloud": seen.cloud,
            "links": sum(stat.S_ISLNK(e.st.st_mode) for e in seen.entries), "folders": sum(e.is_dir for e in seen.entries),
            "special": sum(not (e.is_dir or stat.S_ISREG(e.st.st_mode) or stat.S_ISLNK(e.st.st_mode)) for e in seen.entries),
            "empty": not (seen.entries or seen.more or seen.cloud),
            "newest": time.strftime("%Y-%m-%d", time.localtime(newest[0].st.st_mtime)) if newest else "",
            "types": [end for end, _ in ends.most_common(4) if end][:3],
            "again": "", "why": ""}
    return row, seen


def likely(root: Path) -> bool:
    """Whether the name or a neighbour makes a proof possible, so that it is worth saying that one is looked for."""
    try:
        return root.name == "node_modules" and os.path.lexists(root / ".package-lock.json") \
            or any(_of_zip(name) == _of_zip(root.name + ".zip") for name in os.listdir(root.parent))
    except OSError:
        return False


def prove(root: Path, seen: Seen, left: Optional[List[int]] = None, known: Optional[Known] = None) -> Dict[str, Any]:
    """Whether it can come back, which takes a trial. With left, the bytes that may still be compared, also what can come back further down."""
    again, why = can_come_back(root, seen, known)
    return {"again": again, "why": why, **({} if left is None else {"deeper": [] if again else deeper(root, seen, left, known)})}


def describe(root: Path, left: Optional[List[int]] = None) -> Dict[str, Any]:
    """Both at once."""
    row, seen = look(Path(root))
    return {**row, **prove(Path(root), seen, left)}


MIN_LOOSE, MOST_LOOSE = 100_000_000, 5


def loose(root: Path) -> List[Dict[str, Any]]:
    """The largest files that lie beside the folders, not in one."""
    with os.scandir(root) as found:
        files = [(e.name, e.stat(follow_symlinks=False)) for e in found if e.is_file(follow_symlinks=False)]
    large = sorted((-st.st_size, name) for name, st in files if st.st_size >= MIN_LOOSE and not meta.in_cloud(st))
    return [{"name": name, "bytes": -size} for size, name in large[:MOST_LOOSE]]


def order(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """What is proven to come back first, or may be, and the largest first."""
    return sorted(rows, key=lambda r: (not (r["again"] or r.get("proving")), -r["bytes"], r["name"]))
