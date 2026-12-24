"""What npm, ditto and unzip really make, against what Ariadne says before.

Each made-up folder is made by the tool itself, in one way or another. Ariadne is asked. Then the folder is
put aside, the plain tool makes it again in the same place, and the two are compared: names, contents, permissions
and links. A verdict without an equal folder fails, whatever the reason. Nothing is fetched."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bench"))
import run  # noqa: E402

from ariadne import facts, meta, npm  # noqa: E402
from tests.helpers import LONG  # noqa: E402
from tests.test_npm import TOOL, UNIX, tar  # noqa: E402


def tree(root):
    """All of a folder, or nothing when there is none."""
    out = {}
    for path, st in meta.tree(root) if root.is_dir() else ():
        what = os.readlink(path) if stat.S_ISLNK(st.st_mode) else Path(path).read_bytes() if stat.S_ISREG(st.st_mode) else ""
        out[os.path.relpath(path, root)] = (stat.S_IFMT(st.st_mode), stat.S_IMODE(st.st_mode), what)
    return out


class Real(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="ariadne-real-")))
        self.addCleanup(self.clear)
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in [n for n in os.environ if n.startswith(("PYTHON", "npm_config_", "NODE_")) or n in ("PREFIX", "DESTDIR", "SOURCE_DATE_EPOCH")]:
            del os.environ[name]
        os.environ["HOME"] = str(self.tmp)

    def clear(self):
        meta.unlock(self.tmp)
        shutil.rmtree(self.tmp)

    def compare(self, root, again, found):
        """What Ariadne says, then whether each way of making it again gives the same folder."""
        self.assertTrue(root.is_dir(), "the tool made nothing")
        before, said = tree(root), facts.describe(root)["again"]
        equal = True
        for way in again:
            root.rename(self.tmp / "aside")
            way()
            equal = equal and tree(root) == before
            if root.exists():
                root.rename(Path(tempfile.mkdtemp(dir=self.tmp)) / "made")
            (self.tmp / "aside").rename(root)
        self.assertFalse(said and not equal, "said to come back, and it does not")
        self.assertEqual(bool(said), found, "found" if said else "not found")
        return equal


# ---------------------------------------------------------------- npm

def package(version="1.0.0", files=None, lock=None, **own):
    """A package: what its package.json says besides name and version, its files, and what only the lock file says of it."""
    return version, files or {"index.js": b"module.exports = 1\n"}, lock or {}, own


def edit(file, **what):
    def do(app):
        data = json.loads((app / file).read_text())
        data.update(what)
        (app / file).write_text(json.dumps(data, indent=2) + "\n")
    return do


def both(place, **what):
    """The same change in both lists, as npm would write it."""
    def do(app):
        for name in ("package-lock.json", "node_modules/.package-lock.json"):
            data = json.loads((app / name).read_text())
            data["packages"][place].update(what)
            data["packages"][place] = {k: v for k, v in data["packages"][place].items() if v is not None}
            (app / name).write_bytes(run.in_npms_way(data))
    return do


def put(name, text):
    def do(app):
        (app / name).parent.mkdir(parents=True, exist_ok=True)
        (app / name).write_text(text)
    return do


def remove(name):
    return lambda app: (app / name).unlink()


REACT, DOM = package("18.3.1"), package("18.3.1", dependencies={"tool": "^1.0.0"}, peerDependencies={"react": "^18.3.1"})
CLI = package(files={"bin/cli.js": UNIX, "index.js": b"1\n"}, bin={"cli": "bin/cli.js"})
OTHER_SYSTEM = package(os=["linux"], cpu=["x64"])
PLAIN = {"tool": package()}
SPOIL = "require('fs').writeFileSync(require('path').join(process.env.INIT_CWD, 'node_modules/tool/index.js'), 'mine')"

# name: packages, package.json, how it was installed, what was done since, whether it is found
NPM = {
    "one package": (PLAIN, {}, [], None, True),
    "with a scope": ({"@some/tool": package()}, {}, [], None, True),
    "two versions of one": ({"tool": package(dependencies={"b": "^2.0.0"}), "b": package(), "tool/node_modules/b": package("2.1.0")}, {}, [], None, True),
    "a program": ({"cli": CLI}, {}, [], None, True),
    "a program with the name of its package": ({"@some/cli": package(files={"cli.js": UNIX}, bin="./cli.js")}, {}, [], None, True),
    "a program of a package inside another": ({"tool": package(dependencies={"cli": "2.0.0"}), "cli": CLI,
                                               "tool/node_modules/cli": package("2.0.0", {"x.js": UNIX}, bin={"cli": "x.js"})}, {}, [], None, True),
    "files that start with a dot": ({"tool": package(files={".gitignore": b"out\n", "a/.npmignore": b"x\n", "a/.gitignore": b"y\n"})}, {}, [], None, True),
    "a peer that is there": ({"react": REACT, "react-dom": DOM, "tool": package()}, {"dependencies": {"react": "^18.0.0", "react-dom": "^18.3.0"}},
                             [], None, True),
    "a peer that npm added": ({"react": REACT, "react-dom": DOM, "tool": package()}, {"dependencies": {"react-dom": "^18.3.0"}}, [], None, True),
    "a peer that may be missing": ({"tool": package(peerDependencies={"react": "*"}, peerDependenciesMeta={"react": {"optional": True}})}, {}, [], None, True),
    "for development": ({"tool": package(dependencies={"b": "~1.0.0"}), "b": package(), "c": package(dependencies={"b": "1"})},
                        {"dependencies": {"c": "1.x"}, "devDependencies": {"tool": ">=1.0.0 <2"}}, [], None, True),
    "all kinds of words": ({"tool": package(license="MIT", engines={"node": ">=1", "Bun": "1"}, funding=[{"url": "https://example.org"}],
                                            description="a\u2028b \u00e9 \u007f")}, {"license": "MIT", "engines": {"node": ">=1"}}, [], None, True),
    "names in an odd order": ({n: package() for n in ("a-b", "a_b", "ab", "a.b", "a", "@z/a", "a1", "JSONStream", "json")}, {}, [], None, True),
    "an old lock file": (PLAIN, {}, ["--lockfile-version=2"], None, True),
    "a script of the project that npm does not run": (PLAIN, {"scripts": {"build": "false", "prepack": "false"}}, [], None, True),
    "a script a package has for itself": ({"tool": package(scripts={"test": "false", "prepare": "false"})}, {}, [], None, True),
    "links in the download": ({"tool": package(files={"index.js": b"1\n", "link.js": (b"2", "index.js")})}, {}, [], None, True),
    "an empty folder in the download": ({"tool": package(files={"index.js": b"1\n", "empty": None})}, {}, [], None, True),
    "with npm install": (PLAIN, {}, ["install"], None, True),

    "a peer nobody has, passed over": ({"tool": package(peerDependencies={"react": "^18.0.0"})}, {}, ["--legacy-peer-deps"], None, False),
    "a peer that does not fit, passed over": ({"react": package("17.0.2"), "react-dom": DOM, "tool": package()}, {}, ["--legacy-peer-deps"], None, False),
    "packages for another system": ({"tool": package(optionalDependencies={"tool-linux": "1.0.0"}), "tool-linux": OTHER_SYSTEM},
                                    {"dependencies": {"tool": "1.0.0"}}, ["--os=linux", "--cpu=x64"], None, False),
    "packages for another system, all of them needed": ({"tool": OTHER_SYSTEM}, {}, ["--force"], None, False),
    "a package for this system": ({"tool": package(optionalDependencies={"tool-mac": "1.0.0"}), "tool-mac": package(os=["darwin"])},
                                  {"dependencies": {"tool": "1.0.0"}}, [], None, False),
    "a package that does something, not let": ({"tool": package(files={"bin.js": b"old\n"}, lock={"hasInstallScript": True},
                                               scripts={"postinstall": "node -e \"require('fs').writeFileSync('bin.js', 'new')\""})},
                                               {}, ["--ignore-scripts"], None, False),
    "a package that does something, unsaid": ({"tool": package(scripts={"install": "true"})}, {}, [], None, False),
    "a package that has to be built": ({"tool": package(files={"binding.gyp": b"{}"})}, {}, ["--ignore-scripts"], None, False),
    "a program with a Windows line end": ({"cli": package(files={"cli.js": TOOL}, bin={"cli": "cli.js"})}, {}, [], None, False),
    "without those for development": ({"tool": package(), "b": package()}, {"dependencies": {"tool": "1.0.0"}, "devDependencies": {"b": "1.0.0"}},
                                      ["--omit=dev"], None, False),
    "without the optional ones": ({"tool": package(), "b": package()}, {"dependencies": {"tool": "1.0.0"}, "optionalDependencies": {"b": "1.0.0"}},
                                  ["--omit=optional"], None, False),
    "without the peers": ({"react": REACT, "react-dom": DOM, "tool": package()}, {"dependencies": {"react-dom": "^18.3.0"}}, ["--omit=peer"], None, False),
    "without links": ({"cli": CLI}, {}, ["--no-bin-links"], None, False),
    "a setting of the account": (PLAIN, {"dependencies": {}, "devDependencies": {"tool": "1.0.0"}}, [], put("../.npmrc", "omit=dev\n"), False),
    "settings beside it that change nothing": (PLAIN, {}, [], put(".npmrc", "fund=false\naudit=false\n"), True),
    "a setting beside it": (PLAIN, {"dependencies": {}, "devDependencies": {"tool": "1.0.0"}}, [], put(".npmrc", "omit[]=dev\n"), False),
    "engines, taken seriously": ({"tool": package(engines={"node": "<1"})}, {}, [], put(".npmrc", "engine-strict=true\n"), False),
    "a package without its download": (PLAIN, {}, [], lambda app: next((app.parent / ".npm").rglob("?" * 124)).unlink(), False),
    "another version replaces one": ({"tool": package(dependencies={"b": "1.0.0"}), "b": package("2.0.0")},
                                     {"dependencies": {"tool": "1.0.0"}, "overrides": {"b": "2.0.0"}}, [], None, False),
    "a package under another name": ({"tool": package(lock={"name": "other"}, name="other")}, {"dependencies": {"tool": "npm:other@1.0.0"}}, [], None, False),
    "a package that brings others": ({"tool": package(files={"node_modules/b/package.json": b'{"name": "b", "version": "1.0.0"}'}, dependencies={"b": "1.0.0"},
                                      bundleDependencies=["b"]), "tool/node_modules/b": package(lock={"inBundle": True, "resolved": None, "integrity": None})},
                                     {}, [], None, False),
    "the project does something": (PLAIN, {"scripts": {"postinstall": "node -e \"%s\"" % SPOIL}}, ["--ignore-scripts"], None, False),
    "the project does something for new packages": (PLAIN, {"scripts": {"dependencies": "node -e \"%s\"" % SPOIL}}, ["--ignore-scripts"], None, False),
    "the project has to be built": (PLAIN, {}, [], put("binding.gyp", "{}"), False),
    "only another program may install": (PLAIN, {}, [], edit("package.json", devEngines={"packageManager": {"name": "yarn"}}), False),
    "part of a larger project": (PLAIN, {}, [], put("../package.json", '{"name": "all", "workspaces": ["app"]}'), False),
    "package.json asks for more since": (PLAIN, {}, [], edit("package.json", dependencies={"tool": "1.0.0", "more": "1.0.0"}), False),
    "package.json asks for another version since": (PLAIN, {}, [], edit("package.json", dependencies={"tool": "^2.0.0"}), False),
    "a package asks for a version that is not there": ({"tool": package(dependencies={"b": "^1.0.0"}), "b": package()}, {}, [],
                                                       both("node_modules/tool", dependencies={"b": "^2.0.0"}), False),
    "a package needs one that nobody has": ({"tool": package(), "b": package()}, {}, [], both("node_modules/tool", dependencies={"c": "1.0.0"}), False),
    "a mark that is not so": (PLAIN, {}, [], both("node_modules/tool", dev=True), False),
    "a program nobody has": (PLAIN, {}, [], both("node_modules/tool", bin={"cli": "none.js"}), False),
    "one name for two programs": ({"cli": CLI, "other": package(files={"x.js": UNIX}, bin={"cli": "x.js"})}, {}, [], None, False),
    "a fingerprint that is not so": (PLAIN, {}, [], both("node_modules/tool", integrity="sha512-" + "A" * 86 + "=="), False),
    "letters from other alphabets": ({"tool": package(files={"caf\u00e9.js": b"1\n", "cafe\u0301 2.js": b"2\n", "\u0416\u0434/\U0001f600 #1 & 100%.md": b"3\n",
                                                              "[...slug] (old).tsx": b""})}, {}, [], None, True),
    "one letter written in two ways": ({"tool": package(files={"caf\u00e9.js": b"1\n", "cafe\u0301.js": b"2\n"})}, {}, [], None, False),
    "one name in capitals too": ({"tool": package(files={"readme": b"1\n", "README": b"2\n"})}, {}, [], None, False),
    "a name with a line end": ({"tool": package(files={"a\nb.js": b"1\n"})}, {}, [], None, False),
    "a name with a backslash": ({"tool": package(files={"a\\b.js": b"1\n"})}, {}, [], None, False),
    "a new name for the project": (PLAIN, {}, [], edit("package.json", name="other"), False),
    "the lock file of another tool": (PLAIN, {}, [], put("yarn.lock", ""), False),
    "a file of one's own": (PLAIN, {}, [], put("node_modules/tool/note.js", "mine"), False)}


def is_tried():
    program = shutil.which("npm")
    if not program:
        return False
    version = subprocess.run([program, "--version"], capture_output=True, text=True, timeout=LONG).stdout.strip()
    return bool(npm.TRIED.fullmatch(version))


@unittest.skipUnless(meta.MAC and is_tried(), "Ariadne says what npm can make again only on a Mac, with a version of npm that it knows")
class RealNpm(Real):
    PARTS, part = 4, 0      # npm takes a second or more for each step, so the projects are shared out

    def call(self, app, *args):
        env = {"PATH": os.environ["PATH"], "HOME": str(self.tmp)}
        return subprocess.run(["npm", *args, "--offline", "--no-audit", "--no-fund"], cwd=app, env=env, capture_output=True, text=True, timeout=LONG)

    def project(self, packages, asked):
        """The project, its lock file and the cache, before anything is installed."""
        app = self.tmp / "app"
        app.mkdir()
        with patch.dict(os.environ, npm_config_cache=str(self.tmp / ".npm")):
            listed = {}
            for place, (version, files, more, own) in packages.items():
                name = place.rpartition("node_modules/")[2]
                raw = {"package.json": json.dumps({"name": name, "version": version, **own}).encode(), **files}
                lock = {n: own[n] for n in ("dependencies", "peerDependencies", "peerDependenciesMeta", "optionalDependencies", "bundleDependencies",
                                            "os", "cpu", "engines", "license", "funding") if n in own}
                lock.update(more)
                if "bin" in own:
                    lock["bin"] = own["bin"] if isinstance(own["bin"], dict) else {name.rpartition("/")[2]: own["bin"]}
                what = {"version": version, "resolved": run.address(place, version), "integrity": run.keep(archive(raw)), **lock}
                listed["node_modules/" + place] = {k: v for k, v in what.items() if v is not None}
        wanted = {"name": "app", "version": "1.0.0", "dependencies": {n: packages[n][0] for n in packages if "node_modules" not in n}, **asked}
        (app / "package.json").write_bytes(run.in_npms_way(wanted))
        (app / "package-lock.json").write_bytes(run.in_npms_way({**run.LISTS, "packages": {"": wanted, **listed}}))
        return app

    def test_npm(self):
        for name, (packages, asked, how, since, found) in list(NPM.items())[self.part::self.PARTS]:
            with self.subTest(name):
                self.clear()
                self.tmp.mkdir()
                app = self.project(packages, asked)
                done = self.call(app, "install", "--package-lock-only", *[h for h in how if h[0] == "-"],
                    "--ignore-scripts")     # npm writes the lock file its way
                self.assertEqual(done.returncode, 0, done.stderr)
                done = self.call(app, *(how if how[:1] == ["install"] else ["ci", *how]))
                self.assertEqual(done.returncode, 0, done.stderr)
                if since:
                    since(app)
                self.compare(app / "node_modules", [lambda: self.call(app, "ci")], found)


class RealNpm1(RealNpm):
    part = 1


class RealNpm2(RealNpm):
    part = 2


class RealNpm3(RealNpm):
    part = 3


def archive(files):
    """A pair of bytes and a name is a link, and None a folder."""
    import tarfile
    return tar(*(("package/" + name, raw if isinstance(raw, bytes) else (tarfile.SYMTYPE, raw[1]) if raw else (tarfile.DIRTYPE, ""))
                 for name, raw in files.items()))


# ---------------------------------------------------------------- zip

def entry(name, mode=0o644, system=3, **more):
    info = zipfile.ZipInfo(name)
    info.create_system = system
    info.external_attr = ((stat.S_IFDIR if name.endswith("/") else stat.S_IFREG) | mode) << 16 if system == 3 else 0
    for key, value in more.items():
        setattr(info, key, value)
    return info


def by_hand(*infos, **how):
    def do(root, target):
        with warnings.catch_warnings(), zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
            warnings.simplefilter("ignore")
            for info in infos:
                if info.filename.endswith("/"):
                    z.writestr(info, b"")
                else:
                    with z.open(info, "w", **how) as f:
                        f.write(b"text of " + info.filename.rpartition("/")[2].lower().encode())
    return do


def command(*args):
    return lambda root, target: subprocess.run([a.format(target=target) for a in args], cwd=root.parent, check=True, capture_output=True, timeout=LONG)


def old_names(root, target):
    """Names as DOS wrote them, without a word about it."""
    by_hand(entry("trip/", 0o755), entry("trip/caf_.txt"))(root, target)
    target.write_bytes(target.read_bytes().replace(b"caf_.txt", b"caf\x82.txt"))


def by_python(root, target):
    shutil.make_archive(str(target)[:-4], "zip", root.parent, root.name)


USUAL = {"a.jpg": 0o644, "days/one.txt": 0o644, "run.sh": 0o755}
ZIPS = {"zip": command("/usr/bin/zip", "-qr", "{target}", "trip"), "zip without extras": command("/usr/bin/zip", "-qrX", "{target}", "trip"),
        "zip, only stored": command("/usr/bin/zip", "-qr0", "{target}", "trip"), "the Finder": command(
            "/usr/bin/ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", "trip", "{target}"),
        "ditto": command("/usr/bin/ditto", "-c", "-k", "--keepParent", "trip", "{target}"), "Python": by_python}
# files with their permissions, what packs them, whether it is found
ZIP = {
    **{"usual files, by " + name: (USUAL, how, None if name == "ditto" else True) for name, how in ZIPS.items()},
    **{"a folder closed to others, by " + name: ({"a.txt": 0o600, "": 0o700}, how, None if name == "ditto" else True) for name, how in ZIPS.items()},
    **{"an accent, by " + name: ({"caf\u00e9.txt": 0o644, "\U0001f600/a.txt": 0o644}, how, None) for name, how in ZIPS.items()},
    **{"a semicolon, by " + name: ({"a;1": 0o644}, how, False) for name, how in ZIPS.items()},
    # ditto takes ._a for notes on a and leaves it out. Where macOS has put a note of its own on a, ditto packs that one instead, under the same name
    **{"a name with ._, by " + name: ({"a": 0o644, "._a": 0o644}, how, {"the Finder": True, "ditto": None}.get(name, False)) for name, how in ZIPS.items()},
    "only files": ({}, by_hand(entry("trip/a"), entry("trip/b/c")), True), "from Windows": ({}, by_hand(entry("trip/a", system=0, external_attr=0x20)), True),
    "a name in UTF-8": ({}, by_hand(entry("trip/caf\u00e9")), True), "a name as DOS wrote it": ({}, old_names, False),
    "accents, from Windows": ({}, by_hand(entry("trip/caf\u00e9", system=0, external_attr=0x20)), False),
    "a narrow space in a name": ({}, by_hand(entry("trip/a\u202fb")), True),
    "without a kind": ({}, by_hand(entry("trip/a", external_attr=0o755 << 16)), False),
    "in the long form": ({}, by_hand(entry("trip/a"), force_zip64=True), False),
    "the folder at the end": ({}, by_hand(entry("trip/a"), entry("trip/", 0o700)), False),
    "a day that never was": ({}, by_hand(entry("trip/a", date_time=(1980, 0, 0, 0, 0, 0))), False),
    "one name twice": ({}, by_hand(entry("trip/a"), entry("trip/a", 0o600)), False),
    "one name twice, in capitals": ({}, by_hand(entry("trip/a"), entry("trip/A", 0o600)), False),
    "all signs of a keyboard": ({}, by_hand(*(entry("trip/%d%sx" % (n, c)) for n, c in enumerate(map(chr, range(32, 127))) if c not in "/;\\")), True)}


@unittest.skipUnless(meta.MAC, "ditto is part of macOS")
class RealZip(Real):
    def test_zip(self):
        """Unpacked by either program, with a folder that the other one made. With a secret word there is no verdict, see test_ziphead."""
        for name, (files, how, found) in ZIP.items():
            for maker in ("ditto", "unzip"):
                with self.subTest(name + ", unpacked by " + maker):
                    self.clear()
                    root, target = self.tmp / "trip", self.tmp / "trip.zip"
                    root.mkdir(parents=True)
                    for file, mode in files.items():
                        (root / file).parent.mkdir(exist_ok=True)
                        if file:
                            (root / file).write_bytes(b"text of " + os.fsencode(file))
                        (root / file).chmod(mode)
                    how(root, target)
                    root.rename(self.tmp / "before")
                    ways = {"ditto": ["/usr/bin/ditto", "-x", "-k", str(target), str(self.tmp)], "unzip": ["/usr/bin/unzip", "-qn", str(target), "-d",
                        str(self.tmp)]}

                    def by(way):
                        return lambda: subprocess.run(ways[way], capture_output=True, stdin=subprocess.DEVNULL, timeout=LONG)
                    by(maker)()
                    if not root.exists():
                        self.assertFalse(found)
                        continue
                    marked = all((i.flag_bits & 0x800 or i.filename.isascii()) and "/._" not in (i.filename if not i.filename.startswith("__MACOSX") else "")
                                 for i in zipfile.ZipFile(target).infolist())     # ditto packs the notes of macOS beside the files, when there are any
                    self.compare(root, [by("ditto"), by("unzip")], marked if found is None else found)

    def test_a_file_that_ditto_left_out(self):
        """The folder as it was packed still has it, so it does not come back. What comes out of the zip does."""
        root = self.tmp / "trip"
        by_hand(entry("trip/", 0o755), entry("trip/a"))(root, self.tmp / "trip.zip")
        subprocess.run(["/usr/bin/ditto", "-x", "-k", str(self.tmp / "trip.zip"), str(self.tmp)], check=True, timeout=LONG)
        self.assertTrue(facts.describe(root)["again"])
        (root / "._a").write_text("mine")
        self.assertEqual(facts.describe(root)["again"], "")


if __name__ == "__main__":
    unittest.main()
