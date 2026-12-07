"""Local 127.0.0.1 HTTP bridge for receiving download & media requests from the browser extension."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Optional

DEFAULT_BRIDGE_PORT = 45777


class BridgeServer:
    """Thread-safe localhost-only HTTP server for browser extension integration."""

    def __init__(
        self,
        on_download: Callable[[dict], None],
        port: int = DEFAULT_BRIDGE_PORT,
    ) -> None:
        self.on_download = on_download
        self.requested_port = port
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self.port: int = port

    def start(self) -> int:
        if self._httpd is not None:
            return self.port

        bridge_ref = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                pass

            def _send_json(self, code: int, payload: dict) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.end_headers()
                self.wfile.write(body)

            def do_OPTIONS(self):  # noqa: N802
                self._send_json(200, {"ok": True})

            def do_GET(self):  # noqa: N802
                if self.path == "/health":
                    self._send_json(200, {"ok": True, "app": "HyperFetch DM", "port": bridge_ref.port})
                else:
                    self._send_json(404, {"ok": False, "error": "Not found"})

            def do_POST(self):  # noqa: N802
                if self.path != "/download":
                    self._send_json(404, {"ok": False, "error": "Not found"})
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    raw = self.rfile.read(min(length, 64 * 1024))
                    data = json.loads(raw.decode("utf-8"))
                    url = str(data.get("url", "")).strip()
                    if not url.startswith(("http://", "https://")):
                        self._send_json(400, {"ok": False, "error": "Invalid URL"})
                        return
                    bridge_ref.on_download(data)
                    self._send_json(202, {"ok": True, "queued": True})
                except Exception as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})

        self._httpd = ThreadingHTTPServer(("127.0.0.1", self.requested_port), Handler)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self.port

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
            self._thread = None
