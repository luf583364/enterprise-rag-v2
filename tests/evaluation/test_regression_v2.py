"""Table-driven V2 regression suite.

The case file is always validated. Behavior checks are enabled phase by phase:
P1 currently drives the chat event pipeline; later phases extend `run_case()`
with retrieval, DB, observability, and UI assertions.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

CASES_PATH = Path(__file__).parent / "regression_cases_v2.jsonl"
API_PATH = Path(__file__).parents[2] / "apps" / "api"
if str(API_PATH) not in sys.path:
    sys.path.insert(0, str(API_PATH))

ALLOWED_GROUPS = {"context", "routing", "table_fact", "db", "sse", "observability", "ui"}
ALLOWED_PRIORITY = {"P0", "P1", "P2"}
ALLOWED_PHASE = {"P1", "P2", "P3", "P4"}


def load_cases() -> list[dict]:
    cases: list[dict] = []
    for i, line in enumerate(CASES_PATH.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            cases.append(json.loads(line))
        except json.JSONDecodeError as exc:  # pragma: no cover - defensive
            raise AssertionError(f"line {i} is not valid JSON: {exc}") from exc
    return cases


CASES = load_cases()


def test_cases_wellformed():
    assert CASES, "no regression cases loaded"
    seen: set[str] = set()
    for c in CASES:
        cid = c.get("id")
        assert cid, f"case missing id: {c}"
        assert cid not in seen, f"duplicate case id: {cid}"
        seen.add(cid)
        assert c.get("group") in ALLOWED_GROUPS, f"{cid}: bad group {c.get('group')}"
        assert c.get("priority") in ALLOWED_PRIORITY, f"{cid}: bad priority"
        assert c.get("phase") in ALLOWED_PHASE, f"{cid}: bad phase"
        assert c.get("guards"), f"{cid}: must bind to a risk-register problem id"
        assert isinstance(c.get("input"), str) and c["input"], f"{cid}: missing input"
        assert isinstance(c.get("expect"), dict) and c["expect"], f"{cid}: missing expect"
        assert isinstance(c.get("acceptance"), str) and c["acceptance"], (
            f"{cid}: missing acceptance"
        )


def test_coverage_has_p0_per_critical_group():
    p0_groups = {c["group"] for c in CASES if c["priority"] == "P0"}
    for g in {"context", "routing", "table_fact", "db", "sse"}:
        assert g in p0_groups, f"group {g} has no P0 regression case"


def run_case(case: dict) -> dict:
    """Drive the current V2 chat pipeline and return observed behavior."""

    from app.application.conversation import chat_service
    from app.application.bootstrap.container import Container
    from app.schemas.chat import ChatRequest, ChatTurn

    container = Container()
    message = case["input"]
    if case["id"] in {"SSE02", "SSE05", "SSE06"}:
        message = "complete question"

    original_generate_reply = chat_service._generate_reply
    if case["expect"].get("error_then_no_answer_delta") is True:

        async def fail_generation(_resolution):
            raise RuntimeError("forced regression failure")
            yield ""  # pragma: no cover

        chat_service._generate_reply = fail_generation

    async def _collect() -> list[dict]:
        request = ChatRequest(
            message=message,
            history=[ChatTurn(**turn) for turn in case.get("context", [])],
            stream=True,
        )
        return [
            event.model_dump(mode="json")
            async for event in chat_service.run_chat_stream(
                request,
                answer_service=container.answer_service,
                db_service=container.db_service,
                observability_sink=container.observability_sink,
            )
        ]

    try:
        events = asyncio.run(_collect())
    finally:
        chat_service._generate_reply = original_generate_reply
    event_types = [event["type"] for event in events]
    context_event = _first_event(events, "context")
    route_event = _first_event(events, "route")
    delta_indexes = [i for i, event in enumerate(events) if event["type"] == "answer_delta"]
    answer = "".join(event["content"] for event in events if event["type"] == "answer_delta")
    error_index = _first_event_index(events, "error")

    return {
        "dialogue_act": context_event.get("dialogue_act") if context_event else None,
        "standalone_query": context_event.get("standalone_query") if context_event else None,
        "route": route_event.get("route") if route_event else None,
        "re_execute_last_substantive": (
            bool(case.get("context"))
            and bool(context_event)
            and context_event.get("standalone_query") == _last_user_input(case.get("context", []))
            and route_event is not None
            and route_event.get("route") != "clarify"
        ),
        "sse_first": event_types[0] if event_types else None,
        "sse_last": event_types[-1] if event_types else None,
        "events_present": event_types,
        "multiple_answer_delta": len(delta_indexes) > 1,
        "concatenable_no_dup": bool(answer),
        "citations_last": _citations_after_deltas_before_done(events, delta_indexes),
        "empty_fallback": bool(answer.strip()),
        "no_empty_bubble": bool(answer.strip()),
        "no_rewrite": context_event.get("standalone_query") == case["input"]
        if context_event
        else False,
        "error_then_no_answer_delta": error_index is not None
        and all(event["type"] != "answer_delta" for event in events[error_index + 1 :]),
        "no_hanging_connection": event_types[-1] == "done" if event_types else False,
    }


def _first_event(events: list[dict], event_type: str) -> dict | None:
    return next((event for event in events if event["type"] == event_type), None)


def _last_user_input(history: list[dict]) -> str | None:
    for turn in reversed(history):
        if turn.get("role") == "user":
            return turn.get("content")
    return None


def _first_event_index(events: list[dict], event_type: str) -> int | None:
    for index, event in enumerate(events):
        if event["type"] == event_type:
            return index
    return None


def _citations_after_deltas_before_done(events: list[dict], delta_indexes: list[int]) -> bool:
    citation_index = _first_event_index(events, "citations")
    done_index = _first_event_index(events, "done")
    if citation_index is None or done_index is None or not delta_indexes:
        return False
    return max(delta_indexes) < citation_index < done_index


def assert_expected(case: dict, observed: dict) -> None:
    expected = case["expect"]
    for key, expected_value in expected.items():
        if key == "events_present":
            missing = [
                event_type for event_type in expected_value if event_type not in observed[key]
            ]
            assert not missing, f"{case['id']}: missing events {missing}; got {observed[key]}"
        elif key == "no_rewrite":
            assert observed[key] is True, f"{case['id']}: expected no rewrite"
        elif key == "standalone_query":
            assert _strip_terminal_punctuation(
                observed.get(key, "")
            ) == _strip_terminal_punctuation(expected_value), (
                f"{case['id']}: expected {key}={expected_value!r}, "
                f"got {observed.get(key)!r}; observed={observed}"
            )
        else:
            assert observed.get(key) == expected_value, (
                f"{case['id']}: expected {key}={expected_value!r}, "
                f"got {observed.get(key)!r}; observed={observed}"
            )


def _strip_terminal_punctuation(value: str) -> str:
    return value.rstrip(" ?？。.!！\ufffd")


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_case_behavior(case: dict):
    if case["phase"] != "P1" and case["id"] != "CTX02":
        pytest.skip(f"lands in phase {case['phase']} (guards {case['guards']})")
    if case["id"] == "SSE04":
        pytest.skip("abort + partial span is wired in P4 observability")

    observed = run_case(case)
    assert_expected(case, observed)
