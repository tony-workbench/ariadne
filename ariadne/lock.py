"""Whether npm would take a package-lock.json as it is, without choosing anything anew.

Only the plain case is known here: packages from npm's own registry, in versions that everybody who
asks for them accepts, with nothing that depends on the computer. Whatever else a list says, the
answer is no.
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Set, Tuple

REGISTRY = "https://registry.npmjs.org/"
# What npm writes into its own list, in this order. Anything else in there is somebody's.
LIST_KEYS = ["name", "version", "lockfileVersion", "requires", "packages"]
# Each of these is either compared here or changes nothing that npm installs. Not among them, on purpose: os, cpu, libc,
# hasInstallScript, hasShrinkwrap, inBundle, link, optional, devOptional, name (of an alias), optionalDependencies, workspaces.
PACKAGE_KEYS = {"version", "resolved", "integrity", "dependencies", "peerDependencies", "peerDependenciesMeta", "bin", "dev", "peer",
                "license", "engines", "funding", "deprecated"}
# What package.json may hold: words about the project, what it asks for, its scripts, and settings of other tools that npm does not read.
APP_KEYS = set("""name version private description keywords author contributors license homepage repository bugs funding main module type types
    typings browser exports imports files sideEffects bin man engines browserslist scripts dependencies devDependencies jest eslintConfig
    eslintIgnore prettier stylelint babel postcss lint-staged husky commitlint nyc c8 ava mocha xo standard nodemonConfig""".split())
# npm runs these of the project itself when it installs, and they may put anything into the folder.
OWN_SCRIPT = re.compile(r"(pre|post)?(install|prepublish|prepare|dependencies)")
NAME = re.compile(r"(@[a-z0-9~-][a-z0-9._~-]*/)?[A-Za-z0-9~-][A-Za-z0-9._~-]*")
VERSION = re.compile(r"(0|[1-9]\d{0,8})\.(0|[1-9]\d{0,8})\.(0|[1-9]\d{0,8})(-[0-9A-Za-z.-]+)?")
WISH = re.compile(r"(\^|~|>=|<=|>|<|=|)(0|[1-9]\d{0,8})(?:\.(0|[1-9]\d{0,8}|[xX*]))?(?:\.(0|[1-9]\d{0,8}|[xX*]))?")

Packages = Dict[str, Dict[str, Any]]


# ---------------------------------------------------------------- versions

def fits(version: str, wish: Any) -> bool:
    """Whether a version is one of those asked for. Only the usual ways of asking are known, and to any other the answer is no."""
    if not isinstance(wish, str):
        return False
    found = VERSION.fullmatch(version)
    if not found or found[4]:
        return bool(found) and version == wish      # one that is not finished fits only when it is named
    mine = [int(n) for n in found.groups()[:3]]
    ways = [_between(way, mine) for way in wish.split("||")]
    return None not in ways and True in ways


def _between(way: str, mine: List[int]) -> Optional[bool]:
    way = re.sub(r"([<>=^~]) +", r"\1", re.sub(" +", " ", way.strip(" ")))
    if way in ("", "*"):
        return True
    fit = True
    for one in way.split(" "):
        found = WISH.fullmatch(one)
        if not found:
            return None
        sign, told = found[1], [int(n) for n in found.groups()[1:] if n and n.isdigit()]
        if len(told) == 2 and found[3] in ("x", "X", "*"):
            return None     # 1.x.2
        least, last = told + [0] * (3 - len(told)), len(told) - 1
        if sign == "^":
            last = next((n for n, value in enumerate(told) if value), last)
        elif sign == "~":
            last = min(1, last)
        over = [*least[:last], least[last] + 1, 0, 0][:3]
        fit = fit and {"<": mine < least, "<=": mine < over, ">": mine >= over, ">=": mine >= least}.get(sign, least <= mine < over)
    return fit


# ---------------------------------------------------------------- how npm writes

SMALL = "_-,;:!?.'\"()[]{}@*/\\&#%`^+<=>|~$ 0123456789abcdefghijklmnopqrstuvwxyz"       # in the order npm sorts them


def _place(key: str) -> Tuple[Any, ...]:
    first = ["name", "version", "lockfileVersion", "resolved", "integrity", "requires", "packages", "dependencies"]
    return (0, first.index(key)) if key in first else (1, [SMALL.index(c) for c in key.lower()], [c.isupper() for c in key])


def as_npm_writes(data: Any) -> Any:
    """Names in npm's order, and those that hold more names last. ValueError for a sign whose place is not known."""
    if not isinstance(data, dict):
        return data
    return {k: as_npm_writes(data[k]) for k in sorted(data, key=lambda k: (isinstance(data[k], dict), _place(k)))}


def written(data: Any) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------- who asks for what

def _names(one: Dict[str, Any], key: str) -> Dict[str, Any]:
    value = one.get(key, {})
    if not isinstance(value, dict):
        raise ValueError("not a list of names")
    return value


def _found(packages: Packages, here: str, name: str) -> str:
    """npm looks inside the package first, then beside it, then further and further up."""
    above = here + "/" if here else ""
    while above and above + "node_modules/" + name not in packages:
        above = above[:-1].rpartition("node_modules/")[0]
    return above + "node_modules/" + name


def nobody_chooses(app: Dict[str, Any], packages: Packages) -> bool:
    """Each package is asked for, each that is asked for is there and fits, and the list says rightly whom each one is for."""
    asks: Dict[str, List[Tuple[str, bool]]] = {place: [] for place in packages}
    top: Dict[str, List[str]] = {"dependencies": [], "devDependencies": []}
    for kind, places in top.items():
        for name, wish in _names(app, kind).items():
            place = "node_modules/" + name
            if place not in packages or not fits(packages[place]["version"], wish):
                return False
            places.append(place)
    if set(top["dependencies"]) & set(top["devDependencies"]):
        return False
    must: Dict[str, List[str]] = {place: [] for place in packages}
    for here, package in packages.items():
        may_miss = _names(package, "peerDependenciesMeta")
        for kind in ("dependencies", "peerDependencies"):
            for name, wish in _names(package, kind).items():
                place, loose = _found(packages, here, name), kind != "dependencies" and _names(may_miss, name).get("optional") is True
                if place not in packages:
                    if loose:
                        continue
                    return False
                if not fits(packages[place]["version"], wish) or kind != "dependencies" and place.startswith(here + "/"):
                    return False
                asks[here].append((place, kind == "dependencies"))
                if not loose:
                    must[here].append(place)
    start = [*top["dependencies"], *top["devDependencies"]]
    everybody = {here: [place for place, _ in places] for here, places in asks.items()}
    firmly = {here: [place for place, firm in places if firm] for here, places in asks.items()}
    if _reached(start, must) != set(packages):
        return False
    always, not_beside = _reached(top["dependencies"], everybody), _reached(start, firmly)
    return all((package.get("dev"), package.get("peer")) == (None if place in always else True, None if place in not_beside else True)
               for place, package in packages.items())


def _reached(start: List[str], steps: Dict[str, List[str]]) -> Set[str]:
    found: Set[str] = set()
    left = list(start)
    while left:
        here = left.pop()
        if here not in found:
            found.add(here)
            left += steps[here]
    return found


# ---------------------------------------------------------------- the two lists and package.json

def packages_of(inside: Tuple[str, Dict[str, Any]], outside: Dict[str, Any], app: Dict[str, Any]) -> Packages:
    """All packages, when npm's own list in the folder, the lock file and package.json agree, and npm would write its list like this. Otherwise none."""
    text, listed = inside
    packages, wanted = listed.get("packages"), outside.get("packages")
    if not app or not set(app) <= APP_KEYS or not isinstance(app.get("name"), str) or any(OWN_SCRIPT.fullmatch(s) for s in _names(app, "scripts")):
        return {}
    if not isinstance(packages, dict) or not packages or not isinstance(wanted, dict) or list(wanted)[:1] != [""] \
            or list(listed) != [k for k in LIST_KEYS if k in listed] or listed.get("requires") is not True \
            or json.dumps(listed.get("lockfileVersion")) != "3" or json.dumps(outside.get("lockfileVersion")) not in ("2", "3") \
            or any(not listed.get(k) == outside.get(k) == app.get(k) == wanted[""].get(k) for k in ("name", "version")) \
            or any(_names(app, k) != _names(wanted[""], k) for k in ("dependencies", "devDependencies")) \
            or set(wanted[""]) - APP_KEYS or text != written(as_npm_writes(listed)) \
            or json.dumps(packages) != json.dumps({k: v for k, v in wanted.items() if k}):
        return {}
    for place, package in packages.items():
        name = place.rpartition("node_modules/")[2]
        if not place.startswith("node_modules/") or any(not NAME.fullmatch(p) for p in place[13:].split("/node_modules/")) \
                or not isinstance(package, dict) or not set(package) <= PACKAGE_KEYS or not VERSION.fullmatch(str(package.get("version"))) \
                or package.get("resolved") != "%s%s/-/%s-%s.tgz" % (REGISTRY, name, name.rpartition("/")[2], package["version"]) \
                or not isinstance(package.get("integrity"), str) \
                or not all(isinstance(t, str) for t in _names(package, "bin").values()):
            return {}
        if "/node_modules/" in place and place.rpartition("/node_modules/")[0] not in packages:
            return {}
    return packages if nobody_chooses(app, packages) else {}
