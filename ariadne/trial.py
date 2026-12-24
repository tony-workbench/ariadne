"""The tool itself makes the folder again, in a temporary folder of Ariadne's own, and what comes out is compared
with the folder as a backup is. Only then may Ariadne say that the folder can come back.

macOS holds the tool in: it can write nowhere but in that temporary folder, reach no network and start no other
program. Where macOS cannot do that, there is no trial, and so no verdict.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, NamedTuple, Set, Tuple

from . import archive, check, meta
from .common import CHUNK, STUCK, AriadneError, canonical_digest, disk_free, open_regular, tick, watch
from .scan import scan_tree

HOLDS_IN = "/usr/bin/sandbox-exec"
RULES = """(version 1)
(allow default)
(deny network*)
(deny mach-lookup)
(deny file-write*)
(allow file-write* (subpath (param "TEMP")) (literal "/dev/null"))
(deny process-exec*)
(allow process-exec* (literal (param "PROGRAM")))
"""
# The tool ends with Ariadne, however that ends: then the pipe closes that this small program of the system waits at.
WITH_US = 'exec 3<&0 </dev/null; (read -r _ <&3; kill -9 0) & exec 3<&- "$@"'
LARGEST = 4_000_000_000     # bytes of a folder; for a larger one there is no trial
KEEP_FREE = 2_000_000_000   # bytes that stay free on the disk of the temporary folder, whatever happens
NOT_COMPARED = ("mtime_ns", "created_ns", "gid", "extra", "extra_bytes", "flags")


class Made(NamedTuple):
    """What a form found out: the sentence, how the tool does it, and the most room that takes.
    again gets an empty folder and gives each folder that came out."""
    said: str
    again: Callable[[Path], Iterable[Path]]
    room: int


def outcome(root: Path, view: Set[str]) -> str:
    """One digest of names, contents, permissions, links and all that hangs on them. Dates and download notes are left out: the sentence names them as lost."""
    seen = scan_tree(root)

    def of(rec: Dict[str, Any]) -> Dict[str, Any]:
        return dict({k: v for k, v in rec.items() if k not in NOT_COMPARED},
                    extra={k: v for k, v in rec.get("extra", {}).items() if k not in meta.SYSTEM_MARKS}, flags=rec.get("flags", 0) & ~meta.SYSTEM_FLAGS)
    return canonical_digest({kind: [of(r) for r in seen[kind] if r["path"] not in view] for kind in archive.KINDS})


def holds(root: Path, made: Made, view: Set[str]) -> bool:
    """Whether everything the tool makes is the folder. No for whatever goes wrong: then nothing is known."""
    place = Path(os.path.realpath(tempfile.gettempdir()))
    if not os.access(HOLDS_IN, os.X_OK) or made.room > 2 * LARGEST or disk_free(place) < made.room + made.room // 100 + KEEP_FREE:
        return False
    try:
        check.clear_leftovers(place)
        with check.OwnTemp(place) as temp:
            mine, count = outcome(root, view), 0
            for folder in made.again(temp):
                count += 1
                if outcome(folder, view) != mine:
                    return False
            return count > 0
    except AriadneError as exc:
        if exc.code == "cancelled":
            raise
        return False
    except (OSError, subprocess.SubprocessError):
        return False


def _run(temp: Path, here: Path, program: str, *args: str, **env: str) -> None:
    """Starts one tool, held in, with nothing of the person's own settings. An error when it is not content, gets stuck, never ends or fills the disk."""
    for name in ("home", "tmp"):
        (temp / name).mkdir(exist_ok=True)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(temp / "home"), "TMPDIR": str(temp / "tmp"), "LANG": "en_US.UTF-8", **env}
    command = ["/bin/sh", "-c", WITH_US, "sh", HOLDS_IN, "-D", "TEMP=" + str(temp), "-D", "PROGRAM=" + program, "-p", RULES, program, *args]
    with subprocess.Popen(command, cwd=here, env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          start_new_session=True) as p:
        look = watch(p, STUCK)
        try:
            while True:
                try:
                    if p.wait(.1):
                        raise subprocess.SubprocessError("not content")
                    return
                except subprocess.TimeoutExpired:
                    tick()
                    look()
                    if disk_free(temp) < KEEP_FREE // 2:
                        raise subprocess.SubprocessError("too large") from None
        finally:
            p.kill()


def by_ditto_and_unzip(zipped: Path, inside: str, name: str) -> Callable[[Path], Iterator[Path]]:
    """Each of the two for itself. inside is the folder in the zip, or nothing when its files lie at the top."""
    def again(temp: Path) -> Iterator[Path]:
        link = temp / "it.zip"      # unzip takes some letters in a name for patterns
        link.symlink_to(zipped)
        for program, before, after in (("/usr/bin/ditto", ["-x", "-k", str(link)], []), ("/usr/bin/unzip", ["-qn", str(link), "-d"], [])):
            into = temp / os.path.basename(program)
            into.mkdir()
            if not inside:
                into = into / name
                into.mkdir()
            _run(temp, temp, program, *before, str(into), *after)
            yield into / inside if inside else into
    return again


def by_npm(node: str, cli: str, lists: Dict[str, bytes], archives: List[Tuple[str, str]]) -> Callable[[Path], Iterator[Path]]:
    """npm ci with copies of the lists and of just the downloads it needs. lists: name and text; archives: where one lies in npm's cache, and that cache."""
    def again(temp: Path) -> Iterator[Path]:
        project, cache = temp / "project", temp / "cache"
        project.mkdir()
        for name, raw in lists.items():
            (project / name).write_bytes(raw)
        for path, below in archives:
            to = cache / os.path.relpath(path, below)
            to.parent.mkdir(parents=True, exist_ok=True)
            with open_regular(path) as mine, open(to, "wb") as copy:
                for block in iter(lambda mine=mine: mine.read(CHUNK), b""):
                    tick()
                    copy.write(block)
        _run(temp, project, node, cli, "ci", "--offline", "--ignore-scripts", "--no-audit", "--no-fund", npm_config_cache=str(cache),
             npm_config_userconfig=str(temp / "home/.npmrc"), npm_config_globalconfig=str(temp / "home/npmrc"), npm_config_update_notifier="false")
        yield project / "node_modules"
    return again
