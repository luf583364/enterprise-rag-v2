"""Required diagnostics stop output without changing optional telemetry rollback."""

import asyncio

import pytest

from app.application.observability.query_log_stream import QueryLogStream
from app.application.observability.operation_snapshot_service import OperationSnapshotService
from app.domain.observability.sink import NullSink, observe_stage
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.schemas.chat import ChatRequest
from app.schemas.events import StartEvent, AnswerDeltaEvent, DoneEvent, ErrorEvent


def observer(sink, **kwargs):
    return QueryLogStream(
        sink,
        request=ChatRequest(message="private question"),
        principal=None,
        release_id="test",
        request_id="request-1",
        required=True,
        **kwargs,
    )


def collect(log, source):
    async def run():
        return [e async for e in log.wrap_stream(source, progress_text="")]

    return asyncio.run(run())


async def successful():
    yield StartEvent(
        request_id="request-1", session_id="session-1", timestamp="2026-10-23T00:00:00Z"
    )
    with observe_stage("operation.analysis") as attrs:
        from app.domain.observability.operation_result_projection import stage_result

        attrs["operation_stage"] = stage_result("analysis", "ready").model_dump_json()
    yield AnswerDeltaEvent(content="answer")
    yield DoneEvent(request_id="request-1", latency_ms=1)


@pytest.mark.parametrize("kind", ["null", "not_durable", "disk_full"])
def test_registration_failure_never_enters_runtime(tmp_path, kind):
    class FullSink(JsonlSink):
        def record_query(self, record):
            raise OSError("secret filesystem details")

    sink = {
        "null": NullSink(),
        "not_durable": JsonlSink(tmp_path),
        "disk_full": FullSink(tmp_path, durable=True),
    }[kind]
    entered = []

    async def source():
        entered.append(True)
        yield AnswerDeltaEvent(content="must not execute")

    events = collect(observer(sink), source())
    assert not entered
    assert isinstance(events[-1], ErrorEvent)
    assert events[-1].code == "diagnostic_persistence_unavailable"
    assert "secret" not in events[-1].message
    assert not any(isinstance(e, DoneEvent) for e in events)


def test_success_has_durable_start_end_without_duplicate_request(tmp_path):
    sink = JsonlSink(tmp_path, durable=True)
    events = collect(observer(sink), successful())
    assert isinstance(events[-1], DoneEvent)
    assert len(sink.read_queries()) == 1
    assert "REQUEST_OUTCOME_PENDING" not in sink.read_query(request_id="request-1").reason_codes
    spans = sink.read_request_spans("request-1")
    assert spans[0].span_id == spans[1].span_id
    snapshot = OperationSnapshotService(query_reader=sink, span_reader=sink).detail("request-1")
    analysis = next(s for s in snapshot.stages if s.layer == "analysis")
    assert analysis.status == "succeeded"
    assert "STEP_OUTCOME_PENDING" not in analysis.reason_codes


def test_swallowed_intermediate_failure_still_stops_answer(tmp_path):
    class FullSink(JsonlSink):
        def record_span(self, record):
            raise OSError("full")

    sink = FullSink(tmp_path, durable=True)
    log = observer(sink)

    async def source():
        try:
            with observe_stage("operation.execution"):
                pytest.fail("must not enter a step whose start was not persisted")
        except Exception:
            pass  # Legacy callers currently swallow optional observation errors.
        yield AnswerDeltaEvent(content="must not escape")
        yield DoneEvent(request_id="request-1", latency_ms=1)

    events = collect(log, source())
    assert isinstance(events[-1], ErrorEvent)
    assert not any(isinstance(e, (AnswerDeltaEvent, DoneEvent)) for e in events)
    snapshot = OperationSnapshotService(query_reader=sink, span_reader=sink).detail("request-1")
    assert all("REQUEST_OUTCOME_PENDING" in s.reason_codes for s in snapshot.stages)


def test_terminal_write_failure_never_emits_success_done(tmp_path):
    class FailsFinal(JsonlSink):
        def record_query(self, record):
            if "REQUEST_OUTCOME_PENDING" not in record.reason_codes:
                raise OSError("full")
            super().record_query(record)

    events = collect(observer(FailsFinal(tmp_path, durable=True)), successful())
    assert isinstance(events[-1], ErrorEvent)
    assert not any(isinstance(e, DoneEvent) for e in events)


def test_abrupt_termination_leaves_queryable_pending_anchor(tmp_path):
    sink = JsonlSink(tmp_path, durable=True)
    observer(sink).begin()  # Simulate process exit before any finalizer runs.
    snapshot = OperationSnapshotService(query_reader=sink, span_reader=sink).detail("request-1")
    assert snapshot.overall_status == "partial"
    assert all("REQUEST_OUTCOME_PENDING" in s.reason_codes for s in snapshot.stages)


def test_cancelled_stream_retains_terminal_failure(tmp_path):
    sink = JsonlSink(tmp_path, durable=True)

    async def source():
        yield StartEvent(
            request_id="request-1", session_id="session-1", timestamp="2026-10-23T00:00:00Z"
        )
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        collect(observer(sink), source())
    assert "STREAM_INTERRUPTED" in sink.read_query(request_id="request-1").reason_codes


def test_default_off_and_durable_factory(tmp_path, monkeypatch):
    from app.core.config import FeatureFlags, Settings
    from app.infrastructure.observability.factory import build_observability_sink

    assert FeatureFlags(_env_file=None).operation_recording_required_v1 is False
    monkeypatch.setenv("FF_V2_OBSERVABILITY", "true")
    monkeypatch.setenv("FF_V2_OPERATION_RECORDING_REQUIRED_V1", "true")
    settings = Settings(_env_file=None, observability_log_dir=str(tmp_path))
    assert build_observability_sink(settings).durable is True


def test_reuse_keeps_original_artifact_identity_and_new_request(tmp_path):
    sink = JsonlSink(tmp_path, durable=True)
    log = observer(sink, reused_request_id="old-request")

    async def replay():
        yield StartEvent(request_id="old-request", session_id="session-1", timestamp="old")
        yield AnswerDeltaEvent(content="reused answer")
        yield DoneEvent(request_id="old-request", latency_ms=0)

    events = collect(log, replay())
    assert events[0].request_id == events[-1].request_id == "request-1"
    assert len(sink.read_queries()) == 1
    snapshot = OperationSnapshotService(query_reader=sink, span_reader=sink).detail("request-1")
    assert all(s.status == "not_applicable" for s in snapshot.stages[1:4])
    assert all("AUTHORIZED_RESULT_REUSED" in s.reason_codes for s in snapshot.stages[1:4])


def test_pending_is_not_a_zero_latency_success(tmp_path):
    from app.application.observability.overview_service import _success_metric, _p95_metric

    sink = JsonlSink(tmp_path, durable=True)
    observer(sink).begin()
    assert _success_metric(sink.read_queries(), []).value == "—"
    assert _p95_metric(sink.read_queries(), []).value == "—"


def test_result_reference_survives_snapshot_without_result_body(tmp_path):
    from types import SimpleNamespace
    from app.domain.observability.sink import observation_scope, observe_result
    from app.domain.observability.operation_result_projection import stage_result
    from app.domain.observability.models import QueryLogRecord

    sink = JsonlSink(tmp_path)
    sink.record_query(
        QueryLogRecord(request_id="request-1", route="doc", query_type="doc", latency_ms=5)
    )

    @observe_result("operation.analysis", lambda r: stage_result("analysis", r.outcome))
    def analyze():
        return SimpleNamespace(
            outcome="partial",
            content_hash="a" * 64,
            reason_codes=("EVIDENCE_INSUFFICIENT",),
            secret="private body",
        )

    with observation_scope(sink, "request-1", "test"):
        analyze()
    snapshot = OperationSnapshotService(query_reader=sink, span_reader=sink).detail("request-1")
    stage = snapshot.stages[3]
    assert stage.artifact_refs[0].artifact_hash == "a" * 64
    assert stage.status == "limited" and "EVIDENCE_INSUFFICIENT" in stage.reason_codes
    assert "private body" not in (tmp_path / "spans.jsonl").read_text()


def test_fsync_failure_stops_before_runtime(tmp_path, monkeypatch):
    import os

    sink = JsonlSink(tmp_path, durable=True)

    def failed(_):
        raise OSError("fsync failed")

    monkeypatch.setattr(os, "fsync", failed)
    events = collect(observer(sink), successful())
    assert isinstance(events[-1], ErrorEvent)
    assert not any(isinstance(e, AnswerDeltaEvent) for e in events)


def test_invalid_required_projection_stops_release(tmp_path):
    from app.domain.observability.sink import observe_result

    @observe_result("operation.evidence", lambda result: object())
    def invalid_projection():
        return "private result"

    async def source():
        invalid_projection()
        yield AnswerDeltaEvent(content="must not escape")

    events = collect(observer(JsonlSink(tmp_path, durable=True)), source())
    assert isinstance(events[-1], ErrorEvent)
    assert not any(isinstance(e, AnswerDeltaEvent) for e in events)


def test_safe_template_switches_match_code_defaults():
    from pathlib import Path
    import yaml

    root = Path(__file__).resolve().parents[4]
    assert "FF_V2_OPERATION_RECORDING_REQUIRED_V1=false" in (root / ".env.example").read_text(
        encoding="utf-8"
    )
    example = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )
    assert example["feature_flags"]["operation_recording_required_v1"] is False


@pytest.mark.parametrize("tail", [b'{"request_id":', b'{"text":"\xe4\xb8'])
def test_torn_append_keeps_prior_anchor_readable_and_blocks_new_writes(tmp_path, tail):
    sink = JsonlSink(tmp_path, durable=True)
    observer(sink).begin()
    path = tmp_path / "queries.jsonl"
    with path.open("ab") as handle:
        handle.write(tail)
    before = path.read_bytes()
    assert sink.read_query(request_id="request-1").reason_codes == ["REQUEST_OUTCOME_PENDING"]
    events = collect(observer(sink), successful())
    assert isinstance(events[-1], ErrorEvent)
    assert not any(isinstance(e, AnswerDeltaEvent) for e in events)
    assert path.read_bytes() == before


def test_invalid_explicit_stage_cannot_be_silently_ignored(tmp_path):
    from datetime import UTC, datetime
    from app.domain.observability.sink import record_operation_stage

    async def source():
        try:
            record_operation_stage(object(), started_at=datetime.now(UTC), duration_ms=0)
        except Exception:
            pass
        yield AnswerDeltaEvent(content="must not escape")

    events = collect(observer(JsonlSink(tmp_path, durable=True)), source())
    assert isinstance(events[-1], ErrorEvent)
    assert not any(isinstance(e, AnswerDeltaEvent) for e in events)


@pytest.mark.parametrize("failure", ["none", "tool", "recording"])
def test_tool_attempt_is_recorded_before_dispatch_and_retains_safe_outcome(tmp_path, failure):
    from app.tests.test_plan_executor import _RecordingTool, _executor, _plan, _context
    from app.domain.agent_run.execution_plan import ExecutionNode

    class Sink(JsonlSink):
        def record_span(self, record):
            if failure == "recording" and record.attributes.get("stage_name") == "execution.tool":
                raise OSError("full")
            super().record_span(record)

    sink = Sink(tmp_path, durable=True)
    calls = []

    class Tool(_RecordingTool):
        async def execute(self, node, context):
            assert any(
                s.attributes.get("stage_name") == "execution.tool"
                for s in sink.read_request_spans("request-1")
            )
            return await super().execute(node, context)

    plan = _plan(
        [
            ExecutionNode(
                node_id="analytics",
                tool_name="descriptive_analytics",
                requirement_ids=["data"],
                source_ids=("sales_smoke",),
            )
        ]
    )
    executor = _executor([Tool("descriptive_analytics", calls, raises=failure == "tool")])

    async def source():
        yield StartEvent(
            request_id="request-1", session_id="session-1", timestamp="2026-10-23T00:00:00Z"
        )
        await executor.execute(plan, _context(plan))
        yield DoneEvent(request_id="request-1", latency_ms=1)

    events = collect(observer(sink), source())
    if failure == "recording":
        assert not calls
        assert isinstance(events[-1], ErrorEvent)
        assert not any(isinstance(e, DoneEvent) for e in events)
    else:
        assert calls == ["analytics"]
        step = next(s for s in sink.read_spans("request-1") if s.name == "execution.tool")
        assert step.attributes["node_id"] == "analytics"
        assert step.attributes["tool_call_id"]
        assert step.attributes["outcome"] == ("failed" if failure == "tool" else "ok")
        if failure == "tool":
            assert step.attributes["reason_code"]
        assert "private customer stack detail" not in (tmp_path / "spans.jsonl").read_text()
