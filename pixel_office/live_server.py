"""Endpoint HTTP cục bộ chỉ nghe 127.0.0.1 để đẩy sự kiện live vào iframe Văn phòng Pixel."""

from __future__ import annotations

import atexit
import hmac
import json
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Iterable
from urllib.parse import parse_qs, urlparse

from config import mask_secrets
from pixel_office.renderer import validate_timeline

MAX_STORED_EVENTS = 1000
MAX_EVENTS_PER_RESPONSE = 200
MAX_RESPONSE_BYTES = 64 * 1024

_LOCAL_ORIGIN_RE = re.compile(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$")
_SAFE_EVENT_FIELDS = (
    "t",
    "stage",
    "type",
    "message",
    "requests",
    "tokens",
    "run_id",
    "fix_round",
    "final_status",
    "theme",
)


def sanitize_live_event(event: dict[str, Any]) -> dict[str, Any]:
    """Lọc chỉ giữ các trường hợp lệ qua validate_timeline và che bí mật trong message."""
    raw = {k: event[k] for k in _SAFE_EVENT_FIELDS if k in event}
    if "message" in raw and raw["message"] is not None:
        raw["message"] = mask_secrets(str(raw["message"]))[:80]
    validated = validate_timeline([raw])
    return validated[0]


class LiveEventServer:
    """Server HTTP nhỏ trên 127.0.0.1 (cổng tự chọn) phục vụ polling sự kiện live."""

    def __init__(
        self,
        run_id: str = "",
        allowed_origins: Iterable[str] | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._run_id = run_id
        self._mode = "ambient"
        self._project_name = "ai-studio"
        self._theme = "blue"
        self._events: list[dict[str, Any]] = []
        self._done = False
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._atexit_registered = False
        self.port: int = 0
        self.token: str = secrets.token_urlsafe(24)
        self.allowed_origins: set[str] | None = (
            {o.rstrip("/") for o in allowed_origins if o} if allowed_origins is not None else None
        )

    def _is_origin_allowed(self, origin: str | None, *, token_valid: bool) -> bool:
        if not origin:
            return True
        norm = origin.strip().rstrip("/")
        if norm == "null":
            # Iframe srcdoc của Streamlit có thể gửi Origin: null; chỉ cho phép khi token hợp lệ.
            return token_valid
        if self.allowed_origins is not None:
            return norm in self.allowed_origins
        return bool(_LOCAL_ORIGIN_RE.match(norm))

    def start(self) -> int:
        with self._lock:
            if self._server is not None and self._thread is not None and self._thread.is_alive():
                return self.port
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def _extract_token(self, qs: dict[str, list[str]]) -> str:
                tok = (qs.get("token") or [""])[0]
                if not tok:
                    tok = self.headers.get("X-Office-Token") or ""
                return str(tok)

            def _reject(self, code: int, msg: str) -> None:
                body = json.dumps({"error": msg}, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _method_not_allowed(self) -> None:
                try:
                    clen = int(self.headers.get("Content-Length") or "0")
                    if 0 < clen <= 4096:
                        self.rfile.read(clen)
                except Exception:
                    pass
                body = json.dumps({"error": "method_not_allowed"}, ensure_ascii=False).encode("utf-8")
                self.send_response(405)
                self.send_header("Allow", "GET, OPTIONS")
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_OPTIONS(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                if parsed.path != "/events":
                    self.send_response(404)
                    self.end_headers()
                    return
                origin = self.headers.get("Origin")
                qs = parse_qs(parsed.query)
                tok = self._extract_token(qs)
                token_valid = bool(tok) and hmac.compare_digest(tok, parent.token)
                if not parent._is_origin_allowed(origin, token_valid=token_valid):
                    self._reject(403, "origin_forbidden")
                    return
                self.send_response(204)
                if origin:
                    self.send_header("Access-Control-Allow-Origin", origin.strip())
                    self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "X-Office-Token")
                self.send_header("Access-Control-Max-Age", "300")
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                if parsed.path != "/events":
                    self.send_response(404)
                    self.end_headers()
                    return
                qs = parse_qs(parsed.query)
                tok = self._extract_token(qs)
                token_valid = bool(tok) and hmac.compare_digest(tok, parent.token)
                origin = self.headers.get("Origin")
                if not parent._is_origin_allowed(origin, token_valid=token_valid):
                    self._reject(403, "origin_forbidden")
                    return
                if not token_valid:
                    self._reject(403, "invalid_token")
                    return
                try:
                    since = max(0, int((qs.get("since") or ["0"])[0]))
                except ValueError:
                    since = 0
                req_run_id = (qs.get("run_id") or [""])[0]
                with parent._lock:
                    cur_run_id = parent._run_id
                    if parent._run_id and req_run_id != parent._run_id:
                        events_slice: list[dict[str, Any]] = list(parent._events[:MAX_EVENTS_PER_RESPONSE])
                        since_reset = True
                        done = parent._done
                    else:
                        events_slice = list(parent._events[since : since + MAX_EVENTS_PER_RESPONSE])
                        since_reset = False
                        done = parent._done
                    cur_mode = parent._mode
                    cur_proj = parent._project_name
                    cur_theme = parent._theme

                payload: dict[str, Any] = {
                    "run_id": cur_run_id,
                    "mode": cur_mode,
                    "project_name": cur_proj,
                    "theme": cur_theme,
                    "since_reset": since_reset,
                    "events": events_slice,
                    "done": done,
                }
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                while len(body) > MAX_RESPONSE_BYTES and len(events_slice) > 1:
                    events_slice = events_slice[: max(1, len(events_slice) // 2)]
                    payload["events"] = events_slice
                    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                if origin:
                    self.send_header("Access-Control-Allow-Origin", origin.strip())
                    self.send_header("Vary", "Origin")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self) -> None:  # noqa: N802
                self._method_not_allowed()

            def do_PUT(self) -> None:  # noqa: N802
                self._method_not_allowed()

            def do_DELETE(self) -> None:  # noqa: N802
                self._method_not_allowed()

            def do_PATCH(self) -> None:  # noqa: N802
                self._method_not_allowed()

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        srv.daemon_threads = True
        self._server = srv
        self.port = int(srv.server_address[1])
        self._thread = threading.Thread(target=srv.serve_forever, daemon=True, name="pixel-office-live")
        self._thread.start()
        if not self._atexit_registered:
            atexit.register(self.stop)
            self._atexit_registered = True
        return self.port

    def reset(
        self,
        run_id: str,
        *,
        mode: str = "live",
        project_name: str = "ai-studio",
        theme: str = "blue",
    ) -> None:
        with self._lock:
            self._run_id = run_id
            self._mode = mode
            self._project_name = project_name
            self._theme = theme
            self._events = []
            self._done = False

    def set_meta(self, *, mode: str | None = None, project_name: str | None = None, theme: str | None = None) -> None:
        with self._lock:
            if mode is not None:
                self._mode = mode
            if project_name is not None:
                self._project_name = project_name
            if theme is not None:
                self._theme = theme

    def push(self, event: dict[str, Any]) -> None:
        clean = sanitize_live_event(event)
        with self._lock:
            if len(self._events) >= MAX_STORED_EVENTS:
                self._events = self._events[-(MAX_STORED_EVENTS - 1) :]
            self._events.append(clean)
            if clean.get("type") == "run_end":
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


_SINGLETON_LOCK = threading.Lock()
_SINGLETON_SERVER: LiveEventServer | None = None


def get_singleton_live_server() -> LiveEventServer:
    """Trả về duy nhất một LiveEventServer cho toàn tiến trình (an toàn qua Streamlit rerun)."""
    global _SINGLETON_SERVER
    with _SINGLETON_LOCK:
        if _SINGLETON_SERVER is None:
            _SINGLETON_SERVER = LiveEventServer(run_id="")
        if _SINGLETON_SERVER.port == 0 or _SINGLETON_SERVER._server is None:
            _SINGLETON_SERVER.start()
        return _SINGLETON_SERVER
