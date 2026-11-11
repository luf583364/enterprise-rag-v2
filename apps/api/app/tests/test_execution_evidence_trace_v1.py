import asyncio
import json
from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.application.orchestration.orchestration_runtime import ExecutionRunOptions
from app.domain.observability.execution_evidence_trace import (
    ExecutionEvidenceTraceRecorder,
    FixedE0RetrievalSpanProjection,
    FixedE0StageSpanProjection,
)
from app.domain.observability.span import SpanRecord
from app.tests._evidence_ingress_fixtures import NOW
from app.tests.test_execution_evidence_orchestrator_v1 import _setup


def test_real_orchestrator_stages_keep_actual_times_rounds_and_artifact_hashes() -> None:
    sink = _Sink()
    runtime, _, plan, context, requirements = _setup(("failed", "ok"))
    recorder = ExecutionEvidenceTraceRecorder(
        sink,
        request_ref=context.control.binding.request_ref,
        orchestration_runtime=runtime.runtime_id,
        release_id=context.control.binding.runtime_ref.release_id,
    )
    runtime, orchestrator, plan, context, requirements = _setup(
        ("failed", "ok"),
        trace_recorder=recorder,
    )

    run = asyncio.run(
        orchestrator.run(
            plan,
            context,
            requirements,
            ExecutionRunOptions(idempotency_key="trace-run", expected_plan_revision=plan.revision),
            assessed_at=NOW,
        )
    )
    graph = recorder.build_graph(state_revision=run.bundles[-1].revision)

    kinds = [item.kind for item in graph.nodes]
    assert kinds[0] == "plan_validation"
    assert kinds.count("capability_execution") == 2
    assert kinds.count("batch_sealing") == 2
    assert "normalization" in kinds
    assert "evidence_validation" in kinds
    assert "coverage" in kinds
    assert kinds.count("sufficiency") == 2
    assert "delta_planning" in kinds
    assert kinds[-1] == "analysis_handoff"
    assert [item.execution_mode for item in graph.execution_rounds] == [
        "initial",
        "bounded_delta",
    ]
    assert all(item.completed_at >= item.started_at for item in graph.nodes)
    assert all(item.duration_ms >= 0 for item in graph.nodes)
    assert all(item.object_hash.startswith("sha256:") for item in graph.nodes)
    assert {item.trace_id for item in sink.spans} == {context.control.binding.request_ref.trace_id}
    serialized = json.dumps(
        [item.model_dump(mode="json") for item in sink.spans],
        ensure_ascii=False,
    ).lower()
    for forbidden in ("rd001", "sales_smoke", "company-1", "order_id", "amount"):
        assert forbidden not in serialized


def test_trace_sink_failure_does_not_change_execution_or_final_decision() -> None:
    runtime, _, plan, context, requirements = _setup(("ok",))
    recorder = ExecutionEvidenceTraceRecorder(
        _FailingSink(),
        request_ref=context.control.binding.request_ref,
        orchestration_runtime=runtime.runtime_id,
        release_id=context.control.binding.runtime_ref.release_id,
    )
    _, orchestrator, plan, context, requirements = _setup(("ok",), trace_recorder=recorder)

    run = asyncio.run(
        orchestrator.run(
            plan,
            context,
            requirements,
            ExecutionRunOptions(
                idempotency_key="sink-failure", expected_plan_revision=plan.revision
            ),
            assessed_at=NOW,
        )
    )

    assert run.final_decision.outcome == "sufficient"
    assert recorder.spans


def test_recorder_uses_caller_supplied_real_duration_not_proportional_estimate() -> None:
    _, _, _, context, _ = _setup(("ok",))
    recorder = ExecutionEvidenceTraceRecorder(
        _Sink(),
        request_ref=context.control.binding.request_ref,
        orchestration_runtime="runtime-v1",
        release_id="rel-1",
    )

    span = recorder.record_stage(
        "plan_validation",
        started_at=NOW,
        completed_at=NOW + timedelta(milliseconds=37),
        duration_ms=37,
        object_ref="execution-plan:exec-1.1",
        object_hash="a" * 64,
    )

    assert span is not None
    assert span.duration_ms == 37
    assert span.start_ts == NOW.isoformat()
    assert span.end_ts == (NOW + timedelta(milliseconds=37)).isoformat()


def test_fixed_e0_retrieval_span_rejects_payload_and_stage_spoofing() -> None:
    projection = FixedE0RetrievalSpanProjection(
        stage="resource", selected_kb_count=3, resource_ordinal=1, candidate_count=12
    )
    attrs = projection.model_dump(mode="json", exclude_none=True)
    with pytest.raises(ValidationError):
        SpanRecord(
            trace_id="trace-1",
            name="retrieval.resource",
            start_ts=NOW.isoformat(),
            end_ts=NOW.isoformat(),
            attributes={**attrs, "kb_id": "kb-secret"},
        )
    with pytest.raises(ValidationError):
        SpanRecord(
            trace_id="trace-1",
            name="retrieval.request",
            start_ts=NOW.isoformat(),
            end_ts=NOW.isoformat(),
            attributes=attrs,
        )


def test_fixed_e0_stage_span_rejects_mismatched_stage_and_payload() -> None:
    attrs = FixedE0StageSpanProjection(stage="analysis").model_dump(mode="json")
    with pytest.raises(ValidationError):
        SpanRecord(
            trace_id="trace-1",
            name="fixed_e0.delivery",
            start_ts=NOW.isoformat(),
            end_ts=NOW.isoformat(),
            attributes=attrs,
        )
    with pytest.raises(ValidationError):
        SpanRecord(
            trace_id="trace-1",
            name="fixed_e0.analysis",
            start_ts=NOW.isoformat(),
            end_ts=NOW.isoformat(),
            attributes={**attrs, "query": "private question"},
        )


class _Sink:
    def __init__(self) -> None:
        self.spans = []

    def record_span(self, record) -> None:
        self.spans.append(record)

    def record_query(self, _record) -> None:
        return None

    def record_audit(self, _record) -> None:
        return None


class _FailingSink(_Sink):
    def record_span(self, record) -> None:
        raise OSError(f"trace sink unavailable: {record.span_id}")
