"""Execution handoff proofs; local fixtures are not model or business acceptance."""

import asyncio
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.application.orchestration.artifact_resolver import ArtifactResolverError
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.orchestration.dynamic_analysis_execution_loop import (
    DynamicAnalysisExecutionLoopV1,
)
from app.application.execution.execution_control_context import ExecutionControlContextV2
from app.application.evidence.execution_loop_evidence import build_execution_loop_evidence_input_v1
from app.application.execution.governed_analytics_execution_v2 import (
    prepare_governed_analysis_step_v1,
    require_governed_analysis_step_v1,
)
from app.application.execution.governed_analytics_tool_v2 import _map_rows_to_payload
from app.application.execution.plan_executor import PlanExecutor
from app.application.execution.synthetic_planning_producer import BuiltinSyntheticSalesProducer
from app.domain.agent_run.execution_loop import (
    ExecutionLoopReceiptV1,
    ExecutionStepProposalV1,
    ExecutionStepReceiptV1,
    SafeToolObservationV1,
)
from app.domain.agent_run.execution_loop_evidence import (
    ExecutionLoopEvidenceInputV1,
    require_manifest_receipt_v1,
    require_same_loop_query_scope_v1,
    require_same_loop_query_spec_v1,
)
from app.domain.agent_run.execution_result import (
    ExecutionMetrics,
    Freshness,
    NodeRef,
    PolicyProof,
    RequirementBinding,
    SourceProvenance,
    TemporalScope,
)
from app.domain.agent_run.execution_result_v2 import (
    ExecutionResultBatchV2,
    ToolResultEnvelopeV2,
    describe_inline_payload_v2,
)
from app.tests.test_dynamic_analysis_execution_loop import _loop, _run, _setup
from app.tests.test_governed_query_candidate_v1 import _candidate


class _LocalKnownMonthlyTool:
    """Typed local rows with an explicit fixture watermark, never a live database."""

    tool_name = BuiltinSyntheticSalesProducer.tool_name
    capability_ref = BuiltinSyntheticSalesProducer.capability_ref

    def __init__(self, env):
        self.env = env
        self.calls = []

    async def execute_v2(self, node, context, typed_input, lineage, cancellation, **options):
        self.calls.append(typed_input)
        clock, source = self.env.h.clock(), typed_input
        provenance = SourceProvenance(
            source_kind="governed_database",
            source_id=source.query_spec.source_id,
            source_version=source.source_binding.binding_version,
            release_id=lineage.release_id,
            snapshot_id=source.data_profile.profile_id,
            connector_id="fixture:known-months",
            connector_version="v1",
            data_profile_id=source.data_profile.profile_id,
            data_profile_version=source.data_profile.profile_version,
            retrieved_at=clock,
        )
        months, month = [], source.query_spec.period_start
        while month < source.query_spec.period_end_exclusive:
            months.append((month, Decimal(month.month)))
            month = (
                date(month.year + 1, 1, 1)
                if month.month == 12
                else date(month.year, month.month + 1, 1)
            )
        call_id = f"fixture:known-call:{len(self.calls)}"
        payload = _map_rows_to_payload(
            source,
            rows=tuple(months),
            data_view_id=call_id,
            source_provenance_hash=provenance.provenance_hash,
        )
        grant = source.scope_grant
        result = ToolResultEnvelopeV2(
            tool_call_id=call_id,
            idempotency_key=f"{options['idempotency_key']}:{node.node_id}:attempt-1",
            request_ref=context.control.binding.request_ref,
            plan_ref=context.control.binding.plan_ref,
            scope_grant_ref=grant.to_execution_ref(),
            runtime_lineage_ref=lineage,
            node_ref=NodeRef(
                node_id=node.node_id,
                attempt=1,
                execution_round=options["execution_round"],
                superstep=options["superstep"],
            ),
            capability_ref=self.capability_ref,
            status="ok",
            requirement_bindings=tuple(
                RequirementBinding(
                    requirement_id=value,
                    evidence_kind="analytics_observation",
                    subject_refs=source.analysis_directive.subject_refs,
                )
                for value in node.requirement_ids
            ),
            policy_proof=PolicyProof(
                grant_id=grant.grant_id,
                grant_version=grant.grant_version,
                grant_hash=grant.grant_hash,
                authorized_capability_id=node.capability_id,
                authorized_source_ids=context.control.binding.authorized_source_ids,
                authorized_entity_refs=context.control.binding.authorized_entity_ids,
                decision="filtered",
                row_policy_refs=tuple(ref.artifact_id for ref in source.row_policy_refs),
                field_policy_refs=tuple(ref.artifact_id for ref in source.field_policy_refs),
                output_classification="confidential",
                policy_snapshot_version=lineage.policy_snapshot_version,
            ),
            provenance=(provenance,),
            entity_refs=context.entity_refs,
            temporal_scope=TemporalScope(
                period_start=payload.observations[0].period_start,
                period_end=payload.observations[-1].period_end,
                timezone=source.timezone,
            ),
            freshness=Freshness(status="known", data_as_of=source.data_profile.data_as_of),
            payload_descriptor=describe_inline_payload_v2(payload),
            payload=payload,
            limitation_codes=("POLICY_FILTER_COUNTS_UNAVAILABLE",),
            execution_metrics=ExecutionMetrics(started_at=clock, completed_at=clock, duration_ms=0),
        )
        self.env.ticks[0] += 1
        return result


def _known_loop(monkeypatch, windows=(((1, 7),), ((7, 13),))):
    env = _setup(monkeypatch)
    env.artifacts.put("governed-analytics-execution-input.v2", env.h.root_input)
    env.artifacts.put("execution-plan.v1", env.h.root_plan)
    tool = _LocalKnownMonthlyTool(env)
    executor = PlanExecutor(
        [], tools_v2=[tool], clock=env.h.clock, monotonic_ms=lambda: env.ticks[0]
    )
    runtime = CurrentOrchestrationRuntime(executor, clock=env.h.clock)

    class Planner:
        def propose_next(self, request, *, cancellation):
            env.budget.reserve_model_step()
            selected = windows[request.step_index - 1] if request.step_index <= len(windows) else ()
            return ExecutionStepProposalV1(
                artifact_id=f"fixture:proposal:{request.step_index}",
                step_index=request.step_index,
                action="execute" if selected else "finish",
                observation_refs=tuple(value.to_ref() for value in request.observations),
                queries=tuple(
                    _candidate(
                        env.h.root_input,
                        candidate_id=f"fixture:query:{request.step_index}:{index}",
                        period_start=date(2025, start, 1),
                        period_end_exclusive=date(2026, 1, 1) if end == 13 else date(2025, end, 1),
                    )
                    for index, (start, end) in enumerate(selected)
                ),
            )

    loop = DynamicAnalysisExecutionLoopV1(
        anchor=env.h.anchor,
        artifacts=env.artifacts,
        planner=Planner(),
        budget=env.budget,
        runtime=runtime,
        authorize=lambda: None,
        compile_step=lambda proposal: prepare_governed_analysis_step_v1(
            proposal,
            root_input=env.h.root_input,
            anchor=env.h.anchor,
            catalog=env.catalog,
            closure=env.closure,
            now=env.h.clock(),
        ),
        validate_step=lambda prepared, proposal: require_governed_analysis_step_v1(
            prepared,
            proposal,
            anchor=env.h.anchor,
        ),
        observe=lambda result, step_index: SafeToolObservationV1(
            artifact_id=f"fixture:observation:{result.tool_call_id}",
            step_index=step_index,
            result_ref=result.to_ref(),
            status=result.status,
            data_origin="governed_business",
        ),
        catalog_entry_refs=(env.h.root_input.query_spec.query_catalog_ref,),
    )
    outcome = asyncio.run(loop.run(cancellation=env.h.cancellation))
    assert outcome.receipt.stop_reason == "completed", tuple(
        result.error
        for step in outcome.receipt.steps
        for result in env.artifacts.resolve(
            step.batch_ref,
            expected_kind="execution-result-batch.v2",
            expected_type=ExecutionResultBatchV2,
        ).results
    )
    return SimpleNamespace(env=env, outcome=outcome, tool=tool)


def _manifest(h, **updates):
    values = dict(
        outcome=h.outcome,
        anchor=h.env.h.anchor,
        root_input=h.env.h.root_input,
        artifacts=h.env.artifacts,
        artifact_id="fixture:handoff",
        checked_at=h.env.h.clock(),
    )
    return build_execution_loop_evidence_input_v1(**(values | updates))


def test_two_real_child_batches_retain_all_original_sources_and_root(monkeypatch):
    h = _known_loop(monkeypatch)
    manifest = _manifest(h)
    assert len(manifest.child_bindings) == 2
    assert manifest.execution_input_ref == h.env.h.root_input.to_ref()
    assert manifest.root_query_spec_ref == h.env.h.root_input.query_spec.to_ref()
    assert manifest.plan_ref == h.env.h.anchor.root_plan_ref
    assert all(child.plan_ref != manifest.plan_ref for child in manifest.child_bindings)
    assert manifest.to_ref().artifact_schema_version == "execution-loop-evidence-input.v1"
    assert ExecutionLoopEvidenceInputV1.model_validate_json(manifest.model_dump_json()) == manifest
    require_manifest_receipt_v1(manifest, h.outcome.receipt)
    assert len(h.tool.calls) == h.outcome.receipt.budget.execution.total_calls == 2


def test_composite_step_keeps_every_nodes_input_spec_and_control(monkeypatch):
    h = _known_loop(monkeypatch, windows=(((1, 7), (7, 13)),))
    manifest = _manifest(h)
    assert len(manifest.child_bindings) == 1
    child = manifest.child_bindings[0]
    assert len(child.node_bindings) == 2
    assert tuple(value.execution_input_ref for value in child.node_bindings) == tuple(
        source.to_ref() for source in h.tool.calls
    )
    assert tuple(value.query_spec_ref for value in child.node_bindings) == tuple(
        source.query_spec.to_ref() for source in h.tool.calls
    )


def test_narrow_october_source_does_not_rewrite_original_annual_goal(monkeypatch):
    h = _known_loop(monkeypatch, windows=(((10, 11),),))
    original = h.env.h.root_input.model_dump_json()
    manifest = _manifest(h)
    assert h.env.h.root_input.model_dump_json() == original
    assert h.env.h.root_input.query_spec.period_start == date(2025, 1, 1)
    assert h.env.h.root_input.query_spec.period_end_exclusive == date(2026, 1, 1)
    assert manifest.execution_input_ref == h.env.h.root_input.to_ref()
    assert h.tool.calls[0].query_spec.period_start == date(2025, 10, 1)
    assert manifest.root_query_spec_ref != h.tool.calls[0].query_spec.to_ref()


def test_manifest_requires_original_root_query_spec_ref_with_exact_schema(monkeypatch):
    h = _known_loop(monkeypatch, windows=(((10, 11),),))
    manifest = _manifest(h)
    without_root = manifest.model_dump(exclude={"root_query_spec_ref"})
    with pytest.raises(ValueError, match="root_query_spec_ref"):
        ExecutionLoopEvidenceInputV1.model_validate(without_root)
    with pytest.raises(ValueError, match="schema"):
        ExecutionLoopEvidenceInputV1.model_validate(
            manifest.model_dump()
            | {
                "root_query_spec_ref": manifest.execution_input_ref.model_dump(),
            }
        )


@pytest.mark.parametrize(
    "schema",
    [
        "execution-plan.v1",
        "execution-result-batch.v2",
        "execution-step-receipt.v1",
        "governed-analytics-execution-input.v2",
        "execution-control-context.v2",
    ],
)
def test_missing_original_step_artifact_is_rejected(monkeypatch, schema):
    h = _known_loop(monkeypatch, windows=(((10, 11),),))
    refs = tuple(
        ref for ref in h.outcome.step_artifacts[0] if ref.artifact_schema_version != schema
    )
    with pytest.raises(ValueError):
        _manifest(h, outcome=replace(h.outcome, step_artifacts=(refs,)))


def test_omitted_or_reordered_successful_steps_are_rejected(monkeypatch):
    h = _known_loop(monkeypatch)
    for groups in (h.outcome.step_artifacts[:1], tuple(reversed(h.outcome.step_artifacts))):
        with pytest.raises(ValueError):
            _manifest(h, outcome=replace(h.outcome, step_artifacts=groups))


def test_sealed_artifact_hash_tampering_is_rejected_by_real_resolver(monkeypatch):
    h = _known_loop(monkeypatch, windows=(((10, 11),),))
    refs = tuple(
        ref.model_copy(update={"artifact_hash": "f" * 64})
        if ref.artifact_schema_version == "governed-analytics-execution-input.v2"
        else ref
        for ref in h.outcome.step_artifacts[0]
    )
    with pytest.raises(ArtifactResolverError):
        _manifest(h, outcome=replace(h.outcome, step_artifacts=(refs,)))


@pytest.mark.parametrize(
    "reason",
    [
        "cancelled",
        "authorization_revoked",
        "budget_exhausted",
        "tool_failed",
        "no_progress",
        "planner_unavailable",
        "clarification_required",
        "invalid_proposal",
    ],
)
def test_noncompleted_loop_cannot_deliver_partial_sources(monkeypatch, reason):
    h = _known_loop(monkeypatch, windows=(((10, 11),),))
    receipt = ExecutionLoopReceiptV1.model_validate(
        h.outcome.receipt.model_dump()
        | {
            "artifact_id": f"fixture:terminal:{reason}",
            "stop_reason": reason,
        }
    )
    ref = h.env.artifacts.put("execution-loop-receipt.v1", receipt)
    with pytest.raises(ValueError, match="completed"):
        _manifest(h, outcome=replace(h.outcome, receipt=receipt, receipt_ref=ref))


@pytest.mark.parametrize("boundary", ["deadline", "expiry", "before_grant", "naive"])
def test_handoff_time_cannot_outlive_its_original_authority(monkeypatch, boundary):
    h = _known_loop(monkeypatch, windows=(((10, 11),),))
    checked_at = {
        "deadline": h.env.h.anchor.deadline_at,
        "expiry": h.env.h.root_input.scope_grant.expires_at,
        "before_grant": h.env.h.root_input.scope_grant.issued_at - timedelta(seconds=1),
        "naive": h.env.h.clock().replace(tzinfo=None),
    }[boundary]
    with pytest.raises(ValueError, match="authorization"):
        _manifest(h, checked_at=checked_at)


@pytest.mark.parametrize("binding", ["request", "grant", "runtime"])
def test_execution_reader_remains_bound_to_original_request_scope_and_runtime(monkeypatch, binding):
    h = _known_loop(monkeypatch, windows=(((10, 11),),))
    access = h.env.access
    updates = {
        "request": {
            "request_ref": access.request_ref.model_copy(
                update={"agent_run_id": "fixture:another-run"}
            )
        },
        "grant": {
            "scope_grant_ref": access.scope_grant_ref.model_copy(update={"grant_hash": "b" * 64})
        },
        "runtime": {
            "runtime_lineage_ref": access.runtime_lineage_ref.model_copy(
                update={"release_id": "fixture:other-release"}
            )
        },
    }[binding]
    with pytest.raises((ArtifactResolverError, ValueError)):
        _manifest(h, artifacts=h.env.resolver.bind_v3(access.model_copy(update=updates)))


def test_evidence_cannot_read_original_execution_control(monkeypatch):
    h = _known_loop(monkeypatch, windows=(((10, 11),),))
    ref = _manifest(h).child_bindings[0].node_bindings[0].control_context_ref
    evidence = h.env.resolver.bind_v3(h.env.access.model_copy(update={"stage": "evidence"}))
    with pytest.raises(ArtifactResolverError):
        evidence.resolve(
            ref,
            expected_kind="execution-control-context.v2",
            expected_type=ExecutionControlContextV2,
        )


def test_b1_completed_reuse_keeps_one_physical_source_without_inventing_calls(monkeypatch):
    h = _known_loop(monkeypatch, windows=(((10, 11),),))
    first = h.outcome.receipt.steps[0]
    budget = first.budget.model_copy(update={"model_steps_used": 2})
    reused = ExecutionStepReceiptV1.model_validate(
        first.model_dump()
        | {
            "artifact_id": "fixture:reused-step",
            "step_index": 2,
            "status": "reused",
            "reused_step_index": 1,
            "budget": budget.model_dump(),
        }
    )
    h.env.artifacts.put("execution-step-receipt.v1", reused)
    receipt = ExecutionLoopReceiptV1.model_validate(
        h.outcome.receipt.model_dump()
        | {
            "artifact_id": "fixture:b1-completed-reuse",
            "steps": (first.model_dump(), reused.model_dump()),
            "budget": budget.model_dump(),
        }
    )
    ref = h.env.artifacts.put("execution-loop-receipt.v1", receipt)
    manifest = _manifest(h, outcome=replace(h.outcome, receipt=receipt, receipt_ref=ref))
    assert len(manifest.child_bindings) == 1
    assert manifest.child_bindings[0].reused_step_receipt_refs == (reused.to_ref(),)
    assert receipt.budget.execution.total_calls == len(h.tool.calls) == 1


def test_shared_query_scope_helper_preserves_root_window_and_full_directive(monkeypatch):
    h = _known_loop(monkeypatch, windows=(((10, 11),),))
    root, child = h.env.h.root_input, h.tool.calls[0]
    require_same_loop_query_spec_v1(root.query_spec, child.query_spec)
    require_same_loop_query_scope_v1(
        root.query_spec, child.query_spec, directive=root.analysis_directive
    )
    with pytest.raises(ValueError):
        require_same_loop_query_spec_v1(child.query_spec, root.query_spec)
    with pytest.raises(ValueError):
        require_same_loop_query_scope_v1(
            root.query_spec,
            child.query_spec,
            directive=root.analysis_directive.model_copy(
                update={"time_scope": "2025-01-01/2025-06-30"}
            ),
        )


def test_actual_synthetic_loop_cannot_claim_known_business_freshness(monkeypatch):
    env = _setup(monkeypatch)
    loop, _planner = _loop(env)
    outcome = _run(loop, env)
    env.artifacts.put("governed-analytics-execution-input.v2", env.h.root_input)
    env.artifacts.put("execution-plan.v1", env.h.root_plan)
    with pytest.raises(ValueError, match="watermark"):
        build_execution_loop_evidence_input_v1(
            outcome=outcome,
            anchor=env.h.anchor,
            root_input=env.h.root_input,
            artifacts=env.artifacts,
            artifact_id="handoff:synthetic-rejected",
            checked_at=env.h.clock(),
        )
