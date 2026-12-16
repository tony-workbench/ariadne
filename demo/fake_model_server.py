"""A local stand-in for an OpenAI-compatible chat API (used when there is no API key).

It is a script, not a model: it applies the same fixed policy as Rules mode and wraps
the answer in the chat-completions format, so the real request/response path, the
output checks and the failure handling all run. Every answer says "simulated": true.

Failure modes (for the rehearsal table): ok, invalid_tool, raw_path, timeout,
no_credit (HTTP 402), no_balance (HTTP 403 NOT_ENOUGH_BALANCE, as Novita sends it), malformed.
"""

from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict

from ariadne.agent import policy

MODES = ("ok", "invalid_tool", "raw_path", "timeout", "no_credit", "no_balance", "malformed")


class FakeModelServer:
    def __init__(self, mode: str = "ok", latency_ms: int = 0) -> None:
        if mode not in MODES:
            raise ValueError("unknown mode")
        self.mode = mode
        self.latency_ms = latency_ms
        self.requests = []
        handler = self._handler()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return "http://127.0.0.1:%d/v1/chat/completions" % self.port

    def start(self) -> "FakeModelServer":
        self.thread.start()
        return self

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def answer(self, body: Dict[str, Any]) -> Dict[str, Any]:
        user = json.loads(body["messages"][-1]["content"])
        decision = policy(user["goal"], user["observations"])
        if self.mode == "invalid_tool":
            decision = {"tool": "delete_folder", "why": "free space fast"}
        elif self.mode == "raw_path":
            decision = {"tool": "prove_archive", "why": "archive projects/shop-app/logs"}
        content = json.dumps(decision) if self.mode != "malformed" else "Sure! I think you should"
        return {
            "id": "sim-%d" % int(time.time() * 1000),
            "object": "chat.completion",
            "model": body.get("model", "ariadne-sim-1"),
            "simulated": True,
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": None, "completion_tokens": None,
                      "note": "simulated: no tokens were used"},
        }

    def _handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(min(length, 65536))
                try:
                    body = json.loads(raw.decode("utf-8"))
                except ValueError:
                    self.send_response(400)
                    self.end_headers()
                    return
                server.requests.append(body)
                if server.latency_ms:
                    time.sleep(server.latency_ms / 1000.0)
                if server.mode == "timeout":
                    time.sleep(4.0)
                if server.mode == "no_credit":
                    payload = b'{"error":{"message":"insufficient balance (simulated)"}}'
                    self.send_response(402)
                elif server.mode == "no_balance":   # what Novita really sends for an empty account
                    payload = b'{"code":403,"reason":"NOT_ENOUGH_BALANCE","message":"not enough balance"}'
                    self.send_response(403)
                else:
                    payload = json.dumps(server.answer(body)).encode("utf-8")
                    self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                try:
                    self.wfile.write(payload)
                except OSError:
                    pass

        return Handler


if __name__ == "__main__":
    srv = FakeModelServer(os.environ.get("ARIADNE_SIM_MODE", "ok")).start()
    print(srv.url, flush=True)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        srv.stop()
