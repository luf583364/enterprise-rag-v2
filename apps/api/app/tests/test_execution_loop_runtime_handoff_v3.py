"""Local V3 handoff through the real V4 runtime, never model/Oracle/API acceptance."""

import asyncio
from types import SimpleNamespace

import pytest

from app.application.orchestration.current_five_layer_runtime import (
    CurrentFiveLayerRuntime,
    FiveLayerCancellationRequested,
    FiveLayerScopeExpired,
)
from app.application.orchestration.five_layer_runtime import (
    FiveLayerRunControlV3,
    FiveLayerRunOptions,
)
from app.application.orchestration.governed_analytics_five_layer_nodes_v4 import (
    GovernedAnalyticsAnalysisNodeV4,
    GovernedAnalyticsDeliveryNodeV4,
)
from app.application.orchestration.governed_sales_artifact_codecs import (
    ANALYSIS_OUTPUT_ARTIFACT_KIND,
    ANSWER_VIEW_ARTIFACT_KIND,
    REPORT_SNAPSHOT_ARTIFACT_KIND,
)
from app.application.delivery.governed_sales_delivery import GovernedSalesDeliveryCoordinator
from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.delivery_v1 import DeliveryRequestV1
from app.domain.reporting.snapshot_v2 import ReportSnapshotV2
from app.tests.test_execution_loop_evidence_pipeline_v3 import _source
from app.tests.test_governed_analytics_loop_handoff_v4 import _checkpoint, _evidence_node
from app.tests.test_governed_sales_analysis import _coordinator


def _runtime(h, state, monkeypatch, *, interrupt=None):
    observed, writes, bindings = [], [], []
    coordinator, verifier = _coordinator()
    evidence = _evidence_node()

    class EvidenceBoundary:
        node_id = "evidence"

        async def run(self, current, artifacts, *, cancellation):
            observed.append(current.lifecycle)
            patch = await evidence.run(current, artifacts, cancellation=cancellation)
            if patch.lifecycle == "evidence_processing":
                if interrupt == "cancelled":
                    cancellation.cancel("USER_CANCELLED")
                elif interrupt == "expired":
                    h.env.h.clock.value = state.scope_grant_ref.expires_at
            return patch

    put = h.env.resolver._put_v3

    def record_put(kind, value, *, access):
        writes.append((kind, access.stage))
        return put(kind, value, access=access)

    monkeypatch.setattr(h.env.resolver, "_put_v3", record_put)
    bind = h.env.resolver.bind_v3

    def record_bind(access):
        bindings.append(access)
        return bind(access)

    monkeypatch.setattr(h.env.resolver, "bind_v3", record_bind)
    runtime = CurrentFiveLayerRuntime(
        nodes=(),
        artifacts=h.env.resolver,
        nodes_v4=(
            EvidenceBoundary(),
            GovernedAnalyticsAnalysisNodeV4(coordinator=coordinator, monthly_summary_enabled=True),
            GovernedAnalyticsDeliveryNodeV4(
                coordinator=GovernedSalesDeliveryCoordinator(compose_chat=True),
                delivery_request_factory=lambda current: DeliveryRequestV1(
                    delivery_request_id="delivery:macro-loop-fixture",
                    request_ref=current.request_ref,
                    surface="chat",
                    format="view_model",
                    detail_level="standard",
                    locale="zh-CN",
                    timezone="Asia/Shanghai",
                    requested_at=current.updated_at,
                ),
            ),
        ),
        artifacts_v4=h.env.resolver,
        clock=h.env.h.clock,
    )
    cancellation = ExecutionCancellation()

    async def run():
        return await runtime.run_v4(
            state,
            FiveLayerRunOptions(
                thread_id=state.agent_run_id,
                max_transitions=8,
                stop_before_action="persist_delivery",
            ),
            control=FiveLayerRunControlV3(
                agent_run_id=state.agent_run_id, cancellation=cancellation
            ),
        )

    return SimpleNamespace(
        run=run, observed=observed, writes=writes, bindings=bindings, verifier=verifier
    )


@pytest.mark.parametrize("windows", [(((1, 7),), ((7, 13),)), (((1, 7), (7, 13)),)])
def test_completed_loop_handoff_traverses_actual_runtime_to_original_delivery(monkeypatch, windows):
    h = _source(monkeypatch, windows=windows)
    state = _checkpoint(h)
    macro = _runtime(h, state, monkeypatch)
    ready = asyncio.run(macro.run())
    assert ready.lifecycle in {"delivery_ready", "delivery_ready_degraded"}
    assert ready.next_action.action == "persist_delivery" and ready.persisted_delivery_ref is None
    assert ready.execution_loop_evidence_input_ref == state.execution_loop_evidence_input_ref
    assert ready.execution_batch_refs == state.execution_batch_refs
    assert ready.execution_plan_ref == state.execution_plan_ref
    assert ready.execution_input_ref == state.execution_input_ref
    assert ready.execution_control_context_ref == state.execution_control_context_ref
    assert ready.budget_state == state.budget_state
    assert ready.control_state.execution_round == state.control_state.execution_round
    assert ready.control_state.bounded_replans_used == 0
    assert macro.observed == ["execution_ready", "evidence_processing"]
    assert [access.stage for access in macro.bindings] == [
        "evidence",
        "evidence",
        "analysis",
        "analysis",
        "delivery",
        "delivery",
    ]
    assert all(
        access.request_ref == state.request_ref
        and access.scope_grant_ref == state.scope_grant_ref
        and access.runtime_lineage_ref == state.runtime_lineage_ref
        for access in macro.bindings
    )
    assert [stage for _kind, stage in macro.writes] == [
        "evidence",
        "evidence",
        "evidence",
        "analysis",
        "delivery",
        "delivery",
        "delivery",
    ]
    assert macro.verifier.call_count == 1
    assert len(h.tool.calls) == sum(len(step) for step in windows)
    delivery = h.env.resolver.bind_v3(h.env.access.model_copy(update={"stage": "delivery"}))
    output = delivery.resolve(
        ready.analysis_output_ref,
        expected_kind=ANALYSIS_OUTPUT_ARTIFACT_KIND,
        expected_type=AnalysisOutputEnvelopeV2,
    )
    answer = delivery.resolve(
        ready.answer_view_ref,
        expected_kind=ANSWER_VIEW_ARTIFACT_KIND,
        expected_type=AnswerViewModelV2,
    )
    persistence = h.env.resolver.bind_v3(
        h.env.access.model_copy(update={"stage": "persist_delivery"})
    )
    report = persistence.resolve(
        ready.report_snapshot_ref,
        expected_kind=REPORT_SNAPSHOT_ARTIFACT_KIND,
        expected_type=ReportSnapshotV2,
    )
    assert output.verified_snapshot.analysis_input.schema_version == "analysis-input.v3"
    assert len(output.verified_snapshot.analysis_input.evidence.items) == 12
    assert report.verified_analysis_snapshot_ref == output.verified_snapshot_ref
    assert report.analysis_output_ref == output.to_ref()
    assert report.answer_view == answer


def test_incomplete_root_coverage_refuses_before_analysis_in_actual_runtime(monkeypatch):
    h = _source(monkeypatch, windows=(((10, 11),),))
    state = _checkpoint(h)
    macro = _runtime(h, state, monkeypatch)
    terminal = asyncio.run(macro.run())
    assert terminal.lifecycle == "refused"
    assert terminal.next_action.reason_code == "EVIDENCE_BOUNDED_DELTA_UNAVAILABLE"
    assert terminal.execution_loop_evidence_input_ref == state.execution_loop_evidence_input_ref
    assert terminal.execution_batch_refs == state.execution_batch_refs
    assert terminal.budget_state == state.budget_state
    assert terminal.analysis_input_ref is None and terminal.analysis_output_ref is None
    assert terminal.answer_view_ref is None and terminal.report_snapshot_ref is None
    assert macro.writes == [] and macro.verifier.call_count == 0
    assert len(h.tool.calls) == 1


@pytest.mark.parametrize(
    "interrupt,error",
    [("cancelled", FiveLayerCancellationRequested), ("expired", FiveLayerScopeExpired)],
)
def test_handoff_runtime_control_stops_after_evidence_phase_start_without_results(
    monkeypatch, interrupt, error
):
    h = _source(monkeypatch)
    state = _checkpoint(h)
    macro = _runtime(h, state, monkeypatch, interrupt=interrupt)
    with pytest.raises(error):
        asyncio.run(macro.run())
    assert macro.observed == ["execution_ready"]
    assert state.lifecycle == "execution_ready" and state.analysis_input_ref is None
    assert macro.writes == [] and macro.verifier.call_count == 0
    assert len(h.tool.calls) == 2
