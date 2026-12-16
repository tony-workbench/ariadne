"""The stage server: one local web page that drives the whole demo.

It serves site/ and a small JSON API on 127.0.0.1. All work runs through ariadne.flow,
ariadne.agent and ariadne.render; this file only keeps the live shop server, runs
jobs in a background thread and turns the facts into one "frame" name for the page.
"""

from __future__ import annotations

import json
import mimetypes
import os
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional

from . import agent, flow, observe, render, replay
from .common import MIB, AriadneError, Layout, append_event, read_events, read_json
from .quota import breakdown
from .shop_server import ShopServer

SITE = Path(__file__).resolve().parent.parent / "site"
BASE_SIGN = "OPEN"


def _mib(n: Optional[int]) -> Optional[float]:
    return None if n is None else round(n / MIB, 1)


class Stage:
    def __init__(self, base: os.PathLike, backend: str = "sim", sim_url: Optional[str] = None) -> None:
        self.layout = Layout(base)
        self.backend = backend
        self.sim_url = sim_url
        self.goal = {"need_mib": None, "offline_restore": True, "keep_edits": True}
        self.lock = threading.RLock()
        self.job: Optional[str] = None
        self.shop: Optional[ShopServer] = None
        self.ui: Dict[str, Any] = {}
        self.fault_next: Optional[str] = None  # 3-minute demo: damage the next archive on purpose
        self.skip_render = False  # 30-second demo: remove and reopen, no render (plan p.4)
        observe.install()
        self._watch()

    # ------------------------------------------------------------ helpers
    def _watch(self) -> None:
        L = self.layout
        observe.set_watch([("protected", L.fixed / "protected"), ("not_scanned", L.not_scanned)])

    def start_shop(self) -> None:
        state = flow.load_state(self.layout)
        reg = read_json(self.layout.registry_file) or {}
        item = (reg.get("items") or {}).get("P1")
        if not item:
            return
        root = self.layout.project_dir(item["rel"])
        if not root.is_dir() or state.get("phase") in ("removed",):
            return
        if self.shop is not None:
            self.shop.stop()
        self.shop = ShopServer(root, on_save=self._on_save).start()
        self.ui["shop_started_at"] = time.time()

    def stop_shop(self) -> None:
        if self.shop is not None:
            self.shop.stop()
            self.shop = None

    def _on_save(self, text: str) -> None:
        append_event(self.layout, "sign_saved", sign=text)
        self.ui["last_saved"] = text

    def reset_ui(self) -> None:
        self.ui = {"agent": None, "render": None, "restore": None, "error": None,
                   "consent": None, "notice": None}

    # ------------------------------------------------------------ jobs
    def run_job(self, name: str, fn) -> Dict[str, Any]:
        with self.lock:
            if self.job is not None:
                return {"ok": False, "error": {"code": "busy", "message": "Still working."}}
            self.job = name

        def worker():
            try:
                fn()
            except AriadneError as exc:
                self.ui["error"] = exc.as_dict()
            except Exception as exc:  # shown on screen with the real reason
                self.ui["error"] = {"code": "internal", "message": str(exc)[:200]}
                traceback.print_exc()
            finally:
                with self.lock:
                    self.job = None

        threading.Thread(target=worker, daemon=True).start()
        return {"ok": True}

    def make_room(self) -> Dict[str, Any]:
        b = breakdown(self.layout)
        short = render.CACHE_BYTES - b["free"]
        need_mib = self.goal["need_mib"] if self.goal.get("need_mib") else max(round(short / MIB, 1), 0.1)
        goal = dict(self.goal, need_mib=need_mib)
        self.ui.update({"agent": {"running": True, "steps": [], "label": agent.LABELS[self.backend],
                                  "goal": goal}, "error": None, "consent": None})
        state = flow.load_state(self.layout)
        if state.get("run_id"):
            flow.discard_run_archive(self.layout, state["run_id"])

        def on_step(step):
            self.ui["agent"]["steps"].append(step)
            obs = step.get("observation") or {}
            if obs.get("tool") == "compare_base" and obs.get("status") == "mismatch":
                time.sleep(float(os.environ.get("ARIADNE_DWELL_S", "1.2")))  # let the refusal be seen

        def job():
            fault = self.fault_next
            self.fault_next = None
            if fault:
                os.environ["ARIADNE_FAULT"] = fault
            try:
                res = agent.run_agent(self.layout, goal, self.backend, on_step=on_step,
                                      sim_url=self.sim_url)
            except AriadneError as exc:  # e.g. Novita chosen without a key: nothing runs
                res = {"outcome": "stopped", "code": exc.code, "message": exc.message, "steps": [],
                       "run_id": None, "receipt": None, "backend": self.backend,
                       "label": agent.LABELS[self.backend]}
            finally:
                if fault:
                    os.environ.pop("ARIADNE_FAULT", None)
            res["running"] = False
            res["goal"] = goal
            self.ui["agent"] = res
            if res.get("outcome") == "approval" and res.get("run_id"):
                self.ui["consent"] = flow.create_consent(self.layout, os.path.basename(res["run_id"]))

        return self.run_job("make_room", job)

    def check_again(self) -> Dict[str, Any]:
        """After a stale receipt: verify the current version again (no model needed)."""
        state = flow.load_state(self.layout)
        old = state.get("run_id")
        b = breakdown(self.layout)
        need_mib = (self.ui.get("agent") or {}).get("goal", {}).get("need_mib") or 16

        def job():
            if old:
                flow.discard_run_archive(self.layout, old)
            receipt = flow.prove_archive(self.layout, "P1", int(need_mib * MIB))
            agent_ui = self.ui.get("agent") or {}
            agent_ui["recheck"] = {"run_id": receipt["run_id"], "state": receipt["state"]}
            agent_ui["receipt"] = receipt
            agent_ui["run_id"] = receipt["run_id"]
            agent_ui["outcome"] = "approval" if receipt["state"] == "verified" else receipt["state"]
            self.ui["agent"] = agent_ui
            self.ui["error"] = None
            if receipt["state"] == "verified":
                self.ui["consent"] = flow.create_consent(self.layout, os.path.basename(receipt["run_id"]))
        del b
        return self.run_job("check_again", job)

    def approve(self) -> Dict[str, Any]:
        consent = self.ui.get("consent")
        if not consent:
            return {"ok": False, "error": {"code": "no_consent", "message": "Nothing to approve."}}

        def job():
            try:
                flow.execute_removal(self.layout, consent["consent_id"], pause_writes=self.stop_shop)
            except AriadneError as exc:
                self.ui["consent"] = None
                self.ui["error"] = exc.as_dict()
                self.start_shop()  # nothing was removed: reopen the shop
                return
            self.ui["consent"] = None
            if self.skip_render:
                return
            self.ui["render"] = {"running": True}
            t0 = time.time()
            try:
                res = render.render_preview(self.layout)
            except AriadneError as exc:
                # the removal already succeeded and the archive is kept: show the
                # "removed" screen (Restore offline stays available) and log why
                self.ui["render"] = {"running": False, "error": exc.as_dict()}
                append_event(self.layout, "render_failed", code=exc.code)
                return
            res["ms"] = int((time.time() - t0) * 1000)
            res["running"] = False
            self.ui["render"] = res
            append_event(self.layout, "render_done", **{k: res[k] for k in
                         ("render_id", "preview_bytes", "frames", "cache_bytes", "cache_released", "ms")})

        return self.run_job("approve", job)

    def render_now(self) -> Dict[str, Any]:
        def job():
            t0 = time.time()
            try:
                res = render.render_preview(self.layout)
            except AriadneError as exc:
                append_event(self.layout, "render_blocked", short_bytes=exc.detail.get("short_bytes"))
                raise
            res["ms"] = int((time.time() - t0) * 1000)
            self.ui["render"] = res
        return self.run_job("render", job)

    def restore(self, target: Optional[str] = None) -> Dict[str, Any]:
        state = flow.load_state(self.layout)
        run_id = state.get("run_id")

        def job():
            observe.begin("restore")
            try:
                res = flow.restore_offline(self.layout, run_id, target)
            except AriadneError as exc:
                self.ui["restore"] = {"error": exc.as_dict()}
                append_event(self.layout, "restore_blocked", code=exc.code,
                             short_bytes=exc.detail.get("short_bytes"),
                             suggested=exc.detail.get("suggested"))
                return
            finally:
                observe.end()
            res["remote_connects"] = observe.snapshot()["phase_remote"].get("restore", 0)
            append_event(self.layout, "restore_network", remote_connects=res["remote_connects"],
                         scope="this Python process (audit hook)")
            self.ui["restore"] = res
            self.start_shop()

        return self.run_job("restore", job)

    def put_back(self) -> Dict[str, Any]:
        def job():
            flow.put_back(self.layout)
            self.start_shop()
        return self.run_job("put_back", job)

    def reset(self) -> Dict[str, Any]:
        from demo.reset import reset as do_reset

        def job():
            self.stop_shop()
            do_reset(self.layout.base)
            self.reset_ui()
            self.goal["need_mib"] = None
            observe.reset_counts()
            self.start_shop()
        return self.run_job("reset", job)

    # ------------------------------------------------------------ state
    def facts(self) -> Dict[str, Any]:
        L = self.layout
        state = flow.load_state(L)
        b = breakdown(L)
        reg = read_json(L.registry_file) or {}
        item = (reg.get("items") or {}).get("P1") or {}
        rel = item.get("rel", "projects/shop-app")
        root = L.project_dir(rel)
        local_sign = flow.read_sign_file(root) if root.is_dir() else None
        receipt = None
        if state.get("run_id"):
            receipt = read_json(flow.receipt_path(L, state["run_id"]))
        consent = self.ui.get("consent")
        consent_view = None
        if consent:
            consent_view = {"consent_id": consent["consent_id"],
                            "expires_in_s": max(0, int(consent["expires_at"] - time.time()))}
        short = render.CACHE_BYTES - b["free"]
        f = {
            "phase": state.get("phase", "idle"),
            "job": self.job,
            "backend": self.backend,
            "backend_label": agent.LABELS[self.backend],
            "project": {"rel": rel, "name": Path(rel).name, "exists": root.is_dir()},
            "original_rel": "projects/shop-app",
            "original_exists": L.project_dir("projects/shop-app").is_dir(),
            "local_sign": local_sign,
            "remote_sign": flow.remote_sign(L),
            "base_sign": BASE_SIGN,
            "shop_url": self.shop.url if self.shop else None,
            "shop_port": self.shop.port if self.shop else None,
            "quota": {k: _mib(v) for k, v in b.items()},
            "render_need_mib": _mib(render.CACHE_BYTES),
            "short_mib": _mib(short) if short > 0 else 0,
            "receipt": _receipt_view(receipt),
            "consent": consent_view,
            "agent": self.ui.get("agent"),
            "render": self.ui.get("render"),
            "restore": self.ui.get("restore"),
            "error": self.ui.get("error"),
            "observed": observe.snapshot(),
            "goal": self.goal,
            "fault_next": self.fault_next,
            "skip_render": self.skip_render,
            "server_time": time.time(),
        }
        f["frame"] = frame_for(f)
        return f


def _receipt_view(r: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not r:
        return None
    keys = ("run_id", "item_id", "state", "file_count", "checked_files", "before_bytes",
            "retained_bytes", "net_bytes", "verified_at", "archive_location", "manifest_digest",
            "archive_digest", "consent_id", "restore_location_id", "launch_check",
            "failure_reason", "failure_message", "prove_ms", "sign_at_verify", "removed_at",
            "restored_at")
    out = {k: r.get(k) for k in keys if k in r}
    for k in ("before_bytes", "retained_bytes", "net_bytes"):
        if out.get(k) is not None:
            out[k.replace("_bytes", "_mib")] = _mib(out[k])
    return out


def frame_for(f: Dict[str, Any]) -> str:
    """One name per screen state. Mirrors the table on plan page 3."""
    phase = f["phase"]
    job = f["job"]
    ag = f.get("agent") or {}
    err = f.get("error") or {}
    rest = f.get("restore") or {}
    rend = f.get("render") or {}
    if job == "reset":
        return "resetting"
    if phase == "isolated":
        return "isolated"
    if job == "restore":
        return "restoring"
    if phase == "restored":
        return "reopened"
    if rest.get("error"):
        return "restore_blocked"
    if phase == "removed":
        if rend.get("running") or job == "approve":
            return "rendering"
        if rend.get("preview"):
            return "rendered"
        return "removed"
    if job == "approve":
        return "removing"
    if err.get("code") == "stale_receipt" or phase == "stale":
        return "stale"
    if job in ("make_room", "check_again"):
        steps = ag.get("steps") or []
        if any((s.get("observation") or {}).get("status") == "mismatch" for s in steps):
            return "route_failed"
        if job == "check_again":
            return "checking_again"
        return "thinking"
    if ag:
        outcome = ag.get("outcome")
        if outcome == "approval" and f.get("consent"):
            return "verified"
        if outcome == "not_enough":
            return "not_enough"
        if outcome == "stopped":
            return "agent_stopped"
        if outcome == "ask_remote":
            return "remote_matches"
        if outcome == "kept" or phase == "failed":
            return "prove_failed"
        if outcome == "approval" and phase == "verified":
            return "approval_expired"
    if phase == "failed":
        return "prove_failed"
    if phase == "put_back":
        return "put_back"
    if f["local_sign"] and f["local_sign"] != f["base_sign"]:
        return "saved"
    return "start"


# ---------------------------------------------------------------- HTTP

def make_handler(stage: Stage):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, code: int, obj: Any) -> None:
            body = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _file(self, path: Path) -> None:
            try:
                body = path.read_bytes()
            except OSError:
                return self._json(404, {"error": "not found"})
            ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
            if path.suffix == ".js":
                ctype = "text/javascript"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", "/stage"):
                return self._file(SITE / "stage.html")
            if path == "/replay":
                return self._file(SITE / "replay.html")
            if path == "/still":
                return self._file(SITE / "still.html")
            if path == "/compare":
                return self._file(SITE / "compare.html")
            if path == "/api/state":
                return self._json(200, stage.facts())
            if path == "/api/replay":
                q = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "")
                src = (q.get("src") or [""])[0]
                if src:
                    # a recording shipped with the site (for example replay-sample.json), verified here
                    f = SITE / src
                    if "/" in src or "\\" in src or not src.endswith(".json") or not f.is_file():
                        return self._json(404, {"error": "no such recording"})
                    try:
                        data = json.loads(f.read_text(encoding="utf-8"))
                        if not isinstance(data, dict) or not isinstance(data.get("events"), list):
                            raise ValueError("not a recording")
                        check = replay.verify(data)
                    except (ValueError, KeyError, TypeError):
                        return self._json(404, {"error": "no such recording"})
                    return self._json(200, {"label": data.get("label"), "note": data.get("note"),
                                            "summary": data.get("summary"), "check": check,
                                            "events": data.get("events") or []})
                data = replay.build(stage.layout)
                check = replay.verify(data)
                return self._json(200, {"label": data["label"], "note": data["note"],
                                        "summary": data["summary"], "check": check,
                                        "events": replay._since_reset(data["events"])})
            if path == "/api/events":
                return self._json(200, read_events(stage.layout.events_file)[-200:])
            if path.startswith("/preview/"):
                name = path[len("/preview/"):]
                if "/" in name or not name.endswith(".png"):
                    return self._json(404, {"error": "not found"})
                return self._file(stage.layout.preview / name)
            if path.startswith("/site/"):
                rel = path[len("/site/"):]
                target = (SITE / rel).resolve()
                if SITE not in target.parents:
                    return self._json(404, {"error": "not found"})
                return self._file(target)
            return self._json(404, {"error": "not found"})

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            try:
                data = json.loads(self.rfile.read(min(length, 4096)).decode("utf-8") or "{}")
            except ValueError:
                data = {}
            path = self.path.split("?", 1)[0]
            if path == "/api/make-room":
                return self._json(200, stage.make_room())
            if path == "/api/approve":
                return self._json(200, stage.approve())
            if path == "/api/check-again":
                return self._json(200, stage.check_again())
            if path == "/api/render":
                return self._json(200, stage.render_now())
            if path == "/api/restore":
                target = data.get("target")
                return self._json(200, stage.restore(target if isinstance(target, str) else None))
            if path == "/api/put-back":
                return self._json(200, stage.put_back())
            if path == "/api/reset":
                return self._json(200, stage.reset())
            if path == "/api/goal":
                try:
                    need = float(data.get("need_mib"))
                except (TypeError, ValueError):
                    return self._json(400, {"error": "need_mib must be a number"})
                stage.goal["need_mib"] = need if need > 0 else None
                return self._json(200, {"ok": True, "goal": stage.goal})
            if path == "/api/fault":
                name = data.get("name")
                if name not in ("truncate_archive", "drop_unpacked_file", None):
                    return self._json(400, {"error": "unknown fault"})
                stage.fault_next = name
                append_event(stage.layout, "fault_armed", name=name)
                return self._json(200, {"ok": True, "fault_next": name})
            if path == "/api/version":
                v = data.get("version")
                if v not in ("30s", "60s"):
                    return self._json(400, {"error": "version is 30s or 60s"})
                stage.skip_render = v == "30s"
                return self._json(200, {"ok": True, "skip_render": stage.skip_render})
            if path == "/api/backend":
                b = data.get("backend")
                if b not in agent.LABELS:
                    return self._json(400, {"error": "unknown backend"})
                stage.backend = b
                return self._json(200, {"ok": True, "backend": b})
            return self._json(404, {"error": "not found"})

    return Handler


def serve(stage: Stage, port: int = 8765) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(stage))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd
