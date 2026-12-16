"""Command line: python3 -m ariadne <preflight|reset|rehearse|start|export|verify>."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import sys
import time
import zlib
from pathlib import Path

from .common import MIB, Layout, file_digest, read_json

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASE = os.environ.get("ARIADNE_HOME", str(ROOT / "demo-workspace"))
NEED_DISK = 1100 * MIB  # pristine 240 + workspace up to 320 + trial 192 + restore temp, rounded up


def _port_free(port: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def preflight(base: str, port: int, quiet: bool = False) -> int:
    """Checks before a live run. Prints one line per check and returns non-zero on any fail."""
    from demo.generate import pristine_ok
    from . import flow
    layout = Layout(base)
    checks = []

    def add(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})

    add("python >= 3.9", sys.version_info >= (3, 9), sys.version.split()[0])
    probe = layout.base if layout.base.exists() else layout.base.parent
    while not probe.exists():
        probe = probe.parent
    free = shutil.disk_usage(str(probe)).free
    add("free disk >= %d MiB" % (NEED_DISK // MIB), free >= NEED_DISK, "%d MiB free" % (free // MIB))
    add("stage port %d free" % port, _port_free(port))
    add("zlib works", zlib.decompress(zlib.compress(b"ariadne" * 100)) == b"ariadne" * 100)
    for rel in ("site/stage.html", "site/stage.css", "site/stage.js", "site/frames.js", "site/replay.html",
                "site/still.html", "site/compare.html", "site/compare.json", "demo/shop_template/index.html"):
        add("file %s" % rel, (ROOT / rel).is_file())
    pristine = pristine_ok(layout)
    add("synthetic data generated", pristine, "run: python3 -m ariadne reset" if not pristine else "")
    if pristine:
        info = read_json(layout.pristine / "pristine.json")
        rm = read_json(layout.pristine / "remote" / "remote-manifest.json")["P1"]
        proj = layout.pristine / "workspace" / "projects" / "shop-app"
        bad = [f["path"] for f in rm["files"]
               if not (proj / f["path"]).is_file() or (proj / f["path"]).stat().st_size != f["size"]]
        add("synthetic data sizes match", not bad and rm["total_bytes"] == info["project_bytes"],
            "%d files, %.1f MiB" % (rm["file_count"], rm["total_bytes"] / MIB))
    if (layout.workspace / ".ariadne").exists():
        state = flow.load_state(layout)
        add("workspace state readable", True, state.get("phase", "idle"))
        for r in sorted(layout.receipts.glob("run-*.json")):
            if r.name.endswith(".manifest.json"):
                continue
            rec = read_json(r)
            if rec and rec.get("state") in ("verified", "removed") and rec.get("archive_location"):
                a = layout.workspace / rec["archive_location"]
                ok = a.exists() and file_digest(a) == rec["archive_digest"]
                add("archive %s matches its receipt" % rec["run_id"], ok)
        tmp = [p.name for p in layout.archives.glob(".tmp-*")] if layout.archives.exists() else []
        add("no half-written archives", not tmp, ", ".join(tmp))
    novita = bool(os.environ.get("NOVITA_API_KEY") and os.environ.get("NOVITA_MODEL"))
    add("agent backend", True, "novita (key set)" if novita else "sim (no NOVITA_API_KEY: simulated, labelled)")
    failed = [c for c in checks if not c["ok"]]
    if not quiet:
        for c in checks:
            print("%s  %s%s" % ("PASS" if c["ok"] else "FAIL", c["check"],
                                ("  (%s)" % c["detail"]) if c["detail"] else ""))
        print("preflight: %d checks, %d failed" % (len(checks), len(failed)))
    return 1 if failed else 0


def cmd_start(args) -> int:
    from demo.reset import reset
    from . import flow
    from .app import Stage, serve
    layout = Layout(args.base)
    if not layout.registry_file.exists():
        print("No demo workspace yet; creating it (first time takes about 7 s)...")
        reset(layout.base)
    report = flow.reconcile(layout)
    if report["action"] != "none":
        print("Recovered after an interruption: %s" % report["action"])
    backend = args.backend or ("novita" if os.environ.get("NOVITA_API_KEY") and os.environ.get("NOVITA_MODEL") else "sim")
    sim = None
    sim_url = None
    if backend == "sim":
        from demo.fake_model_server import FakeModelServer
        sim = FakeModelServer(os.environ.get("ARIADNE_SIM_MODE", "ok"),
                              int(os.environ.get("ARIADNE_SIM_LATENCY_MS", "300"))).start()
        sim_url = sim.url
    stage = Stage(layout.base, backend=backend, sim_url=sim_url)
    stage.reset_ui()
    stage.start_shop()
    httpd = serve(stage, args.port)
    url = "http://127.0.0.1:%d/" % httpd.server_address[1]
    print("Ariadne stage: %s" % url)
    print("Agent: %s" % stage.facts()["backend_label"])
    print("Press Ctrl+C to stop.")
    if args.open:
        import webbrowser
        webbrowser.open(url)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
    stage.stop_shop()
    httpd.shutdown()
    if sim:
        sim.stop()
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ariadne", description="Ariadne demo: make room, prove, restore offline.")
    ap.add_argument("--base", default=DEFAULT_BASE, help="demo base folder (default: ./demo-workspace)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("preflight", help="check disk, port, data and archives before a run")
    p.add_argument("--port", type=int, default=8765)
    sub.add_parser("reset", help="fresh copy of the synthetic demo workspace")
    p = sub.add_parser("rehearse", help="reset, then preflight (one step before going on stage)")
    p.add_argument("--port", type=int, default=8765)
    p = sub.add_parser("start", help="start the stage page")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--backend", choices=["sim", "rules", "novita"])
    p.add_argument("--open", action="store_true", help="open the page in the default browser")
    p = sub.add_parser("export", help="export the event log as a replay file")
    p.add_argument("--out", default=str(ROOT / "evidence" / "replay.json"))
    p = sub.add_parser("verify", help="recompute every number in a replay file")
    p.add_argument("replay", nargs="?", default=str(ROOT / "evidence" / "replay.json"))
    sub.add_parser("counterexample", help="media-heavy project: shows 'Not enough saved this time.'")
    args = ap.parse_args(argv)
    if args.cmd == "preflight":
        return preflight(args.base, args.port)
    if args.cmd == "reset":
        from demo.reset import reset
        print(json.dumps(reset(Path(args.base))))
        return 0
    if args.cmd == "rehearse":
        from demo.reset import reset
        print(json.dumps(reset(Path(args.base))))
        return preflight(args.base, args.port)
    if args.cmd == "start":
        return cmd_start(args)
    if args.cmd == "export":
        from .replay import export
        out = export(Layout(args.base), Path(args.out))
        print("wrote %s (%d events)" % (args.out, out["event_count"]))
        return 0
    if args.cmd == "verify":
        from .replay import verify_file
        res = verify_file(Path(args.replay))
        for line in res["lines"]:
            print(line)
        return 0 if res["ok"] else 1
    if args.cmd == "counterexample":
        from demo.counterexample import main as counter_main
        return counter_main()
    return 2


if __name__ == "__main__":
    sys.exit(main())
