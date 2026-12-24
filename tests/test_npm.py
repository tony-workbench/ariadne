"""node_modules can come back only when every file in it is in an archive with the hash from the lock file.

The archives lie in a made-up cache, never in the one of this computer."""

import base64
import contextlib
import gzip
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bench"))
import run  # noqa: E402

from ariadne import facts, lock, meta, npm, trial  # noqa: E402
from ariadne.common import AriadneError, Work, working  # noqa: E402

BUD = b"\0\0\0\1Bud1" + b"\0" * 100      # how the Finder begins its own file
TOOL = b"#!/usr/bin/env node\r\nrun()\r\n"
UNIX = b"#!/usr/bin/env node\nrun()\r\n"


def tar(*items):
    """Items are a name with bytes, or with the kind of entry and where it leads."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as t:
        for name, what in items:
            item = tarfile.TarInfo(name)
            if isinstance(what, bytes):
                item.size = len(what)
                t.addfile(item, io.BytesIO(what))
            else:
                item.type, item.linkname = what
                t.addfile(item)
    return out.getvalue()


SELF = ("package/package.json", b'{"name": "left", "version": "1.0.0"}')


class Npm(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ariadne-npm-"))
        self.addCleanup(shutil.rmtree, self.tmp)
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        run.surroundings(self.tmp)
        # Here the written rule alone has to say no. The trial after it, by the tool itself, is in test_trial.
        after = patch.object(trial, "holds", return_value=True)
        after.start()
        self.addCleanup(after.stop)

    def install(self, archives, disk, links=(), **fields):
        """Lists the archives, puts them into the cache, and writes what is on disk by hand."""
        root = Path(tempfile.mkdtemp(dir=self.tmp)) / "node_modules"
        listed = {"node_modules/" + place: {"version": "1.0.0", "resolved": run.address(place, "1.0.0"), "integrity": run.keep(raw)}
                  for place, raw in archives.items()}
        for place, more in fields.items():
            listed.setdefault("node_modules/" + place, {"version": "1.0.0"}).update(more)
        for name, raw in disk.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_bytes(raw)
        for name, to in links:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            os.symlink(to, root / name)
        app = run.asked_for(listed)
        (root.parent / "package.json").write_bytes(run.in_npms_way(app))
        self.lists(root, listed, {"": app, **listed})
        return root

    def lists(self, root, inside, outside=None, **more):
        (root / ".package-lock.json").write_bytes(run.in_npms_way({**run.LISTS, "packages": inside, **more}))
        if outside:
            (root.parent / "package-lock.json").write_bytes(run.in_npms_way({**run.LISTS, "packages": outside}))

    def whole(self):
        """One of everything that npm does."""
        tool = b'{"name": "tool", "version": "1.0.0", "bin": {"tool": "bin/tool.js"}, "dependencies": {"own": "1.0.0"}}'
        some, own = b'{"name": "@some/lib", "version": "1.0.0", "bin": "./cli.js"}', b'{"name": "own", "version": "1.0.0", "bin": {"own": "index.js"}}'
        root = self.install({
            "tool": tar(("package/package.json", tool), ("package/bin/tool.js", UNIX), ("package/lib/windows.js", TOOL),
                        ("package/empty", (tarfile.DIRTYPE, "")), ("package/link.js", (tarfile.SYMTYPE, "bin/tool.js")),
                        ("package/.gitignore", b"out"), ("package/" + "deep/" * 30 + "a.js", b"deep"),
                        ("package/.DS_Store", b"theirs")),
            "tool/node_modules/own": tar(("own/index.js", b"new"), ("own/package.json", own)),
            "@some/lib": tar(("lib/package.json", some), ("lib/.npmignore", b"npm"), ("lib/.gitignore", b"git"), ("lib/a/.npmignore", b"npm"),
                             ("lib/a/.gitignore", b"git"), ("lib/cli.js", UNIX)),
        }, {
            "tool/package.json": tool, "tool/bin/tool.js": UNIX, "tool/lib/windows.js": TOOL, "tool/.npmignore": b"out",
            "tool/" + "deep/" * 30 + "a.js": b"deep", "tool/.DS_Store": BUD, ".DS_Store": BUD,
            "tool/node_modules/own/index.js": b"new", "tool/node_modules/own/package.json": own,
            "@some/lib/package.json": some, "@some/lib/.npmignore": b"npm", "@some/lib/a/.npmignore": b"npm", "@some/lib/cli.js": UNIX,
        }, [(".bin/tool", "../tool/bin/tool.js"), (".bin/lib", "../@some/lib/cli.js"), ("tool/node_modules/.bin/own", "../own/index.js")],
            **{"tool": {"bin": {"tool": "bin/tool.js"}}, "@some/lib": {"bin": {"lib": "./cli.js"}}, "tool/node_modules/own": {"bin": {"own": "index.js"}}})
        (root / "tool/empty").mkdir()
        for program in ("tool/bin/tool.js", "@some/lib/cli.js", "tool/node_modules/own/index.js"):
            (root / program).chmod(0o755)
        return root

    def said(self, root):
        row = facts.describe(root)
        return row["again"] or row["why"]

    def test_everything_npm_does_itself(self):
        self.assertIn("npm made all of it again", self.said(self.whole()))

    def test_anything_else_ends_it(self):
        def write(name, raw=b"x", like="tool/package.json"):
            def do(root):
                st = (root / like).stat()
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_bytes(raw)
                os.utime(root / name, ns=(st.st_atime_ns, st.st_mtime_ns))
            return do

        def link(name, to):
            def do(root):
                if os.path.lexists(root / name):
                    (root / name).unlink()
                os.symlink(to, root / name)
            return do

        def list_with(change):
            """In both lists, so that they still say the same."""
            def do(root):
                for file in (root / ".package-lock.json", root.parent / "package-lock.json"):
                    data = json.loads(file.read_text())
                    change(data)
                    file.write_bytes(run.in_npms_way(data))
            return do

        def both(first, second):
            def do(root):
                first(root)
                second(root)
            return do
        package = lambda data: data["packages"]["node_modules/tool"]
        for n, change in enumerate((
                write("tool/more.js"), write("tool/lib/LICENSE"), write("tool/deep/deep/more.js"), write("more.js"), write("@some/more.js"), write(".bin/more"),
                write("tool/bin/tool.js", TOOL), lambda root: (root / ".bin/tool").unlink(), lambda root: (root / "tool/node_modules/.bin/own").unlink(),
                list_with(lambda data: data["packages"]["node_modules/@some/lib"].update(bin={"lib": "./cli.js", "tool": "cli.js"})),
                write("tool/node_modules/more.js"), write("tool/node_modules/own/more.js"), write("@some/lib/.gitignore", b"git"), write("tool/link.js", TOOL),
                write("tool/package.json", b"[]"), write("tool/lib/windows.js", UNIX), write("tool/bin/tool.js", UNIX[:-1] + b" "),
                write("tool/node_modules/inner/index.js"),
                write("tool/bin/tool.js", b"#!/usr/bin/env dash\nrun()\r\n"), write("tool/node_modules/own/index.js", b"old"),
                write("@some/lib/.npmignore", b"git"),
                lambda root: (root / "tool/package.json").unlink(), lambda root: (root / "mine").mkdir(), lambda root: (root / "tool/lib/mine").mkdir(),
                lambda root: (root / "tool/.bin").mkdir(), lambda root: os.mkfifo(root / "tool/pipe"),
                link("tool/package.json", "bin/tool.js"), link("tool/link.js", "bin/tool.js"), link("mine", "tool"),
                link(".bin/tool", "../tool/lib/windows.js"), link(".bin/mine", "../tool/bin/tool.js"), link(".bin/lib", str(self.tmp)),
                link("tool/node_modules/.bin/tool", "../../bin/tool.js"),
                list_with(lambda data: data.update(note="mine")), list_with(lambda data: package(data).update(note="mine")),
                list_with(lambda data: package(data).update(bin={"tool": "bin/none.js"})),
                both(link(".bin/lib", "../@some/lib/none.js"),
                     list_with(lambda data: data["packages"]["node_modules/@some/lib"].update(bin={"lib": "none.js"}))),
                list_with(lambda data: package(data).update(bin=["tool"])),
                list_with(lambda data: package(data).update(bin={"tool": 1})), list_with(lambda data: package(data).update(integrity=1)),
                list_with(lambda data: package(data).update(link=True)),
                list_with(lambda data: package(data).update(integrity="sha1-" + base64.b64encode(b"x" * 20).decode())),
                list_with(lambda data: package(data).update(integrity=package(data)["integrity"] + " " + package(data)["integrity"])),
                list_with(lambda data: package(data).update(integrity="sha512-AAAA")), list_with(lambda data: data["packages"].update({"packages/mine": {}})))):
            root = self.whole()
            change(root)
            self.assertEqual(self.said(root), "", n)

    def test_permissions_npm_does_not_give(self):
        self.assertNotEqual(self.said(self.whole()), "")
        for name, mode in (("", 0o700), ("tool", 0o775), ("tool/empty", 0o700), ("tool/node_modules", 0o700), (".bin", 0o700), (".package-lock.json", 0o600),
                           ("tool/package.json", 0o755), ("tool/package.json", 0o444), ("tool/bin/tool.js", 0o644), ("tool/lib/windows.js", 0o4644)):
            root = self.whole()
            (root / name).chmod(mode)
            self.assertEqual(self.said(root), "", (name, mode))
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w:gz") as t:       # a file that is a program in the archive stays one
            item = tarfile.TarInfo("package/index.js")
            item.size, item.mode = 4, 0o750
            t.addfile(item, io.BytesIO(b"left"))
            item = tarfile.TarInfo(SELF[0])
            item.size = len(SELF[1])
            t.addfile(item, io.BytesIO(SELF[1]))
        root = self.one(raw.getvalue())
        self.assertEqual(self.said(root), "")
        (root / "left/index.js").chmod(0o754)
        self.assertNotEqual(self.said(root), "")

    def test_what_the_lists_may_say(self):
        """Lists that agree in everything, with one thing in them that npm may not be able to make again, or not here."""
        def lists(change=lambda packages, app: None):
            app = {"name": "app", "version": "1.0.0", "dependencies": {"a": "^1.0.0"}, "devDependencies": {"d": "~1.0"}}
            packages = {n: {"version": "1.2.0" if n != "node_modules/d" else "1.0.3"} for n in ("node_modules/a", "node_modules/b", "node_modules/d",
                "node_modules/p")}
            packages["node_modules/a"].update(dependencies={"b": ">=1.0.0 <2"}, peerDependencies={"p": "1.x || ^2.0.0", "q": "*"},
                                              peerDependenciesMeta={"q": {"optional": True}}, bin={"a": "x.js"})
            packages["node_modules/p"]["peer"] = packages["node_modules/d"]["dev"] = True
            for n, one in packages.items():
                one.update(resolved=run.address(n[13:], one["version"]), integrity="sha512-x")
            change(packages, app)
            top = {k: v for k, v in app.items() if k in ("name", "version", "dependencies", "devDependencies", "optionalDependencies")}
            inside = lock.as_npm_writes({**run.LISTS, "packages": packages})
            return lock.packages_of((lock.written(inside), inside), {**run.LISTS, "packages": {"": top, **inside["packages"]}}, app)
        self.assertEqual(len(lists()), 4)

        def one(place="a", **what):
            return lambda packages, app: packages["node_modules/" + place].update(what)

        def top(**what):
            return lambda packages, app: app.update(what)
        for n, change in enumerate((
                one(peerDependencies={"p": "^2.0.0"}), one(peerDependencies={"p": "1", "r": "1"}), one(peerDependencies={"p": "latest"}),
                one(peerDependencies={"p": "1", "b": "^3.0.0"}, peerDependenciesMeta={"b": {"optional": True}}), one("p", peer=None), one("b", peer=True),
                one("d", dev=None), one("b", dev=True), one("a", dev=True), one("b", version="2.0.0"), one("b", version="1.2.0-beta.1"), one("b",
                version="1.2"),
                *(one(**{k: v}) for k, v in (("os", ["linux"]), ("os", ["darwin"]), ("cpu", ["x64"]), ("libc", ["musl"]), ("hasInstallScript", True),
                ("hasShrinkwrap", True),
                                              ("inBundle", True), ("optional", True), ("devOptional", True), ("link", True), ("name", "other"),
                                              ("workspaces", ["x"]),
                                              ("optionalDependencies", {"b": "1"}), ("bundleDependencies", ["b"]), ("extraneous", True), ("ideallyInert", True),
                                              ("resolved", "git+ssh://git@example.org/a.git"), ("resolved", run.address("a", "1.2.1")), ("bin", {"a": 1}))),
                *(one(dependencies={"b": wish}) for wish in ("npm:b@1.2.0", "file:../b", "latest", "1.1.x", "1.0.0 - 2.0.0", ">1.2.0", "<1.2.0", "^0.1.0",
                "~1.1.0", "^1.2.0-beta")),
                *(top(**{k: v}) for k, v in (("overrides", {"b": "1.2.0"}), ("workspaces", ["packages/*"]), ("optionalDependencies", {"b": "1.2.0"}),
                                             ("peerDependencies", {"b": "1.2.0"}), ("bundleDependencies", ["a"]), ("devEngines", {}), ("os", ["linux"]),
                                             ("resolutions", {}),
                                             ("name", "other"), ("version", "2.0.0"), ("devDependencies", {"d": "1", "a": "1"}), ("dependencies",
                                             {"a": "^1.0.0", "e": "1"}))),
                *(top(scripts={name: "true"}) for name in ("preinstall", "install", "postinstall", "prepublish", "preprepare", "prepare", "postprepare",
                "dependencies",
                                                           "predependencies", "postdependencies")))):
            with contextlib.suppress(ValueError):       # no verdict either
                self.assertEqual(lists(change), {}, n)
        for text in ("1.2.0", "=1.2.0", "v1.2.0", "1", "1.2", "1.x", "^1.0.0", "~1.2", ">= 1.0", ">1.1", "<=1.2", "<2", "*", "", "0.1.0 || 1.2.0",
            "^1.0.0  <1.3"):
            self.assertEqual(lock.fits("1.2.0", text), text != "v1.2.0", text)
        for text in ("^0.2.0", "~0.1.3", "0.2", ">0.1.2", "<0.1.2", "^0.0.2", "||x", "1.2.3.4", "0.x.2"):
            self.assertFalse(lock.fits("0.1.2", text), text)

    def one(self, raw, disk=b"left"):
        return self.install({"left": raw}, {"left/index.js": disk, "left/package.json": SELF[1]})

    def test_the_archive_itself_is_hashed(self):
        good, other = tar(("package/index.js", b"left"), SELF), tar(("package/index.js", b"mine"))
        self.assertNotEqual(self.said(self.one(good)), "")
        for root, stored in ((self.one(good, b"mine"), other), (self.one(good), good + b"x"), (self.one(good), good[:-9]), (self.one(good), b"")):
            run.kept(good).write_bytes(stored)
            self.assertEqual(self.said(root), "")

    def test_only_an_ordinary_archive_on_this_disk_is_read(self):
        good = tar(("package/index.js", b"left"), SELF)
        root = self.one(good)
        kept = run.kept(good)
        with patch.object(meta, "in_cloud", lambda st: st.st_ino == kept.stat().st_ino):
            self.assertEqual(self.said(root), "")
        kept.rename(self.tmp / "elsewhere")
        os.symlink(self.tmp / "elsewhere", kept)
        self.assertEqual(self.said(root), "")
        kept.unlink()
        os.mkfifo(kept)
        self.assertEqual(self.said(root), "")

    def test_an_archive_that_climbs_out_or_holds_something_odd(self):
        (self.tmp / "outside.js").write_bytes(b"left")
        for name in ("package/../../../outside.js", "/package/index.js", "package/./index.js", "package//index.js", str(self.tmp / "outside.js"), "index.js"):
            self.assertEqual(self.said(self.one(tar((name, b"left")))), "", name)
            self.assertEqual(self.said(self.one(tar(("package/index.js", b"left"), SELF, (name, b"left")))), "", name)
        for kind in (tarfile.FIFOTYPE, tarfile.GNUTYPE_SPARSE):
            root = self.one(tar(("package/index.js", b"left"), SELF, ("package/odd", (kind, ""))))
            (root / "left/odd").touch()
            self.assertEqual(self.said(root), "", kind)

    def test_an_archive_that_would_fill_the_memory(self):
        """It is unpacked no further than the folder is large."""
        bomb = gzip.compress(gzip.decompress(tar(("package/index.js", b"left"), SELF))[:1024] + tar_head("package/.DS_Store",
            300_000_000) + b"\0" * 300_000_000)
        read = []
        real = npm._Limited.read

        def counted(limited, size):
            read.append(size)
            return real(limited, size)
        root = self.one(bomb)
        (root / "left/.DS_Store").write_bytes(BUD)       # is there, and is not compared
        with patch.object(npm._Limited, "read", counted):
            self.assertEqual(self.said(root), "")
        self.assertLess(sum(read), 5_000_000)
        with patch.object(npm, "gzip", None):       # and one larger than the folder is not opened
            self.assertEqual(self.said(self.one(os.urandom(2_000_000))), "")

    def test_an_archive_that_is_gone(self):
        root = self.whole()
        for path in (self.tmp / "npm").rglob("*"):
            if path.is_file():
                path.unlink()
                break
        self.assertEqual(facts.describe(root)["why"],
                         "Ariadne cannot tell whether npm would bring all of it back: npm no longer keeps its download of one package on this Mac.")
        shutil.rmtree(self.tmp / "npm")
        self.assertIn("its downloads of 3 packages", facts.describe(root)["why"])
        self.assertEqual(facts.describe(root)["again"], "")
        self.assertEqual(facts.describe(root.parent, [facts.MOST_READ])["deeper"], [])
        left = [facts.MOST_READ]
        facts.describe(root.parent, left)
        self.assertEqual(left, [facts.MOST_READ])       # nothing was read, so others below still get their turn

    def test_where_the_cache_is(self):
        good = tar(("package/index.js", b"left"), SELF)
        root = self.one(good)
        home = self.tmp / "home"
        home.mkdir()
        (self.tmp / "npm").rename(home / ".npm")
        self.assertIn("cannot tell", self.said(root))
        with patch.dict(os.environ, {"HOME": str(home)}):
            del os.environ["npm_config_cache"]
            self.assertIn("made all of it again", self.said(root))

    def test_a_list_does_not_read_without_a_limit(self):
        root = self.one(tar(("package/index.js", b"left"), SELF))
        size = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
        for left, found in ((size, 1), (size - 1, 0)):
            self.assertEqual(len(facts.describe(root.parent, [left])["deeper"]), found)

    def test_stop(self):
        root, work = self.one(tar(("package/index.js", b"left"), SELF)), Work()
        real = npm._Hashed.read

        def stopping(hashed, size=-1):
            work.stopped = True
            return real(hashed, size)
        with patch.object(npm._Hashed, "read", stopping), patch.object(npm, "same", return_value=True), working(work), \
                self.assertRaises(AriadneError) as stopped:
            facts.describe(root)
        self.assertEqual(stopped.exception.code, "cancelled")


def tar_head(name, size):
    item = tarfile.TarInfo(name)
    item.size = size
    return item.tobuf()


if __name__ == "__main__":
    unittest.main()
