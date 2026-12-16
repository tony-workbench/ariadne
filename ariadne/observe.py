"""Independent observation of file opens and network connects inside this process.

Uses Python's audit hooks (PEP 578). Scope and limits: it sees every open() and
socket.connect made by this Python process, including by the standard library; it
does not see other processes (a browser, Finder, Spotlight). Anything outside that
scope is reported as "not measured".
"""

from __future__ import annotations

import os
import sys
import threading
from typing import Any, Dict, List, Optional

_lock = threading.Lock()
_state: Dict[str, Any] = {
    "installed": False,
    "watch": [],          # [(label, abs_path_prefix)]
    "opens": {},          # label -> count
    "connects_remote": 0,  # connects to non-loopback addresses
    "connects_local": 0,
    "remote_targets": [],
    "phase": None,
    "phase_remote": {},   # phase -> remote connects during it
}


def _hook(event: str, args) -> None:
    if event == "open":
        path = args[0]
        if isinstance(path, int) or path is None:
            return
        try:
            p = os.fsdecode(path)
        except Exception:
            return
        if not os.path.isabs(p):
            p = os.path.abspath(p)
        for label, prefix in _state["watch"]:
            if p == prefix or p.startswith(prefix + os.sep):
                with _lock:
                    _state["opens"][label] = _state["opens"].get(label, 0) + 1
    elif event == "socket.connect":
        addr = args[1] if len(args) > 1 else None
        host = addr[0] if isinstance(addr, tuple) and addr else None
        local = host in ("127.0.0.1", "::1", "localhost") or (isinstance(addr, (str, bytes)))
        with _lock:
            if local:
                _state["connects_local"] += 1
            else:
                _state["connects_remote"] += 1
                if len(_state["remote_targets"]) < 20:
                    _state["remote_targets"].append(str(host))
                ph = _state["phase"]
                if ph:
                    _state["phase_remote"][ph] = _state["phase_remote"].get(ph, 0) + 1


def install(watch: Optional[List] = None) -> None:
    """Install once per process; watch is a list of (label, path) to count opens under."""
    with _lock:
        if watch:
            _state["watch"] = [(label, os.path.abspath(str(path))) for label, path in watch]
        if not _state["installed"]:
            sys.addaudithook(_hook)
            _state["installed"] = True


def set_watch(watch: List) -> None:
    with _lock:
        _state["watch"] = [(label, os.path.abspath(str(path))) for label, path in watch]
        _state["opens"] = {}


def begin(phase: str) -> None:
    with _lock:
        _state["phase"] = phase
        _state["phase_remote"][phase] = _state["phase_remote"].get(phase, 0)


def end() -> None:
    with _lock:
        _state["phase"] = None


def snapshot() -> Dict[str, Any]:
    with _lock:
        return {
            "installed": _state["installed"],
            "scope": "this Python process only (audit hooks); other processes not measured",
            "watched": [label for label, _ in _state["watch"]],
            "opens": dict(_state["opens"]),
            "connects_remote": _state["connects_remote"],
            "connects_local": _state["connects_local"],
            "remote_targets": list(_state["remote_targets"]),
            "phase_remote": dict(_state["phase_remote"]),
        }


def reset_counts() -> None:
    with _lock:
        _state["opens"] = {}
        _state["connects_remote"] = 0
        _state["connects_local"] = 0
        _state["remote_targets"] = []
        _state["phase_remote"] = {}
