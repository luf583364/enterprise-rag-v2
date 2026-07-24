"""Typed, scope-preserving Evidence Requirement Delta planning."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domain.agent_run.evidence import EvidenceRequirementSpec, GovernedEvidenceBundle
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.execution_result import (
    ArtifactRef,
    ExecutionResultBatch,
    PlanRef,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
    TemporalScope,
    ToolResultStatus,
)
from app.domain.agent_run.sufficiency import (
    EvidenceSufficiencyDecision,
    SufficiencyDecision,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

EVIDENCE_REQUIREMENT_DELTA_SCHEMA_VERSION = "evidence-requirement-delta.v1"
DELTA_PLAN_RESULT_SCHEMA_VERSION = "delta-plan-result.v1"

MissingDimension = Literal[
    "evidence",
    "binding",
    "subject",
    "time",
    "freshness",
    "granularity",
    "distinct_count",
    "conflict_resolution",
]


class DeltaBudget(ContractModel):
    remaining_calls: int = Field(ge=0)
    remaining_elapsed_ms: int = Field(ge=0)


class DeltaRequirement(ContractModel):
    requirement_id: ContractId
    evidence_kind: NonEmptyStr
    allowed_evidence_kinds: tuple[NonEmptyStr, ...] = Field(min_length=1)
    subject_refs: tuple[ContractId, ...] = ()
    temporal_scope: TemporalScope
    required_freshness: Literal["known", "not_applicable", "policy_defined"]
    missing_dimensions: tuple[MissingDimension, ...] = Field(min_length=1)
    granularity: NonEmptyStr | None = None
    aggregation: NonEmptyStr | None = None

    @model_validator(mode="after")
    def _requirement_is_neutral_and_unique(self) -> "DeltaRequirement":
        if self.evidence_kind not in self.allowed_evidence_kinds:
            raise ValueError("required Evidence kind must be explicitly allowed")
        groups = (
            self.allowed_evidence_kinds,
            self.subject_refs,
            self.missing_dimensions,
        )
        if any(len(values) != len(set(values)) for values in groups):
            raise ValueError("Delta requirement sets must be unique")
        return self


class CallAttemptRef(ContractModel):
    """Payload-free previous attempt identity; deliberately contains no tool name."""

    node_id: ContractId
    call_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    status: ToolResultStatus
    result_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class EvidenceRequirementDelta(ContractModel):
    schema_version: Literal[EVIDENCE_REQUIREMENT_DELTA_SCHEMA_VERSION] = (
        EVIDENCE_REQUIREMENT_DELTA_SCHEMA_VERSION
    )
    delta_id: ContractId
    request_ref: RequestRef
    parent_plan_ref: PlanRef
    parent_bundle_ref: ArtifactRef
    scope_grant_ref: ScopeGrantRef
    runtime_ref: RuntimeRef
    unresolved_requirements: tuple[DeltaRequirement, ...] = Field(min_length=1)
    previous_attempts: tuple[CallAttemptRef, ...] = ()
    forbidden_call_fingerprints: tuple[str, ...] = ()
    remaining_budget: DeltaBudget
    attempt_number: Literal[1] = 1
    generated_at: datetime
    expires_at: datetime

    @field_validator("generated_at", "expires_at")
    @classmethod
    def _times_are_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Delta timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _delta_is_bounded_and_unique(self) -> "EvidenceRequirementDelta":
        if self.expires_at <= self.generated_at:
            raise ValueError("Delta must expire after it is generated")
        if self.expires_at > self.scope_grant_ref.expires_at:
            raise ValueError("Delta cannot outlive its ScopeGrant")
        requirement_ids = [
            item.requirement_id for item in self.unresolved_requirements
        ]
        fingerprints = [item.call_fingerprint for item in self.previous_attempts]
        groups = (
            requirement_ids,
            fingerprints,
            list(self.forbidden_call_fingerprints),
        )
        if any(len(values) != len(set(values)) for values in groups):
            raise ValueError("Delta requirements and fingerprints must be unique")
        if not set(self.forbidden_call_fingerprints) <= set(fingerprints):
            raise ValueError("forbidden fingerprints must reference previous attempts")
        return self

    @property
    def delta_fingerprint(self) -> str:
        return canonical_sha256(self)


class PreservedDependencyRef(ContractModel):
    node_id: ContractId
    call_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    result_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class DeltaPlanResult(ContractModel):
    schema_version: Literal[DELTA_PLAN_RESULT_SCHEMA_VERSION] = (
        DELTA_PLAN_RESULT_SCHEMA_VERSION
    )
    status: Literal["ready", "stopped", "refused"]
    delta_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    plan: ExecutionPlan | None = None
    selected_call_fingerprints: tuple[str, ...] = ()
    preserved_dependency_refs: tuple[PreservedDependencyRef, ...] = ()
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _status_matches_plan(self) -> "DeltaPlanResult":
        if (self.status == "ready") != (self.plan is not None):
            raise ValueError("only a ready Delta result may carry an ExecutionPlan")
        groups = (
            self.selected_call_fingerprints,
            tuple(item.node_id for item in self.preserved_dependency_refs),
            self.reason_codes,
        )
        if any(len(values) != len(set(values)) for values in groups):
            raise ValueError("Delta plan result refs and reasons must be unique")
        return self


def build_evidence_requirement_delta(
    bundle: GovernedEvidenceBundle,
    decision: EvidenceSufficiencyDecision,
    batch: ExecutionResultBatch,
    parent_plan: ExecutionPlan,
    *,
    remaining_calls: int,
    remaining_elapsed_ms: int,
    generated_at: datetime,
) -> EvidenceRequirementDelta:
    """Translate unresolved Evidence semantics without exposing execution choices."""

    bundle_ref = ArtifactRef(
        artifact_id=bundle.bundle_id,
        revision=bundle.revision,
        artifact_hash=bundle.bundle_hash,
    )
    if decision.outcome != "delta_required" or decision.bundle_ref != bundle_ref:
        raise ValueError("only the current delta_required decision may build a Delta")
    if batch.plan_ref != bundle.plan_ref or batch.scope_grant_ref != bundle.scope_grant_ref:
        raise ValueError("Delta Batch, Bundle and ScopeGrant refs must match")
    if canonical_sha256(parent_plan) != bundle.plan_ref.execution_plan_hash:
        raise ValueError("parent ExecutionPlan hash does not match Bundle")

    coverage_by_id = {
        item.requirement_id: item for item in bundle.requirement_coverage
    }
    requirement_by_id = {item.requirement_id: item for item in bundle.requirements}
    unresolved = tuple(
        _delta_requirement(
            requirement_by_id[requirement_id],
            coverage_by_id[requirement_id].status,
            bundle,
        )
        for requirement_id in decision.unresolved_requirement_ids
    )
    attempts = attempts_from_batch(parent_plan, batch)
    forbidden = tuple(
        sorted(
            item.call_fingerprint
            for item in attempts
            if item.status in {"ok", "empty", "denied"}
        )
    )
    fingerprint = canonical_sha256(
        {
            "bundle_ref": bundle_ref.model_dump(mode="json"),
            "decision_hash": decision.decision_hash,
            "unresolved": tuple(item.model_dump(mode="json") for item in unresolved),
            "attempts": tuple(item.model_dump(mode="json") for item in attempts),
            "remaining_calls": remaining_calls,
            "remaining_elapsed_ms": remaining_elapsed_ms,
            "generated_at": generated_at.isoformat(),
        }
    )
    return EvidenceRequirementDelta(
        delta_id=f"evidence-delta-{fingerprint[:24]}",
        request_ref=bundle.request_ref,
        parent_plan_ref=bundle.plan_ref,
        parent_bundle_ref=bundle_ref,
        scope_grant_ref=bundle.scope_grant_ref,
        runtime_ref=bundle.runtime_ref,
        unresolved_requirements=unresolved,
        previous_attempts=attempts,
        forbidden_call_fingerprints=forbidden,
        remaining_budget=DeltaBudget(
            remaining_calls=remaining_calls,
            remaining_elapsed_ms=remaining_elapsed_ms,
        ),
        generated_at=generated_at,
        expires_at=bundle.scope_grant_ref.expires_at,
    )


def attempts_from_batch(
    plan: ExecutionPlan,
    batch: ExecutionResultBatch,
) -> tuple[CallAttemptRef, ...]:
    nodes = {item.node_id: item for item in plan.nodes}
    return tuple(
        CallAttemptRef(
            node_id=result.node_ref.node_id,
            call_fingerprint=call_fingerprint(
                nodes[result.node_ref.node_id],
                grant_hash=batch.scope_grant_ref.grant_hash,
            ),
            status=result.status,
            result_hash=result.envelope_hash,
        )
        for result in batch.results
    )


def call_fingerprint(node: ExecutionNode, *, grant_hash: str) -> str:
    """Identity stays stable across plan revision/node scheduling changes."""

    return canonical_sha256(
        {
            "tool_name": node.tool_name,
            "capability_id": node.capability_id,
            "inputs": node.inputs,
            "requirement_ids": node.requirement_ids,
            "source_ids": node.source_ids,
            "entity_refs": node.entity_refs,
            "knowledge_base_ids": node.knowledge_base_ids,
            "document_ids": node.document_ids,
            "attachment_refs": node.attachment_refs,
            "grant_hash": grant_hash,
        }
    )


class DeltaReplanner:
    def __init__(self, *, max_replans: int = 1) -> None:
        self._max_replans = max(0, min(max_replans, 1))

    def plan_delta(
        self,
        parent_plan: ExecutionPlan,
        delta: EvidenceRequirementDelta,
        *,
        planned_at: datetime,
    ) -> DeltaPlanResult:
        refusal = _delta_refusal(parent_plan, delta, planned_at=planned_at)
        if refusal:
            return DeltaPlanResult(
                status="refused",
                delta_fingerprint=delta.delta_fingerprint,
                reason_codes=(refusal,),
            )
        if self._max_replans == 0:
            return DeltaPlanResult(
                status="stopped",
                delta_fingerprint=delta.delta_fingerprint,
                reason_codes=("DELTA_ATTEMPT_LIMIT_REACHED",),
            )

        unresolved = {
            item.requirement_id for item in delta.unresolved_requirements
        }
        nodes = {item.node_id: item for item in parent_plan.nodes}
        attempts_by_node = {item.node_id: item for item in delta.previous_attempts}
        selected: set[str] = set()
        planned_requirements: set[str] = set()
        preserved: dict[str, PreservedDependencyRef] = {}
        blocked_fingerprints: set[str] = set()

        def include(node_id: str, *, target: bool = False) -> None:
            node = nodes[node_id]
            fingerprint = call_fingerprint(
                node, grant_hash=delta.scope_grant_ref.grant_hash
            )
            if fingerprint in delta.forbidden_call_fingerprints:
                attempt = attempts_by_node.get(node_id)
                if not target and attempt is not None and attempt.status == "ok":
                    preserved[node_id] = PreservedDependencyRef(
                        node_id=node_id,
                        call_fingerprint=fingerprint,
                        result_hash=attempt.result_hash,
                    )
                else:
                    blocked_fingerprints.add(fingerprint)
                return
            for dependency in node.depends_on:
                include(dependency)
            selected.add(node_id)

        for requirement_id in sorted(unresolved):
            candidates = [
                node
                for node in parent_plan.nodes
                if requirement_id in node.requirement_ids
            ]
            for candidate in candidates:
                before = len(selected)
                include(candidate.node_id, target=True)
                if len(selected) > before:
                    planned_requirements.add(requirement_id)
                    break

        if blocked_fingerprints and not selected:
            return DeltaPlanResult(
                status="stopped",
                delta_fingerprint=delta.delta_fingerprint,
                reason_codes=("DELTA_CALL_FINGERPRINT_ALREADY_TERMINAL",),
            )
        if not selected:
            return DeltaPlanResult(
                status="stopped",
                delta_fingerprint=delta.delta_fingerprint,
                reason_codes=("NO_MINIMAL_DELTA_PLAN",),
            )
        if planned_requirements != unresolved:
            return DeltaPlanResult(
                status="stopped",
                delta_fingerprint=delta.delta_fingerprint,
                reason_codes=("NO_MINIMAL_DELTA_PLAN_FOR_ALL_REQUIREMENTS",),
            )
        if len(selected) > delta.remaining_budget.remaining_calls:
            return DeltaPlanResult(
                status="stopped",
                delta_fingerprint=delta.delta_fingerprint,
                reason_codes=("DELTA_CALL_BUDGET_EXHAUSTED",),
            )
        if delta.remaining_budget.remaining_elapsed_ms == 0:
            return DeltaPlanResult(
                status="stopped",
                delta_fingerprint=delta.delta_fingerprint,
                reason_codes=("DELTA_TIME_BUDGET_EXHAUSTED",),
            )

        selected_nodes = []
        for node in parent_plan.nodes:
            if node.node_id not in selected:
                continue
            selected_nodes.append(
                node.model_copy(
                    update={
                        "depends_on": [
                            dependency
                            for dependency in node.depends_on
                            if dependency in selected
                        ]
                    }
                )
            )
        dependencies = {
            node.node_id: list(node.depends_on) for node in selected_nodes
        }
        capabilities = sorted(
            {
                node.capability_id
                or (
                    "report_generation"
                    if node.tool_name == "report_generate"
                    else node.tool_name
                )
                for node in selected_nodes
            }
        )
        plan = ExecutionPlan(
            execution_id=parent_plan.execution_id,
            revision=parent_plan.revision + 1,
            shape="single" if len(selected_nodes) == 1 else "composite",
            nodes=selected_nodes,
            dependencies=dependencies,
            approved_capabilities=capabilities,
            source_binding_id=parent_plan.source_binding_id,
            required_evidence_ids=sorted(unresolved),
            requirement_types={
                requirement_id: parent_plan.requirement_types[requirement_id]
                for requirement_id in sorted(unresolved)
            },
            max_calls=len(selected_nodes),
            max_elapsed_ms=min(
                parent_plan.max_elapsed_ms,
                delta.remaining_budget.remaining_elapsed_ms,
            ),
            scope_binding=parent_plan.scope_binding,
        )
        return DeltaPlanResult(
            status="ready",
            delta_fingerprint=delta.delta_fingerprint,
            plan=plan,
            selected_call_fingerprints=tuple(
                sorted(
                    call_fingerprint(
                        node,
                        grant_hash=delta.scope_grant_ref.grant_hash,
                    )
                    for node in selected_nodes
                )
            ),
            preserved_dependency_refs=tuple(
                preserved[node_id] for node_id in sorted(preserved)
            ),
            reason_codes=("MINIMAL_SCOPE_PRESERVING_DELTA_PLAN",),
        )

    # Legacy compatibility until EE-11 authoritative cutover.
    def replan(
        self,
        plan: ExecutionPlan,
        decision: SufficiencyDecision,
        *,
        approved_capabilities: set[str],
        replan_count: int,
    ) -> "DeltaReplan":
        if decision.outcome != "requery":
            return DeltaReplan(status="stopped", reason_codes=["REPLAN_NOT_PERMITTED"])
        if replan_count >= self._max_replans:
            return DeltaReplan(
                status="stopped", reason_codes=["REPLAN_BUDGET_EXHAUSTED"]
            )
        missing = set(decision.missing_requirement_ids)
        selected_ids = {
            node.node_id
            for node in plan.nodes
            if set(node.requirement_ids) & missing
            and (
                node.capability_id
                or (
                    "report_generation"
                    if node.tool_name == "report_generate"
                    else node.tool_name
                )
            )
            in approved_capabilities
        }
        changed = True
        while changed:
            before = len(selected_ids)
            selected_ids.update(
                dependency
                for node in plan.nodes
                if node.node_id in selected_ids
                for dependency in node.depends_on
            )
            changed = len(selected_ids) != before
        selected = [node for node in plan.nodes if node.node_id in selected_ids]
        if not selected:
            return DeltaReplan(
                status="stopped", reason_codes=["NO_APPROVED_MINIMAL_DELTA"]
            )
        return DeltaReplan(
            status="ready", nodes=selected, reason_codes=["MINIMAL_DELTA_PLAN"]
        )


class DeltaReplan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["ready", "stopped"]
    nodes: list[ExecutionNode] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)


def _delta_requirement(
    requirement: EvidenceRequirementSpec,
    coverage_status: str,
    bundle: GovernedEvidenceBundle,
) -> DeltaRequirement:
    missing: list[MissingDimension] = {
        "missing": ["evidence"],
        "limited": ["freshness"],
        "insufficient": ["distinct_count"],
        "conflicted": ["conflict_resolution"],
        "covered": ["evidence"],
    }[coverage_status]
    periods = {
        (
            item.candidate.temporal_scope.period_start,
            item.candidate.temporal_scope.period_end,
            item.candidate.temporal_scope.timezone,
        )
        for item in bundle.items
        if item.candidate.requirement_binding.requirement_id
        == requirement.requirement_id
    }
    period = next(iter(periods)) if len(periods) == 1 else None
    temporal = (
        TemporalScope(
            period_start=period[0],
            period_end=period[1],
            timezone=period[2],
        )
        if period is not None
        else TemporalScope()
    )
    if not requirement.subject_refs:
        missing.append("subject")
    if temporal.period_start is None and temporal.period_end is None:
        missing.append("time")
    return DeltaRequirement(
        requirement_id=requirement.requirement_id,
        evidence_kind=requirement.evidence_kind,
        allowed_evidence_kinds=(requirement.evidence_kind,),
        subject_refs=requirement.subject_refs,
        temporal_scope=temporal,
        required_freshness=(
            "known"
            if coverage_status == "limited"
            else "policy_defined"
        ),
        missing_dimensions=tuple(dict.fromkeys(missing)),
    )


def _delta_refusal(
    plan: ExecutionPlan,
    delta: EvidenceRequirementDelta,
    *,
    planned_at: datetime,
) -> str | None:
    if planned_at.tzinfo is None or planned_at.utcoffset() is None:
        return "DELTA_PLANNING_TIME_INVALID"
    if planned_at >= delta.expires_at:
        return "DELTA_EXPIRED"
    if plan.scope_binding is None:
        return "DELTA_PARENT_PLAN_NOT_SCOPE_BOUND"
    if (
        plan.scope_binding.request_ref != delta.request_ref
        or plan.scope_binding.scope_grant_ref != delta.scope_grant_ref
        or plan.scope_binding.runtime_ref != delta.runtime_ref
    ):
        return "DELTA_SCOPE_MISMATCH"
    if (
        delta.parent_plan_ref.execution_plan_id != plan.execution_id
        or delta.parent_plan_ref.execution_plan_revision != plan.revision
        or delta.parent_plan_ref.execution_plan_hash != canonical_sha256(plan)
    ):
        return "DELTA_PARENT_PLAN_MISMATCH"
    if not {
        item.requirement_id for item in delta.unresolved_requirements
    } <= set(plan.required_evidence_ids):
        return "DELTA_REQUIREMENT_SCOPE_EXPANDED"
    return None
