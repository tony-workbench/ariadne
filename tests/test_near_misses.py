"""Folders that look as if they could come back and could not, one for each part that a folder consists of.

The parts are those of the table in docs/decisions.md. In each case a single thing is changed in a folder that can come back."""

import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import unicodedata
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bench"))
import run  # noqa: E402

from ariadne import appledouble, facts, lock, meta, trial  # noqa: E402
from tests.test_npm import UNIX, tar  # noqa: E402

HOME = os.path.dirname(facts.__file__)


# ---------------------------------------------------------------- one change each

def write(name, raw=b"mine"):
    def do(root):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(raw)
    return do


def edit(name, change):
    """The size may stay the same, and the date does."""
    def do(root):
        old = (root / name).stat()
        raw = (root / name).read_bytes()
        assert change(raw) != raw
        (root / name).write_bytes(change(raw))
        os.utime(root / name, ns=(old.st_atime_ns, old.st_mtime_ns))
    return do


def move(name, to):
    def do(root):
        (root / to).parent.mkdir(parents=True, exist_ok=True)
        os.rename(root / name, root / to)
    return do


def link(name, to):
    def do(root):
        if os.path.lexists(root / name):
            (root / name).unlink()
        os.symlink(to, root / name)
    return do


def folder(name):
    return lambda root: (root / name).mkdir(parents=True)


def mode(name, bits):
    return lambda root: (root / name).chmod(bits)


def remove(name):
    return lambda root: (root / name).unlink()


def pipe(name):
    return lambda root: os.mkfifo(root / name)


def second(name, to):
    return lambda root: os.link(root / name, root / to)


def mark(name):
    return lambda root: meta._set_xattr(str(root / name), "com.example.mine" if meta.MAC else "user.mine", b"mine")


def inside_a_file(name):
    """The file becomes a folder of its name that holds it."""
    def do(root):
        raw = (root / name).read_bytes()
        (root / name).unlink()
        write(name + "/" + os.path.basename(name), raw)(root)
    return do


def flip(at):
    return lambda raw: raw[:at % len(raw)] + bytes([raw[at] ^ 1]) + raw[at % len(raw) + 1:]


def anywhere(file):
    """In every kind of folder, with a file that is in it."""
    return {
        "a text file more": write("letter.txt"), "a hidden file more": write(".letter"), "an empty file more": write("letter", b""),
        "a file with a space for a name": write(" "), "a file as Windows leaves it": write("Thumbs.db"),
        "what a copy on a stick leaves": write("._" + os.path.basename(file)),
        "a picture for the folder": write("Icon\r", b""), "text under the Finder's name": write(".DS_Store", b"Bud1 mine"),
        "text in .localized": write(".localized"), "an empty folder more": folder("empty"), "an empty hidden folder": folder(".empty"),
        "empty folders in empty folders": folder("one/two/three"), "a pipe": pipe("pipe"), "a link that leads nowhere": link("later", "nowhere"),
        "a link to a file in it": link("shortcut", file), "a second name for a file": second(file, "second name"),
        "a file nobody else may read": mode(file, 0o600),
        "a file made a program": mode(file, 0o755), "a file that cannot be written": mode(file, 0o444), "a folder closed to others": mode("", 0o700),
        "a note hung on a file": mark(file), "a note hung on the folder": mark(""), "a file cut short": edit(file, lambda raw: raw[:-1]),
        "an empty line more": edit(file, lambda raw: raw + b"\n"), "a zero more": edit(file, lambda raw: raw + b"\0"),
        "a file emptied": edit(file, lambda raw: b""),
        "a file twice in itself": edit(file, lambda raw: raw + raw), "one bit in the first byte": edit(file, flip(0)),
        "one bit in the last byte": edit(file, flip(-1)),
        "a file turned into a folder": inside_a_file(file), "a file with another ending": move(file, file + ".old"),
        "a file moved into a folder": move(file, "old/file")}


def pack(files, method=zipfile.ZIP_DEFLATED, folders=("photos/", "photos/trip/"), top="photos/", bits=0o644, system=3, side=None):
    def do(root):
        with zipfile.ZipFile(root.parent / "photos.zip", "w", method) as z:
            for name in folders:
                info = zipfile.ZipInfo(name)
                info.external_attr = 0o40755 << 16
                z.writestr(info, b"")
            for name in files:
                info = zipfile.ZipInfo(top + name)
                info.external_attr, info.compress_type = (0o100000 | bits) << 16, method
                info.create_system = system
                z.writestr(info, (root / name).read_bytes())
            for name, raw in (side or {}).items():
                info = zipfile.ZipInfo(name)
                info.external_attr = 0o100644 << 16
                z.writestr(info, raw)
    return do


def side(name, **what):
    """A zip as macOS makes it, with something that hangs on one of its files."""
    return pack(ALL, side={name: appledouble.pack({"com.apple." + k: v for k, v in what.items()})})


def swap(root):
    a, b = (root / "a.jpg").read_bytes(), (root / "trip/b.jpg").read_bytes()
    write("a.jpg", b)(root)
    write("trip/b.jpg", a)(root)


def twice(root):
    with zipfile.ZipFile(root.parent / "photos.zip", "a") as z:
        z.writestr("photos/A.JPG", b"another")


ALL = ["a.jpg", "trip/b.jpg", "caf\u00e9.txt"]
ZIP = {
    "a photo renamed in capitals": move("a.jpg", "a.JPG"), "a folder renamed in capitals": move("trip", "Trip"),
    "a folder with another name": move("trip", "trip 2024"),
    "an accent written in another way": lambda root: (remove("caf\u00e9.txt")(root), write(unicodedata.normalize("NFD", "caf\u00e9.txt"), b"menu")(root)),
    "two photos that changed places": swap, "a copy of a photo": lambda root: shutil.copy2(root / "a.jpg", root / "a copy.jpg"),
    "one bit in the middle of a photo": edit("trip/b.jpg", flip(1500)), "a photo of the same size": edit("trip/b.jpg", lambda raw: b"x" * len(raw)),
    "an empty folder further down": folder("trip/later"),
    "an empty folder named like a file in the zip": lambda root: (remove("a.jpg")(root), folder("a.jpg")(root)),
    "a folder that is a link to one elsewhere": lambda root: (move("trip", "../elsewhere")(root), link("trip", "../elsewhere")(root)),
    "a photo that is a link to one elsewhere": lambda root: (move("a.jpg", "../a.jpg")(root), link("a.jpg", "../a.jpg")(root)),
    "a photo missing in the zip": pack(ALL[1:]), "a zip of a folder with another name": pack(ALL, folders=(), top="pictures/"),
    "a zip that calls every file a link": pack(ALL, bits=0o20000 | 0o755), "a zip packed in a way ditto cannot read": pack(ALL, zipfile.ZIP_BZIP2),
    "a zip whose files nobody may read": pack(ALL, bits=0), "a zip with two names for one place": twice,
    "a program made an ordinary file": pack(ALL, bits=0o755), "a file the group may no longer write to": pack(ALL, bits=0o664),
    "a file others may read since": pack(ALL, bits=0o600), "permissions from a system that has others": pack(ALL, bits=0o755, system=0),
    "a comment only the zip has": side("__MACOSX/photos/._a.jpg", comment=b"mine"),
    "a comment beside the file in the zip": side("photos/trip/._b.jpg", comment=b"mine"),
    "a comment on the folder, only in the zip": side("__MACOSX/._photos", comment=b"mine"),
    "a colour only the zip has": side("__MACOSX/photos/._trip", FinderInfo=b"\0" * 9 + b"\4" + b"\0" * 22),
    "a second part only the zip has": side("__MACOSX/photos/._a.jpg", ResourceFork=b"mine"),
    "a side file that is none": pack(ALL, side={"__MACOSX/photos/._a.jpg": b"mine"}),
    "a zip that ends too early": edit("../photos.zip", lambda raw: raw[:-30]),
    "a zip with something before it": edit("../photos.zip", lambda raw: b"#!/bin/sh\n" + raw),
    "a zip with something behind it": edit("../photos.zip", lambda raw: raw + b"mine"), "a zip that is damaged": edit("../photos.zip", flip(400)),
    "a zip with another name": move("../photos.zip", "../photos-1.zip"), "a zip inside the folder": move("../photos.zip", "photos.zip"),
    "a zip that is a link": lambda root: (move("../photos.zip", "../real.zip")(root), link("../photos.zip", "real.zip")(root)),
    "a zip that is an unpacked one": lambda root: (remove("../photos.zip")(root), folder("../photos.zip")(root)),
    "no zip": remove("../photos.zip"), "a deeper folder closed to others": mode("trip", 0o711), "a note hung on a deeper folder": mark("trip")}


def lists(change, first=lambda root: None, inside=True, outside=True, write=run.in_npms_way):
    def do(root):
        first(root)
        for file in [root / ".package-lock.json"] * inside + [root.parent / "package-lock.json"] * outside:
            data = json.loads(file.read_text())
            change(data)
            file.write_bytes(write(data))
    return do


def as_it_is(data):
    return lock.written(data).encode()


def own(change, **where):
    return lists(lambda data: data["packages"]["node_modules/tool"].update(change), **where)


def turned(data):
    data["packages"] = dict(reversed(list(data["packages"].items())))


def without_needs(data):
    data["packages"]["node_modules/tool"].pop("dependencies")


LIST, LOCK = ".package-lock.json", "../package-lock.json"
NPM = {
    "a remark behind npm's list": edit(LIST, lambda raw: raw + b" "),
    "npm's list in one line": edit(LIST, lambda raw: json.dumps(json.loads(raw)).encode()),
    "a name twice in npm's list, the first one mine": edit(LIST, lambda raw: raw.replace(b'"version": "1.0.0"', b'"version": "mine", "version": "1.0.0"', 1)),
    "npm's list in another order": lists(turned, outside=False, write=as_it_is),
    "the lock file in another order": lists(turned, inside=False, write=as_it_is), "both in another order": lists(turned, write=as_it_is),
    "a package described in another order": lists(
        lambda data: data["packages"].update({"node_modules/tool": dict(sorted(data["packages"]["node_modules/tool"].items()))}),
        outside=False, write=as_it_is),
    "a licence only npm's list has": own({"license": "MIT"}, outside=False), "a licence only the lock file has": own({"license": "MIT"}, inside=False),
    "a warning written by hand": own({"deprecated": "mine"}, outside=False), "a price instead of a yes": own({"dev": 1}, outside=False),
    "another app": lists(lambda data: data.update(name="mine"), outside=False),
    "another version of the app": lists(lambda data: data.update(version="mine"), outside=False),
    "a list of the future": lists(lambda data: data.update(lockfileVersion=4)),
    "a list that asks for nothing": lists(lambda data: data.update(requires=False)),
    "a package from another place": own({"resolved": "https://npm.example.org/tool.tgz"}),
    "a package from this disk": own({"resolved": "file:../tool.tgz"}),
    "a package without a fingerprint": own({"integrity": None}),
    "a package that nothing asks for": lists(without_needs),
    "package.json asks for nothing": edit("../package.json", lambda raw: b'{"name": "app"}'), "package.json asks for another version": edit(
        "../package.json", lambda raw: raw.replace(b'"tool": "1.0.0"', b'"tool": "2.0.0"')),
    "package.json is empty": edit("../package.json", lambda raw: b"{}"), "no package.json": remove("../package.json"), "no lock file": remove(LOCK),
    "package.json replaces a package": edit("../package.json", lambda raw: raw.replace(b"{", b'{"overrides": {"inner": "2.0.0"},', 1)),
    "the project does something after installing": edit("../package.json", lambda raw: raw.replace(b"{", b'{"scripts": {"postinstall": "node own.js"},', 1)),
    "the project does something before installing": edit("../package.json", lambda raw: raw.replace(b"{", b'{"scripts": {"preinstall": "node own.js"},', 1)),
    "settings for npm beside it": write("../.npmrc", b"omit=dev\n"),
    "a lock file that goes first": lambda root: shutil.copy2(root / LOCK, root / "../npm-shrinkwrap.json"),
    "an empty folder in a package": folder("tool/later"), "an empty folder for a scope": folder("@mine"),
    "an empty folder for programs, where there are none": folder("inner/node_modules/.bin"),
    "a folder for a package that came with another": lists(
        lambda data: (data["packages"].update({"node_modules/tool/node_modules/mine": {"version": "1.0.0", "inBundle": True}}),
                      data["packages"]["node_modules/tool"]["dependencies"].update(mine="1.0.0")), folder("tool/node_modules/mine")),
    "a program that is a copy, not a link": lambda root: (remove(".bin/tool")(root), write(".bin/tool", UNIX)(root)),
    "a link with the whole path": lambda root: link(".bin/tool", str(root / "tool/bin.js"))(root),
    "a link with a detour": link(".bin/tool", "../tool/../tool/bin.js"),
    "a link to another file of the package": link(".bin/tool", "../tool/package.json"), "npm's list is a link": lambda root: (
        move(LIST, "../list.json")(root), link(LIST, "../list.json")(root)),
    "Windows line ends": edit("tool/README.md", lambda raw: raw.replace(b"\n", b"\r\n")),
    "a package.json put in order": edit("tool/package.json", lambda raw: raw.replace(b" ", b"")),
    "the archive's .gitignore under its old name": move("tool/.npmignore", "tool/.gitignore"),
    "something more in .npmignore": edit("tool/.npmignore", lambda raw: raw + b"mine\n"),
    "a README in capitals": move("tool/README.md", "tool/readme.MD"), "a tool's own store": write(".cache/tool/state.json"),
    "a package put in by hand": write("mine/index.js"),
    "a file missing": remove("tool/README.md"), "a program that may not be started": mode("tool/bin.js", 0o644),
    "a deeper folder closed to others": mode("tool", 0o700)}
if meta.MAC:     # Linux has no such notes on links
    NPM["a note hung on a link"] = mark(".bin/tool")
    NPM["a link closed to others"] = lambda root: os.lchmod(root / ".bin/tool", 0o700)


INNER, LIB = b'{"name": "inner", "version": "1.0.0"}', b'{"name": "@some/lib", "version": "1.0.0"}'


class NearMisses(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="ariadne-near-")))
        self.addCleanup(shutil.rmtree, self.tmp)
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        run.surroundings(self.tmp)
        # Here the written rule alone has to say no. The trial after it, by the tool itself, is in test_trial.
        for what, name, answer in ((trial, "holds", True), (meta, "open_files", [])):       # nor does any other program use these folders
            after = patch.object(what, name, return_value=answer)
            after.start()
            self.addCleanup(after.stop)

    def zipped(self, base):
        for name, raw in zip(ALL, (os.urandom(3000), os.urandom(3000), b"menu")):
            write("photos/" + name, raw)(base)
        pack(ALL)(base / "photos")
        return base / "photos"

    def npm(self, base):
        root = base / "node_modules"
        files = {"package.json": b'{"name": "tool", "version": "1.0.0", "bin": "./bin.js", "dependencies": {"inner": "1.0.0"}}',
            "README.md": b"# tool\nsoup\n", "bin.js": UNIX, ".npmignore": b"out\n"}
        archives = {"tool": tar(*(("package/" + name.replace(".npmignore", ".gitignore"), raw) for name, raw in files.items())),
                    "inner": tar(("package/index.js", b"inner"), ("package/package.json", INNER)),
                    "@some/lib": tar(("package/index.js", b"lib"), ("package/package.json", LIB), ("package/empty", (tarfile.DIRTYPE, "")))}
        listed = {"node_modules/" + name: {"version": "1.0.0", "resolved": run.address(name, "1.0.0"), "integrity": run.keep(raw)}
                  for name, raw in archives.items()}
        listed["node_modules/tool"]["bin"] = {"tool": "bin.js"}
        app = run.asked_for(listed)
        app["dependencies"].pop("inner")        # only tool needs it
        listed["node_modules/tool"]["dependencies"] = {"inner": "1.0.0"}
        for name, raw in {**{"tool/" + n: raw for n, raw in files.items()}, "inner/index.js": b"inner", "@some/lib/index.js": b"lib",
                          "inner/package.json": INNER, "@some/lib/package.json": LIB,
                          LIST: run.in_npms_way({**run.LISTS, "packages": listed}), LOCK: run.in_npms_way({**run.LISTS, "packages": {"": app, **listed}}),
                          "../package.json": run.in_npms_way(app)}.items():
            write(name, raw)(root)
        folder(".bin")(root)
        (root / "tool/bin.js").chmod(0o755)
        link(".bin/tool", "../tool/bin.js")(root)
        return root

    def test_each_ends_the_verdict(self):
        tried = 0
        for make, file, more in ((self.zipped, "a.jpg", ZIP), (self.npm, "tool/package.json", NPM)):
            for name, change in {**anywhere(file), **more}.items():
                with self.subTest(make.__name__ + ": " + name):
                    root = make(Path(tempfile.mkdtemp(dir=self.tmp)))
                    self.assertTrue(facts.describe(root)["again"].endswith(facts.LOST), "nothing was changed yet")
                    change(root)
                    self.assertEqual(facts.describe(root)["again"], "")
                    tried += 1
        self.assertGreaterEqual(tried, 150)

    def test_a_zip_with_permissions_of_its_own(self):
        """A program in it stays one, and one step away from what the zip says ends it. A zip that says nothing gives what a new file gets."""
        root = self.zipped(self.tmp)
        for name, bits in (("a.jpg", 0o755), ("trip/b.jpg", 0o600)):
            write(name)(root)
            (root / name).chmod(bits)
            pack(ALL, bits=bits)(root)
            for other in ALL:
                (root / other).chmod(bits)
            self.assertNotEqual(facts.describe(root)["again"], "")
            for change in (0o644, bits ^ 0o040, bits ^ 0o002):
                (root / name).chmod(change)
                self.assertEqual(facts.describe(root)["again"], "", "%s %o" % (name, change))
        for other in ALL:
            (root / other).chmod(0o644)
        with zipfile.ZipFile(root.parent / "photos.zip", "w") as z:
            for name in ALL:
                info = zipfile.ZipInfo("photos/" + name)
                info.create_system, info.external_attr = 0, 0x20
                z.writestr(info, (root / name).read_bytes())
        self.assertNotEqual(facts.describe(root)["again"], "")
        (root / "a.jpg").chmod(0o640)
        self.assertEqual(facts.describe(root)["again"], "")

    @unittest.skipUnless(meta.MAC, "ditto is part of macOS")
    def test_a_zip_made_by_macos(self):
        """What macOS notes about a download may be in there, a person's tag may not."""
        root = self.zipped(self.tmp)
        remove("caf\u00e9.txt")(root)        # ditto writes the accent in another way than it is here
        meta._set_xattr(str(root / "a.jpg"), "com.apple.quarantine", b"0083;65000000;Safari;")
        meta._set_xattr(str(root / "a.jpg"), "com.apple.metadata:kMDItemWhereFroms", b"bplist00")
        for tag in (False, True):
            if tag:
                meta._set_xattr(str(root / "a.jpg"), "com.apple.metadata:_kMDItemUserTags", b"bplist00")
            (root.parent / "photos.zip").unlink()
            subprocess.run(["/usr/bin/ditto", "-c", "-k", "--keepParent", "--sequesterRsrc", str(root), str(root.parent / "photos.zip")], check=True)
            if tag:
                meta._darwin_libc().removexattr(os.fsencode(root / "a.jpg"), b"com.apple.metadata:_kMDItemUserTags", 1)
            with zipfile.ZipFile(root.parent / "photos.zip") as z:
                self.assertIn("__MACOSX/photos/._a.jpg", z.namelist())
            self.assertEqual(bool(facts.describe(root)["again"]), not tag)

    def test_what_changes_while_it_is_compared(self):
        """One change at each step between the first look and the last, for each kind. Also a thing that is taken away and put back."""
        def back(name):
            return lambda root: (os.rename(root / name, root.parent / "away"), os.rename(root.parent / "away", root / name))

        def folder_back(root):
            os.rename(root, root.parent / "away")
            os.rename(root.parent / "away", root)
        for make, file, deep, beside in ((self.zipped, "a.jpg", "trip", ("../photos.zip",)),
                                         (self.npm, "tool/README.md", "tool", (LOCK, "../package.json", None))):
            changes = {"a file put in": write("mine.txt"), "a file changed": edit(file, flip(-1)), "a file taken away": remove(file),
                       "a file put back": back(file), "a folder more": folder(os.path.join(deep, "later")), "a note hung on it": mark(file),
                       "it is renamed": lambda root: root.rename(root.parent / "gone"), "it is renamed and back": folder_back,
                       "another in its place": lambda root: (root.rename(root.parent / "gone"),
                                                             shutil.copytree(root.parent / "gone", root, symlinks=True))}
            if deep:
                changes.update({"a file put into a deeper folder": write(deep + "/mine.txt"), "a deeper folder put back": back(deep)})
            for name in beside:
                if name:
                    changes.update({name + " changed": edit(name, flip(-1)), name + " put back": back(name)})
                else:       # what npm goes by from another place
                    changes.update({"a setting of npm": lambda root: (self.tmp / "npmrc").write_text("bin-links=false\n"),
                                    "npm's download": lambda root: next((self.tmp / "npm").rglob("*/" + "?" * 124)).write_bytes(b"mine")})
            for name, change in changes.items():
                steps = self.steps(make, None, 0)
                self.assertGreater(steps, 10)
                looked_at = not name.startswith("../") or "changed" in name     # put back before anything looked at it, a file outside is no matter
                for at in sorted({1, 2, 3, steps, *range(1, steps, max(1, steps // 12))}):
                    with self.subTest(make.__name__ + ": " + name, at=at, of=steps):
                        said = self.steps(make, change, at)
                        looked_at = looked_at or not said
                        self.assertEqual(said if looked_at else "", "")
                self.assertTrue(looked_at, name)

    def steps(self, make, change, at):
        """What is said when something changes at the given call of a function. Without a change, how many calls there are before the last look."""
        shutil.rmtree(self.tmp / "npm", ignore_errors=True)
        (self.tmp / "npmrc").unlink(missing_ok=True)
        root = make(Path(tempfile.mkdtemp(dir=self.tmp)))
        time.sleep(.02)     # Linux notes times only to some thousandths of a second
        seen, count = facts.walk(root), [0]
        last = facts._unchanged

        def step(frame, event, arg):
            if event == "call" and frame.f_code.co_filename.startswith(HOME):
                count[0] += 1
                if count[0] == at:
                    sys.setprofile(None)
                    change(root)
                    sys.setprofile(step)

        def ends(*args):
            sys.setprofile(None)
            if count[0] < at:       # fewer steps than the last time: right before the last look
                change(root)
            return last(*args)
        with patch.object(facts, "_unchanged", ends):
            sys.setprofile(step)
            try:
                said = facts.can_come_back(root, seen)[0]
            finally:
                sys.setprofile(None)
        if not change:
            self.assertNotEqual(said, "")
        return said if change else count[0]

    def test_settings_of_npm_for_all_projects(self):
        good = "//registry.npmjs.org/:_authToken=x\n; bin-links=false\n\nfund=false\nregistry=https://registry.npmjs.org\ninit-author-name = Me\n"
        for text, fine in ((good, True), ("bin-links=false\n", False), (good + "omit = dev\n", False), ("omit[]=optional\n", False),
                           ("registry=https://npm.example.org/\n", False), ("install-strategy=linked\n", False), ("bin-links\n", False)):
            root = self.npm(Path(tempfile.mkdtemp(dir=self.tmp)))
            (self.tmp / "npmrc").write_text(text)
            self.assertEqual(bool(facts.describe(root)["again"]), fine, text)
        (self.tmp / "npmrc").write_text(good)
        with patch.dict(os.environ, {"npm_config_omit": "dev"}):
            self.assertEqual(facts.describe(root)["again"], "")

    def test_dates_are_named_as_lost(self):
        """They are not compared, so the sentence says that they do not come back."""
        for make in (self.zipped, self.npm):
            root = make(Path(tempfile.mkdtemp(dir=self.tmp)))
            for p in (root, *root.rglob("*")):
                os.utime(p, (1, 1), follow_symlinks=False)
            self.assertTrue(facts.describe(root)["again"].endswith(" Dates and download notes do not come back."), make.__name__)


if __name__ == "__main__":
    unittest.main()
