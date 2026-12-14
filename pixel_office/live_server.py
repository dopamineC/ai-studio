"""Endpoint HTTP cục bộ chỉ nghe 127.0.0.1 để đẩy sự kiện live vào iframe Văn phòng Pixel."""

from __future__ import annotations

import atexit
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse


class LiveEventServer:
    """Server HTTP nhỏ trên 127.0.0.1 (cổng tự chọn) phục vụ polling sự kiện live."""

    def __init__(self, run_id: str = "") -> None:
        self._lock = threading.Lock()
        self._run_id = run_id
        self._events: list[dict[str, Any]] = []
        self._done = False
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    def start(self) -> int:
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                if parsed.path != "/events":
                    self.send_response(404)
                    self.end_headers()
                    return
                qs = parse_qs(parsed.query)
                try:
                    since = max(0, int((qs.get("since") or ["0"])[0]))
                except ValueError:
                    since = 0
                req_run_id = (qs.get("run_id") or [""])[0]
                with parent._lock:
                    if req_run_id and parent._run_id and req_run_id != parent._run_id:
                        payload = {"run_id": parent._run_id, "events": [], "done": True}
                    else:
                        payload = {
                            "run_id": parent._run_id,
                            "events": list(parent._events[since:]),
                            "done": parent._done,
                        }
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        srv.daemon_threads = True
        self._server = srv
        self.port = int(srv.server_address[1])
        self._thread = threading.Thread(target=srv.serve_forever, daemon=True, name="pixel-office-live")
        self._thread.start()
        atexit.register(self.stop)
        return self.port

    def reset(self, run_id: str) -> None:
        with self._lock:
            self._run_id = run_id
            self._events = []
            self._done = False

    def push(self, event: dict[str, Any]) -> None:
        with self._lock:
            self._events.append(dict(event))
            if event.get("type") == "run_end":
                self._done = True

    def mark_done(self) -> None:
        with self._lock:
            self._done = True

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._events)

    def stop(self) -> None:
        srv = self._server
        self._server = None
        if srv is not None:
            try:
                srv.shutdown()
            except Exception:
                pass
            try:
                srv.server_close()
            except Exception:
                pass
        th = self._thread
        self._thread = None
        if th is not None and th.is_alive():
            th.join(timeout=1.0)
