"""The safe round trip: compare with the remote copy, prove the archive, approve,
remove through the fixed executor, and restore offline. Also crash recovery.

Every step writes events (the replay source) and keeps one receipt per run in
workspace/receipts/, outside the project folder.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

from . import archive as arc
from .common import (AriadneError, Layout, append_event, canonical_digest, crash_point,
                     file_digest, fsync_dir, new_id, now_iso, read_json, write_json_atomic)
from .quota import breakdown, require_disk, require_quota
from .scan import compare_manifests, get_item, refresh_root_identity, scan_project
from .shop_server import ShopServer

CONSENT_TTL_SECONDS = 300  # decision D-07: five minutes, long enough to explain, short enough to expire


# ---------------------------------------------------------------- state

def load_state(layout: Layout) -> Dict[str, Any]:
    return read_json(layout.state_file, None) or {"phase": "idle"}


def save_state(layout: Layout, state: Dict[str, Any]) -> None:
    state["updated_at"] = now_iso()
    write_json_atomic(layout.state_file, state)


RUN_ID = re.compile(r"^run-[A-Za-z0-9-]{1,64}$")


def _run_file(layout: Layout, run_id: str, suffix: str) -> Path:
    """Receipts live only in receipts/ and are named after a run id Ariadne made itself."""
    if not isinstance(run_id, str) or not RUN_ID.match(run_id):
        raise AriadneError("bad_run_id", "That run id is not one Ariadne made.")
    path = layout.receipts / os.path.basename(run_id + suffix)
    if path.parent != layout.receipts:
        raise AriadneError("bad_run_id", "That run id is not one Ariadne made.")
    return path


def receipt_path(layout: Layout, run_id: str) -> Path:
    return _run_file(layout, run_id, ".json")


def manifest_path(layout: Layout, run_id: str) -> Path:
    return _run_file(layout, run_id, ".manifest.json")


def load_receipt(layout: Layout, run_id: str) -> Dict[str, Any]:
    rec = read_json(receipt_path(layout, run_id))
    if rec is None:
        raise AriadneError("no_receipt", "The receipt for this run cannot be read.")
    return rec


def save_receipt(layout: Layout, receipt: Dict[str, Any]) -> None:
    write_json_atomic(receipt_path(layout, receipt["run_id"]), receipt)


def public_receipt(receipt: Dict[str, Any]) -> Dict[str, Any]:
    """Redacted copy for evidence/: no paths, no file names, no sign text."""
    keep = ("run_id", "item_id", "manifest_digest", "archive_digest", "file_count",
            "before_bytes", "retained_bytes", "net_bytes", "verified_at", "state",
            "restore_location_id", "launch_check", "consent_id", "failure_reason")
    out = {k: receipt.get(k) for k in keep}
    if out.get("launch_check"):
        out["launch_check"] = {"ok": receipt["launch_check"].get("ok"),
                               "sign_matches": receipt["launch_check"].get("sign_matches")}
    return out


# ---------------------------------------------------------------- lock

@contextmanager
def exclusive(layout: Layout) -> Iterator[None]:
    layout.control.mkdir(parents=True, exist_ok=True)
    fh = open(layout.lock_file, "a+")
    try:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise AriadneError("busy", "Another step is running on this workspace.") from None
        yield
    finally:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        finally:
            fh.close()


# ---------------------------------------------------------------- remote copy

def remote_manifest(layout: Layout, item_id: str) -> Dict[str, Any]:
    """The remote copy's manifest, fetched once during setup and cached locally."""
    data = read_json(layout.remote / "remote-manifest.json")
    if not data or item_id not in data:
        raise AriadneError("no_remote", "No cached remote copy for this project.")
    return data[item_id]


def remote_sign(layout: Layout) -> Optional[str]:
    data = read_json(layout.remote / "shop-app" / "sign.json")
    return data.get("text") if data else None


def compare_base(layout: Layout, item_id: str) -> Dict[str, Any]:
    """Compare the local project with the cached remote copy. Counts only go out."""
    local = scan_project(layout, item_id)
    remote = remote_manifest(layout, item_id)
    diff = compare_manifests(remote, local)
    result = {
        "tool": "compare_base",
        "status": "match" if diff["match"] else "mismatch",
        "changed_files": diff["changed_files"],
    }
    append_event(layout, "compare_base", item_id=item_id, status=result["status"],
                 changed_files=diff["changed_files"], changed=diff["changed"],
                 local_sign=read_sign_file(layout.project_dir(local["rel"])),
                 remote_sign=remote_sign(layout))
    return result


def read_sign_file(root: Path) -> Optional[str]:
    data = read_json(root / "sign.json")
    return data.get("text") if isinstance(data, dict) else None


def sign_from_manifest_root(root: Path) -> Optional[str]:
    return read_sign_file(root)


# ---------------------------------------------------------------- launch check

def launch_check(root: Path, expected_sign: Optional[str]) -> Dict[str, Any]:
    """Start the shop from a folder on a new port and read the sign over HTTP."""
    t0 = time.time()
    server = ShopServer(root).start()
    try:
        if not server.url.startswith("http://127.0.0.1:"):
            raise AriadneError("launch_failed", "The trial shop must run on this laptop only.")
        with urllib.request.urlopen(server.url + "sign.json", timeout=5) as resp:  # nosec B310 - loopback only
            body = json.loads(resp.read().decode("utf-8"))
        with urllib.request.urlopen(server.url, timeout=5) as resp:  # nosec B310 - loopback only
            page_ok = resp.status == 200 and b'data-testid="sign"' in resp.read()
    finally:
        server.stop()
    sign = body.get("text")
    return {"ok": bool(page_ok and sign), "sign": sign, "sign_matches": sign == expected_sign,
            "port": server.port, "ms": int((time.time() - t0) * 1000)}


# ---------------------------------------------------------------- prove

def prove_archive(layout: Layout, item_id: str, need_bytes: int,
                  run_id: Optional[str] = None) -> Dict[str, Any]:
    """Pack, trial-unpack into a fresh folder, check every file, launch the shop from
    the trial folder, then persist the manifest and the receipt. The original is not
    touched. Returns the receipt (state 'verified', 'not_enough' or 'failed')."""
    with exclusive(layout):
        return _prove(layout, item_id, need_bytes, run_id or new_id("run"))


def _prove(layout: Layout, item_id: str, need_bytes: int, run_id: str) -> Dict[str, Any]:
    t0 = time.time()
    item = get_item(layout, item_id)
    root = layout.project_dir(item["rel"])
    state = load_state(layout)
    state.update({"phase": "proving", "run_id": run_id, "item_id": item_id})
    save_state(layout, state)
    append_event(layout, "prove_start", run_id=run_id, item_id=item_id)
    receipt: Dict[str, Any] = {
        "run_id": run_id, "item_id": item_id, "state": "proving", "failure_reason": None,
        "restore_location_id": None, "launch_check": None, "consent_id": None,
        "archive_location": None, "verified_at": None,
    }
    trial = layout.scratch / ("trial-%s" % run_id)
    try:
        manifest = scan_project(layout, item_id)
        expected_sign = read_sign_file(root)
        dest = layout.archives / ("%s-%s.zip" % (Path(item["rel"]).name, run_id))
        written = arc.write_archive(layout, root, manifest, dest, run_id)
        # trial restore needs at least one project of separate space on the real disk
        require_disk(layout.scratch, manifest["total_bytes"], "unpack the trial copy")
        layout.scratch.mkdir(parents=True, exist_ok=True)
        crash_point("before_trial")
        if os.environ.get("ARIADNE_FAULT") == "truncate_archive":
            _truncate(dest)
        checked = arc.unpack_and_check(dest, manifest, trial, expected_digest=None)
        archive_digest = file_digest(dest)
        if archive_digest != written["digest"]:
            raise AriadneError("archive_changed", "The archive changed after it was written.")
        launch = launch_check(trial, expected_sign)
        if not (launch["ok"] and launch["sign_matches"]):
            raise AriadneError("launch_failed", "The shop did not open from the trial copy.")
        arc.remove_tree(trial)
        if trial.exists():
            raise AriadneError("trial_not_cleared", "The trial folder could not be cleared.")
        write_json_atomic(manifest_path(layout, run_id), manifest)
        receipt.update({
            "manifest_digest": manifest["digest"],
            "archive_digest": archive_digest,
            "archive_location": dest.relative_to(layout.workspace).as_posix(),
            "file_count": manifest["file_count"],
            "before_bytes": manifest["total_bytes"],
            "checked_files": checked["checked"],
            "verified_at": now_iso(),
            "launch_check": {"ok": True, "sign_matches": True, "port": launch["port"],
                             "ms": launch["ms"]},
            "trial_cleared": True,
            "offline_restore": True,
            "sign_at_verify": expected_sign,
            "prove_ms": int((time.time() - t0) * 1000),
        })
        # receipts and the manifest count against the quota too: write once, measure, rewrite
        receipt["retained_bytes"] = 0
        save_receipt(layout, receipt)
        for _ in range(3):
            retained = (written["bytes"] + os.path.getsize(receipt_path(layout, run_id))
                        + os.path.getsize(manifest_path(layout, run_id)))
            receipt["retained_bytes"] = retained
            receipt["net_bytes"] = manifest["total_bytes"] - retained
            receipt["state"] = "verified" if receipt["net_bytes"] >= need_bytes else "not_enough"
            save_receipt(layout, receipt)
        receipt_digest = file_digest(receipt_path(layout, run_id))
        state.update({"phase": receipt["state"], "receipt_digest": receipt_digest,
                      "fingerprint_at_verify": _fp_list(layout, item_id)})
        save_state(layout, state)
        append_event(layout, "prove_done", run_id=run_id, state=receipt["state"],
                     file_count=receipt["file_count"], checked_files=receipt["checked_files"],
                     before_bytes=receipt["before_bytes"], retained_bytes=receipt["retained_bytes"],
                     net_bytes=receipt["net_bytes"], need_bytes=need_bytes,
                     manifest_digest=receipt["manifest_digest"],
                     archive_digest=receipt["archive_digest"], launch_ok=True,
                     sign_at_verify=expected_sign, ms=receipt["prove_ms"])
        return receipt
    except AriadneError as exc:
        arc.remove_tree(trial)
        _cleanup_run_temp(layout, run_id)
        # an archive that failed its check must never be offered for restore: drop it
        failed_archive = layout.archives / ("%s-%s.zip" % (Path(item["rel"]).name, run_id))
        if failed_archive.exists():
            failed_archive.unlink()
        receipt.update({"state": "failed", "failure_reason": exc.code,
                        "failure_message": exc.message})
        save_receipt(layout, receipt)
        state.update({"phase": "failed", "failure": exc.as_dict()})
        save_state(layout, state)
        append_event(layout, "prove_failed", run_id=run_id, code=exc.code, message=exc.message,
                     original_kept=root.is_dir())
        return receipt


def _truncate(path: Path) -> None:
    size = path.stat().st_size
    with open(path, "r+b") as fh:
        fh.truncate(size // 2)


def _fp_list(layout: Layout, item_id: str):
    from .scan import fingerprint
    fp = fingerprint(layout, item_id)
    return [list(x) for x in fp] if fp else None


def _cleanup_run_temp(layout: Layout, run_id: str) -> int:
    """Remove only temp files this run made (archive temp, trial folder, restore temp)."""
    n = 0
    for folder in (layout.archives, layout.projects):
        if not folder.exists():
            continue
        for p in folder.iterdir():
            if p.name.startswith(".tmp-%s-" % run_id) or p.name == ".restore-%s" % run_id:
                if p.is_dir():
                    arc.remove_tree(p)
                else:
                    p.unlink()
                n += 1
    trial = layout.scratch / ("trial-%s" % run_id)
    if trial.exists():
        arc.remove_tree(trial)
        n += 1
    return n


# ---------------------------------------------------------------- approve

def create_consent(layout: Layout, run_id: str) -> Dict[str, Any]:
    receipt = load_receipt(layout, run_id)
    if receipt.get("state") != "verified":
        raise AriadneError("not_verified", "Only a verified run can be approved.")
    consent = {
        "consent_id": new_id("consent"),
        "run_id": run_id,
        "item_id": receipt["item_id"],
        "manifest_digest": receipt["manifest_digest"],
        "archive_digest": receipt["archive_digest"],
        "task": "free-space-for-render",
        "created_at": time.time(),
        "expires_at": time.time() + CONSENT_TTL_SECONDS,
        "used": False,
    }
    write_json_atomic(layout.control / "consents" / ("%s.json" % consent["consent_id"]), consent)
    append_event(layout, "consent_created", run_id=run_id, consent_id=consent["consent_id"],
                 ttl_s=CONSENT_TTL_SECONDS)
    return consent


def is_stale(layout: Layout) -> bool:
    """Cheap check (stat only) used by the stage to notice an edit after verification."""
    state = load_state(layout)
    if state.get("phase") != "verified":
        return False
    return _fp_list(layout, state["item_id"]) != state.get("fingerprint_at_verify")


def mark_stale(layout: Layout, reason: str) -> Dict[str, Any]:
    state = load_state(layout)
    run_id = state.get("run_id")
    receipt = load_receipt(layout, run_id)
    receipt.update({"state": "stale", "failure_reason": reason})
    save_receipt(layout, receipt)
    state.update({"phase": "stale"})
    save_state(layout, state)
    append_event(layout, "receipt_stale", run_id=run_id, reason=reason)
    return receipt


# ---------------------------------------------------------------- execute

def execute_removal(layout: Layout, consent_id: str, task: str = "free-space-for-render",
                    pause_writes: Optional[Callable[[], None]] = None) -> Dict[str, Any]:
    """The fixed executor. It accepts only a consent id: no command, no path."""
    with exclusive(layout):
        return _execute(layout, consent_id, task, pause_writes)


def _execute(layout: Layout, consent_id: str, task: str,
             pause_writes: Optional[Callable[[], None]]) -> Dict[str, Any]:
    if not consent_id or "/" in consent_id or ".." in consent_id:
        raise AriadneError("consent_invalid", "That approval is not valid.")
    cpath = layout.control / "consents" / ("%s.json" % consent_id)
    consent = read_json(cpath)
    if consent is None:
        raise AriadneError("consent_invalid", "That approval is not valid.")
    if consent.get("used"):
        raise AriadneError("consent_used", "That approval was already used.")
    if time.time() > consent["expires_at"]:
        append_event(layout, "consent_rejected", consent_id=consent_id, reason="expired")
        raise AriadneError("consent_expired", "That approval expired. Approve again.")
    if consent["task"] != task:
        append_event(layout, "consent_rejected", consent_id=consent_id, reason="task_changed")
        raise AriadneError("consent_task", "That approval was for another task.")
    state = load_state(layout)
    run_id = consent["run_id"]
    if state.get("run_id") != run_id or state.get("phase") not in ("verified", "stale"):
        append_event(layout, "consent_rejected", consent_id=consent_id, reason="run_changed")
        raise AriadneError("consent_run", "That approval belongs to another run.")
    receipt = load_receipt(layout, run_id)
    # one-time: consume before anything moves
    consent["used"] = True
    consent["used_at"] = time.time()
    write_json_atomic(cpath, consent)
    item = get_item(layout, consent["item_id"])
    root = layout.project_dir(item["rel"])
    if pause_writes is not None:
        pause_writes()
    append_event(layout, "execute_start", run_id=run_id, consent_id=consent_id)
    # recheck everything against what was approved
    try:
        manifest = scan_project(layout, consent["item_id"])
    except AriadneError as exc:
        _refuse_execute(layout, receipt, state, exc.code)
        raise
    if manifest["digest"] != consent["manifest_digest"] or state.get("phase") == "stale":
        _refuse_execute(layout, receipt, state, "changed_after_verify")
        raise AriadneError("stale_receipt", "That receipt belonged to the previous version.",
                           run_id=run_id)
    if file_digest(layout.workspace / receipt["archive_location"]) != consent["archive_digest"]:
        _refuse_execute(layout, receipt, state, "archive_changed")
        raise AriadneError("archive_changed", "The archive is not the one that was verified.")
    # staging: same-volume rename, then check again, then remove
    staged_parent = layout.staging / run_id
    staged_parent.mkdir(parents=True, exist_ok=True)
    staged = staged_parent / root.name
    state.update({"phase": "staging", "staged": staged.relative_to(layout.workspace).as_posix(),
                  "consent_id": consent_id})
    save_state(layout, state)
    append_event(layout, "staging", run_id=run_id)
    os.rename(root, staged)
    fsync_dir(root.parent)
    fsync_dir(staged_parent)
    crash_point("after_staging")
    state["phase"] = "staged"
    save_state(layout, state)
    from .scan import _walk  # same walker, on the staged copy
    files = []
    _walk(staged, staged, os.lstat(staged).st_dev, files, {}, True)
    files.sort(key=lambda f: f["path"])
    if canonical_digest(files) != consent["manifest_digest"]:
        # unexpected difference: stop and keep (put back where it was)
        os.rename(staged, root)
        state["phase"] = "verified"
        save_state(layout, state)
        append_event(layout, "execute_stopped", run_id=run_id, reason="staged_mismatch")
        raise AriadneError("staged_mismatch", "The staged copy differed. It was put back.")
    arc.remove_tree(staged)
    staged_parent.rmdir()
    crash_point("after_remove")
    receipt.update({"state": "removed", "consent_id": consent_id, "removed_at": now_iso()})
    save_receipt(layout, receipt)
    state.update({"phase": "removed", "staged": None})
    save_state(layout, state)
    b = breakdown(layout)
    append_event(layout, "removed", run_id=run_id, consent_id=consent_id,
                 net_bytes=receipt["net_bytes"], used_after=b["used"], free_after=b["free"])
    return receipt


def _refuse_execute(layout: Layout, receipt: Dict[str, Any], state: Dict[str, Any],
                    reason: str) -> None:
    receipt.update({"state": "stale" if reason == "changed_after_verify" else "refused",
                    "failure_reason": reason})
    save_receipt(layout, receipt)
    state["phase"] = "stale" if reason == "changed_after_verify" else "refused"
    save_state(layout, state)
    append_event(layout, "execute_refused", run_id=receipt["run_id"], reason=reason,
                 original_kept=True)


# ---------------------------------------------------------------- restore

def suggest_target(layout: Layout, rel: str) -> str:
    n = 2
    while True:
        cand = "%s-restored-%d" % (rel, n)
        if not layout.project_dir(cand).exists():
            return cand
        n += 1


def restore_offline(layout: Layout, run_id: str, target_rel: Optional[str] = None) -> Dict[str, Any]:
    with exclusive(layout):
        return _restore(layout, run_id, target_rel)


def _restore(layout: Layout, run_id: str, target_rel: Optional[str]) -> Dict[str, Any]:
    t0 = time.time()
    receipt = load_receipt(layout, run_id)
    if receipt.get("state") not in ("removed", "restored"):
        raise AriadneError("not_removed", "There is nothing to restore for this run.")
    manifest = read_json(manifest_path(layout, run_id))
    if manifest is None or canonical_digest(manifest["files"]) != receipt["manifest_digest"]:
        raise AriadneError("manifest_bad", "The saved file list does not match the receipt.")
    rel = target_rel or manifest["rel"]
    if not rel.startswith("projects/") or ".." in Path(rel).parts or "/" in rel[len("projects/"):]:
        raise AriadneError("bad_target", "Restore goes into the demo projects folder only.")
    target = layout.project_dir(rel)
    if target.exists():
        raise AriadneError("target_exists", "A folder with that name exists. It is not overwritten.",
                           suggested=suggest_target(layout, manifest["rel"]))
    archive_path = layout.workspace / receipt["archive_location"]
    if not archive_path.exists():
        raise AriadneError("archive_missing", "The local archive is not there.")
    require_quota(layout, manifest["total_bytes"], "unpack the project")
    require_disk(layout.workspace, manifest["total_bytes"], "unpack the project")
    temp = layout.projects / (".restore-%s" % run_id)
    if temp.exists():
        arc.remove_tree(temp)
    append_event(layout, "restore_start", run_id=run_id, target=rel)
    try:
        arc.unpack_and_check(archive_path, manifest, temp, expected_digest=receipt["archive_digest"])
    except AriadneError:
        arc.remove_tree(temp)
        raise
    os.rename(temp, target)
    fsync_dir(target.parent)
    reg = read_json(layout.registry_file)
    reg["items"][receipt["item_id"]]["rel"] = rel
    write_json_atomic(layout.registry_file, reg)
    refresh_root_identity(layout, receipt["item_id"])
    expected = receipt.get("sign_at_verify")
    launch = launch_check(target, expected)
    location_id = new_id("loc")
    receipt.update({"state": "restored", "restore_location_id": location_id,
                    "restored_at": now_iso(),
                    "launch_check": {"ok": launch["ok"], "sign_matches": launch["sign_matches"],
                                     "port": launch["port"], "ms": launch["ms"]}})
    save_receipt(layout, receipt)
    state = load_state(layout)
    state.update({"phase": "restored", "restored_rel": rel})
    save_state(layout, state)
    b = breakdown(layout)
    ms = int((time.time() - t0) * 1000)
    append_event(layout, "restored", run_id=run_id, location_id=location_id, target=rel,
                 sign=launch["sign"], sign_matches=launch["sign_matches"], files=manifest["file_count"],
                 used_after=b["used"], free_after=b["free"], ms=ms)
    return {"receipt": receipt, "target": rel, "sign": launch["sign"], "ms": ms}


# ---------------------------------------------------------------- crash recovery

def reconcile(layout: Layout) -> Dict[str, Any]:
    """Run on every start. Compares the recorded phase with the real folders and
    never continues a removal. Outcomes:
      proving            -> temp files of that run removed, phase failed
      staging, folder still in place  -> nothing moved, phase refused (check again)
      staging/staged, folder in staging -> phase isolated (the person puts it back)
      staged, folder gone, archive intact -> removal recorded once (no double count)
    """
    with exclusive(layout):
        return _reconcile(layout)


def _reconcile(layout: Layout) -> Dict[str, Any]:
    state = load_state(layout)
    phase = state.get("phase", "idle")
    run_id = state.get("run_id")
    report: Dict[str, Any] = {"phase_before": phase, "action": "none"}
    if run_id and phase in ("proving", "failed"):
        removed = _cleanup_run_temp(layout, run_id)
        if phase == "proving" or removed:
            report["temp_removed"] = removed
        if phase == "proving":
            # the run never finished its check: its archive (if written) is not usable
            for p in layout.archives.glob("*-%s.zip" % run_id):
                p.unlink()
                removed += 1
                report["temp_removed"] = removed
            state["phase"] = "failed"
            state["failure"] = {"code": "interrupted", "message": "The check was interrupted."}
            receipt = read_json(receipt_path(layout, run_id))
            if receipt:
                receipt.update({"state": "failed", "failure_reason": "interrupted"})
                save_receipt(layout, receipt)
            save_state(layout, state)
            report["action"] = "interrupted_prove_cleaned"
    elif run_id and phase in ("staging", "staged"):
        item = get_item(layout, state["item_id"])
        root = layout.project_dir(item["rel"])
        staged = layout.workspace / state["staged"] if state.get("staged") else None
        root_there = root.exists()
        staged_there = staged is not None and staged.exists()
        receipt = load_receipt(layout, run_id)
        if root_there and not staged_there:
            receipt.update({"state": "refused", "failure_reason": "interrupted_before_move"})
            save_receipt(layout, receipt)
            state.update({"phase": "refused", "staged": None})
            report["action"] = "nothing_moved"
        elif staged_there and not root_there:
            state["phase"] = "isolated"
            report["action"] = "isolated_found"
        elif not root_there and not staged_there:
            arch = layout.workspace / receipt["archive_location"]
            if arch.exists() and file_digest(arch) == receipt["archive_digest"]:
                receipt.update({"state": "removed", "removed_at": receipt.get("removed_at") or now_iso(),
                                "recovered_after_restart": True})
                save_receipt(layout, receipt)
                if staged is not None and staged.parent.is_dir():
                    try:
                        staged.parent.rmdir()
                    except OSError:
                        pass
                state.update({"phase": "removed", "staged": None})
                b = breakdown(layout)
                append_event(layout, "removed", run_id=run_id, consent_id=receipt.get("consent_id"),
                             net_bytes=receipt["net_bytes"], used_after=b["used"],
                             free_after=b["free"], recovered=True)
                report["action"] = "removal_recorded"
            else:
                state["phase"] = "isolated"
                report["action"] = "missing_needs_person"
        else:  # both present: should not happen; keep both, ask the person
            state["phase"] = "isolated"
            report["action"] = "both_present"
        save_state(layout, state)
    report["phase_after"] = state.get("phase")
    if report["action"] != "none":
        append_event(layout, "reconcile", **report)
    return report


def put_back(layout: Layout) -> Dict[str, Any]:
    """Return an isolated project to its original place (the default after a crash).
    If the staged copy is complete it is renamed back. If the crash came during the
    removal and the staged copy is incomplete, the original is rebuilt from the
    verified archive instead, and only then the incomplete leftover is cleared."""
    with exclusive(layout):
        state = load_state(layout)
        if state.get("phase") != "isolated":
            raise AriadneError("not_isolated", "Nothing is waiting to be put back.")
        run_id = state["run_id"]
        item = get_item(layout, state["item_id"])
        root = layout.project_dir(item["rel"])
        staged = layout.workspace / state["staged"] if state.get("staged") else None
        if root.exists():
            raise AriadneError("target_exists", "The original place is taken. Nothing was moved.")
        manifest = read_json(manifest_path(layout, run_id)) or {}
        receipt = load_receipt(layout, run_id)
        how = "renamed"
        complete = False
        if staged is not None and staged.exists():
            from .scan import _walk
            files: List[Dict[str, Any]] = []
            try:
                _walk(staged, staged, os.lstat(staged).st_dev, files, {}, True)
                files.sort(key=lambda f: f["path"])
                complete = canonical_digest(files) == manifest.get("digest")
            except (AriadneError, OSError):
                complete = False
        if complete:
            os.rename(staged, root)
            fsync_dir(root.parent)
        else:
            how = "rebuilt_from_archive"
            arch = layout.workspace / receipt["archive_location"]
            tmp = layout.projects / (".putback-" + run_id)
            if tmp.exists():
                arc.remove_tree(tmp)
            arc.unpack_and_check(arch, manifest, tmp, receipt["archive_digest"])
            os.rename(tmp, root)
            fsync_dir(root.parent)
            if staged is not None and staged.exists():
                arc.remove_tree(staged)
        if staged is not None:
            try:
                staged.parent.rmdir()
            except OSError:
                pass
        refresh_root_identity(layout, state["item_id"])
        receipt.update({"state": "put_back", "failure_reason": "interrupted_after_staging",
                        "put_back_how": how})
        save_receipt(layout, receipt)
        state.update({"phase": "put_back", "staged": None})
        save_state(layout, state)
        append_event(layout, "put_back", run_id=run_id, how=how)
        return {"ok": True, "how": how}


def discard_run_archive(layout: Layout, run_id: str) -> int:
    """Delete the archive of a run that can no longer be used (stale, failed, not enough).
    Only Ariadne's own archive for that run is touched; the receipt stays as a record."""
    receipt = read_json(receipt_path(layout, run_id))
    if not receipt or receipt.get("state") not in ("stale", "failed", "not_enough", "refused"):
        return 0
    loc = receipt.get("archive_location")
    freed = 0
    if loc:
        p = layout.workspace / loc
        if p.exists():
            freed = p.stat().st_size
            p.unlink()
    m = manifest_path(layout, run_id)
    if m.exists():
        freed += m.stat().st_size
        m.unlink()
    receipt["archive_discarded"] = True
    save_receipt(layout, receipt)
    append_event(layout, "archive_discarded", run_id=run_id, freed_bytes=freed,
                 reason=receipt.get("state"))
    return freed
