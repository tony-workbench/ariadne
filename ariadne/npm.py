"""Whether npm can put a node_modules folder back exactly as it is.

package-lock.json names the sha512 of every package's archive, and npm keeps these archives under
that hash in its cache on this Mac. A folder passes only in the plain case that lock.py describes, and when each file in it equals the
file in such an archive. Nothing is fetched, and no name from an archive is ever opened. Then npm itself has
to make the same folder from copies, see trial.py.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
import re
import shutil
import stat
import tarfile
from pathlib import Path
from typing import IO, Any, BinaryIO, Callable, Dict, List, NamedTuple, Optional, Set, Tuple, Union

from . import meta
from .common import CHUNK, open_regular, tick
from .lock import REGISTRY, Packages, packages_of
from .trial import Made, by_npm

MAX_LIST = 50_000_000       # a list of packages larger than this is not read
# Settings that change nothing in the folder. Passwords and keys stand under the address they are for.
HARMLESS = re.compile(r"//.*|(@[^:]+:)?_\w+|email|username|always-auth|audit(-level)?|fund|loglevel|progress|color|unicode|"
                      r"update-notifier|save-(exact|prefix)|init[.-].*")

# The versions of npm with which the rule was tried. Another one may install in another way.
TRIED = re.compile(r"10\.9\.\d+")
# Beside package.json each of these can lead to something else, and the last two also in a package.
STEER = ("yarn.lock", "npm-shrinkwrap.json", "binding.gyp")

Watch = Callable[[Union[str, Path]], None]


class Entry(NamedTuple):
    rel: str
    path: str
    st: os.stat_result

    @property
    def is_dir(self) -> bool:
        return stat.S_ISDIR(self.st.st_mode)


class CannotTell(Exception):
    """There is nothing on this Mac to compare the folder with."""


def same(mine: IO[bytes], theirs: IO[bytes]) -> bool:
    while True:
        a, b = mine.read(CHUNK), theirs.read(CHUNK)
        tick(bytes_=len(a))
        if a != b:
            return False
        if not a:
            return True


def read_json(path: Union[str, Path]) -> Tuple[str, Dict[str, Any]]:
    """The text, and what it says. A name that stands twice is lost in this; for npm's own list the text is compared too."""
    with open_regular(path) as f:
        st = os.fstat(f.fileno())
        if st.st_size > MAX_LIST or meta.in_cloud(st):
            return "", {}
        text = f.read(MAX_LIST).decode("utf-8")
    data = json.loads(text)
    return text, data if isinstance(data, dict) else {}


class _Hashed:
    """Hashes an archive while it is unpacked, so that it is read once and cannot change in between."""

    def __init__(self, file: BinaryIO) -> None:
        self.file, self.hash = file, hashlib.sha512()

    def read(self, size: int = -1) -> bytes:
        block = self.file.read(size)
        tick()
        self.hash.update(block)
        return block


class _Limited:
    """A small archive can unpack to more than the memory holds. One that fits the folder cannot."""

    def __init__(self, file: Any, left: int) -> None:
        self.file, self.left = file, left

    def read(self, size: int) -> bytes:
        block = self.file.read(size)
        self.left -= len(block)
        if self.left < 0:
            raise ValueError("unpacks to more than is in the folder")
        return block


def _cached(cache: str, integrity: str) -> Tuple[str, bytes]:
    """Where npm keeps the archive with this hash."""
    found = [part[7:] for part in integrity.split() if part.startswith("sha512-")]
    digest = base64.b64decode(found[0], validate=True) if len(found) == 1 else b""
    if len(digest) != 64:
        raise ValueError("no sha512")
    name = digest.hex()
    return os.path.join(cache, "_cacache", "content-v2", "sha512", name[:2], name[2:4], name[4:]), digest


def _same_as_archive(archive: str, digest: bytes, below: str, disk: Dict[str, Entry], bins: Set[str], room: int, view: Set[str]) -> Set[str]:
    """Everything that npm unpacks from this archive, below its place in the folder. ValueError when something is not on disk in the same form."""
    equal: Dict[str, bool] = {}
    folders: Set[str] = set()
    with open_regular(archive) as raw:
        if os.fstat(raw.fileno()).st_size > room or meta.in_cloud(os.fstat(raw.fileno())):
            raise ValueError("larger than the folder")
        hashed = _Hashed(raw)
        with gzip.GzipFile(fileobj=hashed, mode="rb") as plain, tarfile.open(fileobj=_Limited(plain, room), mode="r|", bufsize=CHUNK // 4) as tar:    # type: ignore[arg-type]
            for item in tar:
                if item.issym() or item.islnk():
                    continue        # npm leaves links out
                parts = item.name.split("/")[1:]        # npm leaves out the top folder, whatever its name is
                if not item.name.isprintable() or "node_modules" in parts:
                    raise ValueError("a name nobody can read, or a package that came with this one")
                if item.isdir():        # whether npm makes an empty one is for the trial to say
                    folders.add("/".join([below, *(p for p in parts if p)]))
                    continue
                if not item.isreg() or item.issparse() or not parts:
                    raise ValueError("not an ordinary file")
                name = "/".join([below, *parts])
                if parts[-1] == ".gitignore":       # npm gives it this name, unless there is one already
                    name = name[:-len("gitignore")] + "npmignore"
                    if name in equal:
                        continue
                if name in equal:
                    raise ValueError("twice")
                mine, theirs = disk.get(name), tar.extractfile(item)
                if mine is None or theirs is None or not stat.S_ISREG(mine.st.st_mode):
                    raise ValueError("not in the folder")
                equal[name] = name in view or (
                    meta.usual(mine.st, item.mode & 0o777 | (0o777 if name in bins else 0o666)) and _same_file(mine, item.size, theirs, name in bins))
        while hashed.read(CHUNK):
            pass
    if hashed.hash.digest() != digest or not all(equal.values()):
        raise ValueError("not the same")
    return folders | set(equal)


def _same_file(mine: Entry, size: int, theirs: Any, program: bool) -> bool:
    if mine.st.st_size != size:
        return False        # known without reading
    start = theirs.read(2048) if program else b""
    if re.match(rb"#![^\n]*\r\n", start):
        return False        # npm rewrites a program with a Windows line end
    with open_regular(mine.path) as f:
        return f.read(len(start)) == start and same(f, theirs)


def _program(target: str) -> str:
    return os.path.normpath("/" + target)[1:]


def _own_words(place: str, package: Dict[str, Any], path: str) -> bool:
    """Whether the package says of itself what the lock file says of it, and does nothing when it is installed."""
    _, own = read_json(path)
    scripts, name = own.get("scripts") or {}, place.rpartition("node_modules/")[2]
    bins = own.get("bin") or {}
    bins = {name.rpartition("/")[2]: bins} if isinstance(bins, str) else bins
    return (own.get("name"), own.get("version")) == (name, package["version"]) and not {"preinstall", "install", "postinstall"} & set(scripts) \
        and not any(own.get(k) for k in ("os", "cpu", "libc", "optionalDependencies", "bundleDependencies", "bundledDependencies", "directories")) \
        and all((own.get(k) or {}) == package.get(k, {}) for k in ("dependencies", "peerDependencies", "peerDependenciesMeta")) \
        and {k: _program(v) for k, v in bins.items()} == {k: _program(v) for k, v in package.get("bin", {}).items()}


def _links(packages: Packages) -> Tuple[Dict[str, str], Set[str]]:
    """The links npm makes in .bin, with where each leads, and the programs they lead to."""
    links: Dict[str, str] = {}
    programs: Set[str] = set()
    for place, package in packages.items():
        above, _, name = place.rpartition("node_modules/")
        for link, target in package.get("bin", {}).items():
            program = _program(target)
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", link) or above + "node_modules/.bin/" + link in links:
                raise ValueError("a name npm may change, or that two packages want")
            links[above + "node_modules/.bin/" + link] = "../" + name + "/" + program
            programs.add(place + "/" + program)
    return links, programs


def _this_npm(watch: Watch) -> str:
    """The folder of the npm that the person would start, when it is one of the versions that were tried."""
    program, node = shutil.which("npm"), shutil.which("node")
    if not program or not node:
        return ""
    watch(program)
    cli = os.path.realpath(program)
    home = os.path.dirname(os.path.dirname(cli))
    if not cli.endswith("/npm/bin/npm-cli.js"):
        return ""       # something else that starts one
    watch(home + "/package.json")
    _, own = read_json(home + "/package.json")
    return home if own.get("name") == "npm" and TRIED.fullmatch(str(own.get("version"))) else ""


def _own_settings(npm_home: str, project: Path, watch: Watch) -> bool:
    """Whether somebody told npm to install in another way. Only the names are looked at, and none is kept."""
    if any(k.lower().startswith("npm_config_") and k.lower() not in ("npm_config_cache", "npm_config_userconfig")
           or k in ("NODE_ENV", "NODE_OPTIONS", "PREFIX", "DESTDIR") for k in os.environ):
        return True
    places = {os.environ.get("npm_config_userconfig") or os.path.expanduser("~/.npmrc"), str(project / ".npmrc"),
              "/usr/local/etc/npmrc", "/opt/homebrew/etc/npmrc", npm_home + "/npmrc"}
    for program in (shutil.which("npm"), shutil.which("node")):     # npm looks beside the folder that node is in
        for path in (program or "", os.path.realpath(program or "")):
            places.add(os.path.join(os.path.dirname(os.path.dirname(path)), "etc/npmrc"))
    for path in sorted(places):
        watch(path)
        if not os.path.lexists(path):
            continue
        with open(path, encoding="utf-8") as f:
            for line in f.read(MAX_LIST).splitlines():
                name, _, value = (part.strip() for part in line.partition("="))
                if name and name[0] not in "#;" and not HARMLESS.fullmatch(name) and (name, value.rstrip("/") + "/") != ("registry", REGISTRY) \
                        and (path, name, value) != (npm_home + "/npmrc", "prefix", "/opt/homebrew"):
                    return True
    return False


def _part_of_another(project: Path, watch: Watch) -> bool:
    """npm installs for a larger project when package.json of a folder further up counts this one in."""
    if "node_modules" in project.parts:
        return True
    for above in project.parents:
        watch(above / "package.json")
        if os.path.lexists(above / "package.json") and "workspaces" in read_json(above / "package.json")[1]:
            return True
    return False


def npm(root: Path, entries: List[Entry], view: Set[str], watch: Watch) -> Optional[Made]:
    """Every file, link and folder has to be one that npm makes, and every file it makes has to be there."""
    if root.name != "node_modules" or not any(e.rel == ".package-lock.json" for e in entries):
        return None
    for name in ("package.json", "package-lock.json", *STEER):
        watch(root.parent / name)
    if any(os.path.lexists(root.parent / name) for name in STEER):
        return None     # npm may install something else
    home = _this_npm(watch)
    if not home or _own_settings(home, root.parent, watch) or _part_of_another(root.parent, watch):
        return None
    packages = packages_of(read_json(root / ".package-lock.json"), read_json(root.parent / "package-lock.json")[1], read_json(root.parent / "package.json")[1])
    if not packages:
        return None
    cache = os.environ.get("npm_config_cache") or os.path.expanduser("~/.npm")
    own = {place: _cached(cache, package["integrity"]) for place, package in packages.items()}
    for path, _ in own.values():
        watch(path)
    gone = sum(not os.path.lexists(path) for path, _ in own.values())
    if gone:
        raise CannotTell("Ariadne cannot tell whether npm would bring all of it back: npm no longer keeps %s on this Mac."
                         % ("its download of one package" if gone == 1 else "its downloads of %d packages" % gone))
    disk = {"node_modules/" + e.rel: e for e in entries}
    room = dict.fromkeys(own, CHUNK)
    for name, e in disk.items():
        at = name.find("/", 13)
        while at > 0:
            if name[:at] in room:       # a file in an archive takes a head, a long name and some padding too
                room[name[:at]] += e.st.st_size + 4096
            at = name.find("/", at + 1)
    links, programs = _links(packages)
    view = {"node_modules/" + rel for rel in view}
    known = {"node_modules/.package-lock.json"}
    for place, (path, digest) in own.items():
        known |= _same_as_archive(path, digest, place, disk, programs, room[place], view)
        if not _own_words(place, packages[place], disk[place + "/package.json"].path) or any(place + "/" + name in disk for name in STEER[-2:]):
            return None
    if not meta.usual(os.lstat(root), 0o777) or not meta.usual(disk["node_modules/.package-lock.json"].st, 0o666):
        return None
    if not programs <= known or links != {name: os.readlink(e.path) for name, e in disk.items() if stat.S_ISLNK(e.st.st_mode)}:
        return None
    known |= {name.rsplit("/", n)[0] for name in known | set(links) for n in range(1, name.count("/") + 1)}
    for name, e in disk.items():
        if stat.S_ISLNK(e.st.st_mode):
            if meta.MAC and not meta.usual(e.st, 0o777):
                return None
        elif name not in known and name not in view or e.is_dir and not meta.usual(e.st, 0o777):
            return None
    lists = {}
    for name in ("package.json", "package-lock.json"):
        with open_regular(root.parent / name) as f:
            lists[name] = f.read(MAX_LIST)
    archives = sorted({path for path, _ in own.values()})
    return Made("npm made all of it again in a test, from the package-lock.json next to it.",
                by_npm(os.path.realpath(shutil.which("node") or ""), home + "/bin/npm-cli.js", lists, [(path, cache) for path in archives]),
                sum(e.st.st_size + 4096 for e in entries) + sum(os.lstat(path).st_size + 4096 for path in archives) + 1_000_000)
