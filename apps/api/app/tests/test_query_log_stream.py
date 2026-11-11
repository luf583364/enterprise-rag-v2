from __future__ import annotations

import asyncio
from dataclasses import replace
from types import SimpleNamespace

import pytest

from app.application.observability.query_log_stream import QueryLogStream, answer_view_text
from app.domain.observability.models import QueryLogRecord
from app.domain.observability.sink import NullSink
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.schemas.chat import ChatRequest
from app.schemas.events import (
    AnswerDeltaEvent,
    DoneEvent,
    ErrorEvent,
    RetrievalEvent,
    RouteEvent,
    StartEvent,
)
from app.tests._report_export_fixtures import report_principal


def _observer(sink, actor="employee"):
    return QueryLogStream(
        sink,
        request=ChatRequest(message="my question", session_id="conversation"),
        principal=replace(report_principal(actor), display_name="张三", department="人事部"),
        release_id="release-test",
    )


async def _primary():
    yield StartEvent(
        request_id="request-1", session_id="conversation", timestamp="2026-09-10T01:00:00+00:00"
    )
    yield RouteEvent(route="doc", reason="fixed_e0_skill_primary")
    yield AnswerDeltaEvent(content="answer with 13812345678")
    yield DoneEvent(request_id="request-1", latency_ms=125)


def test_new_primary_is_logged_before_done_with_trusted_identity(tmp_path):
    sink = JsonlSink(tmp_path)
    observer = _observer(sink)

    async def run():
        stream = observer.wrap_stream(_primary(), progress_text="retrieving")
        async for event in stream:
            if isinstance(event, DoneEvent):
                assert len(sink.read_queries()) == 1
                break  # Real SSE clients are allowed to stop at the terminal event.
        await stream.aclose()

    asyncio.run(run())
    (record,) = sink.read_queries()
    assert (record.actor_id, record.actor_display_name, record.actor_department) == (
        "employee",
        "张三",
        "人事部",
    )
    assert record.session_id == "conversation"
    assert record.latency_ms == 125
    assert record.query_type == "fixed_e0_skill_primary"
    assert record.answer_preview == "answer with [phone]"


@pytest.mark.parametrize("recorded_latency", [25, 125, 200])
def test_legacy_after_done_metrics_are_preserved_without_duplicate(tmp_path, recorded_latency):
    sink = JsonlSink(tmp_path)
    observer = _observer(sink)

    async def legacy():
        async for event in _primary():
            yield event
        observer.record_query(
            QueryLogRecord(
                request_id="request-1",
                route="doc",
                query_type="legacy",
                latency_ms=recorded_latency,
                rerank_hits=17,
                prompt_tokens=1900,
                authorization_outcome="partial",
                answer_preview="legacy answer",
                actor_id="untrusted-provider-identity",
            )
        )

    async def run():
        return [event async for event in observer.wrap_stream(legacy(), progress_text="")]

    events = asyncio.run(run())
    (record,) = sink.read_queries()
    assert isinstance(events[-1], DoneEvent)
    assert record.latency_ms == max(recorded_latency, 125)
    assert record.rerank_hits == 17
    assert record.prompt_tokens == 1900
    assert record.authorization_outcome == "partial"
    assert record.actor_id == "employee"


@pytest.mark.parametrize("code", ["egress_source_denied", "egress_destination_denied"])
def test_policy_denial_before_route_is_logged_as_authorization_without_execution(tmp_path, code):
    sink = JsonlSink(tmp_path)
    observer = _observer(sink)

    async def denied():
        yield ErrorEvent(code=code, message="policy denied")
        yield DoneEvent(request_id="denied-before-route", latency_ms=1250)

    async def run():
        return [event async for event in observer.wrap_stream(denied(), progress_text="")]

    asyncio.run(run())
    (record,) = sink.read_queries()
    assert record.terminal_stage == "authorization" and record.refused
    assert record.reason_codes == [code]
    assert record.latency_ms == 1250
    assert not record.execution_invoked and not record.retrieval_invoked


@pytest.mark.parametrize("failure", ["event", "exception", "disconnect"])
def test_incomplete_stream_is_not_counted_as_success(tmp_path, failure):
    sink = JsonlSink(tmp_path)
    observer = _observer(sink)

    async def failing():
        yield StartEvent(
            request_id="request-1", session_id="conversation", timestamp="2026-09-10T01:00:00+00:00"
        )
        if failure == "exception":
            raise RuntimeError("failed")
        if failure == "event":
            yield ErrorEvent(code="execution_failed", message="failed")
            yield DoneEvent(request_id="request-1", latency_ms=1)

    async def run():
        stream = observer.wrap_stream(failing(), progress_text="")
        try:
            async for _ in stream:
                if failure == "disconnect":
                    break
        except RuntimeError:
            assert failure == "exception"
        finally:
            await stream.aclose()

    asyncio.run(run())
    (record,) = sink.read_queries()
    assert record.refused
    assert record.disposition == "reject"
    assert (
        "execution_failed" if failure == "event" else "STREAM_INTERRUPTED"
    ) in record.reason_codes


def test_structured_only_answer_logs_display_text_and_refusal(tmp_path):
    sink = JsonlSink(tmp_path)
    observer = _observer(sink)
    view = {
        "status": "refused",
        "reason_codes": ["EVIDENCE_MISSING"],
        "blocks": [
            {
                "kind": "refusal",
                "title": "拒答",
                "message": "证据不足",
                "binding": {"private": "hidden"},
            },
        ],
        "internal": "hidden",
    }
    observer.accept_view(SimpleNamespace(model_dump=lambda **_: view))

    async def run():
        return [event async for event in observer.wrap_stream(_primary(), progress_text="")]

    asyncio.run(run())
    (record,) = sink.read_queries()
    assert record.answer_preview == "拒答\n证据不足"
    assert record.refused
    assert "EVIDENCE_MISSING" in record.reason_codes
    assert "hidden" not in answer_view_text(view)


def test_disabled_observability_keeps_transport_unchanged():
    async def run():
        return [
            event async for event in _observer(NullSink()).wrap_stream(_primary(), progress_text="")
        ]

    assert len(asyncio.run(run())) == 4


@pytest.mark.parametrize(
    "planner,invoked",
    [
        ("direct_answer_no_tools", False),
        ("p1_stub", False),
        ("route_plan_guard", False),
        ("table_fact_first_vector_fallback", True),
        ("goal_execution_plan.v1", True),
    ],
)
def test_diagnostics_distinguish_skipped_retrieval_from_a_real_zero_hit_call(
    tmp_path,
    planner,
    invoked,
):
    from app.application.conversation.chat_service import _QueryLogState

    sink = JsonlSink(tmp_path)
    observer = _observer(sink)

    async def source():
        yield StartEvent(request_id="request-1", session_id="conversation", timestamp="now")
        yield RetrievalEvent(planner=planner, table_fact_hits=0, vector_hits=0, rerank_hits=0)
        yield DoneEvent(request_id="request-1", latency_ms=1)

    async def collect():
        return [event async for event in observer.wrap_stream(source(), progress_text="")]

    events = asyncio.run(collect())
    (record,) = sink.read_queries()
    assert record.retrieval_invoked is invoked
    assert record.execution_invoked is invoked
    assert record.table_fact_hits == record.vector_hits == record.rerank_hits == 0
    assert isinstance(events[-1], DoneEvent)
    detailed = _QueryLogState(execution_invoked=invoked)
    detailed.observe(RetrievalEvent(planner=planner, table_fact_hits=0, vector_hits=0))
    detailed_record = detailed.to_record("request-1", 1)
    assert detailed_record.retrieval_invoked is invoked
    assert detailed_record.execution_invoked is invoked


def test_actor_filter_applies_before_limit_and_actor_options_cover_old_records(tmp_path):
    sink = JsonlSink(tmp_path)
    for i, actor in enumerate(["older-employee", "admin", "admin"]):
        sink.record_query(
            QueryLogRecord(
                request_id=str(i),
                actor_id=actor,
                actor_username=actor,
                ts=f"2026-09-{i + 1:02}T00:00:00+00:00",
                route="chat",
                query_type="chat",
                latency_ms=1,
            )
        )
    assert [r.actor_id for r in sink.read_queries(limit=1, actor_id="older-employee")] == [
        "older-employee"
    ]
    assert len(sink.read_query_actors()) == 2
    assert sink.read_queries(actor_id="nonexistent") == []


def test_historical_unknown_latency_is_excluded_from_runtime_metrics():
    from datetime import date
    from app.application.observability.overview_service import (
        _p95_metric,
        _success_metric,
        _trend_point,
    )

    runtime = QueryLogRecord(
        request_id="runtime",
        ts="2026-09-10T12:00:00+00:00",
        route="chat",
        query_type="chat",
        latency_ms=100,
    )
    historical = runtime.model_copy(
        update={"request_id": "old", "record_source": "session_history", "latency_ms": 0}
    )
    assert _p95_metric([historical], []).value == "—"
    assert _success_metric([historical], []).value == "—"
    trend = _trend_point([runtime, historical], date(2026, 9, 10))
    assert trend.requests == 2
    assert trend.avg == 100


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("required,broken", [(False, False), (True, False), (True, True)])
def test_chat_api_wires_primary_log_for_both_transports(
    tmp_path, monkeypatch, stream, required, broken
):
    import importlib
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.auth import resolve_role
    from app.application.bootstrap.container import get_container
    from app.core.config import Settings, get_settings
    from app.core.flags import require_flag

    chat_api = importlib.import_module("app.api.chat")
    sink = JsonlSink(tmp_path, durable=required)
    monkeypatch.setenv("FF_V2_OPERATION_RECORDING_REQUIRED_V1", str(required).lower())
    called = []

    async def primary(*args, **kwargs):
        called.append(True)
        async for event in _primary():
            if isinstance(event, (StartEvent, DoneEvent)):
                event = event.model_copy(
                    update={"request_id": kwargs.get("request_id_override") or event.request_id}
                )
            yield event

    if broken:

        def fail(record):
            raise OSError("full")

        monkeypatch.setattr(sink, "record_query", fail)
    container = SimpleNamespace(
        observability_sink=sink,
        release_id="release-test",
        answer_service=None,
        db_service=None,
        generator=None,
    )
    monkeypatch.setattr(chat_api, "run_chat_stream", primary)
    monkeypatch.setattr(chat_api, "_query_envelope_enabled", lambda settings: False)
    monkeypatch.setattr(chat_api, "_server_memory_service", lambda *args, **kwargs: None)
    monkeypatch.setattr(chat_api, "effective_server_memory_mode", lambda settings: "disabled")
    app = FastAPI()
    app.include_router(chat_api.router)
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[resolve_role] = lambda: "viewer"
    app.dependency_overrides[chat_api.resolve_chat_memory_principal] = lambda: report_principal(
        "employee"
    )
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, chat_response_mode="request"
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/chat",
            json={"message": "question", "stream": stream, "session_id": "conversation"},
        )
    if broken:
        assert response.status_code == (200 if stream else 503)
        assert "diagnostic_persistence_unavailable" in response.text
        assert not called
        assert "event: done" not in response.text
        return
    assert response.status_code == 200
    (record,) = sink.read_queries()
    assert record.actor_id == "employee"
    assert record.answer_preview == "answer with [phone]"
