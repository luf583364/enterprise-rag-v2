"""Real observation/sink/read chain, with deterministic adjacent-layer results."""

import asyncio
from datetime import datetime, UTC, timedelta
from types import SimpleNamespace

import pytest

from app.application.observability.operation_snapshot_service import OperationSnapshotService
from app.application.observability.operation_span_projection import elapsed_union
from app.domain.observability.operation_result_projection import (
    goal_execution,
    goal_evidence,
    goal_analysis,
    goal_delivery,
    record_runtime_versions,
    stage_result,
)
from app.domain.observability.models import QueryLogRecord, AuditRecord
from app.domain.observability.sink import observation_scope, observe_result, NullSink
from app.domain.observability.span import SpanRecord
from app.infrastructure.observability.jsonl_sink import JsonlSink

NOW = datetime(2026, 10, 23, tzinfo=UTC)


def query(rid="request", **values):
    return QueryLogRecord(
        request_id=rid,
        route="chat",
        query_type="unknown",
        latency_ms=15766,
        release_id="release-1",
        **values,
    )


def span(name, duration=10, *, offset=0, **values):
    start = NOW + timedelta(milliseconds=offset)
    return SpanRecord(
        trace_id="request",
        name=name,
        duration_ms=duration,
        start_ts=start.isoformat(),
        end_ts=(start + timedelta(milliseconds=duration)).isoformat(),
        **values,
    )


def service(sink):
    return OperationSnapshotService(query_reader=sink, audit_reader=sink, span_reader=sink)


@pytest.mark.parametrize(
    "codes,authorization,expected",
    [
        (("ATTACHMENT_PRIMARY_ANALYSIS_FAILED",), "full", "failed"),
        (("ATTACHMENT_TARGETED_PRIMARY_ANALYSIS_FAILED", "STEP_TIMEOUT"), "full", "failed"),
        (("ATTACHMENT_SOURCE_EGRESS_DENIED",), "full", "refused"),
        (("ACCESS_DENIED",), "denied", "refused"),
    ],
)
def test_terminal_query_preserves_failure_stage_without_inventing_success(
    tmp_path,
    codes,
    authorization,
    expected,
):
    sink = JsonlSink(tmp_path)
    sink.record_query(
        query(
            disposition="reject",
            refused=True,
            terminal_stage="analysis",
            authorization_outcome=authorization,
            execution_invoked=True,
            retrieval_invoked=True,
            reason_codes=list(codes),
        )
    )
    snapshot = service(sink).detail("request")
    assert snapshot.overall_status == expected
    stages = {s.layer: s for s in snapshot.stages}
    assert stages["analysis"].status == ("failed" if expected == "failed" else "rejected")
    assert set(codes) <= set(stages["analysis"].reason_codes)
    assert stages["analysis"].duration_ms is None
    assert stages["query_routing"].status != "rejected"
    assert stages["execution"].status == "limited"
    assert stages["execution"].duration_ms is None
    assert stages["delivery"].status == "not_applicable"


def test_pending_query_is_not_promoted_to_terminal_failure(tmp_path):
    sink = JsonlSink(tmp_path)
    sink.record_query(
        query(
            disposition="reject",
            terminal_stage="analysis",
            reason_codes=["REQUEST_OUTCOME_PENDING", "ATTACHMENT_PRIMARY_ANALYSIS_FAILED"],
        )
    )
    snapshot = service(sink).detail("request")
    assert snapshot.overall_status == "partial"
    assert snapshot.stages[3].status != "failed"


def test_history_timings_are_read_without_promoting_legacy_work(tmp_path):
    sink = JsonlSink(tmp_path)
    sink.record_query(query())
    for item in (
        span("chat.query_routing", 8922),
        span("chat.route", 0, attributes={"route": "chat", "retrieval_skipped": True}),
        span("chat.answer", 6391, offset=9000),
    ):
        sink.record_span(item)
    snapshot = service(sink).detail("request")
    stages = {s.layer: s for s in snapshot.stages}
    assert stages["query_routing"].duration_ms == 8922
    assert stages["analysis"].duration_ms == 6391
    assert stages["analysis"].authority == "legacy"
    assert stages["analysis"].status == "limited"
    assert stages["execution"].status == stages["evidence"].status == "not_applicable"
    assert stages["delivery"].status == "limited"


@pytest.mark.parametrize(
    "outcome,expected",
    [("ready", "succeeded"), ("partial", "limited"), ("refused", "rejected"), ("failed", "failed")],
)
def test_returned_business_outcomes_survive_sink_and_snapshot(tmp_path, outcome, expected):
    sink = JsonlSink(tmp_path)
    sink.record_query(query())

    @observe_result("chat.goal_delivery", goal_delivery)
    def run():
        return SimpleNamespace(outcome=outcome, citation_catalog=("id",))

    with observation_scope(sink, "request", "release-1"):
        run()
    stage = service(sink).detail("request").stages[-1]
    assert stage.status == expected
    assert stage.authority == "primary"
    assert stage.metrics[0].value == 1


def test_async_execution_cancel_and_disabled_observation(tmp_path):
    sink = JsonlSink(tmp_path)
    sink.record_query(query())

    @observe_result("execution.goal_batch", goal_execution)
    async def cancel():
        raise asyncio.CancelledError()

    async def run():
        with observation_scope(sink, "request", "release-1"):
            with pytest.raises(asyncio.CancelledError):
                await cancel()

    asyncio.run(run())
    assert service(sink).detail("request").stages[1].status == "failed"

    @observe_result("chat.goal_analysis", lambda _: stage_result("analysis", "verified"))
    def normal():
        return 3

    with observation_scope(NullSink(), "disabled", None):
        assert normal() == 3
    assert len(sink.read_spans()) == 1


def test_projection_failure_never_changes_result_or_leaks_payload(tmp_path):
    sink = JsonlSink(tmp_path)
    sink.record_query(query())

    @observe_result("chat.goal_analysis", lambda _: 1 / 0)
    def run():
        return "SECRET_RESULT"

    with observation_scope(sink, "request", None):
        assert run() == "SECRET_RESULT"
    assert "SECRET_RESULT" not in service(sink).detail("request").model_dump_json()
    assert service(sink).detail("request").stages[3].status == "limited"


def test_retained_request_and_audit_do_not_expire_due_to_other_requests(tmp_path):
    sink = JsonlSink(tmp_path)
    sink.record_query(query())
    audit = AuditRecord(
        request_id="request",
        db_slot="secret",
        query_id="private",
        query_type="lookup",
        outcome="ok",
        reason="allowed",
        latency_ms=2,
    )
    sink.record_audit(audit)
    for i in range(1001):
        sink.record_query(query(f"other-{i}"))
        sink.record_audit(audit.model_copy(update={"request_id": f"other-{i}"}))
    snapshot = service(sink).detail("request")
    assert snapshot.audit_summary.record_count == 1
    assert "secret" not in snapshot.model_dump_json()


def test_union_counts_nested_parallel_and_repeated_spans_once():
    parent = span("operation.execution", 100)
    assert (
        elapsed_union(
            [parent, parent, span("db.query", 30, offset=10), span("db.query", 40, offset=80)]
        )
        == 120
    )


def test_historical_versions_remain_absent_but_new_frozen_versions_are_retained(tmp_path):
    sink = JsonlSink(tmp_path)
    sink.record_query(query())
    assert service(sink).detail("request").runtime.configuration_version is None
    frozen = {
        "release_id": "release-1",
        "configuration_version": "config:old",
        "capability_registry_version": "registry:old",
        "data_profile_version": "data:old",
        "source_binding_version": "binding:old",
        "secret": "DO_NOT_RECORD",
    }
    envelope = SimpleNamespace(
        request_context=SimpleNamespace(request_id="request"),
        runtime_snapshot=SimpleNamespace(model_dump=lambda **_: frozen),
    )
    record_runtime_versions(sink, envelope)
    snapshot = service(sink).detail("request")
    assert snapshot.runtime.configuration_version == "config:old"
    assert "DO_NOT_RECORD" not in (tmp_path / "spans.jsonl").read_text()


def test_untrusted_span_layer_mismatch_and_unknown_names_never_promote(tmp_path):
    sink = JsonlSink(tmp_path)
    sink.record_query(query())
    projection = stage_result("analysis", "verified").model_dump_json()
    sink.record_span(span("operation.delivery", attributes={"operation_stage": projection}))
    sink.record_span(span("provider.analysis", attributes={"operation_stage": projection}))
    snapshot = service(sink).detail("request")
    assert snapshot.stages[-1].status == "limited"
    assert snapshot.stages[3].status == "not_recorded"


def test_typed_projectors_count_real_results():
    execution = goal_execution(
        SimpleNamespace(
            disposition="partial",
            used_calls=2,
            results=[SimpleNamespace(status="ok"), SimpleNamespace(status="timeout")],
        )
    )
    evidence = goal_evidence(
        SimpleNamespace(
            sufficiency="refused",
            retained_evidence_ids=(1,),
            requirement_coverage=(
                SimpleNamespace(requirement_id="a"),
                SimpleNamespace(requirement_id="b"),
            ),
            unresolved_requirement_ids=("b",),
            conflicts=(),
        )
    )
    analysis = goal_analysis(
        SimpleNamespace(
            outcome="partial", entries=[SimpleNamespace(verified_claims=(1,), rejected_claims=(2,))]
        )
    )
    assert execution.status == analysis.status == "limited"
    assert evidence.status == "rejected"
    assert {m.name: m.value for m in evidence.metrics}["evidence.covered_requirement_count"] == 1
    assert {m.name: m.value for m in analysis.metrics}["analysis.candidate_claim_count"] == 2


def test_real_macro_runtime_records_all_five_terminal_layers(tmp_path):
    from app.application.orchestration.current_five_layer_runtime import CurrentFiveLayerRuntime
    from app.application.orchestration.five_layer_runtime import FiveLayerRunOptions
    from app.tests.test_five_layer_runtime import _nodes, _Resolver, _state, NOW as CLOCK

    sink = JsonlSink(tmp_path)
    sink.record_query(query("req-1"))
    runtime = CurrentFiveLayerRuntime(nodes=_nodes([]), artifacts=_Resolver(), clock=lambda: CLOCK)
    with observation_scope(sink, "req-1", "release-1"):
        result = asyncio.run(
            runtime.run(_state(), FiveLayerRunOptions(thread_id="run-1", max_transitions=20))
        )
    snapshot = service(sink).detail("req-1")
    assert result.lifecycle == "completed"
    assert all(s.status == "succeeded" and s.authority == "primary" for s in snapshot.stages)
    assert all(s.duration_ms is not None for s in snapshot.stages)


@pytest.mark.anyio
@pytest.mark.parametrize("truncated", [False, True])
async def test_real_business_handoffs_record_limited_and_complete_results(
    tmp_path, monkeypatch, truncated
):
    from app.tests.test_goal_business_evidence_completeness import _delivery

    sink = JsonlSink(tmp_path)
    sink.record_query(query())
    with observation_scope(sink, "request", "release-1"):
        batch, evidence, analysis, composite = await _delivery(monkeypatch, truncated=truncated)
    snapshot = service(sink).detail("request")
    by_layer = {s.layer: s for s in snapshot.stages}
    assert by_layer["execution"].status == "succeeded"
    assert by_layer["evidence"].status != "not_recorded"
    assert by_layer["analysis"].status == ("limited" if truncated else "succeeded")
    assert by_layer["delivery"].status == ("limited" if truncated else "succeeded")
    assert "RD0792504250068" not in (tmp_path / "spans.jsonl").read_text()


def test_request_spans_are_not_truncated_by_nested_operations(tmp_path):
    sink = JsonlSink(tmp_path)
    sink.record_query(query())
    sink.record_span(
        span(
            "operation.analysis",
            attributes={"operation_stage": stage_result("analysis", "verified").model_dump_json()},
        )
    )
    for i in range(1001):
        sink.record_span(span("nested.work", offset=i + 1))
    assert service(sink).detail("request").stages[3].status == "succeeded"


def test_downstream_refusal_does_not_relabel_recorded_routing_as_rejected(tmp_path):
    sink = JsonlSink(tmp_path)
    sink.record_query(
        query(disposition="reject", terminal_stage="analysis", execution_invoked=True)
    )
    sink.record_span(span("chat.query_routing", 50))
    sink.record_span(
        span(
            "chat.goal_analysis",
            attributes={"operation_stage": stage_result("analysis", "refused").model_dump_json()},
        )
    )
    result = service(sink).detail("request")
    assert result.stages[0].status == "succeeded"
    assert result.stages[3].status == "rejected"
