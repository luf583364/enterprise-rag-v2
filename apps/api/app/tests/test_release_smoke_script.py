"""Regression tests for the authenticated release smoke client."""

from __future__ import annotations

import importlib.util
import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest


def _load_smoke_module() -> ModuleType:
    script = Path(__file__).resolve().parents[4] / "scripts" / "maintenance" / "smoke_test.py"
    spec = importlib.util.spec_from_file_location("release_smoke_test", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


smoke = _load_smoke_module()


class _AuthenticatedSmokeHandler(BaseHTTPRequestHandler):
    username = "smoke-user"
    password = "smoke-secret"
    session_token = "smoke-session-token"
    login_count = 0
    session_count = 0
    chat_count = 0
    created_sessions: set[str] = set()

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/healthz":
            self._write_json(200, {"status": "ok"})
            return
        if self.path.endswith("/memory-capability"):
            session_id = self.path.removeprefix("/api/sessions/").removesuffix(
                "/memory-capability"
            )
            if session_id not in self.created_sessions:
                self._write_json(404, {"detail": "session not found"})
                return
            self._write_json(
                200,
                {
                    "session_id": session_id,
                    "enabled": True,
                    "mode": "primary",
                    "session_revision": 0,
                    "turn_state": "ready",
                    "client_history_required": False,
                    "client_message_writes_allowed": False,
                    "expected_revision_required": True,
                },
            )
            return
        self._write_json(404, {"detail": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        payload = self._read_json()
        if self.path == "/api/auth/login":
            type(self).login_count += 1
            if payload != {"username": self.username, "password": self.password}:
                # Deliberately echo the supplied value. The smoke client must
                # still redact the response body from its login error.
                self._write_json(401, {"detail": f"rejected {payload.get('password', '')}"})
                return
            body = json.dumps({"user": {"username": self.username}}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Set-Cookie", f"rag_session={self.session_token}; Path=/; HttpOnly")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path == "/api/sessions":
            type(self).session_count += 1
            session_id = f"smoke-session-{self.session_count}"
            type(self).created_sessions.add(session_id)
            self._write_json(
                201,
                {
                    "session_id": session_id,
                    "session_type": payload.get("session_type", "qa"),
                    "title": payload.get("title", ""),
                    "message_revision": 0,
                    "created_at": "2026-08-10T00:00:00Z",
                    "updated_at": "2026-08-10T00:00:00Z",
                },
            )
            return

        if self.path != "/api/chat":
            self._write_json(404, {"detail": "not found"})
            return
        if f"rag_session={self.session_token}" not in self.headers.get("Cookie", ""):
            self._write_json(401, {"detail": "authentication required"})
            return
        if (
            payload.get("session_id") not in self.created_sessions
            or payload.get("expected_session_revision") != 0
            or not payload.get("client_correlation_id")
        ):
            self._write_json(422, {"detail": "server memory request invalid"})
            return

        type(self).chat_count += 1
        if payload.get("stream"):
            events = (
                {"type": "start", "request_id": "req-smoke"},
                {"type": "answer_delta", "content": "ok"},
                {"type": "citations", "items": []},
                {"type": "done", "request_id": "req-smoke"},
            )
            body = "\n\n".join(
                f"data: {json.dumps(event, ensure_ascii=False)}" for event in events
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self._write_json(
            200,
            {
                "answer": "ok",
                "request_id": "req-smoke",
                "citations": [],
            },
        )

    def log_message(self, _format: str, *args: Any) -> None:
        return

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _write_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@contextmanager
def _authenticated_server() -> Iterator[str]:
    _AuthenticatedSmokeHandler.login_count = 0
    _AuthenticatedSmokeHandler.session_count = 0
    _AuthenticatedSmokeHandler.chat_count = 0
    _AuthenticatedSmokeHandler.created_sessions = set()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _AuthenticatedSmokeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        yield f"http://{host}:{port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_release_smoke_logs_in_once_and_reuses_secure_session_cookie() -> None:
    with _authenticated_server() as base_url:
        smoke.run_smoke_test(
            base_url,
            username=_AuthenticatedSmokeHandler.username,
            password=_AuthenticatedSmokeHandler.password,
        )

    assert _AuthenticatedSmokeHandler.login_count == 1
    assert _AuthenticatedSmokeHandler.session_count == 2
    assert _AuthenticatedSmokeHandler.chat_count == 2


def test_release_smoke_does_not_expose_rejected_password() -> None:
    rejected_password = "must-not-appear-in-errors"
    with _authenticated_server() as base_url:
        with pytest.raises(AssertionError) as exc_info:
            smoke.run_smoke_test(
                base_url,
                username=_AuthenticatedSmokeHandler.username,
                password=rejected_password,
            )

    assert rejected_password not in str(exc_info.value)


@pytest.mark.parametrize(
    "environment",
    (
        {},
        {"SMOKE_USERNAME": "smoke-user"},
        {"SMOKE_PASSWORD": "smoke-secret"},
    ),
)
def test_release_smoke_credentials_fail_closed_when_environment_is_incomplete(
    environment: dict[str, str],
) -> None:
    with pytest.raises(RuntimeError, match="SMOKE_USERNAME and SMOKE_PASSWORD"):
        smoke.credentials_from_environment(environment)


def test_release_smoke_credentials_are_loaded_from_environment() -> None:
    assert smoke.credentials_from_environment(
        {"SMOKE_USERNAME": " smoke-user ", "SMOKE_PASSWORD": "smoke-secret"}
    ) == ("smoke-user", "smoke-secret")
