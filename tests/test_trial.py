"""The trial: the tool makes the folder again in a temporary folder, and what it makes is compared.

Each promise is watched here: nothing of the person changes, no script runs, no network is reached, all is cleared.
Where a promise rests on one protection, the test also takes that away and sees the thing happen."""

import contextlib
import json
import os
import pwd
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from functools import partial
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bench"))
import run  # noqa: E402

from ariadne import check, common, facts, meta, npm, trial  # noqa: E402
from ariadne.common import AriadneError, Work, working  # noqa: E402
from tests import test_near_misses as near  # noqa: E402
from tests.helpers import LONG, MAPPED, OPENED, WORKS, Never, ends_with, hold, let_go  # noqa: E402

HERE = Path(__file__).resolve().parent.parent
CAN = meta.MAC and os.access(trial.HOLDS_IN, os.X_OK)


def left_behind():
    return sorted(n for n in os.listdir(os.environ["TMPDIR"]) if n.startswith(".ariadne-"))


def dates(top):
    """Everything about each entry, also when it was last opened."""
    return {str(p): (st.st_ino, st.st_mode, st.st_size, st.st_atime_ns, st.st_mtime_ns, st.st_ctime_ns)
            for p, st in (meta.tree(top) if top.is_dir() else [(top, os.lstat(top))])}


class Trial(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="ariadne-trials-")))
        self.addCleanup(shutil.rmtree, self.tmp)
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        run.surroundings(self.tmp)
        (self.tmp / "T").mkdir()
        os.environ["TMPDIR"] = str(self.tmp / "T")      # what other programs do in the real one is not looked at
        tempfile.tempdir = None
        self.addCleanup(setattr, tempfile, "tempdir", None)
        (self.tmp / "own").mkdir()
        meta.no_downloads()     # from here on this process leaves the time of the last opening alone, as the program does

    def folder(self, make):
        return make(self, Path(tempfile.mkdtemp(dir=self.tmp / "own")))

    def zipped(self):
        return self.folder(near.NearMisses.zipped)

    def npm(self):
        return self.folder(near.NearMisses.npm)

    def says(self, root):
        return facts.describe(root)["again"]


class Outcome(Trial):
    """What is compared. No tool is needed for these."""

    def test_the_comparison_alone_sees_each_change(self):
        """The same cases as for the written rule, without the rule."""
        tried = 0
        for make, file, more in ((self.zipped, "a.jpg", near.ZIP), (self.npm, "tool/package.json", near.NPM)):
            for name, change in {**near.anywhere(file), **more}.items():
                root = make()
                shutil.copytree(root, root.parent / "before", symlinks=True)
                before, stood = trial.outcome(root, set()), near.run.tree_state(root)
                change(root)
                if not root.exists() or self.dated(near.run.tree_state(root)) == self.dated(stood):
                    continue        # the change is beside the folder, or only in its dates: there the rule and the last look say no
                with self.subTest(make.__name__ + ": " + name):
                    with contextlib.suppress(AriadneError):        # a folder that no backup is made of
                        self.assertNotEqual(trial.outcome(root, set()), before)
                    tried += 1
        self.assertGreater(tried, 70)

    @staticmethod
    def dated(state):
        return [(p, mode, size) for p, _, _, mode, size, *_ in state]

    def test_what_is_named_as_lost_is_left_out(self):
        root = self.zipped()
        before = trial.outcome(root, set())
        for p in (root, *root.rglob("*")):
            os.utime(p, (1, 1), follow_symlinks=False)
        self.assertEqual(trial.outcome(root, set()), before)
        (root / ".DS_Store").write_bytes(b"\0\0\0\1Bud1")
        self.assertEqual(trial.outcome(root, {".DS_Store"}), before)
        self.assertNotEqual(trial.outcome(root, set()), before)

    def test_without_what_holds_the_tools_in_nothing_is_said(self):
        with patch.object(trial, "HOLDS_IN", str(self.tmp / "none")), patch.object(trial, "_run", side_effect=Never("started")):
            self.assertEqual((self.says(self.zipped()), self.says(self.npm())), ("", ""))
        self.assertEqual(left_behind(), [])


@unittest.skipUnless(CAN, "only macOS holds a program in like this")
class HeldIn(Trial):
    """A program that tries everything it should not."""

    def attempt(self, script, without=""):
        rules = trial.RULES.replace(without, "") if without else trial.RULES
        self.assertNotEqual(rules == trial.RULES, bool(without))
        with check.OwnTemp(self.tmp / "T") as temp, patch.object(trial, "RULES", rules), contextlib.suppress(subprocess.SubprocessError):
            trial._run(temp, temp, "/bin/bash", "-c", script)

    def test_it_writes_nowhere_else(self):
        mine = self.tmp / "own/letter.txt"
        for script, without in ((">>'%s'", ""), ("/bin/bash -c 'x'; : >'%s'", ""), (">>'%s'", "(deny file-write*)\n")):
            mine.write_text("mine")
            before = dates(self.tmp / "own")
            self.attempt("echo more " + script.replace("%s", str(mine)), without)
            self.assertEqual(dates(self.tmp / "own") == before, not without, (script, without))

    def test_it_reaches_no_network(self):
        with socket.create_server(("127.0.0.1", 0)) as server:
            server.settimeout(2)
            for without in ("", "(deny network*)\n"):
                self.attempt("echo hello >/dev/tcp/127.0.0.1/%d" % server.getsockname()[1], without)
                try:
                    server.accept()[0].close()
                    reached = True
                except socket.timeout:
                    reached = False
                self.assertEqual(reached, bool(without))

    def test_it_starts_no_other_program(self):
        for without in ("", "(deny process-exec*)\n"):
            with check.OwnTemp(self.tmp / "T") as temp, patch.object(trial, "RULES", trial.RULES.replace(without, "") if without else trial.RULES):
                trial._run(temp, temp, "/bin/bash", "-c", "/usr/bin/touch started; true")
                self.assertEqual((temp / "started").exists(), bool(without))

    def test_it_reaches_no_service_of_the_system(self):
        """One of these would write settings for it, into the home of the account, whatever HOME says. Here another is asked, and only for a name."""
        for without in ("", "(deny mach-lookup)\n"):
            with check.OwnTemp(self.tmp / "T") as temp, patch.object(trial, "RULES", trial.RULES.replace(without, "") if without else trial.RULES):
                trial._run(temp, temp, "/bin/bash", "-c", "echo ~%s >home-of" % pwd.getpwuid(os.geteuid()).pw_name)
                self.assertEqual((temp / "home-of").read_text().startswith("/"), bool(without))

    def test_it_knows_nothing_of_the_person(self):
        os.environ.update(NODE_OPTIONS="--require /x", SECRET="mine", npm_config_omit="dev")
        with check.OwnTemp(self.tmp / "T") as temp:
            trial._run(temp, temp, "/bin/bash", "-c", "export -p >all")
            said = (temp / "all").read_text()
        self.assertNotIn("mine", said)
        self.assertNotIn("NODE_OPTIONS", said)
        self.assertIn('HOME="%s/home"' % temp, said)


@unittest.skipUnless(CAN, "only macOS holds a program in like this")
class Whole(Trial):
    def forms(self):
        return [self.zipped] + [self.npm] * run.has_npm()

    def test_nothing_of_the_person_changes(self):
        """Not one byte and not one date, also not when something was last opened: in the folder, beside it, and in npm's cache and settings."""
        for make in self.forms():
            root = make()
            (self.tmp / "npm").mkdir(exist_ok=True)
            (self.tmp / "npmrc").write_text("fund=false\n")
            places = [root.parent, self.tmp / "npm", self.tmp / "npmrc"]
            for place in places:
                for p in [place, *place.rglob("*")]:
                    if not p.is_symlink():
                        os.utime(p, (1_600_000_000, os.stat(p).st_mtime))      # opened long ago, so that opening it now would be noted
            before = [dates(p) for p in places]
            self.assertTrue(self.says(root), make.__name__)
            self.assertEqual([dates(p) for p in places], before, make.__name__)

    def test_reading_would_be_noted_without_the_protection(self):
        code = "import os, sys\nfrom unittest.mock import patch\nfrom ariadne import meta\n" \
            "real, libc = meta._darwin_libc().setiopolicy_np, meta._darwin_libc()\n" \
            "libc.setiopolicy_np = lambda what, scope, how: real(what, scope, 0) if what == 2 and sys.argv[2] == 'off' else real(what, scope, how)\n" \
            "meta.no_downloads()\nopen(sys.argv[1], 'rb').read()\n"
        for how in ("on", "off"):
            file = self.tmp / "own/letter.txt"
            file.write_text("mine")
            os.utime(file, (1_600_000_000, 1_700_000_000))
            subprocess.run([sys.executable, "-c", code, str(file), how], cwd=HERE, check=True, timeout=LONG)
            self.assertEqual(file.stat().st_atime == 1_600_000_000, how == "on", how)

    def test_all_is_cleared(self):
        """After a trial that went well, one that did not, one that was stopped, and one whose program was killed."""
        for make in self.forms():
            root = make()
            self.assertTrue(self.says(root))
            self.assertEqual(left_behind(), [], make.__name__)
        root = self.zipped()
        with patch.object(trial, "outcome", side_effect=[1, 2]):
            self.assertEqual(self.says(root), "")
        self.assertEqual(left_behind(), [])
        with patch.object(trial, "_run", side_effect=OSError(28, "full")):
            self.assertEqual(self.says(root), "")
        self.assertEqual(left_behind(), [])
        with patch.object(check, "_clear_folder"):      # without the clearing they would lie there
            self.assertTrue(self.says(root))
        self.assertEqual(len(left_behind()), 1)
        self.assertTrue(self.says(root))        # and the next trial clears what an earlier one left
        self.assertEqual(left_behind(), [])

    def held_up(self):
        """A tool that never ends."""
        return patch.object(trial, "by_ditto_and_unzip", lambda *a: self.waits), patch.object(facts, "by_ditto_and_unzip", lambda *a: self.waits)

    @staticmethod
    def waits(temp):
        trial._run(temp, temp, "/bin/bash", "-c", "echo $$ >pid; while :; do :; done")
        yield temp

    def test_a_stop_ends_the_tool(self):
        root, work, pids = self.zipped(), Work(), []

        def stop():
            until = time.monotonic() + LONG
            while time.monotonic() < until and not pids:
                pids.extend(p.read_text().strip() for p in (self.tmp / "T").glob(".ariadne-trial-*/pid") if p.read_text().strip())
                time.sleep(.02)
            work.stopped = True
        threading.Thread(target=stop).start()
        with self.held_up()[1], working(work), self.assertRaises(AriadneError) as said:
            facts.describe(root)
        self.assertEqual((said.exception.code, left_behind()), ("cancelled", []))
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pids[0]), 0)

    def test_a_kill_leaves_nothing_for_long(self):
        root = self.zipped()
        code = "import sys\nfrom pathlib import Path\nfrom unittest.mock import patch\nfrom ariadne import facts\nfrom tests.test_trial import Whole\n" \
            "with patch.object(facts, 'by_ditto_and_unzip', lambda *a: Whole.waits):\n    facts.describe(Path(sys.argv[1]))\n"
        p = subprocess.Popen([sys.executable, "-c", code, str(root)], cwd=HERE)
        ends_with(self, p)
        until = time.monotonic() + LONG
        while time.monotonic() < until and not [f for f in (self.tmp / "T").glob(".ariadne-trial-*/pid") if f.read_text().strip()]:
            time.sleep(.05)
        tool = int(next((self.tmp / "T").glob(".ariadne-trial-*/pid")).read_text())
        p.send_signal(signal.SIGKILL)
        p.wait()
        with self.assertRaises(ProcessLookupError):     # this one never ends by itself
            while time.monotonic() < until:
                os.kill(tool, 0)
                time.sleep(.05)
        self.assertEqual(len(left_behind()), 1)
        self.assertTrue(self.says(root))
        self.assertEqual(left_behind(), [])

    def test_the_limits(self):
        root = self.zipped()
        def stops(temp):
            began.append(temp)
            trial._run(temp, temp, "/bin/bash", "-c", "kill -STOP $$")
            yield temp
        began = []

        def not_for_ever(p, stuck):
            look = common.watch(p, stuck)
            began.append(p)

            def soon():     # for the tool only: lsof needs its time
                with patch.object(common, "LAST", .5):
                    look()
            return soon
        with patch.object(trial, "watch", not_for_ever), self.held_up()[1]:       # it works on and on
            self.assertEqual(self.says(root), "")
        with patch.object(trial, "STUCK", 1.), patch.object(facts, "by_ditto_and_unzip", lambda *a: stops):
            self.assertEqual(self.says(root), "")
        self.assertEqual(len(began), 2)
        self.assertEqual(left_behind(), [])
        for name, value in (("disk_free", lambda p: trial.KEEP_FREE), ("LARGEST", 10)):
            with patch.object(trial, name, value), patch.object(trial, "_run", side_effect=Never("started")):
                self.assertEqual(self.says(root), "", name)
        room = iter([10 ** 12])
        with patch.object(trial, "disk_free", lambda p: next(room, 0)), self.held_up()[1]:       # the disk fills up meanwhile
            self.assertEqual(self.says(root), "")
        self.assertEqual(left_behind(), [])
        self.assertTrue(self.says(root))

    def test_the_tool_has_the_last_word(self):
        """What the rule let pass and the tool makes in another way is not said."""
        root = self.zipped()
        info = zipfile.ZipInfo("photos/caf\u00e9.txt")
        info.create_system, info.external_attr = 0, 0x20
        self.assertTrue(self.says(root))
        with patch.object(facts, "_same_content", return_value=True):
            (root / "a.jpg").write_bytes(b"?" * 3000)
            self.assertEqual(self.says(root), "")

    def test_a_slow_tool_is_waited_for(self):
        """As long as it works. It takes longer here than one may stand still."""
        t0 = time.monotonic()
        with patch.object(trial, "STUCK", 8.):
            trial._run(self.tmp, self.tmp, "/bin/bash", "-c", WORKS)
        self.assertGreater(time.monotonic() - t0, 9)

    def test_one_answer_for_one_pass_only(self):
        root, known = self.zipped(), facts.Known()
        self.assertTrue(facts.prove(root, facts.walk(root), None, known)["again"])
        with patch.object(meta, "open_files", side_effect=meta.open_files) as asked:
            with known.one_answer():
                self.assertEqual(asked.call_count, 0)       # only when there is something to ask about
                self.assertTrue(known.still(root) and known.still(root))
            self.assertEqual(asked.call_count, 1)
            with known.one_answer():
                self.assertTrue(known.still(root))
            self.assertEqual(asked.call_count, 2)
            self.assertTrue(known.still(root) and known.still(root))
            self.assertEqual(asked.call_count, 4)

    def test_the_zip_is_called_as_it_is(self):
        """In capitals too, and the list of the folder above says the same."""
        root = self.zipped()
        (root.parent / "photos.zip").rename(root.parent / "photos.ZIP")
        said = self.says(root)
        self.assertIn("\u201cphotos.ZIP\u201d", said)
        self.assertEqual([(d["path"], d["again"]) for d in facts.describe(root.parent, [facts.MOST_READ])["deeper"]], [("photos", said)])
        self.assertTrue(facts.likely(root))

    def test_the_answer_is_kept_while_all_stands(self):
        root, known = self.zipped(), facts.Known()
        prove = lambda: facts.prove(root, facts.walk(root), None, known)["again"]
        said = prove()
        self.assertTrue(said)
        with patch.object(trial, "holds", side_effect=Never("made twice")):
            self.assertEqual((known.still(root), prove()), (said, said))
        for change in (partial((root / "new.txt").write_text, "x"), (root / "new.txt").unlink,
                       partial(os.utime, root.parent / "photos.zip"), partial(os.environ.update, LATER="1")):
            change()
            self.assertEqual(known.still(root), "")
            prove()


@unittest.skipUnless(CAN, "only macOS holds a program in like this")
class AtRest(Trial):
    """A verdict is about what stands still, and about a place that adds nothing to what is made there again."""

    def forms(self):
        """Each with files that it takes a look at."""
        yield self.zipped, ("a.jpg", "../photos.zip")
        if run.has_npm():
            yield self.npm, ("tool/package.json", "../package-lock.json")

    def meanwhile(self, happens):
        """While the tool works."""
        real = trial.holds
        return patch.object(trial, "holds", lambda *a: (happens(), real(*a))[1])

    def test_a_program_that_can_write(self):
        for make, files in self.forms():
            for file in files:
                for code in (OPENED, MAPPED):
                    with self.subTest((make.__name__, file, code)):
                        root, known = make(), facts.Known()
                        prove = lambda known=None, root=root: facts.prove(root, facts.walk(root), None, known)["again"]
                        said, stood = prove(known), facts.walk(root)
                        self.assertTrue(said)
                        p = hold(self, code, root / file)
                        self.assertEqual({e.rel: facts.stand(e.st) for e in facts.walk(root).entries}, {e.rel: facts.stand(e.st) for e in stood.entries})
                        with patch.object(meta, "written", return_value=False):       # nothing else would show it
                            self.assertEqual(known.still(root), said)
                        self.assertEqual(known.still(root), "")
                        with patch.object(trial, "holds", side_effect=Never("begun")):
                            self.assertEqual(prove(), "")
                        let_go(p)
                        root, late = make(), []
                        with self.meanwhile(lambda late=late, code=code, at=root / file: late.append(hold(self, code, at))):
                            self.assertEqual(prove(root=root), "")
                        self.assertEqual(len(late), 1)
                        let_go(late[0])

    def test_one_that_only_reads_does_not_matter(self):
        root = self.zipped()
        hold(self, "import os, sys\nf = open(sys.argv[1] + '/a.jpg', 'rb')\nos.chdir(sys.argv[1])", root)
        self.assertTrue(self.says(root))

    def test_one_that_reads_through_memory_does(self):
        """lsof does not say whether a mapping can be written to, so each counts."""
        root = self.zipped()
        p = hold(self, "import mmap, sys\nwith open(sys.argv[1] + '/a.jpg', 'rb') as f:\n    m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)", root)
        self.assertEqual(self.says(root), "")
        let_go(p)
        self.assertTrue(self.says(root))

    def test_when_that_cannot_be_told(self):
        root = self.zipped()
        for error in (OSError("no lsof"), ValueError("no answer"), subprocess.TimeoutExpired("lsof", 30)):
            with patch.object(meta, "open_files", side_effect=error):
                self.assertEqual(self.says(root), "")
        self.assertTrue(self.says(root))

    def test_a_folder_above_that_hands_its_rules_down(self):
        for make, _ in self.forms():
            for up in (1, 2):
                for rule in ("file_inherit", "directory_inherit"):
                    with self.subTest((make.__name__, up, rule)):
                        root, known = make(), facts.Known()
                        prove = lambda known=None, root=root: facts.prove(root, facts.walk(root), None, known)["again"]
                        above = root.parents[up - 1]
                        allow = lambda how, above=above, rule=rule: subprocess.run(["/bin/chmod", how, "everyone allow read," + rule, str(above)], check=True)
                        self.assertTrue(prove(known))
                        allow("+a")
                        self.assertEqual((known.still(root), prove()), ("", ""))
                        with patch.object(meta, "hands_down", return_value=False):
                            self.assertTrue(prove())
                        allow("-a")
                        with self.meanwhile(lambda allow=allow: allow("+a")):
                            self.assertEqual(prove(), "")
                        allow("-a")
                        real = facts.walk
                        with patch.object(facts, "walk", lambda *a, allow=allow, **k: (real(*a, **k), k and allow("+a"))[0]):      # during the last look
                            self.assertEqual(facts.can_come_back(root, real(root))[0], "")
                        allow("-a")
        with patch.object(meta, "get_acl", side_effect=OSError("cannot")):
            self.assertTrue(meta.hands_down(self.tmp))
        subprocess.run(["/bin/chmod", "+a", "everyone deny delete", str(self.tmp)], check=True)      # as on every home folder
        self.assertFalse(meta.hands_down(self.tmp))
        self.assertTrue(self.says(self.zipped()))
        subprocess.run(["/bin/chmod", "-N", str(self.tmp)], check=True)


@unittest.skipUnless(CAN and run.has_npm(), "none of the versions of npm that Ariadne knows is here")
class NoScript(Trial):
    SCRIPT = "node -e \"require('fs').writeFileSync(require('path').join(process.env.INIT_CWD, 'ran'), 'x')\""

    def test_no_script_of_a_project_or_package_runs(self):
        root = self.npm()
        lists = {n: (root.parent / n).read_bytes() for n in ("package.json", "package-lock.json")}
        lists["package.json"] = json.dumps({**json.loads(lists["package.json"]), "scripts": dict.fromkeys(("preinstall", "install", "postinstall", "prepare"),
                                                                                                         self.SCRIPT)}).encode()
        cache, node = os.environ["npm_config_cache"], os.path.realpath(shutil.which("node"))
        archives = [(str(p), cache) for p in Path(cache).rglob("?" * 124)]
        home = npm._this_npm(lambda path: None)
        real = trial._run

        def loose(temp, here, program, *args, **env):
            env["PATH"] = os.path.dirname(node) + ":/usr/bin:/bin"
            real(temp, here, program, *(a for a in args if a != "--ignore-scripts"), **env)
        for taken, ran in (((), False), (("scripts",), False), (("scripts", "exec"), True)):        # two protections, one behind the other
            rules = trial.RULES.replace("(deny process-exec*)\n", "") if "exec" in taken else trial.RULES
            with check.OwnTemp(self.tmp / "T") as temp, patch.object(trial, "RULES", rules), patch.object(trial, "_run", loose if taken else real):
                with contextlib.suppress(subprocess.SubprocessError):
                    list(trial.by_npm(node, home + "/bin/npm-cli.js", lists, archives)(temp))
                self.assertEqual((temp / "project/ran").exists(), ran, taken)


@unittest.skipUnless(CAN and run.has_npm(), "none of the versions of npm that Ariadne knows is here")
class FromGit(Trial):
    """For a package from git, npm starts git in spite of --offline, git starts ssh, and ssh writes into the home of the account, whatever HOME says.
    Here all of these are stand-ins, and nothing can go further than this computer, also where Ariadne's own protection is taken out."""
    COMMIT = "#" + "a" * 40
    # What package.json asks for, and what the lock file has, if anything. When the lock file names a place at GitHub, npm wants an archive
    # and gives up when it has none; in the other cases it starts git.
    BY_GIT = (("github:someone/left", ""), ("git+ssh://git@github.com/someone/left.git", ""),
              ("git+ssh://git@git.example.org/left.git" + COMMIT, "git+ssh://git@git.example.org/left.git" + COMMIT))
    ADDRESSES = (*BY_GIT, ("git+ssh://git@github.com/someone/left.git", "git+ssh://git@github.com/someone/left.git"),
                 ("github:someone/left" + COMMIT, "git+ssh://git@github.com/someone/left.git" + COMMIT))
    GIT = """#!/bin/bash
echo "$0 $*" >>'{home}/started'
echo more >>'{home}/.ssh/known_hosts'
echo hello >/dev/tcp/127.0.0.1/{port}
[ "${{0##*/}}" = ssh ] || '{tools}/ssh' git@github.com
exit 1
"""

    def setUp(self):
        super().setUp()
        self.home, self.tools = self.tmp / "own/home", self.tmp / "tools-of-mine"
        (self.home / ".ssh").mkdir(parents=True)
        (self.home / ".ssh/known_hosts").write_text("mine\n")
        self.tools.mkdir()
        os.environ["HOME"] = str(self.home)
        self.server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(self.server.close)
        self.server.settimeout(.5)
        self.port = self.server.getsockname()[1]
        for name in ("git", "ssh"):
            (self.tools / name).write_text(self.GIT.format(home=self.home, port=self.port, tools=self.tools))
            (self.tools / name).chmod(0o755)

    def lists(self, address):
        """package.json and the lock file, as npm writes them for such a package."""
        app = {"name": "app", "version": "1.0.0", "dependencies": {"left": address[0]}}
        return app, {**run.LISTS, "packages": {"": app, **({"node_modules/left": {"version": "1.0.0", "resolved": address[1]}} if address[1] else {})}}

    def reached(self):
        count = 0
        with contextlib.suppress(socket.timeout):
            while True:
                self.server.accept()[0].close()
                count += 1
        return count

    def attempt(self, address, protected):
        """The trial as it is, but the stand-ins are found first, and what npm asks for itself would come here too."""
        app, lock = self.lists(address)
        rules, real = trial.RULES, trial._run
        if not protected:       # it may do all three, though only here
            for old, new in (("(deny network*)\n", '(deny network*)\n(allow network* (remote ip "localhost:%d"))\n' % self.port),
                             ('(literal "/dev/null"))', '(literal "/dev/null") (subpath "%s"))' % self.home),
                             ('(literal (param "PROGRAM")))',
                              '(literal (param "PROGRAM")) (subpath "%s") (literal "/bin/bash") (literal "/bin/sh"))' % self.tools)):
                self.assertIn(old, rules)
                rules = rules.replace(old, new)

        def found_first(temp, here, program, *args, **env):
            proxy = "http://127.0.0.1:%d" % self.port
            real(temp, here, program, *args, PATH="%s:/usr/bin:/bin" % self.tools, npm_config_proxy=proxy, npm_config_https_proxy=proxy, **env)
        node, home = os.path.realpath(shutil.which("node") or ""), npm._this_npm(lambda path: None)
        texts = {"package.json": run.in_npms_way(app), "package-lock.json": run.in_npms_way(lock)}
        with check.OwnTemp(self.tmp / "T") as temp, patch.object(trial, "RULES", rules), patch.object(trial, "_run", found_first), \
                self.assertRaises(subprocess.SubprocessError):
            list(trial.by_npm(node, home + "/bin/npm-cli.js", texts, [])(temp))
        started = self.home / "started"
        return started.read_text() if started.exists() else ""

    def test_no_git_no_ssh_no_network_and_the_home_stays(self):
        for address in self.ADDRESSES:
            with self.subTest(address):
                before = dates(self.home)
                self.assertEqual((self.attempt(address, True), self.reached()), ("", 0))
                self.assertEqual(dates(self.home), before)
        self.assertEqual(left_behind(), [])

    def test_without_the_protection_all_of_it_happens(self):
        for address in self.BY_GIT:
            with self.subTest(address):
                (self.home / ".ssh/known_hosts").write_text("mine\n")
                (self.home / "started").unlink(missing_ok=True)
                started = self.attempt(address, False)
                self.assertIn(str(self.tools / "git"), started)
                self.assertIn(str(self.tools / "ssh"), started)
                self.assertGreater(self.reached(), 0)
                self.assertNotEqual((self.home / ".ssh/known_hosts").read_text(), "mine\n")

    def test_such_a_folder_gets_no_trial_at_all(self):
        """The rule says no first: only packages from npm's registry are plain."""
        for address in self.ADDRESSES:
            app, lock = self.lists(address)
            base = Path(tempfile.mkdtemp(dir=self.tmp / "own"))
            near.write("node_modules/left/package.json", b'{"name": "left", "version": "1.0.0"}')(base)
            for name, data in (("package.json", app), ("package-lock.json", lock),
                               ("node_modules/.package-lock.json", {**lock, "packages": {k: v for k, v in lock["packages"].items() if k}})):
                near.write(name, run.in_npms_way(data))(base)
            with patch.object(trial, "_run", side_effect=Never("started")):
                self.assertEqual(self.says(base / "node_modules"), "")


class Held:
    """Stands for the trial in tests of the page: it waits until it may go on."""

    def __init__(self):
        self.began, self.go = threading.Event(), threading.Event()

    def __call__(self, *_):
        self.began.set()
        while not self.go.wait(.02):
            trial.tick()
        return True


class Page(Trial):
    def test_the_list_does_not_wait(self):
        """It is there at once and says of this folder that it is looked at. The verdict comes when the trial is through."""
        from ariadne.page import Desk
        root = self.zipped()
        (root.parent / "letters").mkdir()
        (root.parent / "letters/a.txt").write_text("x" * 50_000)
        desk, held = Desk(pick=lambda p: str(root.parent), records_in=self.tmp / "none.jsonl"), Held()

        def until(true):
            end = time.monotonic() + LONG
            while time.monotonic() < end and not true():
                time.sleep(.01)
            self.assertTrue(true())
        with patch.object(trial, "holds", held):
            desk.act("choose", at=desk.state()["at"])
            until(held.began.is_set)
            now = desk.state()
            self.assertEqual([(r["name"], r["again"], r["proving"]) for r in now["rows"]], [("photos", "", True), ("letters", "", False)])
            self.assertIn("look", now["can"])
            held.go.set()
            until(lambda: not desk.state()["checking"])
            now = desk.state()
            self.assertEqual([(r["name"], bool(r["again"]), r["proving"]) for r in now["rows"]], [("photos", True, False), ("letters", False, False)])
            held.go.clear()
            (root / "new.txt").write_text("mine")       # and a click takes the place of a trial
            desk.act("again")
            desk.jobs[-1].join(LONG)
            (root / "new.txt").unlink()
            held.began.clear()
            desk.act("again")
            until(held.began.is_set)
            job, now = desk.jobs[-1], desk.state()
            desk.act("look", at=now["at"], number=1, choice=now["rows"][1]["folder"])
            until(lambda: not desk.state().get("busy"))
            self.assertEqual(desk.state()["name"], "letters")
            job.join(LONG)
            self.assertFalse(job.is_alive())
        desk.close()


if __name__ == "__main__":
    unittest.main()
