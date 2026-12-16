"""A tiny local server for one shop folder. Offline: it only reads files on disk."""

from __future__ import annotations

import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

from .common import write_json_atomic

SIGN_RE = re.compile(r"^[A-Za-z0-9 !?.'&#-]{1,20}$")
TYPES = {".html": "text/html; charset=utf-8", ".json": "application/json",
         ".css": "text/css", ".js": "text/javascript", ".txt": "text/plain"}


def valid_sign(text: str) -> bool:
    return bool(SIGN_RE.match(text)) and text.strip() == text and bool(text.strip())


class ShopServer:
    """Serves index.html, sign.json and products.json from one folder on a new port."""

    def __init__(self, root: Path, on_save=None) -> None:
        self.root = Path(root)
        self.on_save = on_save
        self.writable = True
        self._lock = threading.Lock()
        handler = self._make_handler()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    @property
    def url(self) -> str:
        return "http://127.0.0.1:%d/" % self.port

    def start(self) -> "ShopServer":
        self.thread.start()
        return self

    def stop(self) -> None:
        with self._lock:
            self.writable = False
        self.httpd.shutdown()
        self.httpd.server_close()

    def read_sign(self) -> Optional[str]:
        try:
            with open(self.root / "sign.json", "rb") as fh:
                return json.loads(fh.read().decode("utf-8")).get("text")
        except (OSError, ValueError):
            return None

    def _make_handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # quiet
                pass

            def _send(self, code: int, body: bytes, ctype: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path = self.path.split("?", 1)[0]
                name = {"/": "index.html", "/sign.json": "sign.json",
                        "/products.json": "products.json"}.get(path)
                if name is None:
                    return self._send(404, b"not found", "text/plain")
                try:
                    with open(server.root / name, "rb") as fh:
                        body = fh.read()
                except OSError:
                    return self._send(404, b"not found", "text/plain")
                self._send(200, body, TYPES.get(os.path.splitext(name)[1], "text/plain"))

            def do_POST(self):
                if self.path != "/api/sign":
                    return self._send(404, b"not found", "text/plain")
                length = int(self.headers.get("Content-Length") or 0)
                try:
                    data = json.loads(self.rfile.read(min(length, 4096)).decode("utf-8"))
                    text = str(data.get("text", ""))
                except (ValueError, AttributeError):
                    return self._send(400, b'{"error":"bad request"}', "application/json")
                if not valid_sign(text):
                    return self._send(400, b'{"error":"Use 1 to 20 letters, digits or spaces."}',
                                      "application/json")
                with server._lock:
                    if not server.writable:
                        return self._send(409, b'{"error":"The shop is paused."}', "application/json")
                    write_json_atomic(server.root / "sign.json", {"text": text})
                if server.on_save:
                    server.on_save(text)
                self._send(200, json.dumps({"text": text}).encode("utf-8"), "application/json")

        return Handler
