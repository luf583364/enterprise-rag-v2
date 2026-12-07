from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
import yaml

from app.core.config import FeatureFlags
from app.application.conversation.chat_service import run_chat_stream
from app.application.data_services.business_service import BusinessService
from app.domain.observability.lineage import (
    LINEAGE_STAGE_ORDER,
    LineageOrderError,
    LineageProjection,
    TraceLineageRecorder,
)
from app.schemas.chat import ChatRequest
from app.schemas.events import DoneEvent, StartEvent
from app.tests._configuration_surface_fixtures import (
    environment_surfaces,
    local_application_config,
    local_environment_text,
)


def test_lineage_has_one_trace_stable_request_and_ordered_unique_parent_chain() -> None:
    sink = _Sink()
    recorder = TraceLineageRecorder(
        sink,
        request_id="request-123",
        release_id="release-1",
        clock=lambda: "2026-07-20T00:00:00+00:00",
    )

    first = recorder.record(
        "request.received",
        LineageProjection(schema="request", reason="STARTED"),
    )
    second = recorder.record(
        "context.packet.created",
        LineageProjection(
            schema="context_packet",
            reason="CONTEXT_BUILT",
            count=2,
            duration_ms=4,
        ),
    )
    third = recorder.record(
        "legacy.execution.adapted",
        LineageProjection(schema="legacy_execution", reason="LEGACY_ADAPTED"),
    )

    assert first is not None and second is not None and third is not None
    assert recorder.request_id == "request-123"
    assert {record.trace_id for record in sink.spans} == {"request-123"}
    assert len({record.span_id for record in sink.spans}) == 3
    assert first.parent_span_id is None
    assert second.parent_span_id == first.span_id
    assert third.parent_span_id == second.span_id
    assert [record.name for record in sink.spans] == [
        "request.received",
        "context.packet.created",
        "legacy.execution.adapted",
    ]


def test_failed_stage_attaches_to_last_real_parent_and_stops_the_chain() -> None:
    sink = _Sink()
    recorder = TraceLineageRecorder(sink, request_id="request-failed")
    root = recorder.record(
        "request.received",
        LineageProjection(schema="request", reason="STARTED"),
    )
    failed = recorder.record(
        "context.packet.created",
        LineageProjection(
            schema="context_packet",
            reason="STAGE_FAILED",
            status="error",
        ),
    )

    assert root is not None and failed is not None
    assert failed.parent_span_id == root.span_id
    assert failed.status == "error"
    with pytest.raises(LineageOrderError, match="terminal"):
        recorder.record(
            "legacy.execution.adapted",
            LineageProjection(schema="legacy_execution", reason="LEGACY_ADAPTED"),
        )


def test_lineage_rejects_duplicate_or_reverse_stages() -> None:
    recorder = TraceLineageRecorder(_Sink(), request_id="request-order")
    recorder.record(
        "context.packet.created",
        LineageProjection(schema="context_packet", reason="CONTEXT_BUILT"),
    )

    with pytest.raises(LineageOrderError, match="unique and monotonic"):
        recorder.record(
            "request.received",
            LineageProjection(schema="request", reason="STARTED"),
        )


def test_disabled_recorder_preserves_existing_span_path_without_writes() -> None:
    sink = _Sink()
    recorder = TraceLineageRecorder(sink, request_id="request-off", enabled=False)

    result = recorder.record(
        "request.received",
        LineageProjection(schema="request", reason="STARTED"),
    )

    assert result is None
    assert sink.spans == []


def test_trace_lineage_flag_defaults_off_and_config_mirrors_are_explicit(monkeypatch) -> None:
    monkeypatch.delenv("FF_V2_TRACE_LINEAGE", raising=False)
    assert FeatureFlags(_env_file=None).trace_lineage is False

    repo_root = Path(__file__).resolve().parents[4]
    runtime_text = local_environment_text(repo_root)
    runtime = _env_flags_text(runtime_text) if runtime_text is not None else None
    example = _env_flags(repo_root / ".env.example")
    local_yaml = local_application_config(repo_root)
    example_yaml = yaml.safe_load(
        (repo_root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )

    assert example["FF_V2_TRACE_LINEAGE"] == "false"
    assert example_yaml["feature_flags"]["trace_lineage"] is False
    if runtime is not None:
        assert runtime["FF_V2_TRACE_LINEAGE"] == "true"
    if local_yaml is not None:
        assert local_yaml["feature_flags"]["trace_lineage"] is True

    for path in environment_surfaces(repo_root):
        lines = path.read_text(encoding="utf-8").splitlines()
        index = next(i for i, line in enumerate(lines) if line.startswith("FF_V2_TRACE_LINEAGE="))
        comment = lines[index - 1]
        assert comment.startswith("#")
        assert "Trace" in comment
        assert "关闭" in comment


def test_chat_enabled_path_records_only_reached_stages_with_the_sse_request_id(
    monkeypatch,
) -> None:
    monkeypatch.setenv("FF_V2_OBSERVABILITY", "true")
    monkeypatch.setenv("FF_V2_TRACE_LINEAGE", "true")
    monkeypatch.setenv("FF_V2_SHARED_CONTEXT_TOOL", "true")
    monkeypatch.setenv("FF_V2_CONVERSATION_MEMORY_ACTIONS", "true")
    sink = _Sink()

    async def collect():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="你好", session_id="session-1"),
                observability_sink=sink,
                role="analyst",
                release_id="release-1",
            )
        ]

    events = asyncio.run(collect())
    start = next(event for event in events if isinstance(event, StartEvent))
    done = next(event for event in events if isinstance(event, DoneEvent))
    lineage = [span for span in sink.spans if span.name in LINEAGE_STAGE_ORDER]

    assert start.request_id == done.request_id
    assert {span.trace_id for span in lineage} == {start.request_id}
    assert [span.name for span in lineage] == [
        "request.received",
        "identity.resolved",
        "runtime.snapshot.bound",
        "context.packet.created",
        "understanding.candidate.created",
        "slots.resolved",
        "route.plan.created",
        "legacy.execution.adapted",
    ]
    assert "query.envelope.created" not in {span.name for span in lineage}
    assert "scope.authorized" not in {span.name for span in lineage}


def test_chat_disabled_path_keeps_legacy_spans_without_lineage(monkeypatch) -> None:
    monkeypatch.setenv("FF_V2_OBSERVABILITY", "true")
    monkeypatch.setenv("FF_V2_TRACE_LINEAGE", "false")
    monkeypatch.setenv("FF_V2_SHARED_CONTEXT_TOOL", "false")
    sink = _Sink()

    async def collect():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="你好", session_id="session-off"),
                observability_sink=sink,
                role="analyst",
            )
        ]

    events = asyncio.run(collect())

    assert any(isinstance(event, DoneEvent) for event in events)
    assert not any(span.name in LINEAGE_STAGE_ORDER for span in sink.spans)
    assert {"chat.memory", "chat.context", "chat.route", "chat.answer"}.issubset(
        {span.name for span in sink.spans}
    )


def test_business_adapter_preserves_one_request_id_across_sse_and_lineage(monkeypatch) -> None:
    monkeypatch.setenv("FF_V2_OBSERVABILITY", "true")
    monkeypatch.setenv("FF_V2_TRACE_LINEAGE", "true")
    monkeypatch.setenv("FF_V2_SHARED_CONTEXT_TOOL", "false")
    sink = _Sink()

    async def collect():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message="你好",
                    session_id="session-business",
                    workspace_mode="business",
                ),
                observability_sink=sink,
                business_service=BusinessService(observability_sink=sink),
                role="analyst",
            )
        ]

    events = asyncio.run(collect())
    start = next(event for event in events if isinstance(event, StartEvent))
    done = next(event for event in events if isinstance(event, DoneEvent))
    lineage = [span for span in sink.spans if span.name in LINEAGE_STAGE_ORDER]

    assert start.request_id == done.request_id
    assert {span.trace_id for span in lineage} == {start.request_id}
    assert lineage[-1].name == "legacy.execution.adapted"


def test_live_failure_span_is_attached_to_the_last_completed_route_stage(monkeypatch) -> None:
    monkeypatch.setenv("FF_V2_OBSERVABILITY", "true")
    monkeypatch.setenv("FF_V2_TRACE_LINEAGE", "true")
    monkeypatch.setenv("FF_V2_SHARED_CONTEXT_TOOL", "false")
    sink = _Sink()

    async def collect():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message="介绍知识库中的产品",
                    session_id="session-failed",
                    kb_id="kb-1",
                ),
                observability_sink=sink,
                role="analyst",
            )
        ]

    asyncio.run(collect())
    lineage = [span for span in sink.spans if span.name in LINEAGE_STAGE_ORDER]
    route = next(span for span in lineage if span.name == "route.plan.created")
    failed = lineage[-1]

    assert failed.name == "legacy.execution.adapted"
    assert failed.status == "error"
    assert failed.parent_span_id == route.span_id


class _Sink:
    def __init__(self) -> None:
        self.spans = []

    def record_span(self, record) -> None:
        self.spans.append(record)

    def record_query(self, _record) -> None:
        return None

    def record_audit(self, _record) -> None:
        return None


def _env_flags(path: Path) -> dict[str, str]:
    return _env_flags_text(path.read_text(encoding="utf-8"))


def _env_flags_text(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("FF_V2_") and "=" in line:
            key, value = line.split("=", 1)
            values[key] = value.strip().lower()
    return values
