"""Targeted recording acceptance: real boundaries, synthetic adjacent providers."""

import pytest

from app.application.observability.operation_snapshot_service import OperationSnapshotService
from app.domain.observability.sink import (
    DiagnosticPersistenceError,
    observation_scope,
    observe_stage,
)
from app.domain.retrieval.evidence import EvidencePack
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.schemas.events import DoneEvent, ErrorEvent
from app.tests.test_required_conversation_recording import observer, collect
from app.tests.test_model_request_runtime import (
    configured as configured,
    harness as harness,
    runtime,
)


@pytest.mark.parametrize("fail_at", ["before_call", "transport_callback"])
def test_failed_recording_blocks_direct_published_model_not_only_sse(configured, tmp_path, fail_at):
    from app.tests.test_model_access_generator import FakeClient, full_reply

    class Client(FakeClient):
        def request_json(self, *args, **kwargs):
            if fail_at == "transport_callback":
                trip()
            return super().request_json(*args, **kwargs)

    call = runtime(configured, client=Client(full_reply()))
    model = call.resolve("answer", EvidencePack(query="synthetic"))

    class Full(JsonlSink):
        def record_span(self, record):
            raise OSError("full")

    log = observer(Full(tmp_path, durable=True))

    def trip():
        with pytest.raises(DiagnosticPersistenceError):
            with observe_stage("operation.execution"):
                pytest.fail("unrecorded work")

    with observation_scope(log, "request-1", "test"):
        if fail_at == "before_call":
            trip()
        # Office uses a retained published generator directly, not PurposeModelProxy.
        with pytest.raises(DiagnosticPersistenceError):
            model.generate("synthetic", EvidencePack(query="synthetic"))
    assert call.client.calls == []


@pytest.mark.parametrize("explicit_stop", [False, True])
def test_rejected_evidence_never_inherits_transport_success(tmp_path, explicit_stop):
    from app.domain.observability.operation_result_projection import stage_result
    from app.domain.observability.span import SpanRecord
    from app.domain.observability.models import QueryLogRecord

    sink = JsonlSink(tmp_path)
    sink.record_query(
        QueryLogRecord(
            request_id="request-1",
            route="doc",
            query_type="doc",
            latency_ms=1,
            **(
                {"disposition": "reject", "terminal_stage": "evidence", "refused": True}
                if explicit_stop
                else {}
            ),
        )
    )
    for name, stage in (
        ("chat.goal_evidence_governance", stage_result("evidence", "refused")),
        ("chat.delivery_transport", stage_result("delivery", "ready", authority="legacy")),
    ):
        sink.record_span(
            SpanRecord(
                trace_id="request-1",
                name=name,
                start_ts="2026-10-24T00:00:00Z",
                end_ts="2026-10-24T00:00:00Z",
                attributes={"operation_stage": stage.model_dump_json()},
            )
        )
    stages = {
        s.layer: s
        for s in OperationSnapshotService(query_reader=sink, span_reader=sink)
        .detail("request-1")
        .stages
    }
    assert stages["evidence"].status == "rejected"
    assert stages["analysis"].status == ("not_applicable" if explicit_stop else "not_recorded")
    assert stages["delivery"].status == ("not_applicable" if explicit_stop else "limited")


@pytest.mark.parametrize("failure", ["none", "evidence", "analysis"])
def test_office_attempt_artifact_and_layer_outcomes_are_independent(tmp_path, failure):
    from app.application.orchestration.office_skill_primary import OfficeSkillPrimary
    from app.tests.test_office_skill_runtime import Executor, request, candidate

    class SyntheticExecutor(Executor):
        async def execute(self, invocation, *, binding, cancellation):
            self.calls.append(binding)
            result = candidate(
                invocation, extra_text="unapproved addition" if failure == "analysis" else None
            )
            if failure == "evidence":
                result = result.model_copy(update={"invocation_hash": "0" * 64})
            return result

    executor = SyntheticExecutor()
    sink = JsonlSink(tmp_path, durable=True)
    results = []

    async def source():
        result = await OfficeSkillPrimary(
            executor, require_access=lambda *_: None, enabled=lambda: True
        ).run(request())
        results.append(result)
        yield DoneEvent(request_id="request-1", latency_ms=1)

    events = collect(observer(sink), source())
    assert isinstance(events[-1], DoneEvent)
    assert len(executor.calls) == 1
    spans = sink.read_spans("request-1")
    tool = next(s for s in spans if s.name == "execution.tool")
    assert tool.attributes["outcome"] == "ok"
    snapshot = OperationSnapshotService(query_reader=sink, span_reader=sink).detail("request-1")
    stages = {s.layer: s for s in snapshot.stages}
    if failure == "none":
        assert results[0].state.lifecycle == "delivery_ready"
        assert results[0].delivery.artifacts[0].sha256
        assert all(
            stages[layer].status == "succeeded"
            for layer in ("execution", "evidence", "analysis", "delivery")
        )
        assert all(
            stages[layer].artifact_refs
            for layer in ("execution", "evidence", "analysis", "delivery")
        )
    else:
        assert results[0].delivery is None and results[0].state.lifecycle == "refused"
        assert stages[failure].status == "rejected"
        # Transport completion must never turn a refused Office run into successful file delivery.
        for layer in ("analysis", "delivery") if failure == "evidence" else ("delivery",):
            assert stages[layer].status == "not_applicable"
            assert stages[layer].duration_ms is None and not stages[layer].artifact_refs


def test_tool_completion_record_failure_never_retries_or_starts_next_node(tmp_path):
    from app.tests.test_plan_executor import _RecordingTool, _executor, _plan, _context
    from app.domain.agent_run.execution_plan import ExecutionNode

    class Full(JsonlSink):
        def record_span(self, record):
            if record.name == "execution.tool":
                raise OSError("full after actual tool completion")
            super().record_span(record)

    calls = []
    plan = _plan(
        [
            ExecutionNode(
                node_id="first",
                tool_name="descriptive_analytics",
                requirement_ids=["data"],
                source_ids=("sales_smoke",),
            ),
            ExecutionNode(
                node_id="second",
                tool_name="descriptive_analytics",
                requirement_ids=["data"],
                source_ids=("sales_smoke",),
                depends_on=["first"],
            ),
        ]
    )
    executor = _executor([_RecordingTool("descriptive_analytics", calls)])
    sink = Full(tmp_path, durable=True)

    async def source():
        await executor.execute(plan, _context(plan))
        yield DoneEvent(request_id="request-1", latency_ms=1)

    events = collect(observer(sink), source())
    assert calls == ["first"]
    assert isinstance(events[-1], ErrorEvent)
    assert not any(isinstance(e, DoneEvent) for e in events)
    assert "REQUEST_OUTCOME_PENDING" in sink.read_query(request_id="request-1").reason_codes


def test_office_chat_receipt_retains_run_link_without_claiming_delivery(tmp_path):
    from app.schemas.events import OfficeSkillRunEventV1
    from app.tests.test_office_skill_events import event_payload

    sink = JsonlSink(tmp_path, durable=True)

    async def source():
        yield OfficeSkillRunEventV1(**event_payload(request_id="request-1"))
        yield DoneEvent(request_id="request-1", latency_ms=1)

    assert isinstance(collect(observer(sink), source())[-1], DoneEvent)
    receipt = next(s for s in sink.read_spans("request-1") if s.name == "chat.delivery_transport")
    assert receipt.attributes["office_run_id"] == "office-run"
    snapshot = OperationSnapshotService(query_reader=sink, span_reader=sink).detail("request-1")
    delivery = next(s for s in snapshot.stages if s.layer == "delivery")
    assert delivery.status == "limited" and delivery.reason_codes == ("OFFICE_TASK_ACCEPTED",)


@pytest.mark.parametrize("terminal_stage", ["routing", "authorization"])
def test_legacy_terminal_guard_does_not_certify_business_delivery(tmp_path, terminal_stage):
    from app.domain.observability.models import QueryLogRecord
    from app.domain.observability.span import SpanRecord
    from app.domain.observability.operation_result_projection import stage_result

    sink = JsonlSink(tmp_path)
    sink.record_query(
        QueryLogRecord(
            request_id="request-1",
            route="route_guard",
            query_type="route_terminal",
            latency_ms=1,
            disposition="reject",
            terminal_stage=terminal_stage,
            execution_invoked=False,
        )
    )
    sink.record_span(
        SpanRecord(
            trace_id="request-1",
            name="chat.delivery_transport",
            start_ts="2026-10-25T00:00:00Z",
            end_ts="2026-10-25T00:00:00Z",
            attributes={
                "operation_stage": stage_result(
                    "delivery", "ready", authority="legacy"
                ).model_dump_json()
            },
        )
    )
    stages = (
        OperationSnapshotService(query_reader=sink, span_reader=sink).detail("request-1").stages
    )
    assert all(s.status == "not_applicable" and s.duration_ms is None for s in stages[1:])
