"""Checkpoint-safe state for the version-closed governed analytics runtime.

V3 preserves the V2 five-layer lifecycle and reducer semantics while replacing
lossy artifact/runtime references with ``VersionedArtifactRefV1`` and
``RuntimeLineageRefV1``. It is a contract only; it does not install another
runtime, resolver, scheduler, or traffic path.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.artifact_schema_versions import (
    EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION,
    GOVERNED_ANALYTICS_EXECUTION_INPUT_V2_SCHEMA_VERSION,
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
from app.domain.agent_run.execution_result import RequestRef, ScopeGrantRef
from app.domain.agent_run.execution_result_v2 import (
    EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
)
from app.domain.agent_run.state import AppliedPatchRef, ExecutionBudgetState
from app.domain.agent_run.state_machine_v2 import (
    AGENT_RUN_ALLOWED_TRANSITIONS_V2 as _ALLOWED_TRANSITIONS,
    AGENT_RUN_TERMINAL_LIFECYCLES_V2 as _TERMINAL_LIFECYCLES,
    assert_agent_run_budget_not_expanded_v2 as _assert_budget_not_expanded,
    assert_agent_run_control_not_rewound_v2 as _assert_control_not_rewound,
    validate_agent_run_action_v2 as _validate_action,
)
from app.domain.agent_run.state_v2 import (
    AgentRunControlStateV2,
    AgentRunLifecycleV2,
    AgentRunNextActionV2,
    AgentRunNodeIdV2,
    SafeRunErrorV2,
    SafeReasonCode,
)
from app.domain.agent_run.versioned_refs import (
    RuntimeLineageRefV1,
    VersionedArtifactRefV1,
)
from app.domain.query_routing.analysis_directive_v2 import (
    ANALYSIS_DIRECTIVE_DECISION_V2_SCHEMA_VERSION,
    ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.pending_state import PENDING_ROUTE_STATE_SCHEMA_VERSION
from app.domain.query_routing.query_envelope import (
    QUERY_ENVELOPE_SCHEMA_VERSION,
    QUERY_ENVELOPE_V3_SCHEMA_VERSION,
    ContractId,
    ContractModel,
    NonEmptyStr,
)
from app.domain.query_routing.route_plan import ROUTE_PLAN_SCHEMA_VERSION
from app.domain.reporting.snapshot_v2 import REPORT_SNAPSHOT_V2_SCHEMA_VERSION

AGENT_RUN_STATE_V3_SCHEMA_VERSION = "agent-run-state.v3"
AGENT_RUN_STATE_PATCH_V3_SCHEMA_VERSION = "agent-run-state-patch.v3"
CONTEXT_PACKET_V1_SCHEMA_VERSION = "context-packet.v1"
EXECUTION_PLAN_V1_SCHEMA_VERSION = "execution-plan.v1"

_LOOP_HANDOFF_FIELD = "execution_loop_evidence_input_ref"
_LOOP_HANDOFF_SCHEMA = "execution-loop-evidence-input.v1"
_LOOP_EVIDENCE_SCHEMAS = (
    "governed-evidence-bundle.v3",
    "evidence-citation-catalog.v3",
    "analysis-input.v3",
)

__all__ = [
    "AGENT_RUN_STATE_PATCH_V3_SCHEMA_VERSION",
    "AGENT_RUN_STATE_V3_SCHEMA_VERSION",
    "CONTEXT_PACKET_V1_SCHEMA_VERSION",
    "EXECUTION_PLAN_V1_SCHEMA_VERSION",
    "AgentRunStatePatchV3",
    "AgentRunStateV3",
    "apply_state_patch_v3",
]


class AgentRunStateV3(ContractModel):
    schema_version: Literal[AGENT_RUN_STATE_V3_SCHEMA_VERSION] = AGENT_RUN_STATE_V3_SCHEMA_VERSION
    state_id: ContractId
    agent_run_id: ContractId
    revision: int = Field(ge=1)
    parent_revision_ref: VersionedArtifactRefV1 | None = None
    lifecycle: AgentRunLifecycleV2
    request_ref: RequestRef
    query_envelope_ref: VersionedArtifactRefV1
    context_packet_ref: VersionedArtifactRefV1 | None = None
    route_plan_ref: VersionedArtifactRefV1 | None = None
    pending_route_state_ref: VersionedArtifactRefV1 | None = None
    analysis_directive_decision_ref: VersionedArtifactRefV1 | None = None
    analysis_directive_ref: VersionedArtifactRefV1 | None = None
    execution_plan_ref: VersionedArtifactRefV1 | None = None
    execution_input_ref: VersionedArtifactRefV1 | None = None
    execution_control_context_ref: VersionedArtifactRefV1 | None = None
    scope_grant_ref: ScopeGrantRef | None = None
    runtime_lineage_ref: RuntimeLineageRefV1
    knowledge_base_snapshot_ref: VersionedArtifactRefV1 | None = None
    execution_batch_refs: tuple[VersionedArtifactRefV1, ...] = Field(
        default_factory=tuple,
        max_length=64,
    )
    evidence_bundle_ref: VersionedArtifactRefV1 | None = None
    citation_catalog_ref: VersionedArtifactRefV1 | None = None
    delta_requirement_ref: VersionedArtifactRefV1 | None = None
    analysis_input_ref: VersionedArtifactRefV1 | None = None
    analysis_output_ref: VersionedArtifactRefV1 | None = None
    delivery_plan_ref: VersionedArtifactRefV1 | None = None
    answer_view_ref: VersionedArtifactRefV1 | None = None
    report_snapshot_ref: VersionedArtifactRefV1 | None = None
    persisted_delivery_ref: VersionedArtifactRefV1 | None = None
    emission_ref: VersionedArtifactRefV1 | None = None
    budget_state: ExecutionBudgetState
    control_state: AgentRunControlStateV2 = Field(default_factory=AgentRunControlStateV2)
    next_action: AgentRunNextActionV2
    reason_codes: tuple[SafeReasonCode, ...] = Field(min_length=1, max_length=128)
    safe_errors: tuple[SafeRunErrorV2, ...] = Field(default_factory=tuple, max_length=32)
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("state timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _state_is_closed(self) -> "AgentRunStateV3":
        if self.agent_run_id != self.request_ref.agent_run_id:
            raise ValueError("state agent_run_id must match request_ref")
        current_ingress = (
            self.schema_version == "agent-run-state.v4"
            and self.query_envelope_ref.artifact_schema_version
            in {QUERY_ENVELOPE_V3_SCHEMA_VERSION, "structured-data-query-envelope.v1"}
        )
        if not current_ingress:
            _require_schema(self.query_envelope_ref, QUERY_ENVELOPE_SCHEMA_VERSION, "QueryEnvelope")
        if self.query_envelope_ref.artifact_hash != self.request_ref.query_envelope_hash:
            raise ValueError("query envelope ref hash must match request_ref")
        if self.context_packet_ref is not None:
            _require_schema(
                self.context_packet_ref,
                CONTEXT_PACKET_V1_SCHEMA_VERSION,
                "ContextPacket",
            )
            if (
                self.context_packet_ref.artifact_id != self.request_ref.context_packet_id
                or self.context_packet_ref.revision != self.request_ref.context_packet_revision
            ):
                raise ValueError("ContextPacket ref id/revision must match request_ref")
        _validate_optional_schema(
            self.route_plan_ref,
            ROUTE_PLAN_SCHEMA_VERSION,
            "RoutePlan",
        )
        _validate_optional_schema(
            self.pending_route_state_ref,
            PENDING_ROUTE_STATE_SCHEMA_VERSION,
            "PendingRouteState",
        )
        _validate_optional_schema(
            self.analysis_directive_decision_ref,
            ANALYSIS_DIRECTIVE_DECISION_V2_SCHEMA_VERSION,
            "Analysis Directive decision",
        )
        _validate_optional_schema(
            self.analysis_directive_ref,
            ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION,
            "Analysis Directive",
        )
        if self.analysis_directive_ref is not None and self.analysis_directive_decision_ref is None:
            raise ValueError("Analysis Directive requires its Routing decision ref")
        _validate_optional_schema(
            self.execution_plan_ref,
            EXECUTION_PLAN_V1_SCHEMA_VERSION,
            "ExecutionPlan",
        )
        execution_input_schema, execution_input_label = _execution_input_contract(
            self.schema_version
        )
        _validate_optional_schema(
            self.execution_input_ref,
            execution_input_schema,
            execution_input_label,
        )
        _validate_optional_schema(
            self.execution_control_context_ref,
            EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION,
            "Execution control context",
        )
        for ref in self.execution_batch_refs:
            _require_schema(
                ref,
                EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
                "ExecutionResultBatch",
            )
        evidence_schema, catalog_schema, input_schema = _evidence_contracts(self)
        _validate_optional_schema(
            self.evidence_bundle_ref,
            evidence_schema,
            "Governed Evidence Bundle",
        )
        _validate_optional_schema(
            self.citation_catalog_ref,
            catalog_schema,
            "Evidence Citation Catalog",
        )
        _validate_optional_schema(
            self.delta_requirement_ref,
            BOUNDED_EVIDENCE_DELTA_V2_SCHEMA_VERSION,
            "bounded Evidence Delta",
        )
        _validate_optional_schema(
            self.analysis_input_ref,
            input_schema,
            "Analysis Input",
        )
        _validate_optional_schema(
            self.analysis_output_ref,
            ANALYSIS_OUTPUT_ENVELOPE_V2,
            "Analysis Output",
        )
        _validate_optional_schema(
            self.delivery_plan_ref,
            DELIVERY_PLAN_V2,
            "Delivery Plan",
        )
        _validate_optional_schema(
            self.answer_view_ref,
            ANSWER_VIEW_MODEL_V2,
            "Answer View",
        )
        _validate_optional_schema(
            self.report_snapshot_ref,
            REPORT_SNAPSHOT_V2_SCHEMA_VERSION,
            "Report Snapshot",
        )
        _validate_optional_schema(
            self.persisted_delivery_ref,
            PERSISTED_DELIVERY_RECEIPT_V1_SCHEMA_VERSION,
            "persisted Delivery receipt",
        )
        _validate_optional_schema(
            self.emission_ref,
            DELIVERY_EMISSION_V1_SCHEMA_VERSION,
            "Delivery emission",
        )
        execution_refs = (
            self.execution_plan_ref,
            self.execution_input_ref,
            self.execution_control_context_ref,
        )
        if any(ref is not None for ref in execution_refs) and not all(
            ref is not None for ref in execution_refs
        ):
            raise ValueError("ExecutionPlan, Execution input and control context refs must coexist")
        if (
            all(ref is not None for ref in execution_refs)
            and len({ref.revision for ref in execution_refs if ref is not None}) != 1
        ):
            raise ValueError(
                "ExecutionPlan, Execution input and control context revisions must match"
            )
        delivery_refs = (
            self.delivery_plan_ref,
            self.answer_view_ref,
            self.report_snapshot_ref,
        )
        if any(ref is not None for ref in delivery_refs) and not all(
            ref is not None for ref in delivery_refs
        ):
            raise ValueError("Delivery Plan, Answer View and Report Snapshot refs must coexist")
        if self.updated_at < self.created_at:
            raise ValueError("updated_at cannot precede created_at")
        if self.knowledge_base_snapshot_ref is not None and self.scope_grant_ref is None:
            raise ValueError("knowledge base snapshot ref requires ScopeGrant ref")
        if (self.revision == 1) != (self.parent_revision_ref is None):
            raise ValueError("only revision 1 may omit parent_revision_ref")
        if self.parent_revision_ref is not None:
            _require_schema(
                self.parent_revision_ref,
                self.schema_version,
                "parent state",
            )
            if (
                self.parent_revision_ref.artifact_id != self.state_id
                or self.parent_revision_ref.revision != self.revision - 1
            ):
                raise ValueError("parent revision must reference the immediately previous state")
        _assert_unique_refs(self.execution_batch_refs, "execution batch")
        _assert_unique(self.reason_codes, "reason codes")
        _assert_unique((item.error_id for item in self.safe_errors), "safe error ids")
        _validate_action(self.lifecycle, self.next_action.action)
        self._validate_required_refs()
        if self.lifecycle == "failed" and not self.safe_errors:
            raise ValueError("failed state requires a safe error")
        if self.lifecycle == "cancelled" and not self.control_state.cancellation_requested:
            raise ValueError("cancelled state requires a cancellation request")
        return self

    def _validate_required_refs(self) -> None:
        if self.lifecycle in {"created", "routing", "refused", "cancelled", "failed"}:
            return
        if self.lifecycle == "clarification_required":
            if self.context_packet_ref is None or self.route_plan_ref is None:
                raise ValueError("clarification state requires ContextPacket and RoutePlan refs")
            return
        if (
            self.context_packet_ref is None
            or self.route_plan_ref is None
            or self.scope_grant_ref is None
            or self.analysis_directive_decision_ref is None
            or self.analysis_directive_ref is None
        ):
            raise ValueError(
                "post-routing state requires ContextPacket, RoutePlan, ScopeGrant and Directive refs"
            )
        if self.lifecycle == "route_ready":
            return
        if (
            self.execution_plan_ref is None
            or self.execution_input_ref is None
            or self.execution_control_context_ref is None
        ):
            raise ValueError(
                "post-planning state requires ExecutionPlan, Execution input and control context refs"
            )
        if self.lifecycle == "executing":
            return
        if not self.execution_batch_refs:
            raise ValueError("post-execution state requires an Execution batch ref")
        if self.lifecycle in {"execution_ready", "evidence_processing"}:
            return
        if self.evidence_bundle_ref is None or self.citation_catalog_ref is None:
            raise ValueError(
                "post-evidence state requires Evidence Bundle and Citation Catalog refs"
            )
        if self.lifecycle == "delta_required":
            if self.delta_requirement_ref is None:
                raise ValueError("Delta state requires a requirement ref")
            return
        if self.analysis_input_ref is None:
            raise ValueError("Analysis state requires an Analysis input ref")
        if self.lifecycle in {"evidence_ready", "evidence_ready_limited", "analyzing"}:
            return
        if self.analysis_output_ref is None:
            raise ValueError("post-Analysis state requires an Analysis output ref")
        if self.lifecycle in {"analysis_ready", "analysis_ready_limited", "delivery_planning"}:
            return
        if (
            self.delivery_plan_ref is None
            or self.answer_view_ref is None
            or self.report_snapshot_ref is None
        ):
            raise ValueError(
                "post-Delivery state requires Delivery Plan, Answer View and Report Snapshot refs"
            )
        if self.lifecycle in {"delivery_ready", "delivery_ready_degraded", "persisting"}:
            return
        if self.persisted_delivery_ref is None:
            raise ValueError("post-persist state requires a persisted Delivery ref")
        if self.lifecycle in {"persisted", "emitting"}:
            return
        if self.lifecycle == "completed" and self.emission_ref is None:
            raise ValueError("completed state requires an emission ref")

    @property
    def state_hash(self) -> str:
        return canonical_sha256(self)

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.state_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.state_hash,
        )


class AgentRunStatePatchV3(ContractModel):
    schema_version: Literal[AGENT_RUN_STATE_PATCH_V3_SCHEMA_VERSION] = (
        AGENT_RUN_STATE_PATCH_V3_SCHEMA_VERSION
    )
    agent_run_id: ContractId
    expected_revision: int = Field(ge=1)
    source_node: AgentRunNodeIdV2
    idempotency_key: NonEmptyStr
    lifecycle: AgentRunLifecycleV2 | None = None
    context_packet_ref: VersionedArtifactRefV1 | None = None
    route_plan_ref: VersionedArtifactRefV1 | None = None
    pending_route_state_ref: VersionedArtifactRefV1 | None = None
    analysis_directive_decision_ref: VersionedArtifactRefV1 | None = None
    analysis_directive_ref: VersionedArtifactRefV1 | None = None
    execution_plan_ref: VersionedArtifactRefV1 | None = None
    execution_input_ref: VersionedArtifactRefV1 | None = None
    execution_control_context_ref: VersionedArtifactRefV1 | None = None
    scope_grant_ref: ScopeGrantRef | None = None
    knowledge_base_snapshot_ref: VersionedArtifactRefV1 | None = None
    append_execution_batch_refs: tuple[VersionedArtifactRefV1, ...] = Field(
        default_factory=tuple,
        max_length=64,
    )
    evidence_bundle_ref: VersionedArtifactRefV1 | None = None
    citation_catalog_ref: VersionedArtifactRefV1 | None = None
    delta_requirement_ref: VersionedArtifactRefV1 | None = None
    analysis_input_ref: VersionedArtifactRefV1 | None = None
    analysis_output_ref: VersionedArtifactRefV1 | None = None
    delivery_plan_ref: VersionedArtifactRefV1 | None = None
    answer_view_ref: VersionedArtifactRefV1 | None = None
    report_snapshot_ref: VersionedArtifactRefV1 | None = None
    persisted_delivery_ref: VersionedArtifactRefV1 | None = None
    emission_ref: VersionedArtifactRefV1 | None = None
    budget_state: ExecutionBudgetState | None = None
    control_state: AgentRunControlStateV2 | None = None
    next_action: AgentRunNextActionV2 | None = None
    append_reason_codes: tuple[SafeReasonCode, ...] = Field(default_factory=tuple, max_length=64)
    append_safe_errors: tuple[SafeRunErrorV2, ...] = Field(default_factory=tuple, max_length=32)
    updated_at: datetime

    @field_validator("updated_at")
    @classmethod
    def _updated_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("patch updated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _patch_is_closed(self) -> "AgentRunStatePatchV3":
        changes = tuple(
            getattr(self, field) is not None for field in _scalar_patch_fields(self)
        ) + (
            bool(self.append_execution_batch_refs),
            bool(self.append_reason_codes),
            bool(self.append_safe_errors),
        )
        if not any(changes):
            raise ValueError("state patch must contain at least one change")
        _validate_patch_schemas(self)
        _assert_unique_refs(self.append_execution_batch_refs, "patch execution batch")
        _assert_unique(self.append_reason_codes, "patch reason codes")
        _assert_unique(
            (item.error_id for item in self.append_safe_errors),
            "patch safe error ids",
        )
        return self

    @property
    def patch_hash(self) -> str:
        return canonical_sha256(self)


def apply_state_patch_v3(
    state: AgentRunStateV3,
    patch: AgentRunStatePatchV3,
) -> AgentRunStateV3:
    if patch.agent_run_id != state.agent_run_id:
        raise ValueError("patch agent_run_id mismatch")
    replay = next(
        (
            item
            for item in state.control_state.applied_patch_refs
            if item.idempotency_key == patch.idempotency_key
        ),
        None,
    )
    if replay is not None:
        if replay.patch_hash != patch.patch_hash:
            raise ValueError("idempotency key reused with different patch")
        return state
    if patch.expected_revision != state.revision:
        raise ValueError("stale state patch revision")
    if not _patch_has_semantic_change(state, patch):
        raise ValueError("state patch has no semantic change")
    _assert_node_owns_patch(patch)
    if patch.updated_at < state.updated_at:
        raise ValueError("patch updated_at cannot move backwards")
    if state.lifecycle in _TERMINAL_LIFECYCLES:
        raise ValueError("terminal state cannot be patched")
    if patch.lifecycle is not None and patch.lifecycle not in _ALLOWED_TRANSITIONS[state.lifecycle]:
        raise ValueError("illegal lifecycle transition")
    if patch.budget_state is not None:
        _assert_budget_not_expanded(state.budget_state, patch.budget_state)
    if patch.control_state is not None:
        _assert_control_not_rewound(state.control_state, patch.control_state)
    _assert_bounded_delta_transition(state, patch)
    _assert_immutable_ref(
        _loop_handoff_ref(state), _loop_handoff_ref(patch), "Execution loop Evidence input"
    )
    for field, label in (
        ("route_plan_ref", "route plan"),
        ("context_packet_ref", "context packet"),
        ("pending_route_state_ref", "pending route state"),
        ("analysis_directive_decision_ref", "Analysis Directive decision"),
        ("analysis_directive_ref", "Analysis Directive"),
        ("scope_grant_ref", "scope grant"),
        ("knowledge_base_snapshot_ref", "knowledge base snapshot"),
        ("delta_requirement_ref", "delta requirement"),
        ("analysis_input_ref", "analysis input"),
        ("analysis_output_ref", "analysis output"),
        ("delivery_plan_ref", "delivery plan"),
        ("answer_view_ref", "answer view"),
        ("report_snapshot_ref", "Report Snapshot"),
        ("persisted_delivery_ref", "persisted delivery"),
        ("emission_ref", "emission"),
    ):
        _assert_immutable_ref(getattr(state, field), getattr(patch, field), label)
    _assert_versioned_ref(
        state.execution_plan_ref,
        patch.execution_plan_ref,
        "execution plan",
    )
    _assert_versioned_ref(
        state.execution_input_ref,
        patch.execution_input_ref,
        "Execution input",
    )
    _assert_versioned_ref(
        state.execution_control_context_ref,
        patch.execution_control_context_ref,
        "Execution control context",
    )
    _assert_versioned_ref(
        state.evidence_bundle_ref,
        patch.evidence_bundle_ref,
        "evidence bundle",
    )
    _assert_versioned_ref(
        state.citation_catalog_ref,
        patch.citation_catalog_ref,
        "citation catalog",
    )

    batches = (*state.execution_batch_refs, *patch.append_execution_batch_refs)
    _assert_unique_refs(batches, "execution batch")
    errors = (*state.safe_errors, *patch.append_safe_errors)
    _assert_unique((item.error_id for item in errors), "safe error ids")
    reasons = tuple(dict.fromkeys((*state.reason_codes, *patch.append_reason_codes)))
    next_revision = state.revision + 1
    control = patch.control_state or state.control_state
    control = control.model_copy(
        update={
            "applied_patch_refs": (
                *control.applied_patch_refs,
                AppliedPatchRef(
                    idempotency_key=patch.idempotency_key,
                    patch_hash=patch.patch_hash,
                    applied_revision=next_revision,
                ),
            )
        }
    )
    update: dict[str, object] = {
        "revision": next_revision,
        "parent_revision_ref": state.to_ref(),
        "execution_batch_refs": batches,
        "control_state": control,
        "reason_codes": reasons,
        "safe_errors": errors,
        "updated_at": patch.updated_at,
    }
    for field in _scalar_patch_fields(patch):
        value = getattr(patch, field)
        if value is not None:
            update[field] = value
    return type(state).model_validate({**state.model_dump(), **update})


_SCALAR_PATCH_FIELDS = (
    "lifecycle",
    "route_plan_ref",
    "context_packet_ref",
    "pending_route_state_ref",
    "analysis_directive_decision_ref",
    "analysis_directive_ref",
    "execution_plan_ref",
    "execution_input_ref",
    "execution_control_context_ref",
    "scope_grant_ref",
    "knowledge_base_snapshot_ref",
    "evidence_bundle_ref",
    "citation_catalog_ref",
    "delta_requirement_ref",
    "analysis_input_ref",
    "analysis_output_ref",
    "delivery_plan_ref",
    "answer_view_ref",
    "report_snapshot_ref",
    "persisted_delivery_ref",
    "emission_ref",
    "budget_state",
    "control_state",
    "next_action",
)


def _validate_patch_schemas(patch: AgentRunStatePatchV3) -> None:
    execution_input_schema, execution_input_label = _execution_input_contract(patch.schema_version)
    evidence_schema, catalog_schema, input_schema = _evidence_contracts(patch)
    expected = (
        (patch.context_packet_ref, CONTEXT_PACKET_V1_SCHEMA_VERSION, "ContextPacket"),
        (patch.route_plan_ref, ROUTE_PLAN_SCHEMA_VERSION, "RoutePlan"),
        (patch.pending_route_state_ref, PENDING_ROUTE_STATE_SCHEMA_VERSION, "PendingRouteState"),
        (
            patch.analysis_directive_decision_ref,
            ANALYSIS_DIRECTIVE_DECISION_V2_SCHEMA_VERSION,
            "Analysis Directive decision",
        ),
        (patch.analysis_directive_ref, ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION, "Analysis Directive"),
        (patch.execution_plan_ref, EXECUTION_PLAN_V1_SCHEMA_VERSION, "ExecutionPlan"),
        (
            patch.execution_input_ref,
            execution_input_schema,
            execution_input_label,
        ),
        (
            patch.execution_control_context_ref,
            EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION,
            "Execution control context",
        ),
        (
            patch.evidence_bundle_ref,
            evidence_schema,
            "Governed Evidence Bundle",
        ),
        (
            patch.citation_catalog_ref,
            catalog_schema,
            "Evidence Citation Catalog",
        ),
        (
            patch.delta_requirement_ref,
            BOUNDED_EVIDENCE_DELTA_V2_SCHEMA_VERSION,
            "bounded Evidence Delta",
        ),
        (patch.analysis_input_ref, input_schema, "Analysis Input"),
        (patch.analysis_output_ref, ANALYSIS_OUTPUT_ENVELOPE_V2, "Analysis Output"),
        (patch.delivery_plan_ref, DELIVERY_PLAN_V2, "Delivery Plan"),
        (patch.answer_view_ref, ANSWER_VIEW_MODEL_V2, "Answer View"),
        (patch.report_snapshot_ref, REPORT_SNAPSHOT_V2_SCHEMA_VERSION, "Report Snapshot"),
        (
            patch.persisted_delivery_ref,
            PERSISTED_DELIVERY_RECEIPT_V1_SCHEMA_VERSION,
            "persisted Delivery receipt",
        ),
        (patch.emission_ref, DELIVERY_EMISSION_V1_SCHEMA_VERSION, "Delivery emission"),
    )
    for ref, schema, label in expected:
        _validate_optional_schema(ref, schema, label)
    for ref in patch.append_execution_batch_refs:
        _require_schema(
            ref,
            EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
            "ExecutionResultBatch",
        )


def _execution_input_contract(state_or_patch_schema: str) -> tuple[str, str]:
    if state_or_patch_schema in {
        AGENT_RUN_STATE_V3_SCHEMA_VERSION,
        AGENT_RUN_STATE_PATCH_V3_SCHEMA_VERSION,
    }:
        return (
            GOVERNED_MONTHLY_SALES_EXECUTION_INPUT_V1_SCHEMA_VERSION,
            "governed monthly sales Execution input",
        )
    if state_or_patch_schema in {"agent-run-state.v4", "agent-run-state-patch.v4"}:
        return (
            GOVERNED_ANALYTICS_EXECUTION_INPUT_V2_SCHEMA_VERSION,
            "governed analytics Execution input V2",
        )
    raise ValueError("unsupported AgentRun state schema")


def _assert_bounded_delta_transition(
    state: AgentRunStateV3,
    patch: AgentRunStatePatchV3,
) -> None:
    proposed_control = patch.control_state or state.control_state
    handoff = _loop_handoff_ref(state)
    proposed_handoff = _loop_handoff_ref(patch)
    if proposed_handoff is not None and handoff is None:
        if (
            state.schema_version != "agent-run-state.v4"
            or state.lifecycle != "executing"
            or patch.lifecycle != "execution_ready"
            or not (state.execution_batch_refs or patch.append_execution_batch_refs)
        ):
            raise ValueError("Execution loop handoff requires completed V4 Execution and batches")
    if handoff is not None or proposed_handoff is not None:
        if (
            state.delta_requirement_ref is not None
            or patch.delta_requirement_ref is not None
            or state.lifecycle == "delta_required"
            or patch.lifecycle == "delta_required"
            or proposed_control.execution_round != state.control_state.execution_round
            or proposed_control.bounded_replans_used != state.control_state.bounded_replans_used
        ):
            raise ValueError("Execution loop handoff does not permit bounded Delta recovery")
    entering_delta = patch.lifecycle == "delta_required"
    resuming_execution = state.lifecycle == "delta_required" and patch.lifecycle == "executing"
    execution_round_advanced = (
        proposed_control.execution_round > state.control_state.execution_round
    )
    if entering_delta:
        if state.control_state.bounded_replans_used >= 1:
            raise ValueError("bounded delta budget is already exhausted")
        if state.delta_requirement_ref is None and patch.delta_requirement_ref is None:
            raise ValueError("Delta transition requires a requirement ref")
    if (
        state.delta_requirement_ref is None
        and patch.delta_requirement_ref is not None
        and not entering_delta
    ):
        raise ValueError("Delta requirement may be created only when entering Delta")
    if execution_round_advanced and not resuming_execution:
        raise ValueError("execution_round may advance only when Delta resumes Execution")
    if proposed_control.bounded_replans_used > state.control_state.bounded_replans_used:
        if not resuming_execution:
            raise ValueError("bounded replan may advance only when Delta resumes Execution")
        if proposed_control.bounded_replans_used != state.control_state.bounded_replans_used + 1:
            raise ValueError("bounded replan count must advance exactly once")
        if proposed_control.execution_round != state.control_state.execution_round + 1:
            raise ValueError("Delta Execution must advance exactly one execution round")
    elif resuming_execution:
        raise ValueError("Delta Execution must consume the bounded replan")
    if resuming_execution and (
        patch.execution_plan_ref is None or patch.execution_plan_ref == state.execution_plan_ref
    ):
        raise ValueError("Delta Execution requires a new ExecutionPlan revision")
    if resuming_execution and (
        patch.execution_input_ref is None
        or patch.execution_input_ref == state.execution_input_ref
        or patch.execution_control_context_ref is None
        or patch.execution_control_context_ref == state.execution_control_context_ref
    ):
        raise ValueError("Delta Execution requires new input and control context revisions")
    if state.execution_plan_ref is not None and patch.execution_plan_ref is not None:
        if patch.execution_plan_ref != state.execution_plan_ref and not resuming_execution:
            raise ValueError("ExecutionPlan may advance only for bounded Delta")
    for current, proposed, label in (
        (state.execution_input_ref, patch.execution_input_ref, "Execution input"),
        (
            state.execution_control_context_ref,
            patch.execution_control_context_ref,
            "Execution control context",
        ),
    ):
        if current is not None and proposed is not None:
            if proposed != current and not resuming_execution:
                raise ValueError(f"{label} may advance only for bounded Delta")
    evidence_changed = (
        state.evidence_bundle_ref is not None
        and patch.evidence_bundle_ref is not None
        and patch.evidence_bundle_ref != state.evidence_bundle_ref
    )
    catalog_changed = (
        state.citation_catalog_ref is not None
        and patch.citation_catalog_ref is not None
        and patch.citation_catalog_ref != state.citation_catalog_ref
    )
    if evidence_changed or catalog_changed:
        allowed = (
            state.lifecycle == "evidence_processing"
            and state.control_state.bounded_replans_used == 1
            and patch.lifecycle in {"evidence_ready", "evidence_ready_limited"}
        )
        if not allowed:
            raise ValueError("Evidence artifacts may advance only after bounded Delta")
        if not evidence_changed or not catalog_changed:
            raise ValueError("Evidence Bundle and Citation Catalog must advance together")


def _assert_node_owns_patch(patch: AgentRunStatePatchV3) -> None:
    ownership = {
        "query_routing": {
            "context_packet_ref",
            "route_plan_ref",
            "pending_route_state_ref",
            "analysis_directive_decision_ref",
            "analysis_directive_ref",
            "scope_grant_ref",
        },
        "execution": {
            "execution_plan_ref",
            "execution_input_ref",
            "execution_control_context_ref",
            "knowledge_base_snapshot_ref",
            "append_execution_batch_refs",
            "budget_state",
            "control_state",
            *({_LOOP_HANDOFF_FIELD} if patch.schema_version == "agent-run-state-patch.v4" else ()),
        },
        "evidence": {
            "evidence_bundle_ref",
            "citation_catalog_ref",
            "delta_requirement_ref",
            "analysis_input_ref",
        },
        "analysis": {"analysis_output_ref", "delta_requirement_ref"},
        "delivery": {"delivery_plan_ref", "answer_view_ref", "report_snapshot_ref"},
        "persist_delivery": {"persisted_delivery_ref"},
        "emit_delivery": {"emission_ref"},
        "orchestrator": {"control_state"},
    }[patch.source_node]
    written = {
        field
        for field in (
            *_scalar_patch_fields(patch),
            "append_execution_batch_refs",
        )
        if (
            bool(getattr(patch, field))
            if field == "append_execution_batch_refs"
            else getattr(patch, field) is not None
        )
    }
    written.discard("lifecycle")
    written.discard("next_action")
    forbidden = sorted(written - ownership)
    if forbidden:
        raise ValueError(f"{patch.source_node} does not own patch fields: {','.join(forbidden)}")
    if patch.source_node != "orchestrator" and any(
        error.source_node != patch.source_node for error in patch.append_safe_errors
    ):
        raise ValueError("node cannot append a safe error owned by another layer")


def _patch_has_semantic_change(
    state: AgentRunStateV3,
    patch: AgentRunStatePatchV3,
) -> bool:
    if any(
        (value := getattr(patch, field)) is not None and value != getattr(state, field, None)
        for field in _scalar_patch_fields(patch)
    ):
        return True
    if patch.append_execution_batch_refs or patch.append_safe_errors:
        return True
    return any(code not in state.reason_codes for code in patch.append_reason_codes)


def _assert_immutable_ref(current: object | None, proposed: object | None, label: str) -> None:
    if current is not None and proposed is not None and current != proposed:
        raise ValueError(f"{label} ref cannot be overwritten")


def _scalar_patch_fields(patch: AgentRunStatePatchV3) -> tuple[str, ...]:
    if patch.schema_version == "agent-run-state-patch.v4":
        return (*_SCALAR_PATCH_FIELDS, _LOOP_HANDOFF_FIELD)
    return _SCALAR_PATCH_FIELDS


def _loop_handoff_ref(
    value: AgentRunStateV3 | AgentRunStatePatchV3,
) -> VersionedArtifactRefV1 | None:
    if value.schema_version not in {"agent-run-state.v4", "agent-run-state-patch.v4"}:
        return None
    ref = getattr(value, _LOOP_HANDOFF_FIELD, None)
    _validate_optional_schema(ref, _LOOP_HANDOFF_SCHEMA, "Execution loop Evidence input")
    return ref


def _evidence_contracts(
    value: AgentRunStateV3 | AgentRunStatePatchV3,
) -> tuple[str, str, str]:
    handoff = _loop_handoff_ref(value)
    refs = (value.evidence_bundle_ref, value.citation_catalog_ref, value.analysis_input_ref)
    # An Evidence patch cannot write Execution's handoff; the resulting state gates V3.
    loop_patch = value.schema_version == "agent-run-state-patch.v4" and any(
        ref is not None and ref.artifact_schema_version == schema
        for ref, schema in zip(refs, _LOOP_EVIDENCE_SCHEMAS, strict=True)
    )
    if handoff is not None or loop_patch:
        if any(ref is not None for ref in refs) and any(ref is None for ref in refs):
            raise ValueError(
                "Execution loop Evidence requires Bundle, Catalog and Analysis Input together"
            )
        if isinstance(value, AgentRunStateV3) and handoff is not None:
            if (
                value.execution_plan_ref is None
                or value.execution_input_ref is None
                or value.execution_control_context_ref is None
                or not value.execution_batch_refs
            ):
                raise ValueError("Execution loop handoff requires macro Execution refs and batches")
            if value.delta_requirement_ref is not None or value.lifecycle == "delta_required":
                raise ValueError("Execution loop handoff does not permit bounded Delta recovery")
        return _LOOP_EVIDENCE_SCHEMAS
    return (
        GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
        EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION,
        ANALYSIS_INPUT_V2_SCHEMA_VERSION,
    )


def _assert_versioned_ref(
    current: VersionedArtifactRefV1 | None,
    proposed: VersionedArtifactRefV1 | None,
    label: str,
) -> None:
    if current is None or proposed is None or current == proposed:
        return
    if (
        proposed.artifact_id != current.artifact_id
        or proposed.artifact_schema_version != current.artifact_schema_version
        or proposed.revision != current.revision + 1
        or proposed.artifact_hash == current.artifact_hash
    ):
        raise ValueError(f"{label} ref must advance exactly one immutable schema revision")


def _assert_unique_refs(refs: tuple[VersionedArtifactRefV1, ...], label: str) -> None:
    _assert_unique(
        ((item.artifact_id, item.artifact_schema_version, item.revision) for item in refs),
        f"{label} refs",
    )


def _assert_unique(values, label: str) -> None:
    materialized = tuple(values)
    if len(materialized) != len(set(materialized)):
        raise ValueError(f"{label} must be unique")


def _require_schema(ref: VersionedArtifactRefV1, expected: str, label: str) -> None:
    if ref.artifact_schema_version != expected:
        raise ValueError(f"{label} ref requires artifact schema {expected}")


def _validate_optional_schema(
    ref: VersionedArtifactRefV1 | None,
    expected: str,
    label: str,
) -> None:
    if ref is not None:
        _require_schema(ref, expected, label)
