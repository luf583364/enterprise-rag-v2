from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.domain.agent_run.artifact_schema_versions import (
    EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION,
    GOVERNED_MONTHLY_SALES_EXECUTION_INPUT_V1_SCHEMA_VERSION,
)
from app.domain.agent_run.analysis_input_v2 import ANALYSIS_INPUT_V2_SCHEMA_VERSION
from app.domain.agent_run.analysis_output_v2 import ANALYSIS_OUTPUT_ENVELOPE_V2
from app.domain.agent_run.answer_view_model_v2 import ANSWER_VIEW_MODEL_V2
from app.domain.agent_run.delivery_v2 import DELIVERY_PLAN_V2
from app.domain.agent_run.delivery_effects_v3 import (
    DELIVERY_EMISSION_V1_SCHEMA_VERSION,
    PERSISTED_DELIVERY_RECEIPT_V1_SCHEMA_VERSION,
)
from app.domain.agent_run.evidence_v2 import (
    BOUNDED_EVIDENCE_DELTA_V2_SCHEMA_VERSION,
    EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION,
    GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
)
from app.domain.agent_run.execution_result import (
    ArtifactRef,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
)
from app.domain.agent_run.execution_result_v2 import (
    EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
)
from app.domain.agent_run.state import ExecutionBudgetState
from app.domain.agent_run.state_v2 import (
    AgentRunControlStateV2,
    AgentRunNextActionV2,
    AgentRunStatePatchV2,
    AgentRunStateV2,
    apply_state_patch_v2,
)
from app.domain.agent_run.state_v3 import (
    AGENT_RUN_STATE_PATCH_V3_SCHEMA_VERSION,
    AGENT_RUN_STATE_V3_SCHEMA_VERSION,
    CONTEXT_PACKET_V1_SCHEMA_VERSION,
    EXECUTION_PLAN_V1_SCHEMA_VERSION,
    AgentRunStatePatchV3,
    AgentRunStateV3,
    apply_state_patch_v3,
)
from app.domain.agent_run.versioned_refs import (
    SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION,
    RuntimeLineageRefV1,
    VersionedArtifactRefV1,
)
from app.domain.query_routing.analysis_directive_v2 import (
    ANALYSIS_DIRECTIVE_DECISION_V2_SCHEMA_VERSION,
    ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION,
)
from app.domain.query_routing.pending_state import PENDING_ROUTE_STATE_SCHEMA_VERSION
from app.domain.query_routing.query_envelope import QUERY_ENVELOPE_SCHEMA_VERSION
from app.domain.query_routing.route_plan import ROUTE_PLAN_SCHEMA_VERSION
from app.domain.reporting.snapshot_v2 import REPORT_SNAPSHOT_V2_SCHEMA_VERSION

NOW = datetime(2026, 8, 21, 12, 0, tzinfo=UTC)


def _ref(
    artifact_id: str,
    schema: str,
    *,
    revision: int = 1,
    seed: str = "a",
) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema,
        revision=revision,
        artifact_hash=seed * 64,
    )


def _request() -> RequestRef:
    return RequestRef(
        request_id="request-v3",
        trace_id="request-v3",
        agent_run_id="run-v3",
        actor_id="actor-v3",
        workspace="business",
        query_envelope_hash="1" * 64,
        context_packet_id="context-v3",
        context_packet_revision=1,
    )


def _grant() -> ScopeGrantRef:
    return ScopeGrantRef(
        grant_id="grant-v3",
        grant_version="v3",
        grant_hash="2" * 64,
        scope_outcome="full",
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(hours=1),
    )


def _runtime() -> RuntimeLineageRefV1:
    return RuntimeLineageRefV1.build(
        release_id="release-v3",
        runtime_data_profile_refs=(
            _ref(
                "profile-v3",
                SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION,
                seed="3",
            ),
        ),
        capability_registry_version="capability-registry.v3",
        source_binding_versions=("source-binding.v3",),
        policy_snapshot_version="policy-snapshot.v3",
    )


def _budget(*, used_calls: int = 0, elapsed_ms: int = 0) -> ExecutionBudgetState:
    return ExecutionBudgetState(
        max_calls=3,
        used_calls=used_calls,
        max_elapsed_ms=10_000,
        elapsed_ms=elapsed_ms,
    )


def _next(action: str, reason: str) -> AgentRunNextActionV2:
    return AgentRunNextActionV2(action=action, reason_code=reason)


def _route_refs() -> dict[str, object]:
    return {
        "context_packet_ref": _ref(
            "context-v3",
            CONTEXT_PACKET_V1_SCHEMA_VERSION,
            seed="4",
        ),
        "route_plan_ref": _ref("route-v3", ROUTE_PLAN_SCHEMA_VERSION, seed="5"),
        "analysis_directive_decision_ref": _ref(
            "directive-decision-v3",
            ANALYSIS_DIRECTIVE_DECISION_V2_SCHEMA_VERSION,
            seed="6",
        ),
        "analysis_directive_ref": _ref(
            "directive-v3",
            ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION,
            seed="7",
        ),
        "scope_grant_ref": _grant(),
    }


def _execution_refs(*, revision: int = 1) -> dict[str, object]:
    return {
        "execution_plan_ref": _ref(
            "execution-plan-v3",
            EXECUTION_PLAN_V1_SCHEMA_VERSION,
            revision=revision,
            seed="8" if revision == 1 else "d",
        ),
        "execution_input_ref": _ref(
            "execution-input-v3",
            GOVERNED_MONTHLY_SALES_EXECUTION_INPUT_V1_SCHEMA_VERSION,
            revision=revision,
            seed="2" if revision == 1 else "3",
        ),
        "execution_control_context_ref": _ref(
            "execution-control-v3",
            EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION,
            revision=revision,
            seed="4" if revision == 1 else "5",
        ),
    }


def _state(**updates: object) -> AgentRunStateV3:
    values: dict[str, object] = {
        "state_id": "state-v3",
        "agent_run_id": "run-v3",
        "revision": 1,
        "lifecycle": "created",
        "request_ref": _request(),
        "query_envelope_ref": _ref(
            "query-v3",
            QUERY_ENVELOPE_SCHEMA_VERSION,
            seed="1",
        ),
        "runtime_lineage_ref": _runtime(),
        "budget_state": _budget(),
        "next_action": _next("route_request", "RUN_CREATED"),
        "reason_codes": ("RUN_CREATED",),
        "created_at": NOW,
        "updated_at": NOW,
    }
    values.update(updates)
    return AgentRunStateV3(**values)


def _evidence_processing_state() -> AgentRunStateV3:
    return _state(
        lifecycle="evidence_processing",
        **_route_refs(),
        **_execution_refs(),
        execution_batch_refs=(
            _ref(
                "execution-batch-v3-r1",
                EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
                seed="9",
            ),
        ),
        next_action=_next("process_evidence", "EVIDENCE_PROCESSING"),
        reason_codes=("EVIDENCE_PROCESSING",),
    )


def _v2_delta_state() -> AgentRunStateV2:
    artifact = lambda artifact_id, seed: ArtifactRef(  # noqa: E731
        artifact_id=artifact_id,
        revision=1,
        artifact_hash=seed * 64,
    )
    return AgentRunStateV2(
        state_id="state-v2-parity",
        agent_run_id="run-v2-parity",
        revision=8,
        parent_revision_ref=ArtifactRef(
            artifact_id="state-v2-parity",
            revision=7,
            artifact_hash="d" * 64,
        ),
        lifecycle="delta_required",
        request_ref=RequestRef(
            request_id="request-v2-parity",
            trace_id="request-v2-parity",
            agent_run_id="run-v2-parity",
            actor_id="actor-v2-parity",
            workspace="business",
            query_envelope_hash="1" * 64,
            context_packet_id="context-v2-parity",
            context_packet_revision=1,
        ),
        query_envelope_ref=artifact("query-v2-parity", "1"),
        context_packet_ref=artifact("context-v2-parity", "2"),
        route_plan_ref=artifact("route-v2-parity", "3"),
        execution_plan_ref=artifact("execution-plan-v2-parity", "4"),
        scope_grant_ref=_grant(),
        runtime_ref=RuntimeRef(
            release_id="release-v2-parity",
            runtime_data_profile_id="profile-v2-parity",
            runtime_data_profile_version="profile.v2",
            capability_registry_version="capability.v2",
            source_binding_version="source.v2",
            policy_snapshot_version="policy.v2",
        ),
        execution_batch_refs=(artifact("batch-v2-parity", "5"),),
        evidence_bundle_ref=artifact("evidence-v2-parity", "6"),
        delta_requirement_ref=artifact("delta-v2-parity", "7"),
        budget_state=_budget(),
        next_action=_next("request_bounded_delta", "DELTA_REQUIRED"),
        reason_codes=("DELTA_REQUIRED",),
        created_at=NOW,
        updated_at=NOW,
    )


def _v3_delta_state() -> AgentRunStateV3:
    return _state(
        revision=8,
        parent_revision_ref=_ref(
            "state-v3",
            AGENT_RUN_STATE_V3_SCHEMA_VERSION,
            revision=7,
            seed="d",
        ),
        lifecycle="delta_required",
        **_route_refs(),
        **_execution_refs(),
        execution_batch_refs=(
            _ref(
                "execution-batch-v3-r1",
                EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
                seed="9",
            ),
        ),
        evidence_bundle_ref=_ref(
            "evidence-v3",
            GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
            seed="a",
        ),
        citation_catalog_ref=_ref(
            "catalog-v3",
            EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION,
            seed="b",
        ),
        delta_requirement_ref=_ref(
            "delta-v3",
            BOUNDED_EVIDENCE_DELTA_V2_SCHEMA_VERSION,
            seed="c",
        ),
        next_action=_next("request_bounded_delta", "DELTA_REQUIRED"),
        reason_codes=("DELTA_REQUIRED",),
        updated_at=NOW,
    )


def test_v3_is_schema_explicit_and_does_not_accept_v2_or_legacy_refs() -> None:
    state = _state()

    assert state.schema_version == AGENT_RUN_STATE_V3_SCHEMA_VERSION
    assert state.to_ref().artifact_schema_version == AGENT_RUN_STATE_V3_SCHEMA_VERSION
    assert "runtime_ref" not in AgentRunStateV3.model_fields
    assert AgentRunStatePatchV3.model_fields["schema_version"].default == (
        AGENT_RUN_STATE_PATCH_V3_SCHEMA_VERSION
    )
    with pytest.raises(ValidationError):
        AgentRunStateV2.model_validate(state.model_dump(mode="json"))
    with pytest.raises(ValidationError):
        AgentRunStateV3.model_validate(
            {
                **state.model_dump(mode="json"),
                "query_envelope_ref": ArtifactRef(
                    artifact_id="query-v3",
                    revision=1,
                    artifact_hash="1" * 64,
                ).model_dump(mode="json"),
            }
        )
    with pytest.raises(ValidationError, match="QueryEnvelope ref requires artifact schema"):
        _state(
            query_envelope_ref=_ref(
                "query-v3",
                "query-envelope.v999",
                seed="1",
            )
        )


def test_route_patch_is_revision_bound_idempotent_and_keeps_sidecar_typed() -> None:
    created = _state()
    routing_patch = AgentRunStatePatchV3(
        agent_run_id=created.agent_run_id,
        expected_revision=created.revision,
        source_node="query_routing",
        idempotency_key="route-start-v3",
        lifecycle="routing",
        next_action=_next("route_request", "ROUTING_STARTED"),
        append_reason_codes=("ROUTING_STARTED",),
        updated_at=NOW + timedelta(seconds=1),
    )
    routing = apply_state_patch_v3(created, routing_patch)
    route_ready_patch = AgentRunStatePatchV3(
        agent_run_id=routing.agent_run_id,
        expected_revision=routing.revision,
        source_node="query_routing",
        idempotency_key="route-ready-v3",
        lifecycle="route_ready",
        **_route_refs(),
        next_action=_next("execute_plan", "ROUTE_READY"),
        append_reason_codes=("ROUTE_READY",),
        updated_at=NOW + timedelta(seconds=2),
    )

    route_ready = apply_state_patch_v3(routing, route_ready_patch)

    assert route_ready.revision == 3
    assert route_ready.parent_revision_ref == routing.to_ref()
    assert route_ready.analysis_directive_ref is not None
    assert route_ready.analysis_directive_ref.artifact_schema_version == (
        ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION
    )
    assert apply_state_patch_v3(route_ready, route_ready_patch) is route_ready
    conflicting = route_ready_patch.model_copy(
        update={"append_reason_codes": ("DIFFERENT_ROUTE_RESULT",)}
    )
    with pytest.raises(ValueError, match="idempotency key reused"):
        apply_state_patch_v3(route_ready, conflicting)
    stale = route_ready_patch.model_copy(update={"idempotency_key": "stale-route-v3"})
    with pytest.raises(ValueError, match="stale state patch revision"):
        apply_state_patch_v3(route_ready, stale)


def test_post_route_requires_both_v2_directive_sidecar_refs() -> None:
    values = _route_refs()
    values.pop("analysis_directive_ref")
    with pytest.raises(ValidationError, match="Directive refs"):
        _state(
            lifecycle="route_ready",
            **values,
            next_action=_next("execute_plan", "ROUTE_READY"),
            reason_codes=("ROUTE_READY",),
        )
    with pytest.raises(ValidationError, match="Analysis Directive requires"):
        _state(
            analysis_directive_ref=_ref(
                "directive-v3",
                ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION,
                seed="7",
            )
        )


def test_node_ownership_blocks_cross_layer_sidecar_and_citation_writes() -> None:
    state = _state()
    with pytest.raises(ValueError, match="analysis does not own patch fields"):
        apply_state_patch_v3(
            state,
            AgentRunStatePatchV3(
                agent_run_id=state.agent_run_id,
                expected_revision=state.revision,
                source_node="analysis",
                idempotency_key="forged-directive-owner",
                analysis_directive_ref=_ref(
                    "directive-v3",
                    ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION,
                    seed="7",
                ),
                updated_at=NOW + timedelta(seconds=1),
            ),
        )
    with pytest.raises(ValueError, match="delivery does not own patch fields"):
        apply_state_patch_v3(
            state,
            AgentRunStatePatchV3(
                agent_run_id=state.agent_run_id,
                expected_revision=state.revision,
                source_node="delivery",
                idempotency_key="forged-citation-owner",
                citation_catalog_ref=_ref(
                    "catalog-v3",
                    EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION,
                    seed="b",
                ),
                updated_at=NOW + timedelta(seconds=1),
            ),
        )


def test_evidence_ready_requires_versioned_bundle_catalog_and_analysis_input() -> None:
    state = _evidence_processing_state()
    patch = AgentRunStatePatchV3(
        agent_run_id=state.agent_run_id,
        expected_revision=state.revision,
        source_node="evidence",
        idempotency_key="evidence-ready-v3",
        lifecycle="evidence_ready_limited",
        evidence_bundle_ref=_ref(
            "evidence-v3",
            GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
            seed="a",
        ),
        citation_catalog_ref=_ref(
            "catalog-v3",
            EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION,
            seed="b",
        ),
        analysis_input_ref=_ref(
            "analysis-input-v3",
            ANALYSIS_INPUT_V2_SCHEMA_VERSION,
            seed="c",
        ),
        next_action=_next("run_analysis_limited", "EVIDENCE_READY_LIMITED"),
        append_reason_codes=("EVIDENCE_READY_LIMITED",),
        updated_at=NOW + timedelta(seconds=1),
    )

    ready = apply_state_patch_v3(state, patch)

    assert ready.evidence_bundle_ref is not None
    assert ready.citation_catalog_ref is not None
    assert ready.analysis_input_ref is not None
    missing_catalog = patch.model_copy(
        update={
            "idempotency_key": "evidence-missing-catalog",
            "citation_catalog_ref": None,
        }
    )
    with pytest.raises(ValidationError, match="Citation Catalog"):
        apply_state_patch_v3(state, missing_catalog)
    with pytest.raises(ValidationError, match="Evidence Citation Catalog ref requires"):
        AgentRunStatePatchV3(
            **{
                **patch.model_dump(exclude={"schema_version", "citation_catalog_ref"}),
                "citation_catalog_ref": _ref(
                    "catalog-v3",
                    "evidence-citation-catalog.v1",
                    seed="b",
                ),
            }
        )


def test_bounded_delta_advances_plan_then_bundle_and_catalog_once() -> None:
    processing = _evidence_processing_state()
    delta_patch = AgentRunStatePatchV3(
        agent_run_id=processing.agent_run_id,
        expected_revision=processing.revision,
        source_node="evidence",
        idempotency_key="delta-required-v3",
        lifecycle="delta_required",
        evidence_bundle_ref=_ref(
            "evidence-v3",
            GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
            seed="a",
        ),
        citation_catalog_ref=_ref(
            "catalog-v3",
            EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION,
            seed="b",
        ),
        delta_requirement_ref=_ref(
            "delta-v3",
            BOUNDED_EVIDENCE_DELTA_V2_SCHEMA_VERSION,
            seed="c",
        ),
        next_action=_next("request_bounded_delta", "DELTA_REQUIRED"),
        append_reason_codes=("DELTA_REQUIRED",),
        updated_at=NOW + timedelta(seconds=1),
    )
    delta = apply_state_patch_v3(processing, delta_patch)
    resumed = apply_state_patch_v3(
        delta,
        AgentRunStatePatchV3(
            agent_run_id=delta.agent_run_id,
            expected_revision=delta.revision,
            source_node="execution",
            idempotency_key="delta-resume-v3",
            lifecycle="executing",
            **_execution_refs(revision=2),
            control_state=AgentRunControlStateV2(
                execution_round=2,
                superstep=0,
                bounded_replans_used=1,
                applied_patch_refs=delta.control_state.applied_patch_refs,
            ),
            next_action=_next("execute_plan", "DELTA_EXECUTING"),
            append_reason_codes=("DELTA_EXECUTING",),
            updated_at=NOW + timedelta(seconds=2),
        ),
    )
    execution_ready = apply_state_patch_v3(
        resumed,
        AgentRunStatePatchV3(
            agent_run_id=resumed.agent_run_id,
            expected_revision=resumed.revision,
            source_node="execution",
            idempotency_key="delta-batch-v3",
            lifecycle="execution_ready",
            append_execution_batch_refs=(
                _ref(
                    "execution-batch-v3-r2",
                    EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
                    seed="e",
                ),
            ),
            budget_state=_budget(used_calls=2, elapsed_ms=100),
            next_action=_next("process_evidence", "DELTA_EXECUTION_READY"),
            append_reason_codes=("DELTA_EXECUTION_READY",),
            updated_at=NOW + timedelta(seconds=3),
        ),
    )
    second_processing = apply_state_patch_v3(
        execution_ready,
        AgentRunStatePatchV3(
            agent_run_id=execution_ready.agent_run_id,
            expected_revision=execution_ready.revision,
            source_node="evidence",
            idempotency_key="delta-evidence-processing-v3",
            lifecycle="evidence_processing",
            next_action=_next("process_evidence", "DELTA_EVIDENCE_PROCESSING"),
            append_reason_codes=("DELTA_EVIDENCE_PROCESSING",),
            updated_at=NOW + timedelta(seconds=4),
        ),
    )
    ready = apply_state_patch_v3(
        second_processing,
        AgentRunStatePatchV3(
            agent_run_id=second_processing.agent_run_id,
            expected_revision=second_processing.revision,
            source_node="evidence",
            idempotency_key="delta-evidence-ready-v3",
            lifecycle="evidence_ready_limited",
            evidence_bundle_ref=_ref(
                "evidence-v3",
                GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
                revision=2,
                seed="f",
            ),
            citation_catalog_ref=_ref(
                "catalog-v3",
                EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION,
                revision=2,
                seed="1",
            ),
            analysis_input_ref=_ref(
                "analysis-input-v3",
                ANALYSIS_INPUT_V2_SCHEMA_VERSION,
                seed="2",
            ),
            next_action=_next("run_analysis_limited", "DELTA_EVIDENCE_READY"),
            append_reason_codes=("DELTA_EVIDENCE_READY",),
            updated_at=NOW + timedelta(seconds=5),
        ),
    )

    assert ready.control_state.execution_round == 2
    assert ready.control_state.bounded_replans_used == 1
    assert ready.evidence_bundle_ref is not None
    assert ready.evidence_bundle_ref.revision == 2
    assert ready.citation_catalog_ref is not None
    assert ready.citation_catalog_ref.revision == 2
    with pytest.raises(ValueError, match="advance together"):
        apply_state_patch_v3(
            second_processing,
            AgentRunStatePatchV3(
                agent_run_id=second_processing.agent_run_id,
                expected_revision=second_processing.revision,
                source_node="evidence",
                idempotency_key="delta-catalog-not-advanced",
                lifecycle="evidence_ready_limited",
                evidence_bundle_ref=_ref(
                    "evidence-v3",
                    GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
                    revision=2,
                    seed="f",
                ),
                citation_catalog_ref=second_processing.citation_catalog_ref,
                analysis_input_ref=_ref(
                    "analysis-input-v3",
                    ANALYSIS_INPUT_V2_SCHEMA_VERSION,
                    seed="2",
                ),
                next_action=_next("run_analysis_limited", "DELTA_EVIDENCE_READY"),
                updated_at=NOW + timedelta(seconds=5),
            ),
        )
    with pytest.raises(ValueError, match="budget is already exhausted"):
        apply_state_patch_v3(
            ready.model_copy(
                update={
                    "lifecycle": "analyzing",
                    "next_action": _next("run_analysis_limited", "ANALYZING_LIMITED"),
                }
            ),
            AgentRunStatePatchV3(
                agent_run_id=ready.agent_run_id,
                expected_revision=ready.revision,
                source_node="analysis",
                idempotency_key="second-delta-v3",
                lifecycle="delta_required",
                delta_requirement_ref=ready.delta_requirement_ref,
                next_action=_next("request_bounded_delta", "SECOND_DELTA"),
                updated_at=NOW + timedelta(seconds=6),
            ),
        )


def test_bounded_delta_resume_guard_has_v2_v3_behavioral_parity() -> None:
    v2_state = _v2_delta_state()
    v3_state = _v3_delta_state()
    v2_patch = AgentRunStatePatchV2(
        agent_run_id=v2_state.agent_run_id,
        expected_revision=v2_state.revision,
        source_node="execution",
        idempotency_key="delta-parity-v2",
        lifecycle="executing",
        control_state=AgentRunControlStateV2(
            execution_round=2,
            bounded_replans_used=1,
            applied_patch_refs=v2_state.control_state.applied_patch_refs,
        ),
        next_action=_next("execute_plan", "DELTA_EXECUTING"),
        append_reason_codes=("DELTA_EXECUTING",),
        updated_at=NOW + timedelta(seconds=1),
    )
    v3_patch = AgentRunStatePatchV3(
        agent_run_id=v3_state.agent_run_id,
        expected_revision=v3_state.revision,
        source_node="execution",
        idempotency_key="delta-parity-v3",
        lifecycle="executing",
        control_state=AgentRunControlStateV2(
            execution_round=2,
            bounded_replans_used=1,
            applied_patch_refs=v3_state.control_state.applied_patch_refs,
        ),
        next_action=_next("execute_plan", "DELTA_EXECUTING"),
        append_reason_codes=("DELTA_EXECUTING",),
        updated_at=NOW + timedelta(seconds=1),
    )

    with pytest.raises(ValueError) as v2_error:
        apply_state_patch_v2(v2_state, v2_patch)
    with pytest.raises(ValueError) as v3_error:
        apply_state_patch_v3(v3_state, v3_patch)

    assert str(v2_error.value) == "Delta Execution requires a new ExecutionPlan revision"
    assert str(v3_error.value) == str(v2_error.value)


def test_budget_cannot_expand_and_artifact_schema_cannot_change_on_revision() -> None:
    state = _evidence_processing_state()
    with pytest.raises(ValueError, match="cannot increase max_calls"):
        apply_state_patch_v3(
            state,
            AgentRunStatePatchV3(
                agent_run_id=state.agent_run_id,
                expected_revision=state.revision,
                source_node="execution",
                idempotency_key="budget-expanded-v3",
                budget_state=ExecutionBudgetState(
                    max_calls=4,
                    used_calls=0,
                    max_elapsed_ms=10_000,
                    elapsed_ms=0,
                ),
                updated_at=NOW + timedelta(seconds=1),
            ),
        )
    with pytest.raises(ValidationError, match="ExecutionPlan ref requires"):
        AgentRunStatePatchV3(
            agent_run_id=state.agent_run_id,
            expected_revision=state.revision,
            source_node="execution",
            idempotency_key="wrong-plan-schema-v3",
            execution_plan_ref=_ref(
                "execution-plan-v3",
                "execution-plan.v2",
                revision=2,
                seed="d",
            ),
            updated_at=NOW + timedelta(seconds=1),
        )


def test_execution_stage_requires_owned_versioned_input_and_control_refs() -> None:
    route_ready = _state(
        lifecycle="route_ready",
        **_route_refs(),
        next_action=_next("execute_plan", "ROUTE_READY"),
        reason_codes=("ROUTE_READY",),
    )
    with pytest.raises(ValidationError, match="Execution input and control context refs"):
        _state(
            lifecycle="executing",
            **_route_refs(),
            execution_plan_ref=_execution_refs()["execution_plan_ref"],
            next_action=_next("execute_plan", "EXECUTING"),
            reason_codes=("EXECUTING",),
        )

    executing = apply_state_patch_v3(
        route_ready,
        AgentRunStatePatchV3(
            agent_run_id=route_ready.agent_run_id,
            expected_revision=route_ready.revision,
            source_node="execution",
            idempotency_key="execution-artifacts-v3",
            lifecycle="executing",
            **_execution_refs(),
            next_action=_next("execute_plan", "EXECUTING"),
            append_reason_codes=("EXECUTING",),
            updated_at=NOW + timedelta(seconds=1),
        ),
    )
    assert executing.execution_input_ref == _execution_refs()["execution_input_ref"]
    assert (
        executing.execution_control_context_ref
        == _execution_refs()["execution_control_context_ref"]
    )

    with pytest.raises(ValidationError, match="Execution input ref requires"):
        AgentRunStatePatchV3(
            agent_run_id=route_ready.agent_run_id,
            expected_revision=route_ready.revision,
            source_node="execution",
            idempotency_key="wrong-execution-input-schema-v3",
            execution_input_ref=_ref(
                "execution-input-v3",
                "governed-monthly-sales-execution-input.v2",
                seed="2",
            ),
            updated_at=NOW + timedelta(seconds=1),
        )
    with pytest.raises(ValidationError, match="Execution control context ref requires"):
        AgentRunStatePatchV3(
            agent_run_id=route_ready.agent_run_id,
            expected_revision=route_ready.revision,
            source_node="execution",
            idempotency_key="wrong-control-schema-v3",
            execution_control_context_ref=_ref(
                "execution-control-v3",
                "execution-control-context.v3",
                seed="4",
            ),
            updated_at=NOW + timedelta(seconds=1),
        )
    with pytest.raises(ValueError, match="query_routing does not own"):
        apply_state_patch_v3(
            route_ready,
            AgentRunStatePatchV3(
                agent_run_id=route_ready.agent_run_id,
                expected_revision=route_ready.revision,
                source_node="query_routing",
                idempotency_key="routing-cannot-write-execution-input-v3",
                execution_input_ref=_execution_refs()["execution_input_ref"],
                updated_at=NOW + timedelta(seconds=1),
            ),
        )


def test_delta_requires_execution_plan_input_and_control_to_advance_together() -> None:
    processing = _evidence_processing_state()
    delta = apply_state_patch_v3(
        processing,
        AgentRunStatePatchV3(
            agent_run_id=processing.agent_run_id,
            expected_revision=processing.revision,
            source_node="evidence",
            idempotency_key="delta-artifact-sync-required-v3",
            lifecycle="delta_required",
            evidence_bundle_ref=_ref(
                "evidence-v3",
                GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
                seed="a",
            ),
            citation_catalog_ref=_ref(
                "catalog-v3",
                EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION,
                seed="b",
            ),
            delta_requirement_ref=_ref(
                "delta-v3",
                BOUNDED_EVIDENCE_DELTA_V2_SCHEMA_VERSION,
                seed="c",
            ),
            next_action=_next("request_bounded_delta", "DELTA_REQUIRED"),
            append_reason_codes=("DELTA_REQUIRED",),
            updated_at=NOW + timedelta(seconds=1),
        ),
    )

    incomplete = _execution_refs(revision=2)
    incomplete.pop("execution_control_context_ref")
    with pytest.raises(ValueError, match="new input and control context revisions"):
        apply_state_patch_v3(
            delta,
            AgentRunStatePatchV3(
                agent_run_id=delta.agent_run_id,
                expected_revision=delta.revision,
                source_node="execution",
                idempotency_key="delta-artifact-sync-missing-v3",
                lifecycle="executing",
                **incomplete,
                control_state=AgentRunControlStateV2(
                    execution_round=2,
                    bounded_replans_used=1,
                    applied_patch_refs=delta.control_state.applied_patch_refs,
                ),
                next_action=_next("execute_plan", "DELTA_EXECUTING"),
                updated_at=NOW + timedelta(seconds=2),
            ),
        )


def test_report_snapshot_is_delivery_owned_required_and_immutable() -> None:
    state = _state(
        lifecycle="delivery_ready",
        **_route_refs(),
        **_execution_refs(),
        execution_batch_refs=(
            _ref(
                "execution-batch-v3-r1",
                EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
                seed="9",
            ),
        ),
        evidence_bundle_ref=_ref(
            "evidence-v3",
            GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
            seed="a",
        ),
        citation_catalog_ref=_ref(
            "catalog-v3",
            EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION,
            seed="b",
        ),
        analysis_input_ref=_ref(
            "analysis-input-v3",
            ANALYSIS_INPUT_V2_SCHEMA_VERSION,
            seed="c",
        ),
        analysis_output_ref=_ref(
            "analysis-output-v3",
            ANALYSIS_OUTPUT_ENVELOPE_V2,
            seed="d",
        ),
        delivery_plan_ref=_ref("delivery-plan-v3", DELIVERY_PLAN_V2, seed="e"),
        answer_view_ref=_ref("answer-view-v3", ANSWER_VIEW_MODEL_V2, seed="f"),
        report_snapshot_ref=_ref(
            "report-snapshot-v3",
            REPORT_SNAPSHOT_V2_SCHEMA_VERSION,
            seed="1",
        ),
        next_action=_next("persist_delivery", "DELIVERY_READY"),
        reason_codes=("DELIVERY_READY",),
    )
    missing = state.model_dump(mode="json", exclude={"report_snapshot_ref"})
    with pytest.raises(ValidationError, match="Report Snapshot refs"):
        AgentRunStateV3.model_validate(missing)

    with pytest.raises(ValidationError, match="Report Snapshot ref requires"):
        AgentRunStatePatchV3(
            agent_run_id=state.agent_run_id,
            expected_revision=state.revision,
            source_node="delivery",
            idempotency_key="wrong-report-schema-v3",
            report_snapshot_ref=_ref(
                "report-snapshot-v3",
                "report-snapshot.v1",
                seed="1",
            ),
            updated_at=NOW + timedelta(seconds=1),
        )
    with pytest.raises(ValueError, match="analysis does not own"):
        apply_state_patch_v3(
            _state(),
            AgentRunStatePatchV3(
                agent_run_id="run-v3",
                expected_revision=1,
                source_node="analysis",
                idempotency_key="analysis-cannot-write-report-v3",
                report_snapshot_ref=_ref(
                    "report-snapshot-v3",
                    REPORT_SNAPSHOT_V2_SCHEMA_VERSION,
                    seed="1",
                ),
                updated_at=NOW + timedelta(seconds=1),
            ),
        )
    with pytest.raises(ValueError, match="Report Snapshot ref cannot be overwritten"):
        apply_state_patch_v3(
            state,
            AgentRunStatePatchV3(
                agent_run_id=state.agent_run_id,
                expected_revision=state.revision,
                source_node="delivery",
                idempotency_key="report-cannot-be-overwritten-v3",
                report_snapshot_ref=_ref(
                    "report-snapshot-v3",
                    REPORT_SNAPSHOT_V2_SCHEMA_VERSION,
                    revision=2,
                    seed="2",
                ),
                updated_at=NOW + timedelta(seconds=1),
            ),
        )


def test_later_stage_schema_refs_are_exact() -> None:
    state = _state(
        lifecycle="delivery_ready",
        **_route_refs(),
        **_execution_refs(),
        execution_batch_refs=(
            _ref(
                "execution-batch-v3-r1",
                EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
                seed="9",
            ),
        ),
        evidence_bundle_ref=_ref(
            "evidence-v3",
            GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
            seed="a",
        ),
        citation_catalog_ref=_ref(
            "catalog-v3",
            EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION,
            seed="b",
        ),
        analysis_input_ref=_ref(
            "analysis-input-v3",
            ANALYSIS_INPUT_V2_SCHEMA_VERSION,
            seed="c",
        ),
        analysis_output_ref=_ref(
            "analysis-output-v3",
            ANALYSIS_OUTPUT_ENVELOPE_V2,
            seed="d",
        ),
        delivery_plan_ref=_ref("delivery-plan-v3", DELIVERY_PLAN_V2, seed="e"),
        answer_view_ref=_ref("answer-view-v3", ANSWER_VIEW_MODEL_V2, seed="f"),
        report_snapshot_ref=_ref(
            "report-snapshot-v3",
            REPORT_SNAPSHOT_V2_SCHEMA_VERSION,
            seed="1",
        ),
        next_action=_next("persist_delivery", "DELIVERY_READY"),
        reason_codes=("DELIVERY_READY",),
    )

    assert state.analysis_output_ref is not None
    assert state.analysis_output_ref.artifact_schema_version == ANALYSIS_OUTPUT_ENVELOPE_V2
    assert state.delivery_plan_ref is not None
    assert state.delivery_plan_ref.artifact_schema_version == DELIVERY_PLAN_V2
    assert state.answer_view_ref is not None
    assert state.answer_view_ref.artifact_schema_version == ANSWER_VIEW_MODEL_V2
    with pytest.raises(ValidationError, match="Answer View ref requires"):
        AgentRunStateV3.model_validate(
            {
                **state.model_dump(mode="json"),
                "answer_view_ref": _ref(
                    "answer-view-v3",
                    "answer-view-model.v1",
                    seed="f",
                ).model_dump(mode="json"),
            }
        )


def test_delivery_effect_refs_use_exact_published_schemas() -> None:
    state = _state()
    persisted_ref = _ref(
        "persisted-delivery-v3",
        PERSISTED_DELIVERY_RECEIPT_V1_SCHEMA_VERSION,
        seed="2",
    )
    emission_ref = _ref(
        "delivery-emission-v3",
        DELIVERY_EMISSION_V1_SCHEMA_VERSION,
        seed="3",
    )

    persisted_patch = AgentRunStatePatchV3(
        agent_run_id=state.agent_run_id,
        expected_revision=state.revision,
        source_node="persist_delivery",
        idempotency_key="persisted-effect-schema-v3",
        persisted_delivery_ref=persisted_ref,
        updated_at=NOW + timedelta(seconds=1),
    )
    emission_patch = AgentRunStatePatchV3(
        agent_run_id=state.agent_run_id,
        expected_revision=state.revision,
        source_node="emit_delivery",
        idempotency_key="emission-effect-schema-v3",
        emission_ref=emission_ref,
        updated_at=NOW + timedelta(seconds=1),
    )

    assert persisted_patch.persisted_delivery_ref == persisted_ref
    assert emission_patch.emission_ref == emission_ref
    for field, wrong_schema, expected_error in (
        (
            "persisted_delivery_ref",
            "persisted-delivery.v1",
            "persisted Delivery receipt ref requires",
        ),
        ("emission_ref", "delivery-emission.v2", "Delivery emission ref requires"),
    ):
        with pytest.raises(ValidationError, match=expected_error):
            AgentRunStateV3.model_validate(
                {
                    **state.model_dump(mode="json"),
                    field: _ref(f"wrong:{field}", wrong_schema, seed="4").model_dump(mode="json"),
                }
            )

    with pytest.raises(ValidationError, match="persisted Delivery receipt ref requires"):
        AgentRunStatePatchV3(
            agent_run_id=state.agent_run_id,
            expected_revision=state.revision,
            source_node="persist_delivery",
            idempotency_key="wrong-persisted-effect-schema-v3",
            persisted_delivery_ref=_ref(
                "persisted-delivery-v3",
                "persisted-delivery.v1",
                seed="2",
            ),
            updated_at=NOW + timedelta(seconds=1),
        )
    with pytest.raises(ValidationError, match="Delivery emission ref requires"):
        AgentRunStatePatchV3(
            agent_run_id=state.agent_run_id,
            expected_revision=state.revision,
            source_node="emit_delivery",
            idempotency_key="wrong-emission-effect-schema-v3",
            emission_ref=_ref(
                "delivery-emission-v3",
                "delivery-emission.v2",
                seed="3",
            ),
            updated_at=NOW + timedelta(seconds=1),
        )


def test_pending_route_ref_remains_versioned_and_schema_checked() -> None:
    state = _state(
        lifecycle="clarification_required",
        context_packet_ref=_ref(
            "context-v3",
            CONTEXT_PACKET_V1_SCHEMA_VERSION,
            seed="4",
        ),
        route_plan_ref=_ref("route-v3", ROUTE_PLAN_SCHEMA_VERSION, seed="5"),
        pending_route_state_ref=_ref(
            "pending-v3",
            PENDING_ROUTE_STATE_SCHEMA_VERSION,
            seed="6",
        ),
        next_action=_next("request_clarification", "CLARIFICATION_REQUIRED"),
        reason_codes=("CLARIFICATION_REQUIRED",),
    )

    assert state.pending_route_state_ref is not None
    assert state.pending_route_state_ref.artifact_schema_version == (
        PENDING_ROUTE_STATE_SCHEMA_VERSION
    )
