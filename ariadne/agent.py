"""The agent loop: at most three model decisions, each a choice from a fixed tool list.

The model sees only the goal, one anonymous item (id, kind, size, has a base copy),
the allowed tool names and counts returned by earlier tools. It never sees file names,
paths, file contents, the sign text, digests, credentials or a command line. It has no
way to remove anything: a verified route ends with a request for the person's approval.

Backends
  novita  Novita's OpenAI-compatible chat API (needs NOVITA_API_KEY and NOVITA_MODEL)
  sim     a local stand-in server that answers in the same format (labelled Simulated)
  rules   no model: the same fixed policy, labelled Rules mode
"""

from __future__ import annotations

import json
import os
import re
import socket
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional

from . import flow
from .common import MIB, AriadneError, Layout, append_event, now_iso
from .scan import get_item

ALLOWED = ["compare_base", "prove_archive", "keep", "ask_user"]
MAX_DECISIONS = 3
DECISION_TIMEOUT_S = 3.0
MAX_TOKENS = 40
NOVITA_URL = "https://api.novita.ai/openai/v1/chat/completions"

SYSTEM_PROMPT = (
    "You pick the next step before a project folder is removed to free disk space. "
    "Tools: compare_base = check whether the remote copy holds every local edit (match or mismatch); "
    "prove_archive = pack a local archive and restore it into an empty folder to prove it "
    "(verified, not_enough when it saves less than need_mib, or failed); "
    "ask_user = hand the decision to the person, who must approve any removal; "
    "keep = stop and keep the folder. "
    "observations lists what your earlier steps found, oldest first. "
    "Never rely on a remote copy that misses local edits; offline_restore needs a proven local archive; "
    "a failed proof means keep. Prefer proof over speed. "
    'Reply with JSON only: {"tool": one of allowed, "why": under 12 words}.'
)

LABELS = {
    "novita": "Novita model",
    "sim": "Simulated model (local stand-in, no API key)",
    "rules": "Rules mode (no model)",
}

PATHLIKE = re.compile(r"[/\\]|\.(json|log|txt|zip|html|py|sh)\b|projects|workspace|~", re.I)


class AgentStop(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# ---------------------------------------------------------------- policy

def policy(goal: Dict[str, Any], observations: List[Dict[str, Any]]) -> Dict[str, str]:
    """The fixed baseline. Used by Rules mode and by the simulated model server."""
    last = observations[-1] if observations else None
    if last is None:
        return {"tool": "compare_base", "why": "check if the remote copy has every edit"}
    if last["tool"] == "compare_base":
        if last["status"] == "mismatch":
            return {"tool": "prove_archive", "why": "remote copy would lose the local edit"}
        if goal.get("offline_restore"):
            return {"tool": "prove_archive", "why": "offline restore needs a local copy"}
        return {"tool": "ask_user", "why": "remote copy matches; ask before relying on it"}
    if last["tool"] == "prove_archive":
        if last["status"] == "verified":
            return {"tool": "ask_user", "why": "proof passed; the person must approve removal"}
        if last["status"] == "not_enough":
            return {"tool": "ask_user", "why": "saves less than the goal; ask to widen scope"}
        return {"tool": "keep", "why": "proof failed, so keep the original"}
    return {"tool": "keep", "why": "nothing safe to do"}


# ---------------------------------------------------------------- model calls

def build_request(goal: Dict[str, Any], item: Dict[str, Any],
                  observations: List[Dict[str, Any]], model: str) -> Dict[str, Any]:
    user = {"goal": goal, "item": item, "allowed": ALLOWED, "observations": observations}
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(user, separators=(",", ":"), sort_keys=True)},
        ],
        "max_tokens": MAX_TOKENS,
        "temperature": 0,
        # answer straight away: a thinking model spends all 40 tokens thinking and returns no text
        "enable_thinking": False,
    }


def _allowed_model_url(url: str) -> bool:
    """Only the Novita https endpoint or the local stand-in on loopback. No file: or other schemes."""
    return url == NOVITA_URL or bool(re.match(r"^http://127\.0\.0\.1:\d{1,5}/", url))


def call_model(url: str, api_key: str, body: Dict[str, Any], timeout: float) -> Dict[str, Any]:
    if not _allowed_model_url(url):
        raise AgentStop("bad_url", "The model address is not the Novita endpoint or the local stand-in.")
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer %s" % api_key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310 - scheme checked above
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read(2048).decode("utf-8", "replace").lower()
        except Exception:  # a cut-off body (IncompleteRead) must not escape as a crash
            detail = ""
        # Novita answers an empty account with 403 NOT_ENOUGH_BALANCE, not 402
        if exc.code == 402 or (exc.code == 403 and ("balance" in detail or "credit" in detail)):
            raise AgentStop("no_credit", "The model service says there is no credit left.") from None
        if exc.code in (401, 403):
            raise AgentStop("auth", "The model service refused the key.") from None
        raise AgentStop("http_%d" % exc.code, "The model service answered with error %d." % exc.code) from None
    except (socket.timeout, TimeoutError):
        raise AgentStop("timeout", "The model took longer than 3 seconds.") from None
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (socket.timeout, TimeoutError)):
            raise AgentStop("timeout", "The model took longer than 3 seconds.") from None
        raise AgentStop("unreachable", "The model service could not be reached.") from None
    except ValueError:
        raise AgentStop("malformed", "The model service sent something that is not JSON.") from None


def parse_decision(resp: Dict[str, Any]) -> Dict[str, str]:
    try:
        text = resp["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise AgentStop("malformed", "The model answer had no message.") from None
    if not isinstance(text, str):
        raise AgentStop("malformed", "The model answer had no text.")
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").split("\n", 1)[-1]
    try:
        data = json.loads(text)
    except ValueError:
        raise AgentStop("malformed", "The model answer was not the expected JSON.") from None
    if not isinstance(data, dict):
        raise AgentStop("malformed", "The model answer was not the expected JSON.")
    tool = data.get("tool")
    why = str(data.get("why", ""))[:120]
    if tool not in ALLOWED:
        raise AgentStop("invalid_tool", "The model named a tool that is not allowed.")
    for value in (str(tool), why):
        if PATHLIKE.search(value):
            raise AgentStop("raw_path", "The model answer contained a file path. Nothing was run.")
    return {"tool": tool, "why": why}


# ---------------------------------------------------------------- loop

def anonymous_item(layout: Layout, item_id: str) -> Dict[str, Any]:
    from .common import logical_size
    item = get_item(layout, item_id)
    size = logical_size(layout.project_dir(item["rel"]))
    return {"id": item_id, "kind": item["kind"], "size_mib": round(size / MIB), "base": bool(item["base"])}


def run_agent(layout: Layout, goal: Dict[str, Any], backend: str = "sim",
              item_id: str = "P1", on_step: Optional[Callable[[Dict[str, Any]], None]] = None,
              sim_url: Optional[str] = None) -> Dict[str, Any]:
    """Returns {"outcome": ..., "steps": [...], "run_id": ..., "receipt": ...}."""
    if backend not in LABELS:
        raise AriadneError("bad_backend", "Unknown agent backend.")
    if backend == "novita":
        key = os.environ.get("NOVITA_API_KEY")
        model = os.environ.get("NOVITA_MODEL")
        if not key or not model:
            raise AriadneError("no_key", "Novita needs NOVITA_API_KEY and NOVITA_MODEL. Use sim or rules.")
        url = NOVITA_URL
    elif backend == "sim":
        key, model = "sim-no-key", "ariadne-sim-1"
        url = sim_url or os.environ.get("ARIADNE_SIM_URL")
        if not url:
            raise AriadneError("no_sim", "The simulated model server is not running.")
    else:
        key = model = url = None
    agent_id = "agent-%d" % int(time.time() * 1000)
    item = anonymous_item(layout, item_id)
    observations: List[Dict[str, Any]] = []
    steps: List[Dict[str, Any]] = []
    run_id = None
    receipt = None
    append_event(layout, "agent_start", agent_id=agent_id, backend=backend, label=LABELS[backend],
                 goal=goal, item=item, allowed=ALLOWED)
    outcome = "stopped"
    question = None
    for n in range(1, MAX_DECISIONS + 1):
        t0 = time.time()
        try:
            if backend == "rules":
                decision = policy(goal, observations)
                request_fields = None
            else:
                body = build_request(goal, item, observations, model)
                _log_request(layout, agent_id, n, body)
                request_fields = sorted(json.loads(body["messages"][1]["content"]).keys())
                resp = call_model(url, key, body, DECISION_TIMEOUT_S)
                decision = parse_decision(resp)
        except AgentStop as stop:
            ms = int((time.time() - t0) * 1000)
            step = {"n": n, "error": stop.code, "message": stop.message, "ms": ms}
            steps.append(step)
            append_event(layout, "agent_stop", agent_id=agent_id, n=n, code=stop.code,
                         message=stop.message, ms=ms, action_taken=False)
            if on_step:
                on_step(step)
            return {"outcome": "stopped", "code": stop.code, "message": stop.message,
                    "steps": steps, "run_id": run_id, "receipt": receipt, "backend": backend,
                    "label": LABELS[backend], "agent_id": agent_id}
        ms = int((time.time() - t0) * 1000)
        step = {"n": n, "tool": decision["tool"], "why": decision["why"], "ms": ms,
                "request_fields": request_fields}
        # run the tool; the model never executes anything itself
        if decision["tool"] == "compare_base":
            obs = flow.compare_base(layout, item_id)
        elif decision["tool"] == "prove_archive":
            receipt = flow.prove_archive(layout, item_id, int(goal["need_mib"] * MIB))
            run_id = receipt["run_id"]
            obs = {"tool": "prove_archive", "status": receipt["state"],
                   "net_mib": round(receipt.get("net_bytes", 0) / MIB, 1),
                   "checked_files": receipt.get("checked_files", 0),
                   "offline_ok": receipt["state"] in ("verified", "not_enough")}
            if receipt["state"] == "failed":
                obs["reason"] = receipt.get("failure_reason")
        elif decision["tool"] == "keep":
            obs = {"tool": "keep", "status": "kept"}
            outcome = "kept"
        else:
            obs = {"tool": "ask_user", "status": "asked"}
            outcome, question = _question(observations)
        step["observation"] = obs
        steps.append(step)
        observations.append(obs)
        append_event(layout, "agent_step", agent_id=agent_id, n=n, tool=decision["tool"],
                     why=decision["why"], ms=ms, observation=obs, backend=backend)
        if on_step:
            on_step(step)
        if decision["tool"] in ("keep", "ask_user"):
            break
    append_event(layout, "agent_done", agent_id=agent_id, outcome=outcome, question=question)
    return {"outcome": outcome, "question": question, "steps": steps, "run_id": run_id,
            "receipt": receipt, "backend": backend, "label": LABELS[backend], "agent_id": agent_id}


def _question(observations: List[Dict[str, Any]]):
    last = observations[-1] if observations else {}
    if last.get("tool") == "prove_archive" and last.get("status") == "verified":
        return "approval", "Remove the original folder and keep the archive?"
    if last.get("tool") == "prove_archive" and last.get("status") == "not_enough":
        return "not_enough", "Not enough saved this time. Widen the scope?"
    if last.get("tool") == "compare_base" and last.get("status") == "match":
        return "ask_remote", "The remote copy matches. Rely on it?"
    return "asked", "What should I do next?"


def _log_request(layout: Layout, agent_id: str, n: int, body: Dict[str, Any]) -> None:
    layout.control.mkdir(parents=True, exist_ok=True)
    with open(layout.model_log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"agent_id": agent_id, "n": n, "at": now_iso(), "body": body},
                            sort_keys=True) + "\n")
