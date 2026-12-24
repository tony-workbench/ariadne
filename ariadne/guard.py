"""Checks for the local server.

It listens on 127.0.0.1 only, but any web page open in the same browser can still send requests
there, and so can any other program on this computer. So every request must name this server as
its Host. Whoever wants to read the state or change something needs a token as well, and gets it
once, in exchange for the secret at the end of the address that Ariadne opens in the browser. A
browser does not send that part of an address anywhere. Requests that change something must also
be JSON and come from this server's own page. Bodies over 4 KiB are refused unread.
"""

from __future__ import annotations

import contextlib
import hmac
import json
import secrets
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from typing import Any, Dict, Optional, Tuple

MAX_BODY = 4096
TOKEN_HEADER = "X-Ariadne-Token"     # noqa: S105 (a name, not a token)
RULES = "default-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"


class Door:
    """A secret that opens the page once, and the token given for it."""

    def __init__(self) -> None:
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.secret = ""

    def new_secret(self) -> str:
        with self.lock:
            self.secret = secrets.token_urlsafe(32)
            return self.secret

    def enter(self, secret: str) -> Optional[str]:
        with self.lock:
            if not self.secret or not same(secret, self.secret):
                return None
            self.secret = ""
            return self.token


def same(given: str, wanted: str) -> bool:
    return hmac.compare_digest(given.encode("utf-8", "replace"), wanted.encode("ascii"))


class GuardedHandler(BaseHTTPRequestHandler):
    timeout = 10    # a client that stops sending does not hold a thread

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def reply(self, code: int, body: bytes, kind: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "origin")
        self.send_header("Content-Security-Policy", RULES)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def reply_json(self, code: int, obj: Any) -> None:
        self.reply(code, json.dumps(obj).encode("utf-8"), "application/json")

    def refuse(self, code: int, name: str, message: str) -> None:
        """Every refusal has this one form."""
        self.reply_json(code, {"code": name, "message": message})

    def _hosts(self) -> Tuple[str, str]:
        port = int(self.server.server_address[1])       # pyright: ignore[reportIndexIssue]
        return ("127.0.0.1:%d" % port, "localhost:%d" % port)

    def _deny(self, code: int, name: str, message: str) -> None:
        self.close_connection = True
        self.refuse(code, name, message)
        # What still arrives of the body is thrown away. To close with something unread resets the connection, and the answer is lost.
        with contextlib.suppress(OSError):
            self.wfile.flush()
            self.connection.shutdown(1)      # nothing more to send, but still listening
            self.connection.settimeout(1)
            for _ in range(64):
                if not self.connection.recv(MAX_BODY):
                    break

    def host_ok(self) -> bool:
        named = self.headers.get_all("Host") or []
        if len(named) == 1 and named[0].lower() in self._hosts():
            return True
        self._deny(HTTPStatus.FORBIDDEN, "host", "This address is not served here.")
        return False

    def token_ok(self, door: Door) -> bool:
        if same(self.headers.get(TOKEN_HEADER) or "", door.token):
            return True
        self._deny(HTTPStatus.FORBIDDEN, "token", "Open Ariadne again from its own window.")
        return False

    def read_change(self) -> Optional[Dict[str, Any]]:
        """The JSON object of an allowed change, or None after the refusal was sent."""
        if not self.host_ok():
            return None
        origin = self.headers.get("Origin")
        if origin is not None and origin.lower() not in ["http://" + h for h in self._hosts()]:
            return self._deny(HTTPStatus.FORBIDDEN, "origin", "Changes are accepted only from this page.")
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            return self._deny(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "type", "Send JSON.")
        length = self.headers.get("Content-Length") or ""
        if self.headers.get("Transfer-Encoding") or not (length.isascii() and length.isdigit()):
            return self._deny(HTTPStatus.LENGTH_REQUIRED, "length", "The length of the request is missing.")
        if int(length) > MAX_BODY:
            return self._deny(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "large", "The request is too large.")
        try:
            data = json.loads(self.rfile.read(int(length)).decode("utf-8") or "{}")
        except (ValueError, OSError):
            data = None
        if not isinstance(data, dict):
            return self._deny(HTTPStatus.BAD_REQUEST, "form", "The request is not a JSON object.")
        return data
