"""Tiny stdlib HTTP server for the caregiver dashboard (no Flask needed)."""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
from typing import Callable, Optional

from .dashboard_state import DashboardState


MAX_BODY_BYTES = 64 * 1024  # dashboard commands are tiny JSON objects


class DashboardHTTPServer:
    """Serves the dashboard page and a small JSON API.

    ``command_handler(path, body) -> dict`` is supplied by the ROS node and
    translates API calls into ROS topic publications.
    """

    def __init__(
        self,
        state: DashboardState,
        html_path: str,
        command_handler: Callable[[str, dict], dict],
        host: str = "127.0.0.1",
        port: int = 5000,
    ):
        self.state = state
        self.html_path = html_path
        self.command_handler = command_handler
        self.host = host
        self._requested_port = int(port)
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------------ server
    def start(self) -> int:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "NursingDashboard/1.0"

            def log_message(self, fmt, *args):  # noqa: A003 - silence access log
                return

            def _send(self, status: int, body: bytes, content_type: str) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _json(self, obj: dict, status: int = 200) -> None:
                self._send(
                    status,
                    json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                    "application/json; charset=utf-8",
                )

            def do_GET(self):  # noqa: N802
                path = self.path.split("?", 1)[0]
                if path in ("/", "/index.html"):
                    try:
                        with open(outer.html_path, "rb") as fh:
                            html = fh.read()
                        self._send(200, html, "text/html; charset=utf-8")
                    except OSError as exc:
                        self._json({"ok": False, "error": str(exc)}, 500)
                elif path == "/api/state":
                    self._json(outer.state.snapshot())
                else:
                    self._json({"ok": False, "error": "not found"}, 404)

            def do_POST(self):  # noqa: N802
                path = self.path.split("?", 1)[0]
                if not path.startswith("/api/"):
                    self._json({"ok": False, "error": "not found"}, 404)
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0") or 0)
                except ValueError:
                    self._json({"ok": False, "error": "bad Content-Length"}, 400)
                    return
                if length < 0 or length > MAX_BODY_BYTES:
                    self._json({"ok": False, "error": "body too large"}, 413)
                    return
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    body = json.loads(raw.decode("utf-8") or "{}")
                    if not isinstance(body, dict):
                        raise ValueError("JSON body must be an object")
                except Exception as exc:  # noqa: BLE001
                    self._json({"ok": False, "error": f"bad json: {exc}"}, 400)
                    return
                try:
                    result = outer.command_handler(path, body)
                except Exception as exc:  # noqa: BLE001
                    self._json({"ok": False, "error": str(exc)}, 500)
                    return
                self._json(result if isinstance(result, dict) else {"ok": True})

        self._httpd = ThreadingHTTPServer((self.host, self._requested_port), Handler)
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, name="dashboard-http", daemon=True
        )
        self._thread.start()
        return self.port

    @property
    def port(self) -> int:
        if self._httpd is None:
            return self._requested_port
        return int(self._httpd.server_address[1])

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
