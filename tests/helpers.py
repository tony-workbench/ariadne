"""A small made-up folder for each test, and the two things several tests need."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, Dict, Tuple
from unittest.mock import patch

from ariadne import archive, bring, check, meta
from ariadne.common import open_regular
from ariadne.scan import scan_tree

LONG = 900      # seconds until a test gives up on something that hangs. A busy computer is slow, not wrong, so nothing is ever this near


# Lines of shell that take twelve seconds by the clock. This one only uses the processor
WORKS = "s=$SECONDS; while [ $((SECONDS-s)) -lt 12 ]; do :; done; "

# The program, with its last arguments, but in the step of a backup that is named first it goes on only to its middle: there it makes the file that is
# named second, and waits until it is stopped. So a stop comes neither too early nor too late, however busy the computer is.
HELD = """if 1:
    import signal, sys, time
    from pathlib import Path
    from ariadne import __main__, check, common, page
    for name in __main__.ENDS:       # whoever began the tests may have told them to ignore some, as nohup does
        signal.signal(getattr(signal, name), signal.SIG_DFL)
    step, sign, read, now, real = sys.argv[1], Path(sys.argv[2]), 0, "", check.make_backup
    class Held(common.Work):
        @property
        def bytes(self):
            return self.so_far
        @bytes.setter
        def bytes(self, n):
            global read
            read, self.so_far = read + max(0, n - getattr(self, "so_far", 0)), n
            if now == step and read > 30_000_000:
                sign.touch()
                while not self.stopped:
                    time.sleep(.005)
    def make_backup(root, place, trial, told):
        def tell(name):
            global now, read
            told(name)
            now, read = name, 0
        return real(root, place, trial, tell)
    __main__.Work = page.Work = Held
    check.make_backup = make_backup
    sys.exit(__main__.main(sys.argv[3:]))
"""


def ends_with(test: unittest.TestCase, p: subprocess.Popen) -> None:
    """However the test ends, the program it began does not outlive it."""
    test.addCleanup(p.wait)
    test.addCleanup(p.kill)


def until_held(test: unittest.TestCase, p: subprocess.Popen, sign: Path) -> None:
    until = time.monotonic() + LONG
    while not sign.exists():
        test.assertIsNone(p.poll(), "it ended before it was stopped")
        test.assertLess(time.monotonic(), until)
        time.sleep(.005)


def on_disk(root: Path) -> None:
    """Until all of it lies on the disk, however busy that is: before that macOS counts other blocks for a file. sync only asks for it."""
    for path in root.rglob("*"):
        if path.is_file() and not path.is_symlink():
            with open(path, "rb") as f:
                os.fsync(f.fileno())


def lsof_that(does: str):
    """A stand-in for lsof: a line of shell that runs first. "$@" is the real one with what it is asked."""
    real = meta.ask

    def ask(command, *how):
        return real(["/bin/sh", "-c", does, "sh", *command] if command[0] == "/usr/sbin/lsof" else command, *how)
    return patch.object(meta, "ask", ask)


def pack(root: Path, manifest: Dict[str, Any], dest: Path) -> Path:
    with open(dest, "x+b") as raw:
        archive.write(raw, root, manifest)
    return dest


def unpack_and_check(path: Path, manifest: Dict[str, Any], target: Path) -> Dict[str, Any]:
    with open_regular(path) as raw:
        return archive.unpack_open(raw, manifest, target)


def tree_state(root: Path) -> Tuple:
    """Everything stat can tell about a tree; any write, rename or attribute change shows."""
    return tuple(sorted((p, st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns) for p, st in meta.tree(root)))


class Never(BaseException):
    """For what must not happen. Not an Exception, as the program takes any of those for "cannot be proven"."""


def hold(test: unittest.TestCase, code: str, path: Path) -> subprocess.Popen:
    """Another program that holds something at path until it is told to stop."""
    p = subprocess.Popen([sys.executable, "-c", code + "\nprint('ready', flush=True)\nsys.stdin.read()", str(path)],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert p.stdin and p.stdout
    test.addCleanup(p.stdout.close)
    test.addCleanup(p.wait)
    test.addCleanup(p.stdin.close)
    test.assertEqual(p.stdout.readline().strip(), "ready")
    return p


def let_go(p: subprocess.Popen) -> None:
    assert p.stdin
    p.stdin.close()
    p.wait()


# Writes into the file through memory, and holds on to it. Others read the new content, and no date has changed.
MAPPED = "import mmap, sys\nwith open(sys.argv[1], 'r+b') as f:\n    m = mmap.mmap(f.fileno(), 0)\nm[0:4] = b'mine'"
OPENED = "import sys\nf = open(sys.argv[1], 'ab')"


class Workspace(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="ariadne-test-")))
        self.addCleanup(self._clear)
        self.root, self.place = self.tmp / "chosen/Old laptop", self.tmp / "place"
        (self.root / "logs").mkdir(parents=True)
        self.place.mkdir()
        (self.root / "note.txt").write_text("Grandma's soup: two bay leaves\n")
        (self.root / "budget.csv").write_text("date,what,cost\n" * 200)
        (self.root / "READ ME.txt").write_text("Nothing here belongs to anyone.\n")
        (self.root / "logs/app-01.log").write_text("a line\n" * 3000)

    def _clear(self) -> None:
        meta.unlock(self.tmp)
        shutil.rmtree(self.tmp)

    def there_and_back(self) -> Path:
        """Backed up with the test that belongs to it, then brought back beside the original."""
        done = check.make_backup(self.root, self.place)
        return Path(bring.bring_back(Path(done["backup"]), self.place)["folder"])

    def digest(self, root: Path) -> str:
        manifest = scan_tree(root)
        return archive.manifest_digest(manifest)
