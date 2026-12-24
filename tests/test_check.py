"""The check of a real folder: never a change to it, never an untested backup, honest numbers."""

import ast
import http.client
import json
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bench"))
import run  # noqa: E402

from ariadne import archive, check, facts, meta, shared, trial  # noqa: E402
from ariadne.common import AriadneError
from ariadne.page import Desk, glance
from ariadne.scan import scan_tree
from tests.helpers import LONG, Never, on_disk

HERE = Path(__file__).resolve().parent.parent
MAC = sys.platform == "darwin"
CAN_TRY = MAC and run.has_npm()
BUD = b"\0\0\0\1Bud1" + b"\0" * 6140        # how the Finder begins its own file

# Every call in the program that can delete, move or change something, and what it is allowed on.
# A new one has to be added here on purpose.
MAY_WRITE = {
    ("appledouble", None): set(),
    ("archive", "write"): set(),
    ("archive", "_pack_file"): {"open w"},                              # an entry inside the backup
    ("archive", "_unpack_file"): None, ("archive", "_put_back"): None,
    ("archive", "_unpack"): None, ("archive", "unpack_open"): None,       # the test copy
    ("bring", "restore"): {"unpack_open"},                              # into its own hidden folder, as above
    ("bring", "_name_it"): {"unlock_one", "rename_new_folder", "apply"},        # which then gets a name that nothing has
    ("records", "Records.clear"): {"unlink"},
    ("records", "Records._write"): {"mkdir", "open new"},                  # its own list of backups
    ("check", "OwnTemp._make"): {"mkdir"}, ("check", "OwnFile._make"): {"open new"},    # the two things it makes
    ("check", "OwnTemp.__exit__"): {"_clear_folder"}, ("check", "OwnFile.__exit__"): {"unlink"},    # and clears, when they are its own
    ("check", "clear_leftovers"): {"_clear_folder", "unlink"},          # also those of an earlier run
    ("check", "_clear_folder"): {"unlock", "rmtree"},
    ("check", "OwnFile.name_it"): {"rename_new"},                       # the backup gets its name
    ("check", "_holds_it_all"): {"write_text", "symlink", "link", "apply"},     # in the temporary folder
    ("common", "ask"): {"Popen"},                                       # programs of the system that only tell something
    ("trial", "_run"): {"Popen", "mkdir"},                              # a tool that macOS holds in the temporary folder
    ("trial", "by_npm"): {"mkdir", "write_bytes", "open w"}, ("trial", "by_ditto_and_unzip"): {"mkdir", "symlink_to"},     # what it gets there
    ("meta", None): None,                                               # apply and unlock are the only ways in
}
WRITES = {"unlink", "remove", "rmdir", "rmtree", "rename", "renames", "replace", "chmod", "lchmod", "chflags", "lchflags",
          "chown", "lchown", "utime", "symlink", "link", "link_to", "symlink_to", "hardlink_to", "mkdir", "makedirs", "truncate",
          "ftruncate", "write_text", "write_bytes", "touch", "move", "copy", "copy2", "copyfile", "copytree", "setxattr",
          "removexattr", "mkfifo", "mknod", "apply", "unlock", "system", "Popen", "execv", "extractall", "extract",
          "rename_new", "rename_new_folder", "unlock_one", "unpack_open", "_rename_in_one_step", "renamex_np", "_clear_folder"}

# None of these sends anything anywhere.
SYSTEM_PROGRAMS = {"/bin/df", "/usr/bin/hdiutil", "/usr/bin/open", "/usr/bin/osascript", "/usr/bin/tmutil", "/usr/sbin/diskutil", "/usr/sbin/lsof"}


def used_name(call):
    return getattr(call.func, "id", getattr(call.func, "attr", ""))


def fill(root):
    (root / "sub" / "empty").mkdir(parents=True)
    (root / "novel.txt").write_text("the only copy")
    (root / "sub/data.bin").write_bytes(os.urandom(300000))
    os.symlink("novel.txt", root / "shortcut")
    os.link(root / "novel.txt", root / "sub/second name.txt")
    os.chmod(root / "sub/data.bin", 0o600)
    if MAC:
        meta._set_xattr(str(root / "novel.txt"), "com.apple.metadata:_kMDItemUserTags", b"bplist00\xa1\x01VRed\n6")
        os.lchflags(root / "sub/data.bin", 0x8000)
    os.utime(root, (1500000000, 1500000000))


def everything(root):
    """All that a change would show in. The change time moves with any change at all."""
    out = {}
    for p in [root, *sorted(root.rglob("*"))]:
        st = os.lstat(p)
        out[str(p)] = (st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns, getattr(st, "st_flags", 0))
    return out, {k: scan_tree(root)[k] for k in archive.KINDS}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="ariadne-check-")))
        self.addCleanup(lambda: (meta.unlock(self.tmp), shutil.rmtree(self.tmp)))
        self.root, self.place = self.tmp / "chosen" / "Old laptop", self.tmp / "place"
        self.root.mkdir(parents=True)
        self.place.mkdir()
        fill(self.root)
        if not CAN_TRY:     # then the written rule is all there is to test
            after = patch.object(trial, "holds", return_value=True)
            after.start()
            self.addCleanup(after.stop)

    def stops(self, code, *args, **kw):
        with self.assertRaises(AriadneError) as caught:
            check.make_backup(self.root, *args, **kw)
        self.assertEqual(caught.exception.code, code)
        return caught.exception


class NeverChanges(Base):
    def reachable(self):
        """Modules the page and the command line can load, by following every import."""
        seen, todo = {}, ["__main__"]
        while todo:
            name = todo.pop()
            if name in seen:
                continue
            seen[name] = tree = ast.parse((HERE / "ariadne" / (name + ".py")).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.level:
                    todo += [node.module] if node.module else [a.name for a in node.names if a.name != "__version__"]
        return seen

    def test_no_code_that_deletes_can_be_reached(self):
        modules = self.reachable()
        self.assertNotIn("flow", modules)
        found = {}
        for module, tree in modules.items():
            for name, node in functions(tree):
                for call in calls(node):
                    found.setdefault((module, name), set()).add(call)
        for (module, name), used in found.items():
            allowed = MAY_WRITE.get((module, name), MAY_WRITE.get((module, None), set()))
            if allowed is not None:
                self.assertLessEqual(used, allowed, "%s.%s" % (module, name))
        self.assertIn("unlink", found[("check", "OwnFile.__exit__")])       # the search does find such calls
        self.assertIn("open new", found[("check", "OwnFile._make")])
        for name in ("page", "facts", "guard", "scan", "ziphead", "__main__"):
            self.assertFalse([k for k in found if k[0] == name], name)

    def test_no_code_that_goes_online_can_be_reached(self):
        for module, tree in self.reachable().items():
            for node in ast.walk(tree):
                names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
                self.assertFalse({n.split(".")[0] for n in names} & {"urllib", "socket", "ssl", "ftplib", "smtplib", "requests"}, module)
                self.assertNotIn("http.client", names, module)
                used = getattr(node, "id", getattr(node, "attr", ""))      # nor in a roundabout way
                self.assertNotIn(used, {"__import__", "import_module", "importlib", "eval", "exec", "create_connection"}, module)
                if isinstance(node, ast.Call) and used_name(node) == "ask":
                    self.assertIn(node.args[0].elts[0].value, SYSTEM_PROGRAMS, module)
                    if node.args[0].elts[0].value == "/usr/bin/open":       # shows a file, never starts it
                        self.assertEqual([getattr(e, "value", e.__class__) for e in node.args[0].elts[1:2]] + [len(node.args[0].elts)], ["-R", 3])

    def test_only_test_copies_are_written_to(self):
        """apply() and unlock() change files; nobody but the unpacking and the own temporary folder calls them."""
        callers = {(m, n) for m, tree in self.reachable().items() for n, node in functions(tree)
                   if {"apply", "unlock"} & calls(node)}
        self.assertEqual({c for c in callers if c[0] != "archive"}, {("check", "_clear_folder"), ("check", "_holds_it_all"), ("bring", "_name_it")})

    def run_page(self, start):
        """The whole way through the page, from the list to the proven backup."""
        proc = subprocess.Popen(start + [sys.executable, "-m", "ariadne", "--no-browser", "--folder", str(self.root.parent),
                                         "--to", str(self.place)], cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            port, secret = re.search(r":(\d+)/#(\S+)", proc.stdout.readline()).groups()

            def ask(method, path, body=None, headers={}):
                c = http.client.HTTPConnection("127.0.0.1", int(port), timeout=LONG)
                c.request(method, path, body, headers)
                raw = c.getresponse().read().decode("utf-8")
                c.close()
                return raw
            as_json = {"Content-Type": "application/json"}
            token = {"X-Ariadne-Token": json.loads(ask("POST", "/api/open", json.dumps({"secret": secret}), as_json))["token"]}
            wait = lambda: next(v for v in iter(lambda: (time.sleep(.05), json.loads(ask("GET", "/api/state", None, token)))[1], None) if not v.get("busy"))
            steps = [wait()]
            for step, body in (("look", {"number": 0, "choice": steps[0]["paths"][0]}), ("put", {}), ("back-up", {})):
                ask("POST", "/api/" + step, json.dumps(dict({"at": steps[-1]["at"], "choice": steps[-1].get("choice")}, **body)), dict(as_json, **token))
                steps.append(wait())
            return steps
        finally:
            proc.terminate()
            proc.wait()
            proc.stdout.close()

    def test_nothing_changes_on_the_way_through_the_page(self):
        before = everything(self.root)
        steps = self.run_page([])
        self.assertEqual([s["step"] for s in steps], ["list", "ready", "plan", "proven"], steps[-1])
        self.assertEqual(everything(self.root), before)
        self.assertEqual([p.name for p in self.place.iterdir()], ["Old laptop backup.zip"])

    @unittest.skipUnless(os.path.exists("/usr/bin/sandbox-exec"), "sandbox-exec is part of macOS")
    def test_works_while_the_system_forbids_every_write_to_the_folder(self):
        box = ["/usr/bin/sandbox-exec", "-p", '(version 1)(allow default)(deny file-write* (subpath "%s"))' % self.root.parent]
        self.assertNotEqual(subprocess.run(box + ["/usr/bin/touch", str(self.root / "x")], capture_output=True).returncode, 0)
        self.assertNotEqual(subprocess.run(box + ["/usr/bin/xattr", "-w", "a", "b", str(self.root)], capture_output=True).returncode, 0)
        steps = self.run_page(box)
        self.assertEqual(steps[-1]["step"], "proven", steps[-1])

    def test_no_write_is_even_tried(self):
        code = """if 1:
            import sys
            sys.path.insert(0, %r)
            from ariadne.__main__ import main
            root, bad = %r, []
            def watch(event, args):
                # reading is everything that may happen to the folder
                if event == "open" and not isinstance(args[2], int): return
                if event == "open" and args[2] & 0o3 == 0 and not args[2] & 0x600: return
                if event in ("os.listdir", "os.scandir", "os.listxattr", "os.getxattr", "os.walk", "os.fwalk", "shutil.disk_usage",
                             "subprocess.Popen", "pathlib.Path.glob", "pathlib.Path.rglob", "os.chdir", "glob.glob"): return
                if event.startswith(("os.", "shutil.", "open")) and any(root in str(a) for a in args): bad.append((event, args))
            sys.addaudithook(watch)
            code = main(["back-up", root, %r])
            import os
            try: os.rename(root + "/no such file", root + "/x")
            except OSError: pass
            assert len(bad) == 1, bad       # only the one tried here on purpose
            sys.exit(code)
        """ % (str(HERE), str(self.root), str(self.place))
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)


def functions(tree):
    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                yield from walk(child, prefix + child.name + ".")
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield prefix + child.name, child
            elif not isinstance(child, (ast.Import, ast.ImportFrom)):
                yield "", child
    return walk(tree, "")


def calls(node):
    """Names of changing calls. str.replace and text methods share a name with os.replace: those are told
    apart by what they are called on."""
    out = set()
    for n in ast.walk(node):
        if not isinstance(n, ast.Call):
            continue
        name = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
        on = n.func.value.id if isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) else None
        if name == "replace" and on != "os":
            continue
        if name == "copy" and on != "shutil":
            continue
        if name in WRITES:
            out.add(name)
        modes = [a.value for a in list(n.args) + [k.value for k in n.keywords] if isinstance(a, ast.Constant) and isinstance(a.value, str)]
        if name == "open" and any(re.fullmatch(r"[rwxab+t]*[wxa+][rwxab+t]*", m) for m in modes):
            out.add("open w")
        if name == "open" and "O_CREAT" in ast.dump(n):
            out.add("open new")
    return out


class Backups(Base):
    def test_backup_comes_back_and_says_what(self):
        steps = []
        done = check.make_backup(self.root, self.place, told=steps.append)
        self.assertEqual(steps, ["reading", "packing", "testing", "comparing"])
        self.assertEqual(done["backup"], str(self.place / "Old laptop backup.zip"))
        back = {b["what"]: b["count"] for b in done["back"]}
        self.assertEqual([back[k] for k in ("File contents, compared byte for byte", "Links", "Files with two names", "Empty folders")],
                         [3, 1, 1, 1])
        if MAC:
            self.assertEqual([back["Finder tags"], back["Hidden or locked marks"]], [2, 1])     # both names of one file
        again = check.make_backup(self.root, self.place)
        self.assertEqual(again["backup"], str(self.place / "Old laptop backup 2.zip"))

    def test_place_inside_the_folder_is_refused(self):
        os.symlink(self.root / "sub", self.tmp / "way in")
        for place in (self.root, self.root / "sub", self.tmp / "way in"):
            self.assertEqual(self.stops("inside", place).code, "inside")
            self.stops("inside", self.place, place)
        if MAC:
            self.stops("inside", Path(str(self.root).upper()))

    def test_whole_disk_is_refused(self):
        with self.assertRaises(AriadneError):
            check.real_folder(Path("/"))

    def test_nothing_is_left_when_the_test_fails(self):
        def broken(step):
            if step == "testing":
                backup = next(self.place.iterdir())
                raw = bytearray(backup.read_bytes())
                raw[len(raw) // 2] ^= 1
                backup.write_bytes(raw)
        before = everything(self.root)
        self.assertTrue(self.stops("archive_changed", self.place, self.tmp, broken).detail["failed_test"])
        self.assertEqual(list(self.place.iterdir()), [])
        self.assertEqual({p.name for p in self.tmp.iterdir()}, {"chosen", "place"})
        self.assertEqual(everything(self.root), before)

    def test_nothing_is_left_when_the_folder_changes_meanwhile(self):
        def told(step):
            if step == "comparing":
                (self.root / "novel.txt").write_text("one more line!")
        self.stops("changed", self.place, told=told)
        self.assertEqual(list(self.place.iterdir()), [])

    def test_an_interrupted_backup_does_not_look_like_one(self):
        def told(step):
            if step == "testing":
                self.assertRegex(next(self.place.iterdir()).name, r"^\.ariadne-not-tested-\w+\.zip$")
                raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            check.make_backup(self.root, self.place, told=told)
        self.assertEqual(list(self.place.iterdir()), [])

    def test_too_little_room_stops_before_packing(self):
        size = 300000 + 13
        with patch.object(check, "disk_free", return_value=size * 2):       # one copy fits, the test does not
            plan = check.plan(self.root, self.place)
            steps = []
            stop = self.stops("no_disk_space", self.place, told=steps.append)
        self.assertEqual((plan["enough"], len(plan["rooms"]), steps), (False, 1, ["reading"]))
        self.assertIn("backup and the test", stop.message)
        self.assertGreaterEqual(plan["rooms"][0]["need"], 2 * size)
        self.assertEqual([r["what"] for r in archive.groups(scan_tree(self.root))][0], "File contents, compared byte for byte")
        self.assertTrue(check.plan(self.root, self.place)["enough"])

    def test_test_disk_must_hold_everything(self):
        with patch.object(check.meta, "apply", side_effect=OSError("not here")):
            self.stops("trial_disk", self.place)
        self.assertEqual(list(self.place.iterdir()), [])

    def test_a_file_being_written_stops_it(self):
        """At the start, and again at the end when somebody opened one meanwhile."""
        for at in ("reading", "comparing"):
            held = []

            def told(step):
                if step == at:
                    held.append(subprocess.Popen([sys.executable, "-c", "import sys; f = open(sys.argv[1], 'ab'); print(1, flush=True); sys.stdin.read()",
                                                  str(self.root / "sub/data.bin")], stdin=subprocess.PIPE, stdout=subprocess.PIPE))
                    held[0].stdout.readline()
            if MAC:
                os.lchflags(self.root / "sub/data.bin", 0)
            try:
                self.assertIn("open for writing", self.stops("still_open", self.place, told=told).message)
            finally:
                held[0].communicate()
            self.assertEqual(list(self.place.iterdir()), [])
        check.make_backup(self.root, self.place)

    def test_says_which_tool_brings_what_back(self):
        needs = {r["what"]: r["needs"] for r in check.make_backup(self.root, self.place)["back"]}
        self.assertEqual((needs["Links"], needs["Files with two names"]), ("any", "Ariadne"))
        if MAC:
            self.assertEqual((needs["Finder tags"], needs["Hidden or locked marks"]), ("ditto", "Ariadne"))

    def test_folders_nested_hundreds_deep(self):
        deep, here = self.tmp / "deep", os.getcwd()
        deep.mkdir()
        os.chdir(deep)
        try:
            for _ in range(380):
                os.mkdir("a")
                os.chdir("a")
            Path("letter.txt").write_text("at the bottom")
        finally:
            os.chdir(here)
        self.assertEqual(check.look(deep)["refused"], [])
        self.assertTrue(check.make_backup(deep, self.place)["backup"])

    def test_very_long_name(self):
        long = self.root.with_name("\u00e9" * 120)
        self.root.rename(long)
        self.assertTrue(os.path.exists(check.make_backup(long, self.place)["backup"]))


@unittest.skipUnless(MAC, "clones and cloud files are about macOS")
class HonestSpace(Base):
    def test_shared_data_is_not_promised(self):
        big = self.tmp / "chosen" / "big"
        big.mkdir()
        (big / "film.bin").write_bytes(os.urandom(8_000_000))
        on_disk(big)
        alone = scan_tree(big)["private_bytes"]
        self.assertGreaterEqual(alone, 8_000_000)
        subprocess.run(["cp", "-c", big / "film.bin", self.tmp / "clone.bin"], check=True)
        with open(big / "sparse.bin", "wb") as f:
            f.truncate(50_000_000)
        on_disk(big)
        self.assertLess(scan_tree(big)["private_bytes"], 1_000_000)
        with patch.object(check, "_quiet"):
            done = check.make_backup(big, self.place)
        self.assertEqual((done["same_disk"], done["frees_at_least"]), (True, 0))

    def shared(self, *steps):
        """What is told of a folder with a film of 4 MB after each step, in whole MB: sure, on top, and the growth when it is back."""
        top = self.tmp / "chosen" / "films"
        top.mkdir()
        (top / "A").write_bytes(os.urandom(4_000_000))
        out = []
        for step in steps:
            step(top)
            on_disk(top)
            m = scan_tree(top)
            out.append((round(m["private_bytes"] / 1e6), round(m["shared_bytes"] / 1e6), round(m["grows"]["bytes"] / 1e6), m["grows"]["shared"]))
        return top, out

    def test_duplicates_inside_a_folder(self):
        def twin(old, new):
            subprocess.run(["cp", "-c", old, new], check=True)

        def part(top):
            with open(top / "B", "r+b") as f:
                f.write(b"z" * 1_000_000)
        top, seen = self.shared(lambda t: twin(t / "A", t / "B"),                       # both here: all of it, unless a changed one is elsewhere
                                lambda t: twin(t / "A", self.tmp / "outside"),          # one is elsewhere: nothing is freed
                                lambda t: os.unlink(self.tmp / "outside"),
                                part,                                                   # one MB is now its own, on both sides
                                lambda t: twin(t / "B", self.tmp / "outside"))
        self.assertEqual(seen, [(0, 4, 4, 2), (0, 0, 4, 2), (0, 4, 4, 2), (2, 3, 3, 2), (1, 0, 3, 2)])
        os.unlink(self.tmp / "outside")
        on_disk(top)
        before = sum(b - a for a, b in self.extents(top))
        plan, done = check.plan(top, self.place), check.make_backup(top, self.place)
        self.assertAlmostEqual(plan["frees_elsewhere"] + plan["elsewhere_more"], before, delta=100_000)      # what they really take on the disk
        self.assertEqual(done["grows"]["shared"], 2)
        with patch.object(meta, "same_disk", return_value=False):
            now = check.frees(dict(done), scan_tree(top))
        self.assertAlmostEqual(now["frees_at_least"] + now["frees_more"], before, delta=100_000)

    def test_every_place_names_what_is_really_freed(self):
        """List, plan, result and a later look, each against a real delete on a disk of its own, with the backup there and on another disk."""
        def small(size, path):
            path.write_bytes(os.urandom(size))

        def plain(top, out):
            small(8_000_000, top / "A")

        def a_duplicate(top, out):          # all of it is also outside
            small(8_000_000, out / "A")
            subprocess.run(["/bin/cp", "-c", str(out / "A"), str(top / "A")], check=True)

        def twins(top, out):
            small(8_000_000, top / "A")
            subprocess.run(["/bin/cp", "-c", str(top / "A"), str(top / "B")], check=True)

        def hollow(top, out):
            small(3_000_000, top / "A")
            os.truncate(top / "A", 30_000_000)

        def second_name(top, out):          # the list shows it, a backup is refused
            small(8_000_000, top / "A")
            os.link(top / "A", out / "A")
        disk, free = self.own_disk()
        for made, frees in ((plain, 8), (a_duplicate, 0), (twins, 8), (hollow, 3), (second_name, 0)):
            for there in (True, False):
                empty = free()
                top, out, place = disk / "all" / "films", disk / "out", disk / "place" if there else self.place
                for folder in (top, out, place):
                    folder.mkdir(parents=True, exist_ok=True)
                made(top, out)
                free()
                said = {}
                row = Desk(pick=lambda p: "", records_in=self.tmp / "none.jsonl")._gather(top.parent)["rows"][0]
                said["list"] = row["frees_at_least"], row["frees_more"]
                before, packed = free(), 0
                if made is not second_name:
                    plan = check.plan(top, place, self.tmp)
                    self.assertEqual(plan["same_disk"], True)       # an image lies on this Mac's disk, and counts as the same
                    said["plan, another disk"] = plan["frees_elsewhere"], plan["elsewhere_more"]
                    with patch.object(meta, "same_disk", return_value=there):
                        plan, done = check.plan(top, place, self.tmp), check.make_backup(top, place, self.tmp)
                        now = check.frees(done, check.still(done))
                        said["later"] = now["frees_at_least"], now["frees_more"]
                    said["plan"], said["result"] = (plan["frees_about"], plan["frees_more"]), (done["frees_at_least"], done["frees_more"])
                    packed = os.lstat(done["backup"]).st_blocks * 512 if there else 0       # the disk may set aside more than the size
                free()
                shutil.rmtree(top.parent)
                freed = free(before + max(said["list"][0] - packed, 0) - 400_000) - before
                for name, (least, more) in said.items():
                    with self.subTest(made.__name__, there=there, place=name):
                        real = freed + packed if name in ("list", "plan, another disk") else max(0, freed)
                        self.assertGreaterEqual(real, least - 400_000)
                        self.assertLessEqual(real, least + more + 400_000)
                        if name in ("list", "plan, another disk"):
                            self.assertAlmostEqual((least + more) / 1e6, frees, delta=.5)
                shutil.rmtree(out)
                shutil.rmtree(place)
                free(empty - 400_000)

    def own_disk(self):
        """An APFS image, and what is free there once the disk has settled."""
        image, disk = self.tmp / "image", self.tmp / "disk"
        subprocess.run(["/usr/bin/hdiutil", "create", "-quiet", "-type", "SPARSE", "-size", "400m", "-fs", "APFS", str(image)], check=True)
        subprocess.run(["/usr/bin/hdiutil", "attach", "-quiet", "-nobrowse", "-mountpoint", str(disk), str(image) + ".sparseimage"], check=True)
        self.addCleanup(lambda: subprocess.run(["/usr/bin/hdiutil", "detach", "-quiet", "-force", str(disk)], check=False))

        def free(least=0):
            """A busy disk gives the room back later. So less than is expected counts only when nothing has changed for half a minute."""
            last, times = -1, 0
            while True:
                os.sync()
                st = os.statvfs(disk)
                now = st.f_bavail * st.f_frsize
                times = times + 1 if now == last else 0
                if times >= (1 if now >= least else 120):
                    return now
                last = now
                time.sleep(.25)
        return disk, free

    def test_what_deleting_really_frees(self):
        """On a disk of its own, folders by chance: clones, holes, changed clones, some outside. The free room is read before and after."""
        disk, free = self.own_disk()

        def compare(inside, what):
            on_disk(inside)
            free()
            m = scan_tree(inside)
            before = free()
            shutil.rmtree(inside)
            freed = free(before + m["private_bytes"] - 300_000) - before
            with self.subTest(what):
                self.assertGreaterEqual(freed, m["private_bytes"] - 300_000)
                self.assertLessEqual(freed, m["private_bytes"] + m["shared_bytes"] + 300_000)
            return m["shared_bytes"] > 0
        for changed in ("", "B", "AB"):         # a film with a hole in it and one at its end, its duplicate, and one MB changed in them
            empty, inside = free(), disk / "in"
            inside.mkdir()
            with open(inside / "A", "wb") as f:
                f.write(os.urandom(5_000_000))
                f.seek(20_000_000)
                f.write(os.urandom(5_000_000))
                f.truncate(40_000_000)
            subprocess.run(["/bin/cp", "-c", str(inside / "A"), str(inside / "B")], check=True)
            on_disk(inside)
            free()
            held = shared._places(inside / "A", 40_000_000, 4096)
            self.assertEqual(sum(b - a for a, b in held or []), os.lstat(inside / "A").st_blocks * 512)
            for name in changed:
                with open(inside / name, "r+b") as f:
                    f.seek(21_000_000 if name == "A" else 0)
                    f.write(os.urandom(1_000_000))
            self.assertTrue(compare(inside, "holes, changed: " + changed))
            free(empty - 300_000)
        ranges = 0
        for seed in (0, 4, 5, 8, 12, 15, 19, 25):
            empty, rnd, inside, out = free(), random.Random(seed), disk / "in", disk / "out"
            inside.mkdir()
            out.mkdir()
            for n in range(rnd.randint(2, 7)):
                have = [p for d in (inside, out) for p in sorted(d.iterdir())]
                what = rnd.choice(["new", "hole", "clone", "clone", "part", "part", "tail", "out"]) if have else rnd.choice(["new", "hole"])
                if what in ("new", "hole"):
                    with open(inside / str(n), "wb") as f:
                        f.write(os.urandom(rnd.randint(1, 6) * 10 ** 6))
                        if what == "hole":
                            f.seek(rnd.randint(2, 12) * 10 ** 6, 1)
                            f.write(os.urandom(10 ** 6))
                            f.truncate(f.tell() + rnd.randint(0, 9) * 10 ** 6)
                elif what in ("clone", "out"):
                    subprocess.run(["/bin/cp", "-c", str(rnd.choice(have)), str((inside if what == "clone" else out) / str(n))], check=True)
                else:
                    path = rnd.choice(have)
                    size = path.stat().st_size
                    with open(path, "r+b") as f:
                        f.seek(rnd.randint(0, size) if what == "part" else size + rnd.randint(0, 3) * 10 ** 6)
                        f.write(os.urandom(rnd.randint(1, 20) * 10 ** 5))
            ranges += compare(inside, seed)
            shutil.rmtree(out)
            free(empty - 300_000)
        self.assertGreater(ranges, 4)

    def test_room_that_lies_at_no_place(self):
        """macOS can set room aside for a file and give no place for it. It counts as shared here, once, in what can be freed at most."""
        real = shared.fcntl.fcntl

        def half(fd, what, arg):
            if what != shared.WHERE:
                return real(fd, what, arg)
            _, long, at = struct.unpack("=Iqq", arg)
            return struct.pack("=Iqq", 0, 2_000_000 - at, 10 ** 9 + at) if at < 2_000_000 else struct.pack("=Iqq", 0, long, -1)
        _, seen = self.shared(lambda t: subprocess.run(["cp", "-c", t / "A", t / "B"], check=True))
        top = self.tmp / "chosen/films"
        with patch.object(shared.fcntl, "fcntl", half):
            self.assertEqual(shared._places(top / "A", 4_000_000, 4096), [(10 ** 9, 10 ** 9 + 2_002_944)])
            self.assertAlmostEqual(scan_tree(top)["shared_bytes"], 4_000_000, delta=5000)
        self.assertEqual(seen, [(0, 4, 4, 2)])

    def extents(self, top):
        """The places on the disk that the files take, each counted once."""
        out = []
        for path in top.iterdir():
            out += shared._places(path, os.path.getsize(path), 4096)
        merged = []
        for a, b in sorted(out):
            if merged and a <= merged[-1][1]:
                merged[-1][1] = max(b, merged[-1][1])
            else:
                merged.append([a, b])
        return merged

    def test_cloud_files_are_named_and_never_fetched(self):
        real = meta.in_cloud
        ino = os.lstat(self.root / "sub").st_ino
        with patch.object(meta, "in_cloud", lambda st: st.st_ino == ino or real(st)):
            seen = check.look(self.root)
            self.assertTrue(facts.describe(self.root)["cloud"])
        self.assertEqual([(r["code"], r["rel_path"]) for r in seen["refused"]], [("placeholder", "sub"), ("hard_link", "novel.txt")])
        self.assertEqual(meta._darwin_libc().getiopolicy_np(3, 0), 1)       # fetching is off for this process


NPM = {"id": "n", "name": "node_modules", "files": [], "npm": {"packages": {"left": "1.0.0", "@some/right": "2.1.0"}}}


by_the_rule = patch.object(trial, "holds", new=lambda *_: True)      # the rule alone has to say no, before any trial


class CanComeBack(Base):
    """Said only when every single file is explained by one of the listed forms. For npm, see also test_npm.py."""

    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        run.surroundings(self.tmp)
        nobody = patch.object(meta, "open_files", return_value=[])      # that nothing else uses the folder is for test_trial.AtRest
        nobody.start()
        self.addCleanup(nobody.stop)

    def made(self, **change):
        base = Path(tempfile.mkdtemp(dir=self.tmp))
        return run.build({**NPM, "npm": {**NPM["npm"], **change}}, base)

    def zipped(self, above="photos/"):
        base = Path(tempfile.mkdtemp(dir=self.tmp))
        (base / "photos/trip").mkdir(parents=True)
        with zipfile.ZipFile(base / "photos.zip", "w") as z:
            for name in ("a.jpg", "trip/b.jpg"):
                (base / "photos" / name).write_bytes(os.urandom(3000))
                z.write(base / "photos" / name, above + name)
        return base / "photos"

    def again(self, root):
        """What is said when its own parent is chosen, and that the list of any folder above says the same."""
        said = facts.describe(root)["again"]
        for above in (root.parent, root.parent.parent):
            row = facts.describe(above, [facts.MOST_READ])
            if not row["again"]:
                named = {d["path"]: d["again"] for d in row["deeper"]}
                self.assertEqual(named.get(str(root.relative_to(above)), ""), said, (str(above), named))
        return said

    def test_further_down(self):
        top = self.tmp / "years/work"
        top.mkdir(parents=True)
        self.made().parent.rename(top / "app")
        self.zipped().parent.rename(top / "trip")
        named = lambda left=facts.MOST_READ: {d["path"]: d["bytes"] for d in facts.describe(top.parent, [left])["deeper"]}
        apps = next(p for p in (top / "app").rglob("node_modules"))
        self.assertEqual(set(named()), {str(apps.relative_to(top.parent)), "work/trip/photos"})
        self.assertEqual(named()["work/trip/photos"], 6000)
        self.assertNotIn("work/trip/photos", named(5999))       # a list does not read without a limit
        hidden = top / "trip/photos/trip"
        with patch.object(meta, "in_cloud", lambda st: st.st_ino == os.lstat(hidden).st_ino):
            self.assertNotIn("work/trip/photos", named())
            self.assertIn(str(apps.relative_to(top.parent)), named())
        real = os.scandir

        def scandir(path):
            if str(path) == str(hidden):
                raise PermissionError(13, "no")
            return real(path)
        with patch.object(facts.os, "scandir", scandir):
            self.assertNotIn("work/trip/photos", named(), "a folder in it could not be read")
            self.assertIn(str(apps.relative_to(top.parent)), named())

    def test_the_two_forms(self):
        for root, word in ((self.made(), "npm"), (self.zipped(), "photos.zip"), (self.zipped(""), "photos.zip")):
            self.assertIn(word, self.again(root))

    @by_the_rule
    def test_one_file_more_ends_it(self):
        """In every folder of every form, new or with an old date."""
        for make in (self.made, self.zipped):
            for name in ("letter.docx", "notes.md", "a.jpg.txt", "index2.js", "tool.pyc", "LICENSE-2"):
                for at in range(len([p for p in make().rglob("*") if p.is_dir()]) + 1):
                    for years in (0, 5):
                        root = make()
                        here = sorted([root, *(p for p in root.rglob("*") if p.is_dir())])[at]
                        (here / name).write_text("x")
                        os.utime(here / name, (time.time(), time.time() - years * 31557600))
                        self.assertEqual(self.again(root), "", (str(here), name, years))
                        shutil.rmtree(root.parent)

    @by_the_rule
    def test_one_changed_file_ends_it(self):
        for make, name in ((self.made, "left/index.js"), (self.zipped, "trip/b.jpg")):
            root = make()
            old = (root / name).stat()
            raw = (root / name).read_bytes()
            (root / name).write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))      # another byte, whatever it was
            os.utime(root / name, ns=(old.st_atime_ns, old.st_mtime_ns))
            self.assertEqual(self.again(root), "")

    @by_the_rule
    def test_a_list_that_does_not_fit_ends_it(self):
        for change in ({"without": ["package.json"]}, {"without": ["package-lock.json"]}, {"not_in_lock": ["left"]}, {"lock_says": {"left": "1.0.1"}},
                       {"changed": {"left": {"resolved": "file:../left.tgz"}}}, {"changed": {"left": {"link": True}}},
                       {"changed": {"left": {"resolved": "https://registry.npmjs.org.evil.example/left"}}}, {"changed": {"left": {"integrity": None}}}):
            self.assertEqual(self.again(self.made(**change)), "", change)
        root = self.made()
        (root / ".package-lock.json").write_text("{")
        self.assertEqual(self.again(root), "")
        root = self.made()
        self.assertEqual(self.again(root.rename(root.parent / "modules")), "")

    def test_a_python_cache_is_a_folder_like_any_other(self):
        """Python can make it again, but two sets in a row held names that Python treats in its own way, so nothing is said."""
        (self.tmp / "work").mkdir()
        (self.tmp / "work/tool.py").write_text("x = 1\n")
        subprocess.run([sys.executable, "-c", "import sys; sys.pycache_prefix = None; sys.dont_write_bytecode = False; sys.path.insert(0, ''); import tool"],
                       cwd=self.tmp / "work", check=True)
        root = self.tmp / "work/__pycache__"
        self.assertEqual((self.again(root), facts.likely(root), facts.describe(root)["files"]), ("", False, 1))
        self.assertTrue(check.make_backup(root, self.place)["backup"])

    @by_the_rule
    def test_what_was_not_seen_or_is_marked_ends_it(self):
        root = self.zipped()
        with patch.object(facts, "MAX_ENTRIES", 1):
            self.assertEqual(self.again(root), "")
        ino = os.lstat(root / "trip").st_ino
        with patch.object(meta, "in_cloud", lambda st: st.st_ino == ino):
            self.assertEqual(self.again(root), "")
        os.symlink("a.jpg", root / "link")
        self.assertEqual(self.again(root), "")
        (root / "link").unlink()
        if MAC:
            meta._set_xattr(str(root / "a.jpg"), "com.apple.metadata:_kMDItemUserTags", b"bplist00\xa1\x01VRed\n6")
            self.assertEqual(self.again(root), "")

    @by_the_rule
    def test_what_hangs_on_a_file_ends_it(self):
        """The content is the same. In every form, on a file, a folder and the folder itself."""
        def mark(name, value=b"mine"):
            return lambda p: meta._set_xattr(str(p), name, value)
        changes = [lambda p: p.chmod(0o700 if p.is_dir() else 0o600), lambda p: p.chmod(0o777), lambda p: p.chmod(p.stat().st_mode ^ 0o1000)]
        others = [g for g in os.getgroups() if g != os.lstat(self.tmp).st_gid]
        if others:
            changes.append(lambda p: os.chown(p, -1, others[0]))
        if MAC:
            changes += [lambda p: meta._set_acl(str(p), b"!#acl 1\ngroup:ABCDEFAB-CDEF-ABCD-EFAB-CDEF0000000C:everyone:12:deny:delete\n"),
                        lambda p: os.lchflags(p, 0x2), lambda p: os.lchflags(p, 0x8000), lambda p: os.lchflags(p, 0x1),
                        mark("com.apple.metadata:kMDItemFinderComment"), mark("com.apple.metadata:_kMDItemUserTags"), mark("com.example.mine"),
                        mark("com.apple.FinderInfo", b"\1" * 32), mark("com.apple.ResourceFork"), mark("com.apple.TextEncoding")]
        else:
            changes.append(mark("user.mine"))
        fork = len(changes) - 2 if MAC else None        # a folder cannot have one
        for make, inside in ((self.made, ("left", "left/index.js", "@some", ".package-lock.json")), (self.zipped, ("trip", "trip/b.jpg"))):
            for n, change in enumerate(changes):
                for name in ("", *inside):
                    root = make()
                    if n == fork and (root / name).is_dir():
                        continue
                    self.assertNotEqual(self.again(root), "")
                    p = next(root.glob(name)) if name else root
                    change(p)
                    self.assertEqual(self.again(root), "", (make.__name__, n, name))
                    meta.unlock(root)
                    shutil.rmtree(root.parent)

    @by_the_rule
    def test_only_what_the_zip_says_fits(self):
        root = self.zipped()
        for name in ("a.jpg", "trip/b.jpg"):
            (root / name).chmod(0o600)
        with zipfile.ZipFile(root.parent / "photos.zip", "w") as z:
            for name in ("a.jpg", "trip/b.jpg"):
                z.write(root / name, "photos/" + name)
        self.assertNotEqual(self.again(root), "")
        for name in ("a.jpg", "trip/b.jpg"):       # Python's zipfile gives this, but so could the person
            (root / name).chmod(0o644)
            self.assertEqual(self.again(root), "")
        for name in ("a.jpg", "trip/b.jpg"):
            (root / name).chmod(0o600)
        self.assertNotEqual(self.again(root), "")
        others = [g for g in os.getgroups() if g != os.lstat(root).st_gid]
        if MAC and others:      # a new folder gets the group of the one it is in
            for p in (root, *root.rglob("*")):
                os.chown(p, -1, others[0])
            self.assertEqual(self.again(root), "")

    @unittest.skipUnless(MAC, "marks of macOS")
    def test_what_macos_adds_by_itself_is_no_matter(self):
        for make in (self.made, self.zipped):
            root = make()
            for p in (root, *root.rglob("*")):
                for name in ("com.apple.quarantine", "com.apple.lastuseddate#PS", "com.apple.metadata:kMDItemWhereFroms"):
                    meta._set_xattr(str(p), name, b"0083;65000000;Safari;")
                os.lchflags(p, 0x40)
            (root / ".DS_Store").write_bytes(BUD)
            meta._set_xattr(str(root / ".DS_Store"), "com.apple.FinderInfo", b"\1" * 32)
            self.assertNotEqual(self.again(root), "", make.__name__)

    @by_the_rule
    def test_only_the_view_of_the_finder_is_left_out_and_named(self):
        for make in (self.made, self.zipped):
            root = make()
            plain = self.again(root)
            self.assertTrue(plain.endswith(facts.LOST))
            plain = plain[:-len(facts.LOST)]
            (root / ".DS_Store").write_bytes(BUD)
            self.assertEqual(self.again(root), plain + facts.VIEW % ".DS_Store", make.__name__)
            for name, raw in ((".DS_Store", b"my list"), (".DS_Store", b""), (".DS_Store", BUD[:7]), (".localized", b"my list")):
                (root / name).write_bytes(raw)
                self.assertEqual(self.again(root), "", (make.__name__, name, raw))
                (root / ".DS_Store").write_bytes(BUD)
            (root / ".localized").write_bytes(b"")
            self.assertEqual(self.again(root), plain + facts.VIEW % ".DS_Store, .localized", make.__name__)
            (root / ".localized").unlink()
            meta._set_xattr(str(root / ".DS_Store"), "com.example.mine" if MAC else "user.mine", b"mine")
            self.assertEqual(self.again(root), "", "a note hung on the Finder's own file")
            (root / ".DS_Store").unlink()
            (root / ".DS_Store").write_bytes(BUD)
            self.assertNotEqual(self.again(root), "")
            os.link(root / ".DS_Store", root.parent / "second name")
            self.assertEqual(self.again(root), "", "a second name is somebody's")
        root = self.zipped()
        (root / ".DS_Store").write_bytes(b"in the zip too")
        with zipfile.ZipFile(root.parent / "photos.zip", "a") as z:
            z.write(root / ".DS_Store", "photos/.DS_Store")
        self.assertEqual(self.again(root), "All of it came out of \u201cphotos.zip\u201d again in a test. Keep that file." + facts.LOST)

    @by_the_rule
    def test_no_folder_gains_the_verdict(self):
        """Over all sets, against the rule before the first run of blind-9: a file of the Finder's name was passed over."""
        def by_name(entries):
            return {e.rel for e in entries if os.path.basename(e.rel) in meta.FINDER and not e.is_dir}
        lost = []
        with patch.dict(os.environ, {"npm_config_cache": str(self.tmp / "npm"), "npm_config_userconfig": str(self.tmp / "npmrc")}):
            for file in sorted((HERE / "bench").glob("*.json")):
                if file.name.startswith("result"):
                    continue
                for case in json.loads(file.read_text()):
                    base = Path(tempfile.mkdtemp(dir=self.tmp))
                    root = run.build(case, base)
                    now = facts.describe(root)["again"]
                    with patch.object(facts, "finders_view", by_name):
                        before = re.sub(r" Only the Finder.*", "", facts.describe(root)["again"])
                    if now != before:
                        self.assertTrue(before and (not now or now.startswith(before + " Only the Finder")), (file.name, case["id"], before, now))
                        lost.append(case["id"])
                    meta.unlock(base)
                    shutil.rmtree(base)
        self.assertEqual(lost, ["t006", "t099", "n910", "n976"])

    @unittest.skipUnless(MAC, "programs of macOS")
    def test_what_the_usual_programs_unpack(self):
        ways = (["/usr/bin/ditto", "-x", "-k", "photos.zip", "."], ["/usr/bin/unzip", "-q", "photos.zip"],
                [sys.executable, "-m", "zipfile", "-e", "photos.zip", "."])
        for pack in (["/usr/bin/ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", "photos", "photos.zip"],
                     ["/usr/bin/zip", "-qr", "photos.zip", "photos"]):
            for unpack in ways:
                root = self.zipped()
                (root / "run.sh").write_text("#!/bin/sh\n")
                (root / "run.sh").chmod(0o755)
                (root / "trip").chmod(0o700)
                (root.parent / "photos.zip").unlink()
                subprocess.run(pack, cwd=root.parent, check=True)
                shutil.rmtree(root)
                subprocess.run(unpack, cwd=root.parent, check=True)
                shutil.rmtree(root.parent / "__MACOSX", ignore_errors=True)
                # Python's zipfile passes over permissions, so the script there is none any more
                self.assertEqual(bool(self.again(root)), unpack[0] != sys.executable, (pack, unpack))

    def test_a_name_or_a_telling_folder_proves_nothing(self):
        for name, files in (("node_modules", ["left/index.js"]), ("__pycache__", ["tool.cpython-312.pyc"]), ("Cache", ["startupcache/a.bin"]),
                            ("Software", ["a.dmg", "b.pkg"]), ("empty", [])):
            root = self.tmp / "names" / name
            root.mkdir(parents=True)
            for f in files:
                (root / f).parent.mkdir(exist_ok=True)
                (root / f).write_text("x")
            self.assertEqual(self.again(root), "", name)

    def test_a_pipe_in_place_of_a_list_does_not_hold_it_up(self):
        for name in ("package.json", "package-lock.json"):
            root = self.made()
            (root.parent / name).unlink()
            os.mkfifo(root.parent / name)
            done = subprocess.run([sys.executable, "-c", "import sys; from pathlib import Path; from ariadne import facts; "
                                   "print(repr(facts.describe(Path(sys.argv[1]))['again']))", str(root)], cwd=HERE,
                                  capture_output=True, text=True, timeout=LONG)
            self.assertEqual(done.stdout.strip(), "''", done.stderr)

    def test_a_zip_that_would_fill_the_memory_is_not_opened(self):
        for way in (zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA):
            base = Path(tempfile.mkdtemp(dir=self.tmp))
            (base / "photos").mkdir()
            (base / "photos/a.bin").write_bytes(b"\0" * 100000)
            with zipfile.ZipFile(base / "photos.zip", "w", way) as z:
                z.write(base / "photos/a.bin", "photos/a.bin")
            with patch.object(zipfile.ZipFile, "open", side_effect=Never("opened")):
                self.assertEqual(self.again(base / "photos"), "")
        root = self.zipped()
        self.assertNotEqual(self.again(root), "")
        with patch.object(facts, "MAX_INDEX", 10), patch.object(zipfile, "ZipFile", side_effect=Never("read")):
            self.assertEqual(self.again(root), "")
        raw = (root.parent / "photos.zip").read_bytes()
        at = raw.rindex(b"PK\5\6")        # an index of the large kind is not read
        (root.parent / "photos.zip").write_bytes(raw[:at] + b"PK\6\7" + b"\0" * 16 + raw[at:])
        self.assertEqual(self.again(root), "")

    def test_the_newest_change(self):
        root = self.tmp / "ages"
        root.mkdir()
        for n, name in enumerate(("a", "b", "c", "d")):
            (root / name).write_text("x")
            os.utime(root / name, (1500000000 + n * 86400 * 40, ) * 2)
        row = facts.describe(root)
        self.assertEqual(row["newest"], time.strftime("%Y-%m-%d", time.localtime(1500000000 + 3 * 86400 * 40)))

    def test_facts(self):
        row = facts.describe(self.root)
        self.assertEqual((row["files"], row["types"], row["again"]), (3, [".txt", ".bin"], ""))
        self.assertEqual(glance(self.root)["types"], [".bin"])        # by what takes the room, not by number

    def test_what_it_mostly_is_goes_by_size(self):
        top = self.tmp / "films"
        top.mkdir()
        self.assertEqual(glance(top)["types"], [])
        for n in range(20):
            (top / ("%d.txt" % n)).write_text("a note")
        self.assertEqual(glance(top)["types"], [".txt"])
        (top / "Trip.MOV").write_bytes(b"x" * 5_400_000)
        self.assertEqual(glance(top)["types"], [".mov"])
        (top / "one").write_bytes(b"x" * 3_000_000)
        self.assertEqual(glance(top)["types"], [".mov"])
        (top / "two").write_bytes(b"x" * 9_000_000)
        self.assertEqual(glance(top)["types"], [])                    # not even half of it is known
        desk = Desk(pick=lambda p: str(self.tmp), records_in=self.tmp / "none.jsonl")
        os.unlink(top / "two")
        rows = {r["name"]: r["types"] for r in desk._gather(top.parent)["rows"]}
        self.assertEqual(rows["films"], [".mov"])
        rows = [{"name": n, "bytes": b, "again": a} for n, b, a in (("s", 1, ""), ("p", 2, "npm"), ("l", 9, ""))]
        self.assertEqual([r["name"] for r in facts.order(rows)], ["p", "l", "s"])


if __name__ == "__main__":
    unittest.main()
