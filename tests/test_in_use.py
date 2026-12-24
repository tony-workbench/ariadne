"""A folder that a program still works in is not backed up, and a backup is on the disk before it is called one."""

import fcntl
import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from ariadne import check, common, meta
from ariadne.common import AriadneError
from tests.helpers import LONG, MAPPED, OPENED, WORKS, Workspace, hold, let_go, lsof_that


class InUse(Workspace):
    def hold(self, code):
        return hold(self, code, self.root)

    def refused(self, code):
        with self.assertRaises(AriadneError) as cm:
            check.make_backup(self.root, self.place)
        self.assertEqual((cm.exception.code, list(self.place.iterdir())), (code, []))

    def test_file_open_for_writing(self):
        p = self.hold("import sys\nf = open(sys.argv[1] + '/logs/app-01.log', 'ab')")
        self.refused("still_open")
        let_go(p)
        check.make_backup(self.root, self.place)

    def test_folder_held_open(self):
        self.hold("import os, sys\nos.chdir(sys.argv[1] + '/logs')")
        self.refused("still_open")

    def test_file_mapped_into_memory(self):
        self.hold("import mmap, sys\nwith open(sys.argv[1] + '/logs/app-01.log', 'r+b') as f:\n    m = mmap.mmap(f.fileno(), 0)")
        self.refused("still_open")

    def test_reading_is_no_matter(self):
        self.hold("import sys\nf = open(sys.argv[1] + '/logs/app-01.log', 'rb')")
        check.make_backup(self.root, self.place)

    def test_when_that_cannot_be_told(self):
        with patch.object(meta, "open_files", side_effect=OSError("no lsof")), patch.object(meta, "_proc_handles", side_effect=OSError("no /proc")):
            self.refused("cannot_check_open")

    def test_a_change_while_the_backup_is_read_the_last_time(self):
        """That takes long with a large one. Of the folder, or of the backup itself right after it was read, through memory."""
        real = check.OwnFile.digest
        for of, code in (("the folder", "changed"), ("the backup", "archive_changed")):
            calls = []

            def late(made, of=of, calls=calls):
                said = real(made)
                calls.append(said)
                if len(calls) == 2:
                    if of == "the folder":
                        (self.root / "budget.csv").write_text("other")
                    else:
                        let_go(hold(self, MAPPED, made.path))
                return said
            with self.subTest(of), patch.object(check.OwnFile, "digest", late):
                self.refused(code)
                self.assertEqual(len(calls), 2)
        check.make_backup(self.root, self.place)

    def test_a_change_after_the_last_comparison(self):
        """Something changes the folder and lets go, just before the backup gets its name."""
        real, calls = meta.in_use, []

        def late(root):
            calls.append(root)
            if len(calls) == 2:
                (root / "budget.csv").write_text("other")
            return real(root)
        with patch.object(meta, "in_use", late):
            self.refused("changed")
        self.assertEqual(len(calls), 2)

    def test_backed_up_is_not_said_meanwhile(self):
        """Neither of a folder nor of a backup that a program can write into, also when it began while the two were read."""
        done = check.make_backup(self.root, self.place)
        for at in (self.root / "budget.csv", self.root / "logs/app-01.log", done["backup"]):
            for code in (OPENED, MAPPED):
                before, dates, raw, real = [], check.as_it_stands(self.root), Path(at).read_bytes(), check.same_file

                def meanwhile(*args, code=code, at=at, before=before, real=real):
                    said = real(*args)
                    before.append(hold(self, code, at))
                    return said
                with self.subTest((str(at), code)), patch.object(check, "same_file", meanwhile):
                    self.assertEqual(check.still(done)["state"], "open")
                    if meta.MAC:        # there the dates alone do not show it
                        self.assertEqual(check.as_it_stands(self.root), dates)
                let_go(before[0])
                if code == MAPPED:
                    self.assertNotEqual(check.still(done)["state"], "same")
                    Path(at).write_bytes(raw)
                    done = dict(done, content=check.content(check.scan_tree(self.root), set()))
        self.assertEqual(check.still(done)["state"], "same")
        with patch.object(meta, "open_files", side_effect=OSError("no lsof")), patch.object(meta, "_proc_handles", side_effect=OSError("no /proc")):
            self.assertEqual(check.still(done)["state"], "open")
        self.hold("import os, sys\nos.chdir(sys.argv[1] + '/logs')")        # a window or a terminal that only stands there
        self.assertEqual(check.still(done)["state"], "same")


    def test_the_backup_is_looked_at_once_more(self):
        """A program changes the backup through memory right after it was read, and lets go."""
        done, real = check.make_backup(self.root, self.place), check.same_file
        for change, state in ((lambda: let_go(hold(self, MAPPED, done["backup"])), "damaged"), (lambda: os.unlink(done["backup"]), "gone")):
            raw = Path(done["backup"]).read_bytes()

            def meanwhile(*args, change=change):
                said = real(*args)
                change()
                return said
            with patch.object(check, "same_file", meanwhile):
                self.assertEqual(check.still(done)["state"], state)
            Path(done["backup"]).write_bytes(raw)
            self.assertEqual(check.still(done)["state"], "same")

    @unittest.skipUnless(meta.MAC, "lsof is asked on macOS only")
    def test_lsof_without_an_answer_is_not_asked_again_and_again(self):
        """Each time can take minutes. Until it answers nobody knows, so all that is asked meanwhile counts as in use."""
        self.addCleanup(meta._failed.clear)
        real, asked = meta.ask, []

        def ends_with(code, out=None):
            def ask(command, *how):
                if command[0] != "/usr/sbin/lsof":
                    return real(command, *how)
                asked.append(command)
                if code is None:
                    raise subprocess.TimeoutExpired(command, 30)
                done = real(command, *how)
                return subprocess.CompletedProcess(command, code, done.stdout if out is None else out)
            return patch.object(meta, "ask", ask)
        for code, out in ((None, None), (0, ""), (1, None), (-9, None)):        # silent, empty, with an error, killed
            meta._failed.clear()
            asked.clear()
            with self.subTest((code, out)), ends_with(code, out):
                for _ in range(5):
                    with self.assertRaises(AriadneError):
                        meta.written(self.root)
                self.assertEqual(len(asked), 1)
                meta._failed[0] -= meta.PAUSE       # a minute later
                with self.assertRaises(AriadneError):
                    meta.written(self.root)
                self.assertEqual(len(asked), 2)
        with self.assertRaises(AriadneError):       # it would answer again, but the pause is not over
            meta.written(self.root)
        self.assertFalse(meta.in_use(self.root))        # somebody who clicks gets a new answer, and it ends the pause
        self.assertFalse(meta.written(self.root))
        for code, out in ((None, None), (0, ""), (1, None), (1, "p%d\nftxt\n" % os.getpid()), (-9, None)):      # one is half a list that names only us
            with self.subTest((code, out)), ends_with(code, out):
                self.refused("cannot_check_open")


SAYS = "i=0; while [ $i -lt 24 ]; do i=$((i+1)); echo z; sleep .5; done; "


@unittest.skipUnless(meta.MAC, "lsof is asked on macOS only")
class SlowOrStuck(Workspace):
    """A busy Mac is slow, and that is no reason to give up. One that does nothing any more is."""

    def setUp(self):
        super().setUp()
        self.addCleanup(meta._failed.clear)

    def test_a_slow_answer_is_waited_for(self):
        """Longer than the time after which nothing may stand still. Once it says something now and then, once it only uses the processor,
        in the process that is asked. What it says in the end is what lsof said right before, with all the time it wanted: how long that
        one is quiet is up to the Mac."""
        kept = self.tmp / "kept"
        for does, worked in ((SAYS, lambda pid: ()), (WORKS, common._worked)):
            for held in (False, True):
                p = hold(self, OPENED, self.root / "budget.csv") if held else None
                with lsof_that('"$@" >"%s" && cat "%s"' % (kept, kept)):
                    self.assertEqual(meta.in_use(self.root), held)
                t0 = time.monotonic()
                with self.subTest((does, held)), patch.object(meta, "STUCK", 8.), patch.object(common, "_worked", worked), \
                        lsof_that(does + 'cat "%s"' % kept):
                    self.assertEqual(meta.in_use(self.root), held)
                    self.assertGreater(time.monotonic() - t0, 9)
                if p:
                    let_go(p)

    def refused(self, does):
        meta._failed.clear()        # or it is not even asked
        with lsof_that(does), self.assertRaises(AriadneError) as cm:
            check.make_backup(self.root, self.place)
        self.assertEqual((cm.exception.code, list(self.place.iterdir())), ("cannot_check_open", []))
        meta._failed.clear()
        with lsof_that(does), self.assertRaises(AriadneError):      # and no verdict either
            meta.written(self.root)

    def test_one_that_is_stuck_is_a_refusal(self):
        """Also after a whole answer, as nobody knows that it was whole."""
        for before in ("", '"$@"; ', '"$@"; exec >&-; '):
            with self.subTest(before), patch.object(meta, "STUCK", 1.):
                self.refused(before + "exec sleep %d" % LONG)
        with patch.object(meta, "STUCK", 1.):       # it ended, but something it began still holds the line
            self.refused('"$@"; sleep 40 & exit 0')

    def test_one_that_never_comes_to_an_end_is_a_refusal(self):
        with patch.object(common, "LAST", 2.):
            self.refused("while :; do echo z; done")

    def test_a_stop_while_it_is_waited_for(self):
        work, said = common.Work(), []

        def tell(about):
            said.append((about, work.waits))
            work.stopped = True
        work.tell = tell
        t0 = time.monotonic()
        with patch.object(common, "SOON", .3), lsof_that("exec sleep %d" % LONG), common.working(work), self.assertRaises(AriadneError) as cm:
            check.make_backup(self.root, self.place)
        self.assertEqual((cm.exception.code, said, work.waits), ("cancelled", [("which files are open",) * 2], ""))
        self.assertLess(time.monotonic() - t0, LONG)
        self.assertEqual(list(self.place.iterdir()), [])


@unittest.skipUnless(meta.MAC, "lsof is asked on macOS only")
class CtrlC(Workspace):
    def test_in_a_terminal_it_reaches_lsof_too(self):
        """It is a stop, not an answer that did not come."""
        asked = self.tmp / "asked"
        code = "import sys\nfrom ariadne.__main__ import main\nfrom tests.helpers import lsof_that\n" \
            "with lsof_that('echo > \"%s\"; exec sleep %d'):\n    sys.exit(main(sys.argv[1:]))\n" % (asked, LONG)
        p = subprocess.Popen([sys.executable, "-c", code, "back-up", str(self.root), str(self.place)], cwd=Path(__file__).parents[1], start_new_session=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: p.poll() is None and os.killpg(p.pid, signal.SIGKILL))      # with the stand-in it began
        until = time.monotonic() + LONG
        while not asked.exists() and time.monotonic() < until:
            time.sleep(.02)
        time.sleep(.3)      # the shell has become the sleep then
        os.killpg(p.pid, signal.SIGINT)
        out, said = p.communicate(timeout=LONG)
        self.assertEqual((p.returncode, out, said.splitlines()[-1:]), (130, "", ["Stopped. Nothing was kept, and the folder is as it was."]), said)
        self.assertEqual(list(self.place.iterdir()), [])


class OnTheDisk(Workspace):
    def test_the_backup_is_stored_before_it_gets_its_name(self):
        order, sync, name = [], check.full_sync, meta.rename_new
        with patch.object(check, "full_sync", lambda fd: (order.append(os.fstat(fd).st_ino), sync(fd))), \
                patch.object(meta, "rename_new", lambda a, b: (order.append("named"), name(a, b))):
            done = check.make_backup(self.root, self.place)
        self.assertEqual(order, [os.lstat(done["backup"]).st_ino, "named"])

    @unittest.skipUnless(meta.MAC, "F_FULLFSYNC is a macOS command")
    def test_macos_empties_the_cache_of_the_drive(self):
        real, commands = fcntl.fcntl, []
        with patch.object(common.fcntl, "fcntl", lambda fd, c, *a: (commands.append(c), real(fd, c, *a))[1]):
            check.make_backup(self.root, self.place)
        self.assertIn(fcntl.F_FULLFSYNC, commands)


if __name__ == "__main__":
    unittest.main()
