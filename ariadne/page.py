"""The page for checking a folder: a small server on 127.0.0.1 for one person.

A folder is chosen in the system's own window, which this server opens. No path from the page is
ever used: it repeats what it shows, and that has to be the same as what the server is about to use.

What the page says about a folder can be out of date a moment later. So each time it is shown, also when
its window comes to the front again, it asks for "again", and until all is read once more it says "Checking".
"""

from __future__ import annotations

import contextlib
import os
import pkgutil
import stat
import subprocess
import sys
import threading
import time
from collections import Counter
from http import HTTPStatus
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Type

from . import archive, bring, check, disk, facts, guard, meta, partly, records, shared, versions
from .common import STUCK, AriadneError, Work, ask, begin, disk_free, in_words, open_regular, rest, tick, working

FILES = {"/": ("folder.html", "text/html; charset=utf-8"), "/page.css": ("page.css", "text/css"),
         "/folder.js": ("folder.js", "text/javascript")}
MOST_ROWS = 200
MOST_DEEPER = 10
MOST_KEPT = 100
START = ["choose", "backups", "test-again", "bring-back"]
SHOWN = {"look", "put", "test-on", "back-up", "show-backup", "show-original", "show-it", "look-again", "compare",
         "bring-this", "bring-now", "bring-to", "older"}     # clicks about something the page shows
STEPS = SHOWN | {"choose", "back", "stop", "again", "test-again", "bring-back", "backups", "clear"}
ELSEWHERE = ("inside", "in_trash", "no_access", "no_disk_space", "trial_disk", "missing", "too_large", "name", "disk_error", "file_limit")
NOT_THE_SAME = {"gone": "The backup is not there any more.", "damaged": "It has changed since it was tested.",
                "unread": "The backup cannot be read now. Is its disk still connected?"}
SHORT = .25     # seconds a click waits for its result, so that a small folder does not flash "Checking"
View = Dict[str, Any]


def system_picker(prompt: str) -> Optional[str]:
    """The Mac's own window for choosing a folder. None when the person cancels."""
    if sys.platform != "darwin":
        raise AriadneError("no_picker", "Start Ariadne with --folder and --to on this system.")
    done = ask(["/usr/bin/osascript", "-e", "on run argv", "-e", "tell current application to activate", "-e",
                "POSIX path of (choose folder with prompt (item 1 of argv))", "-e", "end run", prompt])
    return done.stdout.rstrip("\n") or None if done.returncode == 0 else None


def zip_picker(prompt: str) -> Optional[str]:
    """The Mac's own window for choosing a zip file."""
    if sys.platform != "darwin":
        raise AriadneError("no_picker", "Use the commands test-again and bring-back on this system.")
    done = ask(["/usr/bin/osascript", "-e", "on run argv", "-e", "tell current application to activate", "-e",
                "POSIX path of (choose file with prompt (item 1 of argv) of type {\"public.zip-archive\"})", "-e", "end run", prompt])
    return done.stdout.rstrip("\n") or None if done.returncode == 0 else None


def show_in_finder(path: str) -> None:
    """Opens the folder around it, with it selected. It opens or changes nothing itself."""
    if not os.path.lexists(path):
        raise AriadneError("missing", "It is not there any more.")
    try:
        if ask(["/usr/bin/open", "-R", path], STUCK).returncode == 0:
            return
    except (OSError, subprocess.SubprocessError):
        pass
    raise AriadneError("no_finder", "The Finder did not answer.")


class Desk:
    """What the page shows, and the one job that may run. Every view says in "can" what may be done next,
    and has a number: an answer to an older view, from a second tab, is refused.

    What was chosen is kept nowhere but in the view that shows it, as "choice". A click has to repeat
    it, and is refused when that differs. What is used is the server's own; the request is only compared."""

    def __init__(self, pick: Callable[[str], Optional[str]] = system_picker, folder: Optional[str] = None, place: Optional[str] = None,
                 show: Optional[Callable[[str], None]] = show_in_finder if meta.MAC else None,
                 pick_zip: Callable[[str], Optional[str]] = zip_picker, records_in: Optional[Path] = None) -> None:
        self.pick, self.show, self.pick_zip = pick, show, pick_zip
        self.lock = threading.RLock()
        self.given = place      # from the command line, instead of the window
        self.list: View = {}
        self.seen: Dict[str, facts.Seen] = {}       # each folder of the list as it stood when it was listed
        self.known = facts.Known()
        self.records = records.Records(records_in)
        self.marks: Dict[str, View] = {}        # what the last look found out about each backup; empty until it is compared
        self.compared: Dict[Tuple[str, str, str], Tuple[View, Any]] = {}       # the last comparison of each folder and backup, and how both stood before it
        self.reads = "", 0                      # how much there is to read in the folder of the plan
        self.made: View = {}                    # the backup that the result page is about
        self.found: View = {}                   # and the one tested again
        self.work = Work()
        self.jobs: List[threading.Thread] = []
        self.closed = False
        self.at = 0
        self.view: View = {}
        self.before: Optional[Tuple[View, int]] = None      # while the shown page is only checked again
        self._show(step="start", can=START)
        if folder:
            self._start("listing", lambda: self._list(folder))

    def state(self) -> View:
        with self.lock:
            out = dict(self.view, at=self.at)
            if out.get("busy"):
                out["stopping"] = self.work.stopped
                out["done"] = {"files": self.work.files, "bytes": self.work.bytes, "of": self.work.of, "share": self.work.share(), "waits": self.work.waits}
            return out

    def _mine(self) -> bool:
        """False in a job that another click took the place of. Nothing it finds out is shown any more."""
        work = getattr(threading.current_thread(), "work", None)
        return work is None or work is self.work

    def _show(self, **view: Any) -> None:
        with self.lock:
            if self._mine():
                self.view = view
                self.at += 1

    def _busy(self, step: str, **more: Any) -> None:
        """One step has one count from its start to its end, however many parts it has."""
        if step != self.view.get("step") and self._mine():
            begin()
        self._show(step=step, busy=True, can=["stop"], **more)

    def act(self, name: str, at: Any = None, number: Any = None, choice: Any = None) -> None:
        """One click. Only what the view on the screen offers is done, and only with what it shows."""
        steps = {"choose": self._choose, "look": self._look, "put": self._put, "test-on": self._test_on, "back-up": self._back_up,
                 "back": self._back, "stop": self._stop, "look-again": self._look, "test-again": self._test_again, "compare": self._compare,
                 "bring-back": self._bring_back, "show-original": self._show_original,
                 "backups": self._backups, "bring-this": self._bring_this, "bring-now": self._bring_now, "bring-to": self._bring_to,
                 "older": self._older_of, "clear": self._clear}
        show = ""
        with self.lock:
            if name == "again":
                self._again()
            else:
                # a click on the page as it was before it was checked again is good: every step checks for itself
                view, now = self.before if self.before and name != "stop" and at == self.before[1] else (self.view, self.at)
                if name not in view["can"]:
                    raise AriadneError("busy" if view.get("busy") else "not_ready", "That cannot be done now.")
                if name != "stop" and at != now:
                    raise AriadneError("old_view", "Another window went on meanwhile. This is how it stands now.")
                if name == "look":
                    if type(number) is not int or not 0 <= number < len(view["paths"]):
                        raise AriadneError("unknown", "That folder is not on the list.")
                    shown = {"folder": view["paths"][number], "to": "", "test_on": ""}
                elif name == "bring-this":
                    if type(number) is not int or not 0 <= number < len(view.get("kept", [])):
                        raise AriadneError("unknown", "That backup is not on the list.")
                    shown = view["kept"][number]
                elif name == "older":
                    shown = {"folder": next((f for f in _with_older(view) if f == choice), "")}
                else:
                    shown = dict(view.get("choice") or {})
                if name in SHOWN and choice != (shown["folder"] if name in ("look", "older") else shown["id"] if name == "bring-this" else shown):
                    raise AriadneError("old_view", "Another window went on meanwhile. This is how it stands now.")
                self.view, self.at = view, now
                if name == "show-backup" and self._elsewhere(self.made):
                    self._compare_both()        # which says so, with the way to it
                elif name in ("show-backup", "show-it"):
                    show = self.view["backup"] if name == "show-backup" else self.view["folder"]
                else:
                    steps[name](shown)
            job = self.jobs[-1] if self.jobs and name in ("again", "back", "show-original", "show-backup") else None
        if show and self.show:
            self.show(show)
        if job:
            job.join(SHORT)

    def _job(self, work: Callable[[], None]) -> None:
        """Called with the lock held. The one before it ends, and shows nothing any more."""
        if self.closed:
            return
        self.work.stopped = True
        self.work = mine = Work()

        def run() -> None:
            with working(mine):
                work()
        job = threading.Thread(target=run, daemon=True)
        job.work = mine     # type: ignore[attr-defined]
        self.jobs = [j for j in self.jobs if j.is_alive()] + [job]
        job.start()

    def _start(self, step: str, work: Callable[[], Any], choice: Optional[Dict[str, str]] = None, again: bool = False,
               first: str = "", **more: Any) -> None:
        """Two clicks cannot both start something. When it is stopped, the view
        before it comes back with the choice it showed; choice may change while the work goes on. With again the
        view before it is what is being checked: after a stop nobody knows whether it still holds."""
        if self.closed:
            raise AriadneError("closed", "Ariadne is closing.")
        before, at = {k: v for k, v in self.view.items() if k != "note"}, self.at

        def run() -> None:
            try:
                if work() == "cancelled":
                    self._return_to(before)
            except Exception as exc:    # shown, so that a stop is never silent
                said = in_words(exc)
                if said.code == "cancelled" and again:
                    self._back()
                elif said.code == "cancelled":
                    self._return_to(before, said.message if step == "reading" else "")
                else:
                    self._show(**self._stopped(said, step, choice or {}), left=getattr(exc, "left", False))
        with self.lock:     # or a job that is over at once is shown as busy for good
            self._job(run)      # from here on the job that calls this, if one does, may not show anything itself
            self.view, self.at = dict(more, step=first or step, busy=True, can=["stop"]), self.at + 1
            self.before = (before, at) if again else None

    def _return_to(self, before: View, note: str = "") -> None:
        if before["step"] == "list":
            self._back()        # it may have changed while the other window was open
        elif before["step"] in ("proven", "aged", "tested"):
            with self.lock:
                if self._mine():
                    self._show(**before)
                    self._again()
        else:
            self._show(**dict(before, note=note))

    def _stopped(self, exc: AriadneError, step: str, choice: Dict[str, str]) -> View:
        """What went wrong, with the most useful way on first."""
        can = []
        if step in ("placing", "planning", "reading"):
            again = ["back-up"] if step == "reading" else []
            can = ["put"] + again if exc.code in ELSEWHERE else again + ["put"]
            if exc.detail.get("what") == "test":
                can = ["test-on"] + can
            elif choice.get("to") and exc.code in ("inside", "no_disk_space", "trial_disk", "no_access", "disk_gone"):
                can.append("test-on")
        elif step == "retesting":
            can = ["test-on"] * (exc.code in ("no_disk_space", "trial_disk", "missing", "no_access")) + ["test-again"]
        elif step == "bringing":
            can = ["look-again"] * bool(choice.get("folder") and exc.code in ("backup_gone", "backup_damaged")) + ["bring-back"]
        moved = str(exc.detail.get("moved") or "")
        can += ["older"] * bool(moved) + ["back" if self.list or can else "choose"]
        return {"step": "stopped", "message": exc.message, "code": exc.code, "can": can, "choice": dict(choice), "about": step,
                "moved": moved, "failed_test": bool(exc.detail.get("failed_test")), "where": str(exc.detail.get("rel_path") or "")}

    def close(self) -> None:
        """Stops the jobs and waits until their copies are cleared."""
        with self.lock:
            self.closed = self.work.stopped = True
        for job in self.jobs:
            job.join()

    # ------------------------------------------------------------ what is shown, checked again
    def _again(self) -> None:
        """The window came to the front, or the page was loaded."""
        step, choice = self.view["step"], dict(self.view.get("choice") or {})
        if self.view.get("busy") or self.closed:
            return
        if step == "list":
            self._back()
        elif step in ("ready", "refused"):
            self._look(choice, again=True)
        elif step == "plan":
            self._start("planning", lambda: self._plan(choice), choice, again=True, name=self.view["name"])
        elif step == "tested" or step == "aged" and self.view.get("found"):
            self._start("rechecking", lambda: self._tested(self.found, choice, choice["folder"], again=True), choice, again=True, name=self.view["name"])
        elif step in ("proven", "aged"):
            self._compare_both()
        elif step == "brought" and not os.path.isdir(self.view["folder"]):
            self._back()
        elif step == "backups":
            self._backups(again=True, folder=self.view["folder"])
        elif step == "room":
            self._fit(choice, self.view["kept"], again=True)

    def _compare_both(self, then: str = "") -> None:
        """The result page says that a folder has a backup. Both are read again before it says so once more."""
        made = self.made

        def work() -> None:
            rest(made["reads"] + made["backup_bytes"])
            now = self._still(made, lambda found: check.frees(made, found))
            if now["state"] == "same":
                self._result(made, now)
                if then and self.show and self._mine():
                    self.show(then)
            else:
                self._aged(made, now, made["choice"])
        self._start("rechecking", work, made["choice"], again=True, name=made["name"])

    def _aged(self, made: View, now: View, choice: Dict[str, str], found: bool = False) -> None:
        """The folder or the backup is not as it was. With found, of a backup that was tested again."""
        older, moved = self._older(choice["folder"], made, now["state"]), now.get("moved", "")
        kept = [self._kept(made)] if now["state"] in ("away", "other") else []
        can = ["look-again"] * (now["state"] not in ("away", "other", "offline", "open") and bool(choice["folder"])) + ["bring-this"] * bool(kept)
        was = now["state"] in ("gone", "moved") or now["state"] == "trash" and not in_trash(made["backup"])       # not at that place now
        self._show(step="aged", state=now["state"], was=was, name=made["name"], backup=made["backup"], can=[*can, *["older"] * bool(older or moved), "back"],
                   choice=choice, kept=kept, moved=moved, disk=now.get("disk", ""), found=found, older=older)

    def _show_original(self, shown: Any = None) -> None:
        self._compare_both(then=self.made["folder"])

    def _stop(self, shown: Any = None) -> None:
        self.work.stopped = True

    # ------------------------------------------------------------ the list
    def _choose(self, shown: Any = None) -> None:
        def work():
            path = self.pick("Which folder should Ariadne look at? It is only read.")
            return self._list(path) if path else "cancelled"
        self._start("choosing", work)

    def _list(self, path: str) -> None:
        """The chosen folder and the folders in it, those proven to come back first."""
        top = check.real_folder(Path(path))
        self._busy("listing", name=top.name)
        begin()
        fresh = self._gather(top)
        with self.lock:
            if self._mine():
                self.list = fresh
                self._back(fresh=True)

    def _gather(self, top: Path) -> View:
        meta.no_downloads()
        inside = sorted(p for p in top.iterdir() if p.is_dir() and not p.is_symlink())
        self.seen = seen = {}
        rows, whole = [self._row(p, seen) for p in inside], self._row(top, seen)
        out = {"name": top.name, "top": str(top), "whole": whole, "deeper": [], "deeper_left_out": 0,
               "loose": facts.loose(top), "kept": self._kept_in(str(top))}
        with self.known.one_answer():       # what was proven before is said once more, so the look for it comes last
            for r in [*rows, whole]:
                if r["proving"]:
                    r["again"] = self.known.still(Path(r["folder"]))
                    r["proving"] = not r["again"] and facts.likely(Path(r["folder"]))
        rows = facts.order(rows)
        return dict(out, rows=rows[:MOST_ROWS], left_out=len(rows[MOST_ROWS:]))

    def _row(self, folder: Path, seen: Dict[str, facts.Seen]) -> View:
        """What can be said at once. A proof takes a trial, so the list does not wait for it. "proving": whether one is possible at all."""
        row, seen[str(folder)] = facts.look(folder)
        return dict(row, proving=not row["more"] and not row["cloud"], folder=str(folder), **glance(folder))

    def _prove(self) -> None:
        """One folder after the other, those the page says it is checking first and those with a verdict last. Each verdict appears when it is known.
        Those further down are said all at once, so they are looked at once more just before."""
        with self.lock:
            rows, whole, left = list(self.list["rows"]), self.list["whole"], [facts.MOST_READ]
        deeper: List[View] = []
        every = [*rows, whole]
        for part in (sorted([r for r in every if not r["again"]], key=lambda r: not r["proving"]), [r for r in every if r["again"]]):
            with self.known.one_answer():
                for r in part:
                    folder = Path(r["folder"])
                    found = facts.prove(folder, self.seen.get(r["folder"]) or facts.walk(folder), None if r is whole else left, self.known)
                    deeper += [dict(d, path=os.path.join(r["name"], d["path"]), folder=os.path.join(r["folder"], d["path"]))
                               for d in found.pop("deeper", ())]
                    with self.lock:
                        if not self._mine():
                            return
                        r.update(found, proving=False)
                        self._show_list("proofs")
        deeper.sort(key=lambda d: (-d["bytes"], d["path"]))
        shown, more = deeper[:MOST_DEEPER], len(deeper[MOST_DEEPER:])
        for d in shown:
            d["versions"] = glance(Path(d["folder"]))["versions"]
        with self.known.one_answer():
            shown = [d for d in shown if self.known.still(Path(d["folder"]))]
        with self.lock:
            if self._mine():
                self.list.update(rows=facts.order(rows), deeper=shown, deeper_left_out=more)

    def _back(self, shown: Any = None, fresh: bool = False) -> None:
        """The list, or the start when there is none. Every row is looked at again, and each folder that has a
        backup is compared with it; until then its row says that it is being checked."""
        with self.lock:
            if not self._mine():
                return
            self.before = None
            if not self.list:
                self._show(step="start", can=START)
                return
            self.marks = {}
            top = self.list["top"]
            self._show_list("backups" if fresh else "all")
            self._job(lambda: self._check_list(top, fresh))

    def _check_list(self, top: str, fresh: bool) -> None:
        try:
            if not fresh:
                now = self._gather(check.real_folder(Path(top)))
                with self.lock:
                    if not self._mine():
                        return
                    self.list = now
                    self._show_list("backups")
            self._compare_all()
            self._prove()
            self._compare_all()     # those further down that came with the proofs
            with self.lock:
                self._show_list("")
        except Exception as exc:
            said = in_words(exc)
            if said.code != "cancelled":
                with self.lock:
                    if self._mine():
                        self.list = {}
                        self._show(**self._stopped(said, "listing", {}))

    def _compare_all(self) -> None:
        """Each folder on the list that has a backup, with this backup."""
        known = self.records.by_folder()
        with self.lock:
            paths = [d["folder"] for d in [*self.list["rows"], self.list["whole"], *self.list["deeper"]] if d["folder"] in known] if self._mine() else []
        for path in dict.fromkeys(p for p in paths if p not in self.marks):
            with self.lock:
                self._show_list("backups")
            on = Path(known[path]["backup"]).parent
            found = self._still(known[path], lambda now, on=on, path=path: {"same_disk": meta.same_disk(on, Path(path))})
            older = self._older(path, known[path], found["state"])
            with self.lock:
                if not self._mine():
                    return
                self.marks[path] = dict(found, backup=known[path]["backup"], same_disk=found.get("same_disk", False),
                                         from_disk=known[path]["from_disk"], older=older)
                self._show_list("backups")

    def _show_list(self, checking: str) -> None:
        """Called with the lock held. The place in the list stays, so a click on it stays good."""
        if not self._mine():
            return
        known, view = self.records.by_folder(), dict(self.list)

        def row(r: View) -> View:
            out = dict(r)
            if checking == "all" and (r["again"] or r.get("why")):
                out.update(again="", why="", proving=True)
            if r["folder"] in self.marks or checking in ("all", "backups") and r["folder"] in known:
                out["backup"] = self.marks.get(r["folder"]) or {"state": "checking"}
            return out
        view["rows"] = [row(r) for r in view["rows"] if os.path.isdir(r["folder"])]
        view["deeper"] = [] if checking == "all" else [row(r) for r in view["deeper"] if os.path.isdir(r["folder"])]
        view["whole"] = row(view["whole"])
        # something else at the old place may be the same folder, copied back: that is known when it was compared
        view["kept"] = [] if checking == "all" else [k for k in view["kept"] if k["original"]["state"] != "other"
                                                     or not checking and self.marks.get(k["folder"], {}).get("state") != "same"]
        paths = [r["folder"] for r in [*view["rows"], view["whole"], *view["deeper"]]]
        view = dict(view, step="list", paths=paths, can=["look", "older", "bring-this", *START], checking=checking)
        if self.view["step"] == "list" and paths[:len(self.view["paths"])] == self.view["paths"]:
            self.view = view
        else:
            if checking == "" and self.view["step"] == "list":
                self.before = (self.view, self.at)      # a click meant for a row as it stood a moment ago stays good
            self.view, self.at = view, self.at + 1

    # ------------------------------------------------------------ one folder
    def _look(self, choice: Dict[str, str], again: bool = False) -> None:
        root = Path(choice["folder"])
        known = self.records.by_folder().get(choice["folder"])      # a backup made before: the next one goes to the same place
        last = choice.get("to") or (os.path.dirname(known["backup"]) if known else "")
        choice = {"folder": choice["folder"], "to": "", "test_on": ""}

        def work():
            begin()
            seen = check.look(root)
            m, refused = seen["manifest"], seen["refused"]
            if last and not again and not refused and not self.given:
                with contextlib.suppress(AriadneError):
                    no_trash(last)
                    choice["to"] = str(check.check_place(root, Path(last)))
                if choice["to"]:
                    return self._plan(choice)
            return self._ready(root, m, refused, choice)
        self._start("looking", work, choice, again=again, name=root.name)

    def _ready(self, root: Path, m: View, refused: List[Dict[str, Any]], choice: Dict[str, str]) -> None:
        self._show(step="refused" if refused else "ready", name=root.name, files=m["file_count"], versions=m["versions"], partly=m["partly"],
                   bytes=m["total_bytes"], count=len(refused), can=["back"] if refused else ["put", "back"],
                   refused=check.grouped(refused), choice=choice,
                   links_outside=sum(n["note"] == "link_outside" for n in m["notes"]))

    def _put(self, choice: Dict[str, str]) -> None:
        """Choose where the backup goes, then show what room that needs."""
        root = Path(choice["folder"])
        given = self.given if self.view["step"] == "ready" else None      # asked for another place: ask in the window

        def work():
            place = given or self.pick("Where should the backup go? Best is another disk.")
            if not place:
                return "cancelled"
            check.check_place(root, Path(place))
            no_trash(place)
            choice["to"] = os.path.abspath(place)       # from the command line it may be a short one
            if choice["test_on"] and not os.path.isdir(choice["test_on"]):
                choice["test_on"] = ""      # that disk is gone; the plan shows where the test runs instead
            return self._plan(choice)
        self._start("planning" if given else "placing", work, choice, name=root.name)

    def _test_on(self, choice: Dict[str, str]) -> None:
        """Choose another disk for the trial restore."""
        if choice.get("zip"):
            self._test_again(choice, elsewhere=True)
            return
        root = Path(choice["folder"])

        def work():
            place = self.pick("Which disk may Ariadne use for the test? It clears its test copy afterwards.")
            if not place:
                return "cancelled"
            check.check_place(root, Path(place), "test")
            choice["test_on"] = place
            return self._plan(choice)
        self._start("placing", work, choice, name=root.name)

    def _plan(self, choice: Dict[str, str]) -> None:
        root = Path(choice["folder"])
        self._busy("planning", name=root.name)
        begin()
        plan = check.plan(root, *_places(choice))
        self.reads = choice["folder"], plan["reads"]
        short = any(row["free"] < row["need"] and "test" in row["for"] for row in plan["rooms"])
        older = any(r["folder"] == choice["folder"] and os.path.lexists(r["backup"]) for r in self.records.every())
        self._show(step="plan", name=root.name, choice=choice, older=older,
                   can=["back-up"] * plan["enough"] + ["put"] + ["test-on"] * short + ["back"], **plan)

    def _back_up(self, choice: Dict[str, str]) -> None:
        root = Path(choice["folder"])

        def told(step: str) -> None:
            self._busy(step, name=root.name)
            if step == "reading" and self.reads[0] == choice["folder"]:
                rest(self.reads[1])

        def work():
            done = check.make_backup(root, *_places(choice), told)
            made = dict(done, choice=choice)
            made.update(self.records.add(made))
            self._result(made)
        self._start("reading", work, choice, name=root.name)

    def _result(self, made: View, now: Optional[View] = None) -> None:
        """Says that the backup works. now is what a new comparison found, else it was just made. Nothing here may take long:
        it is said of the moment of the last look, and that time is shown."""
        again, looked = now is not None, made.get("looked")
        self.made = made = {k: v for k, v in made.items() if k != "looked"}
        if now:
            made.update({k: now[k] for k in ("grows", "versions", "partly", "same_disk", "snapshots", "frees_at_least", "frees_more")})
        can = ["back", "test-again"] + ["show-backup", "show-original"] * bool(self.show)
        self._show(step="proven", can=can, at_time=now["at"] if now else clock(looked), again=again, **made)

    # ------------------------------------------------------------ a backup from earlier
    def _test_again(self, choice: Any = None, elsewhere: bool = False) -> None:
        choice = dict(choice or {}) if elsewhere else {"zip": "", "test_on": ""}

        def work():
            if elsewhere:
                place = self.pick("Which disk may Ariadne use for the test? It clears its test copy afterwards.")
                choice["test_on"] = place or ""
            else:
                choice["zip"] = self.pick_zip("Which backup should be tested? It is only read.") or ""
            if not choice["test_on" if elsewhere else "zip"]:
                return "cancelled"
            name = os.path.basename(choice["zip"])
            self._busy("retesting", name=name)
            done = dict(bring.test_again(Path(choice["zip"]), Path(choice["test_on"]) if choice["test_on"] else None), at_time=clock())
            self.records.tested(done)
            from_ = self.records.of(done["digest"])
            return self._tested(done, choice, from_["folder"] if from_ else "")
        self._start("retesting", work, choice, first="placing")

    def _tested(self, done: View, choice: Dict[str, str], folder: str, again: bool = False) -> None:
        """The backup is fine. Now its original, when Ariadne knows it or somebody pointed to it. With again some time
        has passed since the test, so the file has to be the same still."""
        state, self.found, choice = "unknown", done, dict(choice, folder=folder)
        if again:
            rest(done["backup_bytes"] + (done["reads"] + done["backup_bytes"] if folder else 0))
            file = check.same_file(done["backup"], done["digest"])
            this = dict(done, folder=folder)
            known = self._known(this) if file == "gone" else None
            at = _where(known) if known else {}
            if known and at["state"] == "here" and known["backup"] != done["backup"]:       # put back where it was noted
                done = self.found = dict(done, backup=known["backup"], from_disk=done["from_disk"] and known["from_disk"])
                choice["zip"] = done["backup"]
                file = check.same_file(done["backup"], done["digest"])
            if file != "same":
                now = at if at.get("state") == "offline" else file == "gone" and self._elsewhere(this) or {"state": file}
                return self._aged(done, now, choice, found=True)
        if folder:
            self._busy("rechecking", name=done["name"])
            rest(done["reads"] + done["backup_bytes"])
            made = dict({k: v for k, v in done.items() if k != "at_time"}, folder=folder, choice={"folder": folder, "to": "", "test_on": ""})
            notes: List[View] = []

            def first(found: View) -> View:
                notes.append(self.records.note(made))       # an older one lends nothing to what this run says
                return check.frees(made, found)
            now = self._still(made, first)
            state = now["state"]
            if state == "same":
                note = notes[0]
                if self.records.by_folder().get(folder) != note:
                    self.records._write(note)       # this copy is known from now on
                self._result(dict(made, **note), now)
                return None
            if state not in ("changed", "away", "other"):
                return self._aged(done, now, choice, found=True)
        known = self.records.by_folder().get(folder)
        where = check.whereabouts(folder, known["folder_spot"]) if known and state in ("away", "changed") else {}
        if state == "changed" and where.get("state", "here") != "here":
            state = "other"
        can = ["look-again"] * (state == "changed") + ["test-again"] * (not done["from_disk"]) + ["compare", "back"]
        self._show(step="tested", can=can, state=state, original=folder, where=where, made=done["made"], choice=choice,
                   at_time=done["at_time"], **{k: done[k] for k in ("name", "backup", "backup_bytes", "files", "links_outside", "sealed", "from_disk")})
        return None

    def _compare(self, choice: Dict[str, str]) -> None:
        """With a folder that somebody points to."""
        done = self.found

        def work():
            folder = self.pick("Which folder is this a backup of? It is only read.")
            return self._tested(done, choice, str(check.real_folder(Path(folder))), again=True) if folder else "cancelled"
        self._start("placing", work, choice, name=done["name"])

    def _still(self, made: View, first: Callable[[View], View]) -> View:
        """check.still, with its time, and noted."""
        before = _stands(made["folder"]), check._state_of(made["backup"])       # a change from here on shows later
        found = dict(check.still(made, first), at=clock())
        if found["state"] == "gone" or found["state"] == "same" and in_trash(made["backup"]):
            found.update(self._elsewhere(made) or {"state": "trash" if found["state"] == "same" else "gone"})
        self.compared[made["folder"], made["backup"], made["digest"]] = found, before
        return found

    def _known(self, made: View) -> Optional[View]:
        """The newest note of this very backup, best of the same place and folder. Another one can have had the same place and name, and
        this one can have been noted at another place."""
        same = [r for r in self.records.newest_first() if r["digest"] == made["digest"]]
        return max(same, key=lambda r: (r["backup"] == made["backup"], r["folder"] == made["folder"]), default=None)

    def _elsewhere(self, made: View, place: str = "") -> View:
        """Whether a backup on the list was moved or is in the Trash, and of which folder it is. It is not at its place then, or not at the
        other place where it was found, but still on its disk. Nothing for one that cannot be found."""
        known = self._known(made)
        state = _where(known)["state"] if known else "missing"
        if known and state == "here" and known["backup"] != (place or made["backup"]):
            state = "moved"
        return {"state": state, "moved": known["folder"]} if known and state in ("moved", "trash") else {}

    def _is_the_same(self, backup: str, kept: List[View]) -> None:
        """One from the list has to be the file that was tested."""
        state = check.same_file(backup, kept[0]["digest"]) if kept else "same"
        now = self._elsewhere(kept[0], backup) if state == "gone" else {}
        if now:
            raise AriadneError("backup_moved", "The backup is in the Trash, so it was not brought back." if now["state"] == "trash"
                               else "The backup was moved, so it was not brought back.", moved=now["moved"])
        if state != "same":
            raise AriadneError("backup_" + state, NOT_THE_SAME[state])

    def _lasts(self, rows: List[View], every: List[View]) -> None:
        """What the last comparison said, for each row. All that can take long comes first, then macOS is asked once which files are open, and
        then each folder and backup is looked at, so nothing is said of a look before that."""
        ones = []
        for row, known in zip(rows, every):
            if row["there"] and row["original"]["state"] == "here":
                found = self.compared.get((known["folder"], known["backup"], known["digest"]), ({}, None))[0]
                same = False
                with contextlib.suppress(OSError):      # gone since: then it does not stand as it did
                    same = found.get("state") == "same" and meta.same_disk(Path(known["backup"]).parent, Path(known["folder"]))
                ones.append((row, known, same))
        opened: Dict[str, Any] = {}
        for row, known, same in ones:
            row["last"] = self._last(known, row["now"]["path"], same, opened)

    def _last(self, known: View, there: str, same: bool, asked: Dict[str, Any]) -> View:
        """What the last comparison said, for the page of all backups, which compares nothing by itself. It says the same as the list as
        long as nothing was changed since, which the system notes with a time that no program can set back. Whether a program has something open
        is asked anew, and first: a change through memory gets its time only when the program lets go. That a backup could not be found
        or read is not repeated, as now it is here."""
        folder, backup = known["folder"], known["backup"]
        found, stood = self.compared.get((folder, backup, known["digest"]), ({}, None))
        if not found or there != backup or found["state"] not in ("same", "open", "changed", "other", "damaged"):
            return {}
        opened = found["state"] in ("same", "open") and _written(folder, backup, asked)
        if found["state"] == "open":
            return dict(found) if opened else {}        # closed again, but not compared since
        if stood != (_stands(folder), check._state_of(backup)):
            return {"state": "since", "at": found["at"]}
        if found["state"] == "same":
            found = dict(found, state="open" if opened else "same", same_disk=same, from_disk=known["from_disk"])
        return found

    def _older(self, folder: str, newest: View, state: str) -> int:
        """How many other tested backups of the folder are here, when this one cannot be used. Nothing is said about whether they fit the folder."""
        if state not in ("offline", "gone", "damaged", "unread"):
            return 0
        every = [r for r in self.records.newest_first() if r["folder"] == folder]
        known = {_file(newest["backup"])}       # one file can be on the list twice, with the places it had before and after it was moved
        found = 0
        for this in (True, False):
            for r in every:
                if ((r["backup"], r["digest"]) == (newest["backup"], newest["digest"])) == this:
                    at = _where(r)
                    file = _file(at["path"]) if at["state"] in ("here", "moved", "trash") else None
                    found += not this and at["state"] != "trash" and file is not None and file not in known and r["from_disk"] \
                        and not check.touched(at["path"], r["backup_spot"])
                    known.add(file)
        return found

    def _kept(self, known: View) -> View:
        """What is known of a backup without reading it: where it is, from when, and what became of its folder.
        Whether it is still whole is found out when it is brought back."""
        folder, backup = check.whereabouts(known["folder"], known["folder_spot"]), _where(known)
        there = backup["state"] in ("here", "moved", "trash") and bool(backup["path"])
        return {"id": records.number(known), "name": os.path.basename(known["folder"]), "folder": known["folder"], "original": folder,
                "backup": known["backup"], "now": backup, "last": {},
                "older": 0 if there else self._older(known["folder"], known, backup["state"] if backup["state"] == "offline" else "gone"),
                "there": there, "touched": there and check.touched(backup["path"], known["backup_spot"]),
                "made": known["made"], "digest": known["digest"], "content": known["content"],
                "disk": disk.name(Path(os.path.dirname(backup["path"]))) if there else ""}

    def _kept_in(self, top: str) -> List[View]:
        """The folders that were in this one, have a backup and are not there any more."""
        rows: List[View] = []
        for f, r in reversed(list(self.records.by_folder().items())):
            tick()
            if f.startswith(top + "/") and check.whereabouts(f, r["folder_spot"])["state"] != "here":
                rows.append(self._kept(r))
                if len(rows) == MOST_KEPT:
                    break
        return rows

    def _backups(self, shown: Any = None, again: bool = False, folder: str = "") -> None:
        """All of them, those whose folder is gone first, or with folder only those of this one."""
        def work() -> None:
            every = [r for r in self.records.newest_first() if not folder or r["folder"] == folder]
            here = {f: check.whereabouts(f, r["folder_spot"])["state"] in ("here", "moved", "offline", "unread") for f, r in self.records.by_folder().items()}
            every.sort(key=lambda r: here[r["folder"]])
            kept = [self._kept(r) for r in every[:MOST_KEPT]]
            self._lasts(kept, every)
            self._show(step="backups", kept=kept, left_out=len(every[MOST_KEPT:]), file=str(self.records.file),
                       folder=folder, name=os.path.basename(folder),
                       can=["bring-this", "back"] + (["backups"] if folder else ["test-again", "bring-back"] + ["clear"] * bool(every)))
        self._start("finding", work, again=again)

    def _older_of(self, shown: View) -> None:
        self._backups(folder=shown["folder"])

    def _clear(self, shown: Any = None) -> None:
        self.records.clear()
        self._backups()

    def _bring_this(self, kept: View) -> None:
        """To where the folder was, and beside whatever is there now."""
        here, place = kept["original"]["state"] == "here", os.path.dirname(kept["folder"])      # with the folder there, a new backup can be made
        self._fit({"folder": kept["folder"] if here else "", "backup": kept["now"]["path"] if kept["there"] else kept["backup"],
                   "into": place if os.path.isdir(place) else "", "from": "backups" if self.view["step"] == "backups" else "back"}, [kept])

    def _bring_to(self, choice: Dict[str, str]) -> None:
        self._fit(dict(choice, into=""), self.view["kept"])

    def _bring_back(self, shown: Any = None) -> None:
        self._fit({"folder": "", "backup": "", "into": "", "from": "backups"}, [])

    def _fit(self, choice: Dict[str, str], kept: List[View], again: bool = False) -> None:
        """Before anything is unpacked: where the folder goes, and how much room it needs there."""
        def work():
            if not choice["backup"]:
                choice["backup"] = self.pick_zip("Which backup should come back? It is only read.") or ""
            if choice["backup"] and not choice["into"]:
                choice["into"] = self.pick("Where should the folder go? Ariadne makes a new one there.") or ""
            if not choice["backup"] or not choice["into"]:
                return "cancelled"
            return self._room(choice, kept)
        self._start("bringing", work, choice, again=again, first="fitting" if choice["backup"] and choice["into"] else "placing",
                    name=kept[0]["name"] if kept else "")

    def _room(self, choice: Dict[str, str], kept: List[View], note: str = "") -> None:
        self._busy("fitting", name=kept[0]["name"] if kept else os.path.basename(choice["backup"]))
        stood = _file_stands(choice["backup"])
        try:
            fits = fit(Path(choice["backup"]), Path(choice["into"]))
        except AriadneError as exc:
            if exc.code != "cancelled":
                self._is_the_same(choice["backup"], kept)
            raise
        self._show(step="room", kept=kept, choice=choice, backup=choice["backup"], stood=stood, note=note,
                   can=["bring-now"] * fits["enough"] + ["bring-to", choice["from"]], **fits)

    def _bring_now(self, choice: Dict[str, str]) -> None:
        kept, stood, unpack = self.view["kept"], self.view["stood"], self.view["unpack"]

        def work():
            if os.path.isfile(choice["backup"]):        # one from the list is read once more
                rest((2 if kept else 1) * os.path.getsize(choice["backup"]) - 64 + unpack)
            now = _file_stands(choice["backup"])
            self._is_the_same(choice["backup"], kept)
            if not kept and now != stood:        # nothing is known of it but what the page has said
                return self._room(choice, kept, "The backup file has changed meanwhile. This is what is in it now.")
            done = bring.bring_back(Path(choice["backup"]), Path(choice["into"]), stood=now[1:])
            if kept and done["folder"] == kept[0]["folder"]:        # from now on this is the folder that the backup is of
                now = {k: done[k] for k in ("content", "made", "from_disk")}
                known = self._known(kept[0])
                if not in_trash(choice["backup"]):
                    self.records.add(dict(kept[0], backup=choice["backup"], **now))
                elif known:     # noted where it was, for when it is put back
                    self.records._write(dict(known, folder_spot=check.spot(done["folder"]), **now))
            return self._brought(done)
        self._start("bringing", work, choice, name=self.view["name"])

    def _brought(self, done: View) -> None:
        self._show(step="brought", can=["show-it"] * bool(self.show) + ["back"], choice={"folder": done["folder"]}, at_time=clock(done.pop("looked")), **done)


def _written(folder: str, backup: str, asked: Dict[str, Any]) -> bool:
    """Whether a program may have one of them open for writing. Also when nobody can tell. asked keeps the answer of macOS for the next one."""
    try:
        if "said" not in asked:
            asked["said"] = meta.open_files()
        return meta.written(Path(folder), backup, handles=asked["said"])
    except (AriadneError, OSError, ValueError, subprocess.SubprocessError) as exc:
        if getattr(exc, "code", "") == "cancelled":
            raise
        return True


def in_trash(path: str) -> bool:
    """Something in the Trash, or the Trash itself, of the Mac or of another disk."""
    parts = os.path.realpath(path).lower().split("/")
    return ".trash" in parts or ".trashes" in parts


def no_trash(place: str) -> None:
    if in_trash(place):
        raise AriadneError("in_trash", "That is in the Trash, so the backup would go when it is emptied. Choose another place.")


def _where(known: View) -> Dict[str, str]:
    """Where a backup on the list is now. One that was used in the Trash, and so noted there, is still in the Trash."""
    at = check.whereabouts(known["backup"], known["backup_spot"])
    return dict(at, state="trash") if at["state"] == "here" and in_trash(at["path"]) else at


def _file(path: str) -> Optional[Tuple[int, int]]:
    """What tells one file from another, whatever its name is."""
    try:
        st = os.stat(path)
        return st.st_dev, st.st_ino
    except OSError:
        return None


def _file_stands(path: str) -> Tuple[Any, ...]:
    """Another one after any change, also when a link leads elsewhere now."""
    real = os.path.realpath(path)
    return (real, *check._state_of(real))


def fit(backup: Path, into: Path, name: str = "") -> View:
    """How much room the folder of a backup needs, and the name it would get in the folder into. Reads only the list inside."""
    backup, into = bring._zip_file(backup), check.real_folder(into)
    with open_regular(backup) as raw:
        listed = bring.read_list(raw)
    need, free = archive.room(listed, check._block(into))[1], disk_free(into)
    need += need // 100
    dest, n = into / (name or listed["name"]), 1
    while not name and os.path.lexists(dest):
        n += 1
        dest = into / ("%s %d" % (listed["name"], n))
    return {"name": listed["name"], "made": listed["made"], "goes_to": str(dest), "another": n > 1, "need": need, "free": free, "enough": free >= need,
            "disk": disk.name(into), "unpack": archive.work_of(listed)["unpack"]}


def _stands(folder: str) -> str:
    """How a folder stands, or nothing, which is never the same as before."""
    try:
        return check.as_it_stands(Path(folder))
    except (AriadneError, OSError) as exc:
        if getattr(exc, "code", "") == "cancelled":
            raise
        return "unknown %f" % time.monotonic()


def _with_older(view: View) -> List[str]:
    """The folders of which the view offers the backups."""
    rows = [r for r in [*view.get("rows", ()), view.get("whole", {}), *view.get("deeper", ())]
            if r.get("backup", {}).get("older") or r.get("backup", {}).get("state") in ("moved", "trash")]
    folders = [r["folder"] for r in [*rows, *(k for k in view.get("kept", ()) if k["older"])]] + [f for f in (view.get("moved"),) if f]
    return [*folders, view["choice"]["folder"]] if view.get("older") else folders


def glance(folder: Path) -> View:
    """What the list says of a folder beside facts.describe: what deleting it frees, whether older versions would go with it, and the ends of
    the names of the files that take most of its room, at most three, or none when those are not even half of it."""
    size: Dict[str, int] = {}
    seen = facts.walk(folder, again=True)
    view = facts.finders_view(seen.entries)
    names = Counter((e.st.st_dev, e.st.st_ino) for e in seen.entries)
    freed, older = shared.Shared(max(512, os.statvfs(folder).f_frsize)), versions.Count()
    older.add(folder, os.lstat(folder))
    once: Set[Tuple[int, int]] = set()
    for e in seen.entries:
        older.add(Path(e.path), e.st)
        file = (e.st.st_dev, e.st.st_ino)
        if not stat.S_ISREG(e.st.st_mode):
            continue
        if file not in once and names[file] == e.st.st_nlink:       # with a second name elsewhere it stays
            once.add(file)
            freed.add(Path(e.path), e.st)
        if e.st.st_size and e.rel not in view:
            end = os.path.splitext(e.rel)[1].lower()
            size[end] = size.get(end, 0) + e.st.st_size
    return {"types": _most(size), "versions": older.told(), "partly": partly.of(folder, [e.rel for e in seen.entries]), "frees_at_least": freed.private,
        "frees_more": freed.sums()["maybe"]}


def _most(size: Dict[str, int]) -> List[str]:
    most, told, whole = sorted(size, key=lambda end: (-size[end], end)), 0, sum(size.values())
    out: List[str] = []
    for end in most[:4]:
        if told * 2 > whole or len(out) == 3:
            break
        if end:
            out.append(end)
            told += size[end]
    return out if told * 2 > whole else []


def clock(at: Optional[float] = None) -> str:
    return time.strftime("%H:%M", time.localtime(at))


def _places(choice: Dict[str, str]) -> Tuple[Path, Optional[Path]]:
    return Path(choice["to"]), Path(choice["test_on"]) if choice["test_on"] else None


def make_handler(desk: Desk, door: guard.Door) -> Type[guard.GuardedHandler]:
    class Handler(guard.GuardedHandler):
        def do_GET(self) -> None:
            if not self.host_ok():
                return
            path = self.path.split("?", 1)[0]
            if path in FILES:
                name, kind = FILES[path]
                self.reply(HTTPStatus.OK, pkgutil.get_data("ariadne", "pages/" + name) or b"", kind)
            elif path == "/api/state":
                if self.token_ok(door):
                    self.reply_json(HTTPStatus.OK, desk.state())
            else:
                self.refuse(HTTPStatus.NOT_FOUND, "not_found", "There is nothing here.")

        def do_POST(self) -> None:
            data = self.read_change()
            if data is None:
                return
            if self.path == "/api/open":
                token = door.enter(str(data.get("secret")))
                if token:
                    self.reply_json(HTTPStatus.OK, {"token": token})
                else:
                    self.refuse(HTTPStatus.FORBIDDEN, "used", "This address was used already.")
                return
            if not self.token_ok(door):
                return
            try:
                name = self.path[len("/api/"):]
                if self.path[:5] != "/api/" or name not in STEPS:
                    self.refuse(HTTPStatus.NOT_FOUND, "not_found", "There is nothing here.")
                    return
                desk.act(name, data.get("at"), data.get("number"), data.get("choice"))
                self.reply_json(HTTPStatus.OK, {"ok": True})
            except AriadneError as exc:
                self.refuse(HTTPStatus.CONFLICT, exc.code, exc.message)

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64     # on a busy computer more than the usual five may wait


def serve(desk: Desk, door: guard.Door, port: int = 0) -> ThreadingHTTPServer:
    httpd = Server(("127.0.0.1", port), make_handler(desk, door))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd
