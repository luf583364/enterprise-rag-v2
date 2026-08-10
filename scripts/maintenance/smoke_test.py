"""P5 release smoke checks for the deployed V2 API.

Checks:
- /healthz responds ok;
- /api/auth/login establishes an authenticated session cookie;
- /api/sessions creates a fresh server-memory context for each chat turn;
- non-streaming /api/chat returns a stable JSON response;
- streaming /api/chat emits start, at least one answer_delta token, and done;
- CitationItem payloads use the public whitelist and do not leak local paths.

Credentials are read from SMOKE_USERNAME and SMOKE_PASSWORD. The password is
intentionally unavailable as a command-line argument so it does not enter shell
history or process listings.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
from collections.abc import Mapping
from http import cookiejar
from typing import Any
from urllib import request
from urllib.error import HTTPError

_CITATION_KEYS = {
    "citation_id",
    "source_type",
    "file_id",
    "file_name",
    "page",
    "table_id",
    "score",
    "source_span",
    "preview_text",
}
_PATH_LEAK_RE = re.compile(r"([A-Za-z]:[\\/]|file://|\\\\|/(?:home|var|tmp|data|mnt|Users)/)")


def run_smoke_test(
    base_url: str,
    *,
    username: str,
    password: str,
    message: str = "complete question",
    kb_id: str | None = None,
    timeout: float = 10.0,
) -> None:
    """Run release smoke checks against a deployed API endpoint."""

    base = base_url.rstrip("/")
    session_cookies = cookiejar.CookieJar()
    opener = request.build_opener(request.HTTPCookieProcessor(session_cookies))

    health = _request_json("GET", f"{base}/healthz", timeout=timeout, opener=opener)
    assert health.get("status") == "ok", f"healthz not ok: {health}"

    login = _request_json(
        "POST",
        f"{base}/api/auth/login",
        payload={"username": username, "password": password},
        timeout=timeout,
        opener=opener,
        expose_error_body=False,
    )
    logged_in_user = login.get("user") or {}
    assert logged_in_user.get("username") == username, "login response user does not match"
    assert any(session_cookies), "login response did not establish a session cookie"

    chat_payload = {
        "message": message,
        "kb_id": kb_id,
        "stream": False,
        **_create_chat_context(base, opener=opener, timeout=timeout),
    }
    chat = _request_json(
        "POST",
        f"{base}/api/chat",
        payload=chat_payload,
        timeout=timeout,
        opener=opener,
    )
    assert isinstance(chat.get("answer"), str), f"non-stream chat missing answer: {chat}"
    assert chat.get("request_id"), f"non-stream chat missing request_id: {chat}"
    _assert_safe_citations(chat.get("citations") or [])

    stream_payload = {
        "message": message,
        "kb_id": kb_id,
        "stream": True,
        **_create_chat_context(base, opener=opener, timeout=timeout),
    }
    events = _request_sse(f"{base}/api/chat", stream_payload, timeout=timeout, opener=opener)
    event_types = [event.get("type") for event in events]
    assert event_types and event_types[0] == "start", f"SSE first event not start: {event_types}"
    assert event_types[-1] == "done", f"SSE last event not done: {event_types}"
    first_delta = next(
        (event for event in events if event.get("type") == "answer_delta" and event.get("content")),
        None,
    )
    assert first_delta is not None, f"SSE missing first answer token: {event_types}"
    for event in events:
        if event.get("type") == "citations":
            _assert_safe_citations(event.get("items") or [])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:5100")
    parser.add_argument("--message", default="complete question")
    parser.add_argument("--kb-id", default=None)
    parser.add_argument("--timeout", type=float, default=10.0)
    return parser


def credentials_from_environment(
    environment: Mapping[str, str] | None = None,
) -> tuple[str, str]:
    """Read required smoke credentials without exposing either value."""

    source = os.environ if environment is None else environment
    username = source.get("SMOKE_USERNAME", "").strip()
    password = source.get("SMOKE_PASSWORD", "")
    if not username or not password:
        raise RuntimeError("SMOKE_USERNAME and SMOKE_PASSWORD must both be set")
    return username, password


def _create_chat_context(base_url: str, *, opener: Any, timeout: float) -> dict[str, Any]:
    session = _request_json(
        "POST",
        f"{base_url}/api/sessions",
        payload={"session_type": "qa", "title": "Release smoke"},
        timeout=timeout,
        opener=opener,
    )
    session_id = str(session.get("session_id") or "").strip()
    assert session_id, f"session creation missing session_id: {session}"
    capability = _request_json(
        "GET",
        f"{base_url}/api/sessions/{session_id}/memory-capability",
        timeout=timeout,
        opener=opener,
    )
    context: dict[str, Any] = {"session_id": session_id}
    if capability.get("expected_revision_required"):
        context.update(
            {
                "client_correlation_id": f"smoke-{secrets.token_hex(12)}",
                "expected_session_revision": int(capability.get("session_revision", 0)),
            }
        )
    return context


def main() -> None:
    args = build_parser().parse_args()
    username, password = credentials_from_environment()
    run_smoke_test(
        base_url=args.base_url,
        username=username,
        password=password,
        message=args.message,
        kb_id=args.kb_id,
        timeout=args.timeout,
    )
    print("smoke_test: ok")


def _request_json(
    method: str,
    url: str,
    payload: dict[str, Any] | None = None,
    timeout: float = 10.0,
    *,
    opener: Any,
    expose_error_body: bool = True,
) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = request.Request(url, data=data, headers=headers, method=method)
    try:
        with opener.open(req, timeout=timeout) as response:
            body = response.read().decode("utf-8")
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        detail = f" {body}" if expose_error_body else ""
        raise AssertionError(f"{method} {url} failed: {exc.code}{detail}") from exc
    return json.loads(body)


def _request_sse(
    url: str,
    payload: dict[str, Any],
    timeout: float = 10.0,
    *,
    opener: Any,
) -> list[dict[str, Any]]:
    data = json.dumps(payload).encode("utf-8")
    req = request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
        method="POST",
    )
    try:
        with opener.open(req, timeout=timeout) as response:
            body = response.read().decode("utf-8")
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise AssertionError(f"POST {url} SSE failed: {exc.code} {body}") from exc
    return _parse_sse(body)


def _parse_sse(body: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for block in body.replace("\r\n", "\n").strip().split("\n\n"):
        data_lines = [
            line.removeprefix("data:").strip()
            for line in block.splitlines()
            if line.startswith("data:")
        ]
        if data_lines:
            events.append(json.loads("\n".join(data_lines)))
    return events


def _assert_safe_citations(citations: list[dict[str, Any]]) -> None:
    for item in citations:
        extra = set(item) - _CITATION_KEYS
        assert not extra, f"citation has non-whitelist keys: {sorted(extra)}"
        for value in item.values():
            if isinstance(value, str) and _PATH_LEAK_RE.search(value):
                raise AssertionError(f"path-like citation leak: {value}")


if __name__ == "__main__":
    main()
