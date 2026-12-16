"""Replay export and verification.

export: copies the time-ordered events since the last reset and a summary computed
from them into one JSON file. verify: checks the hash chain (a removed or edited
event breaks it) and recomputes every summary number from the events. A number that
cannot be recomputed is reported as "Not verified", never as 0.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from .common import MIB, Layout, event_hash, read_events, write_json_atomic

LABEL = "Recorded"


def _since_reset(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    idx = 0
    for i, e in enumerate(events):
        if e.get("kind") == "reset":
            idx = i
    return events[idx:]


def summarize(events: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Every number on the replay page comes from here."""
    s: Dict[str, Any] = {
        "local_sign": None, "remote_sign": None, "refused_remote": None,
        "files_checked": None, "net_saved_mib": None, "restored_sign": None,
        "sign_matches": None, "restore_ms": None, "restore_remote_connects": None,
        "render_cache_released": None, "preview_bytes": None, "stale_refusals": 0,
        "failures": 0, "agent_steps": 0, "removed_runs": 0,
    }
    removed_run = None
    proven: Dict[str, Dict[str, Any]] = {}
    for e in events:
        k = e.get("kind")
        if k == "compare_base":
            s["local_sign"] = e.get("local_sign")
            s["remote_sign"] = e.get("remote_sign")
            s["refused_remote"] = e.get("status") == "mismatch"
        elif k == "prove_done":
            proven[e["run_id"]] = e
        elif k == "removed":
            removed_run = e["run_id"]
            s["removed_runs"] += 1
            pd = proven.get(removed_run)
            if pd is not None and pd.get("net_bytes") == e.get("net_bytes"):
                s["net_saved_mib"] = round(e["net_bytes"] / MIB, 1)
                s["files_checked"] = pd.get("checked_files")
        elif k == "render_done":
            s["render_cache_released"] = e.get("cache_released")
            s["preview_bytes"] = e.get("preview_bytes")
        elif k == "restored":
            if e.get("run_id") == removed_run:
                s["restored_sign"] = e.get("sign")
                s["sign_matches"] = e.get("sign_matches")
                s["restore_ms"] = e.get("ms")
        elif k == "restore_network":
            s["restore_remote_connects"] = e.get("remote_connects")
        elif k in ("execute_refused",):
            if e.get("reason") == "changed_after_verify":
                s["stale_refusals"] += 1
            s["failures"] += 1
        elif k in ("prove_failed", "agent_stop", "restore_blocked", "consent_rejected"):
            s["failures"] += 1
        elif k == "agent_step":
            s["agent_steps"] += 1
    return s


def build(layout: Layout, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    events = read_events(layout.events_file)
    data = {
        "label": LABEL,
        "note": "Recorded from a real local run. Synthetic data only.",
        "events": events,
        "summary": summarize(_since_reset(events)),
        "event_count": len(events),
    }
    if extra:
        data.update(extra)
    return data


def export(layout: Layout, out: Path, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    data = build(layout, extra)
    write_json_atomic(out, data)
    return data


def verify(data: Dict[str, Any]) -> Dict[str, Any]:
    lines: List[str] = []
    ok = True
    events = data.get("events") or []
    prev = None
    chain_ok = True
    for i, e in enumerate(events):
        if prev is None:
            # the first exported event may follow earlier history; trust its stated prev only by seq 1
            expected_prev = "0" * 64 if e.get("seq") == 1 else None
        else:
            expected_prev = prev["h"]
            if e.get("seq") != prev.get("seq", 0) + 1:
                chain_ok = False
                lines.append("FAIL  event %s: sequence gap after %s" % (e.get("seq"), prev.get("seq")))
        if expected_prev is not None and event_hash(expected_prev, e) != e.get("h"):
            chain_ok = False
            lines.append("FAIL  event %s: hash does not match (edited or a line removed)" % e.get("seq"))
        prev = e
    if not events:
        chain_ok = False
        lines.append("FAIL  no events")
    lines.append("%s  hash chain over %d events" % ("PASS" if chain_ok else "FAIL", len(events)))
    ok = ok and chain_ok
    stated = data.get("summary") or {}
    recomputed = summarize(_since_reset(events))
    numbers: Dict[str, str] = {}
    for key, value in recomputed.items():
        claim = stated.get(key)
        if value is None:
            numbers[key] = "Not verified"
            if claim is not None:
                ok = False
                lines.append("FAIL  %s: stated %r but the events do not show it" % (key, claim))
            continue
        if claim != value:
            ok = False
            numbers[key] = "Mismatch"
            lines.append("FAIL  %s: stated %r, recomputed %r" % (key, claim, value))
        else:
            numbers[key] = "Verified" if chain_ok else "Not verified"
    if ok:
        lines.append("PASS  every stated number recomputed from the events")
    return {"ok": ok and chain_ok, "chain_ok": chain_ok, "numbers": numbers,
            "recomputed": recomputed, "lines": lines}


def verify_file(path: Path) -> Dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"ok": False, "lines": ["FAIL  cannot read %s: %s" % (path, exc)], "numbers": {}}
    return verify(data)
