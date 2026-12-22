"""Legal V4 reducer transitions through real bounded artifacts, never live API/model data."""

import asyncio

import pytest

from app.application.execution.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
)
from app.application.orchestration.governed_analytics_five_layer_nodes_v4 import (
    GovernedAnalyticsAnalysisNodeV4,
    GovernedAnalyticsDeliveryNodeV4,
    GovernedAnalyticsEvidenceNodeV4,
)
from app.application.execution.execution_control_context import ExecutionControlContextV2
from app.application.delivery.governed_sales_delivery import GovernedSalesDeliveryCoordinator
from app.application.orchestration.governed_sales_artifact_codecs import (
    ANALYSIS_OUTPUT_ARTIFACT_KIND,
    ANSWER_VIEW_ARTIFACT_KIND,
)
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_input_v3 import AnalysisInputV3
from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.delivery_v1 import DeliveryRequestV1
from app.domain.agent_run.execution_loop_evidence import ExecutionLoopEvidenceInputV1
from app.domain.agent_run.state_v4 import (
    AgentRunStatePatchV4,
    AgentRunStateV4,
    apply_state_patch_v4,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.snapshot_v2 import ReportSnapshotV2
from app.tests.test_execution_loop_evidence_pipeline_v3 import _reseal_first_batch, _source
from app.tests.test_governed_sales_analysis import _coordinator


def _ref(name, schema):
    return VersionedArtifactRefV1(
        artifact_id=name,
        artifact_schema_version=schema,
        revision=1,
        artifact_hash=canonical_sha256(name),
    )


def _checkpoint(h, *, handoff=True, batch_refs=None, macro="root"):
    execution = h.env.artifacts
    manifest = h.evidence.resolve(
        h.ref,
        expected_kind="execution-loop-evidence-input.v1",
        expected_type=ExecutionLoopEvidenceInputV1,
    )
    if macro == "root":
        source, plan, control = h.env.h.root_input, h.env.h.root_plan, h.env.h.root_control
    else:
        node = manifest.child_bindings[0].node_bindings[0]
        source = execution.resolve(
            node.execution_input_ref,
            expected_kind="governed-analytics-execution-input.v2",
            expected_type=GovernedAnalyticsExecutionInputV2,
        )
        control = execution.resolve(
            node.control_context_ref,
            expected_kind="execution-control-context.v2",
            expected_type=ExecutionControlContextV2,
        )
        plan = control.plan
    plan_ref = execution.put("execution-plan.v1", plan)
    input_ref = execution.put("governed-analytics-execution-input.v2", source)
    control_ref = execution.put("execution-control-context.v2", control)
    now = h.env.h.clock()
    budget = dict(
        max_calls=h.outcome.receipt.anchor.execution_budget.max_calls,
        used_calls=0,
        max_elapsed_ms=h.outcome.receipt.anchor.execution_budget.max_elapsed_ms,
        elapsed_ms=0,
    )
    state = AgentRunStateV4(
        state_id="state:loop-node",
        agent_run_id=manifest.request_ref.agent_run_id,
        revision=1,
        lifecycle="created",
        request_ref=manifest.request_ref,
        query_envelope_ref=source.query_envelope_ref,
        runtime_lineage_ref=source.runtime_lineage,
        budget_state=budget,
        next_action=dict(action="route_request", reason_code="FIXTURE_CREATED"),
        reason_codes=("FIXTURE_CREATED",),
        created_at=now,
        updated_at=now,
    )

    def apply(owner, lifecycle, action, **values):
        nonlocal state
        patch = AgentRunStatePatchV4(
            agent_run_id=state.agent_run_id,
            expected_revision=state.revision,
            source_node=owner,
            idempotency_key=f"fixture:{state.revision}",
            lifecycle=lifecycle,
            next_action=dict(action=action, reason_code=f"FIXTURE_{lifecycle.upper()}"),
            append_reason_codes=(f"FIXTURE_{lifecycle.upper()}",),
            updated_at=now,
            **values,
        )
        state = apply_state_patch_v4(state, patch)

    apply("query_routing", "routing", "route_request")
    apply(
        "query_routing",
        "route_ready",
        "execute_plan",
        context_packet_ref=_ref(manifest.request_ref.context_packet_id, "context-packet.v1"),
        route_plan_ref=source.route_plan_ref,
        scope_grant_ref=source.scope_grant.to_execution_ref(),
        analysis_directive_decision_ref=_ref(
            "fixture:directive-decision", "analysis-directive-decision.v2"
        ),
        analysis_directive_ref=source.analysis_directive.to_ref(),
    )
    apply(
        "execution",
        "executing",
        "execute_plan",
        execution_plan_ref=plan_ref,
        execution_input_ref=input_ref,
        execution_control_context_ref=control_ref,
    )
    used = h.outcome.receipt.budget.execution
    apply(
        "execution",
        "execution_ready",
        "process_evidence",
        append_execution_batch_refs=tuple(child.batch_ref for child in manifest.child_bindings)
        if batch_refs is None
        else batch_refs,
        budget_state={**budget, "used_calls": used.total_calls, "elapsed_ms": used.elapsed_ms},
        **({"execution_loop_evidence_input_ref": h.ref} if handoff else {}),
    )
    return state


def _evidence_node():
    return GovernedAnalyticsEvidenceNodeV4(
        analysis_budget=AnalysisBudget(
            max_claims=64, max_comparison_cells=128, max_output_tokens=2048, max_duration_ms=5000
        )
    )


async def _advance(h, node, state):
    artifacts = h.env.resolver.bind_v3(h.env.access.model_copy(update={"stage": node.node_id}))
    patch = await node.run(state, artifacts, cancellation=ExecutionCancellation())
    return apply_state_patch_v4(state, patch)


def test_handoff_resolves_all_original_batches_through_real_state_reducer(monkeypatch):
    h = _source(monkeypatch)
    state = _checkpoint(h)
    original_root_refs = (
        state.execution_plan_ref,
        state.execution_input_ref,
        state.execution_control_context_ref,
    )

    async def run():
        processing = await _advance(h, _evidence_node(), state)
        assert processing.lifecycle == "evidence_processing"
        return await _advance(h, _evidence_node(), processing)

    ready = asyncio.run(run())
    assert ready.lifecycle == "evidence_ready"
    assert ready.evidence_bundle_ref.artifact_schema_version == "governed-evidence-bundle.v3"
    assert ready.citation_catalog_ref.artifact_schema_version == "evidence-citation-catalog.v3"
    assert ready.analysis_input_ref.artifact_schema_version == "analysis-input.v3"
    assert (
        ready.execution_plan_ref,
        ready.execution_input_ref,
        ready.execution_control_context_ref,
    ) == original_root_refs
    analysis = h.env.resolver.bind_v3(h.env.access.model_copy(update={"stage": "analysis"}))
    value = analysis.resolve(
        ready.analysis_input_ref, expected_kind="analysis-input.v3", expected_type=AnalysisInputV3
    )
    assert len(value.evidence.items) == 12 and len(value.evidence.execution_batches) == 2
    assert ready.control_state.execution_round == state.control_state.execution_round
    assert ready.control_state.bounded_replans_used == 0


@pytest.mark.parametrize(
    "windows,handoff",
    [
        ((((1, 7),), ((7, 13),)), True),
        ((((1, 7), (7, 13)),), True),
        ((((1, 13),),), False),
    ],
)
def test_handoff_reuses_one_verified_snapshot_in_original_analysis_delivery(
    monkeypatch, windows, handoff
):
    h = _source(monkeypatch, windows=windows)
    state = _checkpoint(h, handoff=handoff, macro="root" if handoff else "child")
    coordinator, verifier = _coordinator()
    analysis = GovernedAnalyticsAnalysisNodeV4(
        coordinator=coordinator, monthly_summary_enabled=True
    )
    delivery = GovernedAnalyticsDeliveryNodeV4(
        coordinator=GovernedSalesDeliveryCoordinator(compose_chat=True),
        delivery_request_factory=lambda current: DeliveryRequestV1(
            delivery_request_id="delivery:loop-node",
            request_ref=current.request_ref,
            surface="chat",
            format="view_model",
            detail_level="standard",
            locale="zh-CN",
            timezone="Asia/Shanghai",
            requested_at=current.updated_at,
        ),
    )

    async def run():
        current = state
        for node in (_evidence_node(), _evidence_node(), analysis, analysis, delivery, delivery):
            current = await _advance(h, node, current)
        return current

    ready = asyncio.run(run())
    assert ready.lifecycle in {"delivery_ready", "delivery_ready_degraded"}
    bound = h.env.resolver.bind_v3(h.env.access.model_copy(update={"stage": "delivery"}))
    output = bound.resolve(
        ready.analysis_output_ref,
        expected_kind=ANALYSIS_OUTPUT_ARTIFACT_KIND,
        expected_type=AnalysisOutputEnvelopeV2,
    )
    answer = bound.resolve(
        ready.answer_view_ref,
        expected_kind=ANSWER_VIEW_ARTIFACT_KIND,
        expected_type=AnswerViewModelV2,
    )
    persistence = h.env.resolver.bind_v3(
        h.env.access.model_copy(update={"stage": "persist_delivery"})
    )
    report = persistence.resolve(
        ready.report_snapshot_ref,
        expected_kind="report-snapshot.v2",
        expected_type=ReportSnapshotV2,
    )
    assert output.verified_snapshot.analysis_input.schema_version == (
        "analysis-input.v3" if handoff else "analysis-input.v2"
    )
    assert report.verified_analysis_snapshot_ref == output.verified_snapshot_ref
    assert answer.delivery_plan_ref == report.answer_view.delivery_plan_ref
    assert report.analysis_output_ref == output.to_ref()
    assert len(output.verified_snapshot.analysis_input.evidence.items) == 12
    assert verifier.call_count == 1
    assert len(h.tool.calls) == sum(len(step) for step in windows)


def test_missing_root_months_exit_with_typed_terminal_and_no_analysis(monkeypatch):
    h = _source(monkeypatch, windows=(((10, 11),),))
    state = _checkpoint(h)

    async def run():
        state1 = await _advance(h, _evidence_node(), state)
        return await _advance(h, _evidence_node(), state1)

    terminal = asyncio.run(run())
    assert terminal.lifecycle == "refused"
    assert terminal.next_action.reason_code == "EVIDENCE_BOUNDED_DELTA_UNAVAILABLE"
    assert terminal.analysis_input_ref is None and terminal.analysis_output_ref is None
    assert terminal.execution_loop_evidence_input_ref == h.ref
    assert terminal.execution_batch_refs == state.execution_batch_refs


@pytest.mark.parametrize("mutation", ["missing", "reordered", "wrong_root"])
def test_mismatched_handoff_state_sources_are_rejected_before_pipeline(monkeypatch, mutation):
    h = _source(monkeypatch)
    refs = tuple(child.batch_ref for child in h.manifest.child_bindings)
    state = _checkpoint(
        h,
        batch_refs=refs[:1]
        if mutation == "missing"
        else refs[::-1]
        if mutation == "reordered"
        else refs,
        macro="child" if mutation == "wrong_root" else "root",
    )

    async def run():
        processing = await _advance(h, _evidence_node(), state)
        return await _advance(h, _evidence_node(), processing)

    with pytest.raises(ValueError, match="handoff"):
        asyncio.run(run())


def test_unknown_watermark_remains_rejected_at_the_node_boundary(monkeypatch):
    h = _source(monkeypatch, windows=(((10, 11),),))
    _reseal_first_batch(h, freshness=dict(status="unknown", reason_code="FIXTURE_UNKNOWN"))
    state = _checkpoint(h)

    async def run():
        processing = await _advance(h, _evidence_node(), state)
        return await _advance(h, _evidence_node(), processing)

    with pytest.raises(ValueError, match="watermark"):
        asyncio.run(run())


def test_without_handoff_keeps_original_single_batch_v2_path(monkeypatch):
    h = _source(monkeypatch, windows=(((1, 13),),))
    state = _checkpoint(h, handoff=False, macro="child")

    async def run():
        processing = await _advance(h, _evidence_node(), state)
        return await _advance(h, _evidence_node(), processing)

    ready = asyncio.run(run())
    assert ready.evidence_bundle_ref.artifact_schema_version == "governed-evidence-bundle.v2"
    assert ready.citation_catalog_ref.artifact_schema_version == "evidence-citation-catalog.v2"
    assert ready.analysis_input_ref.artifact_schema_version == "analysis-input.v2"
    assert ready.execution_loop_evidence_input_ref is None
