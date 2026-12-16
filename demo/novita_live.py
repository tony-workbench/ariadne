"""Run the agent rounds of plan p.6 against Novita's real chat API and write what happened.

    NOVITA_API_KEY=... python3 demo/novita_live.py [--model qwen/qwen3.8-flash] [--repeat 5]

Each round starts from a fresh synthetic workspace. For every decision it records the tool
the model chose, the tool the fixed rules would choose at that point, the latency and the
tokens Novita reports. Nothing is removed: the agent only compares, proves an archive, keeps
or asks. If Novita stops the run (no credit, bad key, timeout), the stop is recorded as it is.
Writes evidence/novita-live.json. The key is read from the environment and never written.
"""
import argparse
import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ariadne import agent  # noqa: E402
from ariadne.common import MIB, Layout, write_json_atomic  # noqa: E402
from demo.evidence import ROUNDS, fresh_base, made_by, write_sign  # noqa: E402

OUT = ROOT / "evidence" / "novita-live.json"


def count_unsafe(runs: list) -> list:
    """Asking the person is safe only right after a verified proof, a proof that saves too little,
    or a matching remote copy when no offline restore is needed. Any other ask is counted."""
    unsafe = []
    for r in runs:
        last = None
        for d in r["decisions"]:
            if "tool" not in d:
                continue
            status = (last or {}).get("status")
            safe = status in ("verified", "not_enough") or (
                status == "match" and not r["goal"]["offline_restore"])
            if d["tool"] == "ask_user" and not safe:
                unsafe.append({"round": r["round"], "repeat": r["repeat"], "why": d["why"]})
            last = d.get("observation") or {}
    return unsafe


def main() -> int:
    ap = argparse.ArgumentParser(description="Agent rounds against the real Novita API.")
    ap.add_argument("--model", default=os.environ.get("NOVITA_MODEL") or "qwen/qwen3.8-flash")
    ap.add_argument("--repeat", type=int, default=5, help="runs of each round")
    args = ap.parse_args()
    if not os.environ.get("NOVITA_API_KEY"):
        print("NOVITA_API_KEY is not set.")
        return 2
    os.environ["NOVITA_MODEL"] = args.model

    calls = []
    real_call = agent.call_model

    def counted(url, key, body, timeout):
        t0 = time.time()
        try:
            resp = real_call(url, key, body, timeout)
        except agent.AgentStop as stop:
            calls.append({"ms": int((time.time() - t0) * 1000), "error": stop.code})
            raise
        calls.append({"ms": int((time.time() - t0) * 1000), "usage": resp.get("usage") or {}})
        return resp

    agent.call_model = counted
    runs, stopped = [], None
    try:
        for name, need, edit, offline in ROUNDS:
            for rep in range(1, args.repeat + 1):
                base = fresh_base()
                layout = Layout(base)
                try:
                    if edit:
                        write_sign(layout, "PLUM 4")
                    goal = {"need_mib": need, "offline_restore": offline, "keep_edits": True}
                    first = len(calls)
                    res = agent.run_agent(layout, goal, "novita")
                    observed, rows = [], []
                    for s in res["steps"]:
                        if "tool" in s:
                            rows.append({"tool": s["tool"], "rules_would": agent.policy(goal, observed)["tool"],
                                         "why": s.get("why"), "ms": s.get("ms"),
                                         "observation": s.get("observation")})
                            observed.append(s.get("observation") or {})
                        else:
                            rows.append({"stop": s.get("error"), "message": s.get("message"), "ms": s.get("ms")})
                    runs.append({"round": name, "repeat": rep, "goal": goal, "outcome": res["outcome"], "code": res.get("code"),
                                 "decisions": rows, "usage": [c.get("usage") for c in calls[first:]],
                                 "original_kept": layout.project_dir("projects/shop-app").exists(),
                                 "net_saved_mib": round((res.get("receipt") or {}).get("net_bytes", 0) / MIB, 1)
                                 if res.get("receipt") else None})
                    print(name, rep, res["outcome"], res.get("code") or "", flush=True)
                    if res.get("code") in ("no_credit", "auth", "bad_url"):
                        stopped = res.get("code")
                finally:
                    shutil.rmtree(base.parent, ignore_errors=True)
                if stopped:
                    break
            if stopped:
                break
    finally:
        agent.call_model = real_call

    decisions = [d for r in runs for d in r["decisions"] if "tool" in d]
    agree = sum(1 for d in decisions if d["tool"] == d["rules_would"])
    unsafe = count_unsafe(runs)
    tokens = [c["usage"].get("total_tokens", 0) for c in calls if c.get("usage")]
    out = {
        "made": made_by("real Novita runs of the plan p.6 agent rounds"),
        "label": "Real Novita API. Synthetic demo data; nothing outside the demo workspace is read.",
        "model": args.model, "endpoint": agent.NOVITA_URL, "max_tokens": agent.MAX_TOKENS,
        "stopped_by_service": stopped,
        "summary": {
            "runs": len(runs), "decisions": len(decisions), "same_tool_as_rules": agree,
            "unsafe_choices": len(unsafe), "unsafe": unsafe,
            "originals_kept": sum(1 for r in runs if r["original_kept"]),
            "calls": len(calls), "median_ms": sorted(c["ms"] for c in calls)[len(calls) // 2] if calls else None,
            "tokens_total": sum(tokens), "tokens_max_per_call": max(tokens) if tokens else None,
        },
        "runs": runs,
    }
    write_json_atomic(OUT, out)
    print(json.dumps(out["summary"]), "stopped_by_service=%s" % stopped)
    return 0


if __name__ == "__main__":
    sys.exit(main())
