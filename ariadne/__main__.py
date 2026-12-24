"""Command line. Without a command it opens the page for checking a folder of your own."""

from __future__ import annotations

import argparse
import contextlib
import errno
import json
import os
import select
import signal
import sys
import tempfile
import time
import webbrowser
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import __version__, bring, check, meta, records
from .common import AriadneError, Work, in_words, plain, working
from .guard import Door
from .page import Desk, fit, in_trash, no_trash, serve

ENDS = ("SIGINT", "SIGTERM", "SIGHUP")      # Ctrl-C, a shutdown, and closing the window


class Ending:
    """Notes that the program should end. The copies it made are cleared first, so nothing is cut short."""

    def __init__(self, work: Optional[Work] = None) -> None:
        self.signal = 0
        self.work = work
        for name in ENDS:
            signal.signal(getattr(signal, name), self._note)

    def _note(self, number: int, frame: Any) -> None:
        self.signal = self.signal or number
        if self.work:
            self.work.stopped = True


def say(text: str) -> None:
    """For people. The window may be closed already."""
    with contextlib.suppress(OSError):
        print(plain(text), file=sys.stderr, flush=True)


def page(args: argparse.Namespace) -> int:
    ending, door = Ending(), Door()
    desk = Desk(folder=args.folder, place=args.to)
    try:
        httpd = serve(desk, door, args.port)
    except OSError as exc:
        desk.close()
        if exc.errno in (errno.EADDRINUSE, errno.EACCES):
            raise AriadneError("port", "Port %d is %s. Leave --port out and Ariadne finds a free one."
                               % (args.port, "in use" if exc.errno == errno.EADDRINUSE else "not allowed")) from None
        raise

    def open_page() -> None:
        url = "http://127.0.0.1:%d/#%s" % (httpd.server_address[1], door.new_secret())
        print(("Ariadne is ready. Open this address in your browser: %s" if args.no_browser else "Ariadne is open in your browser: %s") % url)
        print("This address works once. Press Return for a new one.\n"
              "Keep this window open. Close it when you are done.", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
    open_page()
    typed = sys.stdin if sys.stdin is not None and sys.stdin.isatty() else None
    while not ending.signal:
        if typed is None:
            time.sleep(.2)
        elif select.select([typed], [], [], .2)[0]:
            if typed.readline():
                open_page()
            else:
                typed = None
    desk.close()
    httpd.shutdown()
    httpd.server_close()
    return 0


def back_up(args: argparse.Namespace) -> int:
    seen = check.look(Path(args.folder))
    if seen["refused"]:
        for r in check.grouped(seen["refused"]):
            more = r["count"] - len(r["where"])
            say("%s  %s" % (r["message"], ", ".join(_named(w, args.folder) for w in r["where"]) + (", and %d more" % more if more else "")))
        return 1
    no_trash(args.to)
    done = check.make_backup(Path(args.folder), Path(args.to), _folder(args.test_on), lambda step: say(step + "..."))
    records.Records().add(done)
    if done["versions"]:
        say("Older versions of documents, as in File > Revert To, are not in the backup."
            + (" Documents here that have some: %d." % done["versions"] if done["versions"] > 0 else ""))
    for one in done["partly"]:
        say(one["text"] + one.get("how", ""))
    _only_in_memory(done)
    return show(done)


def test_again(args: argparse.Namespace) -> int:
    """Ends with 1 as well when the backup is fine and the folder is no longer what it was, or the backup is in the Trash."""
    known = records.Records()
    done = bring.test_again(Path(args.backup), _folder(args.test_on), lambda step: say("testing..."))
    known.tested(done)
    from_ = known.of(done["digest"])
    folder = str(check.real_folder(Path(args.original))) if args.original else from_["folder"] if from_ else ""
    state, trash = "unknown", in_trash(done["backup"])
    if trash:       # not compared: whatever came out, the original may not go
        say("The backup is in the Trash. Put it back before you delete anything.")
    # Asked before the last look, as that can take long. One broken disk would take both; nobody can say so about an original that is not there
    same = meta.same_disk(Path(done["backup"]).parent, Path(folder)) if folder and os.path.isdir(folder) else None
    if folder and not trash:
        say("comparing...")
        state = check.still(dict(done, folder=folder))["state"]
        if state == "same":
            known.add(dict(done, folder=folder))
    if same:
        say("The backup is on the same disk as the original. Copy it to another disk before you delete anything.")
    _only_in_memory(done)
    show(dict(done, original=folder, original_is=state, same_disk=same, in_trash=trash))
    return 0 if not trash and (state in ("same", "unknown") or state == "away" and not args.original) else 1


def bring_back(args: argparse.Namespace) -> int:
    to = Path(os.path.abspath(args.new_folder))
    if not to.name:
        raise AriadneError("target_exists", "Name a new folder that is not there yet.")
    if not os.path.lexists(to):
        fits = fit(Path(args.backup), to.parent, to.name)
        if fits["enough"]:      # else it is said with the refusal
            say("It needs up to %s in %s. %s is free there." % (check._mb(fits["need"]), to.parent, check._mb(fits["free"])))
    done = bring.bring_back(Path(args.backup), to.parent, to.name, lambda step: say("unpacking and comparing..."))
    if not done["from_disk"]:
        say(bring.KEEP)
    return show(done)


def _only_in_memory(done: Dict[str, Any]) -> None:
    if not done["from_disk"]:
        say("This could not be read from the disk itself, only from the memory of this computer. Connect the disk again, or restart, "
            "then use test-again before you delete anything. If this comes again, use another disk.")


def _named(rel: str, folder: str) -> str:
    """The folder itself by its name."""
    return os.path.basename(os.path.realpath(folder)) if rel == "." else rel


def _folder(path: Optional[str]) -> Optional[Path]:
    return Path(path) if path else None


def show(done: Dict[str, Any]) -> int:
    done = {k: v for k, v in done.items() if k not in ("reads", "looked")}      # which are for the page
    print("\n".join(plain(line) for line in json.dumps(done, indent=1, ensure_ascii=False).split("\n")))
    return 0


def stoppable(command: Callable[[argparse.Namespace], int], args: argparse.Namespace) -> int:
    work = Work()
    work.tell = lambda about: say("still waiting for macOS to say %s..." % about)
    ending = Ending(work)
    try:
        with working(work):
            return command(args)
    except AriadneError as exc:
        if exc.code != "cancelled":
            raise
        say(exc.message)
        return 128 + ending.signal


def port(text: str) -> int:
    if not text.isdigit() or int(text) > 65535:
        raise argparse.ArgumentTypeError("a number from 0 to 65535")
    return int(text)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="ariadne", description="Make a backup of a folder and prove it with a trial restore. "
                                                             "The folder is only read.")
    ap.add_argument("--version", action="version", version="Ariadne " + __version__)
    ap.add_argument("--folder", help="start with this folder instead of asking")
    ap.add_argument("--to", help="put backups here instead of asking")
    ap.add_argument("--port", type=port, default=0, help="default: any free port")
    ap.add_argument("--no-browser", action="store_true", help="only print the address")
    sub = ap.add_subparsers(dest="command")
    b = sub.add_parser("back-up", help="the same without a page, for scripts")
    b.add_argument("folder")
    b.add_argument("to")
    b.add_argument("--test-on", help="a folder on the disk to use for the trial restore")
    b.set_defaults(run=back_up)
    t = sub.add_parser("test-again", help="unpack a backup from earlier as a test and compare it with its own list")
    t.add_argument("backup")
    t.add_argument("--original", help="compare it with this folder too")
    t.add_argument("--test-on", help="a folder on the disk to use for the test")
    t.set_defaults(run=test_again)
    r = sub.add_parser("bring-back", help="unpack a backup into a new folder, with everything it holds")
    r.add_argument("backup")
    r.add_argument("new_folder", help="must not exist yet")
    r.set_defaults(run=bring_back)
    args = ap.parse_args(argv)
    try:
        check.clear_leftovers(Path(tempfile.gettempdir()))
        return stoppable(args.run, args) if args.command else page(args)
    except (AriadneError, OSError) as exc:
        said = in_words(exc)
        where = said.detail.get("rel_path")
        where = _named(where, args.folder) if where and args.folder else where
        say(said.message + (" (%s)" % where if where else ""))
        return 1


if __name__ == "__main__":
    sys.exit(main())
