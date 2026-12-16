"""Write the evidence files in evidence/ from real local runs.

  evidence/replay.json + site/replay-sample.json  one recorded 60-second run (stage + HTTP)
  evidence/agent-rounds.json      plan p.6: same project, different goals, edits, offline goal
  evidence/novita-sim-trace.json  plan p.8 tier 2: one success and one refusal trace
                                  (simulated model, no API key, labelled as such)
  evidence/privacy.json           plan p.9 rows 1-2: file opens per folder, fields sent

Every file says how it was made. Nothing here is typed in by hand.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from ariadne import agent, flow, observe, replay  # noqa: E402
from ariadne.common import MIB, Layout, read_json, write_json_atomic  # noqa: E402
from demo.fake_model_server import FakeModelServer  # noqa: E402
from demo.generate import generate_pristine, pristine_ok  # noqa: E402
from demo.reset import reset  # noqa: E402

EVIDENCE = REPO / "evidence"
CACHE = Path(os.environ.get("ARIADNE_TEST_CACHE", Path(tempfile.gettempdir()) / "ariadne-test-cache"))


def _commit() -> str:
    try:
        return subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True).stdout.strip() or "uncommitted"
    except OSError:
        return "uncommitted"


def made_by(what: str) -> dict:
    return {"made_by": "demo/evidence.py", "what": what, "python": platform.python_version(),
            "os": platform.system(), "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def fresh_base() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="ariadne-evidence-"))
    base = tmp / "base"
    base.mkdir()
    (base / ".ariadne-demo-base").write_text("evidence\n")
    if not pristine_ok(Layout(CACHE)):
        CACHE.mkdir(parents=True, exist_ok=True)
        (CACHE / ".ariadne-demo-base").write_text("cache\n")
        generate_pristine(Layout(CACHE))
    os.symlink(Layout(CACHE).pristine, base / "pristine")
    reset(base)
    return base


def write_sign(layout: Layout, word: str) -> None:
    write_json_atomic(layout.project_dir("projects/shop-app") / "sign.json", {"text": word})


# ------------------------------------------------------------- recorded full run
def recorded_run() -> dict:
    from demo.record_fixtures import Recorder, _post
    base = fresh_base()
    rec = Recorder(base)
    try:
        rec.reset()
        rec.word("KIWI 7")
        _post(rec.B + "/api/make-room")
        rec.wait("verified")
        _post(rec.B + "/api/approve")
        rec.wait("rendered")
        _post(rec.B + "/api/restore")
        rec.wait("reopened")
        data = replay.build(rec.stage.layout, {"made": made_by("one recorded 60-second run")})
    finally:
        rec.close()
        shutil.rmtree(base.parent, ignore_errors=True)
    check = replay.verify(data)
    if not check["ok"]:
        raise SystemExit("replay did not verify: %s" % check["lines"])
    write_json_atomic(EVIDENCE / "replay.json", data)
    write_json_atomic(REPO / "site" / "replay-sample.json", data)
    return {"events": data["event_count"], "summary": data["summary"]}


# ------------------------------------------------------------- agent rounds (p.6)
ROUNDS = [
    ("goal 16 MiB, local edit, offline goal", 16, True, True),
    ("goal 16 MiB, no local edit, offline goal", 16, False, True),
    ("goal 16 MiB, no local edit, no offline goal", 16, False, False),
    ("goal 120 MiB, local edit, offline goal", 120, True, True),
    ("goal 200 MiB, local edit, offline goal (viewer changes the goal)", 200, True, True),
]


def agent_rounds() -> dict:
    server = FakeModelServer("ok", latency_ms=0).start()
    rows = []
    try:
        for name, need, edit, offline in ROUNDS:
            base = fresh_base()
            layout = Layout(base)
            try:
                if edit:
                    write_sign(layout, "PLUM 4")
                goal = {"need_mib": need, "offline_restore": offline, "keep_edits": True}
                res = agent.run_agent(layout, goal, "sim", sim_url=server.url)
                bodies = [json.loads(l)["body"] for l in layout.model_log.read_text().splitlines()]
                rows.append({
                    "round": name,
                    "input_fields": sorted(json.loads(bodies[0]["messages"][1]["content"]).keys()),
                    "item_sent": json.loads(bodies[0]["messages"][1]["content"])["item"],
                    "decisions": [{"tool": s.get("tool"), "why": s.get("why"),
                                   "result": (s.get("observation") or {}).get("status"),
                                   "ms": s.get("ms")} for s in res["steps"]],
                    "outcome": res["outcome"],
                    "question": res.get("question"),
                    "net_saved_mib": round((res.get("receipt") or {}).get("net_bytes", 0) / MIB, 1)
                    if res.get("receipt") else None,
                    "original_kept": layout.project_dir("projects/shop-app").exists(),
                    "request_bytes": [len(json.dumps(b["messages"])) for b in bodies],
                })
            finally:
                shutil.rmtree(base.parent, ignore_errors=True)
    finally:
        server.stop()
    out = {"made": made_by("plan p.6 rounds with the simulated model"), "label": agent.LABELS["sim"],
           "note": "The simulated model answers with the same fixed policy as Rules mode. "
                   "These rounds show the tool loop and the logged fields, not a real model's judgement.",
           "rounds": rows}
    write_json_atomic(EVIDENCE / "agent-rounds.json", out)
    return out


# ------------------------------------------------------------- novita stand-in trace
def novita_trace() -> dict:
    traces = {}
    for mode in ("ok", "invalid_tool"):
        server = FakeModelServer(mode, latency_ms=300).start()
        base = fresh_base()
        layout = Layout(base)
        try:
            write_sign(layout, "FIG 3")
            res = agent.run_agent(layout, {"need_mib": 16, "offline_restore": True, "keep_edits": True},
                                  "sim", sim_url=server.url)
            lines = [json.loads(l) for l in layout.model_log.read_text().splitlines()]
            traces["success" if mode == "ok" else "refusal"] = {
                "model_id": "ariadne-sim-1 (simulated, stands in for a Novita model)",
                "endpoint_when_real": agent.NOVITA_URL,
                "requests": [{"n": l["n"], "body": l["body"]} for l in lines],
                "steps": res["steps"],
                "outcome": res["outcome"],
                "stop_code": res.get("code"),
                "max_tokens": agent.MAX_TOKENS,
                "sandbox": "Not run (Novita cloud sandbox needs an API key)",
            }
        finally:
            server.stop()
            shutil.rmtree(base.parent, ignore_errors=True)
    out = {"made": made_by("simulated Novita traces"), "label": "Simulated. No API key was used.",
           "real_novita": "See evidence/novita-live.json (python3 demo/novita_live.py).",
           "traces": traces}
    write_json_atomic(EVIDENCE / "novita-sim-trace.json", out)
    return out


# ------------------------------------------------------------- privacy (p.9 rows 1-2)
def privacy() -> dict:
    base = fresh_base()
    layout = Layout(base)
    server = FakeModelServer("ok").start()
    try:
        info = read_json(base / "pristine" / "pristine.json")
        word = "SECRET PLUM"
        write_sign(layout, word)
        observe.install()
        observe.reset_counts()
        observe.set_watch([("protected", layout.fixed / "protected"),
                           ("not_scanned", layout.not_scanned),
                           ("project", layout.project_dir("projects/shop-app"))])
        res = agent.run_agent(layout, {"need_mib": 16, "offline_restore": True, "keep_edits": True},
                              "sim", sim_url=server.url)
        snap = observe.snapshot()
        observe.set_watch([])
        log = layout.model_log.read_text()
        sent = sorted({k for l in log.splitlines()
                       for k in json.loads(json.loads(l)["body"]["messages"][1]["content"]).keys()})
        found = {name: (value in log) for name, value in (
            ("the code word", word), ("synthetic record marker", info["record_marker"]),
            ("protected decoy marker", info["marker"]), ("project folder name", "shop-app"))}
    finally:
        server.stop()
        shutil.rmtree(base.parent, ignore_errors=True)
    out = {"made": made_by("file opens counted by Python audit hooks during one agent run"),
           "outcome": res["outcome"],
           "file_opens": {"protected folder (decoy, fake thesis)": snap["opens"].get("protected", 0),
                          "not-scanned folder (fake secret)": snap["opens"].get("not_scanned", 0),
                          "project folder (read to hash and compress)": snap["opens"].get("project", 0)},
           "fields_sent_to_model": sent,
           "found_in_model_requests": found,
           "how": "ariadne/observe.py counts open() calls under each folder with sys.addaudithook. "
                  "'Not opened' and 'read but not sent' are measured separately."}
    write_json_atomic(EVIDENCE / "privacy.json", out)
    return out


def main() -> int:
    EVIDENCE.mkdir(exist_ok=True)
    print("replay:", json.dumps(recorded_run()["summary"]))
    r = agent_rounds()
    for row in r["rounds"]:
        print("round:", row["round"], "->", row["outcome"], [d["tool"] for d in row["decisions"]])
    t = novita_trace()
    print("novita sim:", {k: v["outcome"] for k, v in t["traces"].items()})
    p = privacy()
    print("privacy:", json.dumps(p["file_opens"]), json.dumps(p["found_in_model_requests"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
