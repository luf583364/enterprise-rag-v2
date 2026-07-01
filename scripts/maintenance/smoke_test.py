"""P5 release smoke checks for the deployed V2 API.

Checks:
- /healthz responds ok;
- non-streaming /api/chat returns a stable JSON response;
- streaming /api/chat emits start, at least one answer_delta token, and done;
- CitationItem payloads use the public whitelist and do not leak local paths.
"""

from __future__ import annotations

import argparse
import json
import re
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
    message: str = "complete question",
    kb_id: str | None = None,
    timeout: float = 10.0,
) -> None:
    """Run release smoke checks against a deployed API endpoint."""

    base = base_url.rstrip("/")
    health = _request_json("GET", f"{base}/healthz", timeout=timeout)
    assert health.get("status") == "ok", f"healthz not ok: {health}"

    chat_payload = {"message": message, "kb_id": kb_id, "stream": False}
    chat = _request_json("POST", f"{base}/api/chat", payload=chat_payload, timeout=timeout)
    assert isinstance(chat.get("answer"), str), f"non-stream chat missing answer: {chat}"
    assert chat.get("request_id"), f"non-stream chat missing request_id: {chat}"
    _assert_safe_citations(chat.get("citations") or [])

    stream_payload = {"message": message, "kb_id": kb_id, "stream": True}
    events = _request_sse(f"{base}/api/chat", stream_payload, timeout=timeout)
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


def main() -> None:
    args = build_parser().parse_args()
    run_smoke_test(
        base_url=args.base_url,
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
) -> dict[str, Any]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    req = request.Request(url, data=data, headers=headers, method=method)
    try:
        with request.urlopen(req, timeout=timeout) as response:
            body = response.read().decode("utf-8")
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise AssertionError(f"{method} {url} failed: {exc.code} {body}") from exc
    return json.loads(body)


def _request_sse(url: str, payload: dict[str, Any], timeout: float = 10.0) -> list[dict[str, Any]]:
    data = json.dumps(payload).encode("utf-8")
    req = request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=timeout) as response:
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
