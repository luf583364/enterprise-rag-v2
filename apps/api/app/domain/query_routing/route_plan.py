"""Immutable semantic output contract for the Query Routing layer.

This module deliberately contains no tool, connector, SQL, retrieval, model,
or scheduling fields. Execution owns those decisions downstream.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator, model_serializer

from app.domain.analytics.monthly_summary import SALES_METRICS
from app.domain.query_routing.analysis_binding import (
    ANALYSIS_GOALS,
    AnalysisAnswerV1,
    AnalysisBindingV1,
)
from app.domain.query_routing.query_envelope import (
    AnalysisOutputArtifactRefV2,
    ContractId,
    ContractModel,
    DeliveryPreference,
    NonEmptyStr,
    RequestedResources,
)
from app.domain.query_routing.knowledge_overview import OverviewPoints, is_subject_overview
from app.domain.query_routing.report_work_intent import AttachmentSalesQuestion
from app.domain.query_routing.attachment_order_question import (
    AttachmentOrderQuestion,
    attachment_order_question,
)
from app.domain.query_routing.goal_registry import (
    DocumentAnswerPurpose,
    EvidenceKind,
    GoalDomain,
    GoalOutputIntent,
)

ROUTE_PLAN_SCHEMA_VERSION = "route-plan.v1"
ROUTE_PLAN_V2_SCHEMA_VERSION = "route-plan.v2"
ROUTE_PLAN_V3_SCHEMA_VERSION = "route-plan.v3"
ROUTE_PLAN_V6_SCHEMA_VERSION = "route-plan.v6"
AUTHORIZED_SCOPE_GRANT_V2_SCHEMA_VERSION = "authorized-scope-grant.v2"
AUTHORIZED_SCOPE_GRANT_V3_SCHEMA_VERSION = "authorized-scope-grant.v3"
REPORT_REQUEST_GOAL_TYPE = "delivery.report_request"


class RequestRef(ContractModel):
    request_id: ContractId
    trace_id: ContractId
    query_envelope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    context_packet_id: ContractId
    context_packet_revision: int = Field(ge=0)

    @model_validator(mode="after")
    def _request_id_is_trace_id(self) -> "RequestRef":
        if self.request_id != self.trace_id:
            raise ValueError("request_id must equal trace_id during compatibility rollout")
        return self


class QueryResolution(ContractModel):
    effective_query: NonEmptyStr
    dialogue_act: NonEmptyStr
    conversation_action: NonEmptyStr
    relation_type: NonEmptyStr
    memory_selection_ref: ContractId | None = None


class EvidenceRequirement(ContractModel):
    requirement_id: ContractId
    evidence_kind: EvidenceKind
    subject_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    time_scope: NonEmptyStr | None = None
    freshness_requirement: NonEmptyStr | None = None
    granularity: NonEmptyStr | None = None
    required: bool = True
    must_cite: bool = True


class GoalSpec(ContractModel):
    attachment_order_question: AttachmentOrderQuestion | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    attachment_sales_question: AttachmentSalesQuestion | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    goal_id: ContractId
    ordinal: int = Field(ge=1)
    domain: GoalDomain
    goal_type: NonEmptyStr
    objective: NonEmptyStr
    standalone_query: NonEmptyStr
    entity_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    resolved_slot_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    evidence_requirements: tuple[EvidenceRequirement, ...] = Field(
        default_factory=tuple,
        max_length=32,
    )
    depends_on_goal_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)
    confidence: float = Field(ge=0.0, le=1.0)
    reason_codes: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=32)

    @model_validator(mode="after")
    def _sales_question_is_attachment_scoped(self):
        question = self.attachment_order_question
        if question and (
            self.attachment_sales_question is not None
            or self.goal_type != "knowledge.attachment_full_text_analysis"
            or question
            != attachment_order_question(
                self.standalone_query,
                replacement=question.replacement,
                proposal=question.proposal,
                framing_review_sha256=question.framing_review_sha256,
                scope_partition=question.scope_partition,
            )
        ):
            raise ValueError("ATTACHMENT_ORDER_INTENT_MISMATCH")
        if (
            self.attachment_sales_question
            and self.goal_type != "knowledge.attachment_full_text_analysis"
        ):
            raise ValueError("ATTACHMENT_SALES_GOAL_MISMATCH")
        return self


class ScopeIntent(ContractModel):
    requested_resource_refs: RequestedResources = Field(default_factory=RequestedResources)
    inferred_entity_refs: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    time_scope: NonEmptyStr | None = None
    metadata_filter_candidates: tuple[NonEmptyStr, ...] = Field(
        default_factory=tuple,
        max_length=32,
    )
    derivation: Literal["explicit_user_selection", "deterministic_slot", "llm_candidate"]


class ScopeIntentV2(ScopeIntent):
    """Structurally resolved historical artifact awaiting authorization."""

    resolved_analysis_output_ref: AnalysisOutputArtifactRefV2

    @model_validator(mode="after")
    def _resolved_artifact_is_not_model_authoritative(self) -> "ScopeIntentV2":
        if self.derivation == "llm_candidate":
            raise ValueError("resolved AnalysisOutput ref requires deterministic derivation")
        return self


class AuthorizedScopeGrantRef(ContractModel):
    grant_id: ContractId
    grant_version: NonEmptyStr
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    expires_at: datetime
    authorization_revision: int = Field(default=0, ge=0)
    authorization_revalidate_at: datetime | None = None

    @field_validator("expires_at")
    @classmethod
    def _expires_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("expires_at must be timezone-aware")
        return value


class AuthorizedScopeGrantRefV2(AuthorizedScopeGrantRef):
    """Hash-bound reference that can point only to a V2 scope grant."""

    grant_version: Literal[AUTHORIZED_SCOPE_GRANT_V2_SCHEMA_VERSION] = (
        AUTHORIZED_SCOPE_GRANT_V2_SCHEMA_VERSION
    )


class AuthorizedScopeGrantRefV3(AuthorizedScopeGrantRef):
    """Instance-aware reference; never a legacy execution permission."""

    grant_version: Literal[AUTHORIZED_SCOPE_GRANT_V3_SCHEMA_VERSION] = (
        AUTHORIZED_SCOPE_GRANT_V3_SCHEMA_VERSION
    )


class RouteScope(ContractModel):
    scope_intent: ScopeIntent
    authorized_scope_grant_ref: AuthorizedScopeGrantRef | None = None
    scope_outcome: Literal["full", "partial", "denied"]
    limitation_codes: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=32)

    @model_validator(mode="after")
    def _partial_scope_has_limitation(self) -> "RouteScope":
        if self.scope_outcome == "partial" and not self.limitation_codes:
            raise ValueError("partial scope requires limitation codes")
        return self


class RouteScopeV2(RouteScope):
    scope_intent: ScopeIntentV2
    authorized_scope_grant_ref: AuthorizedScopeGrantRefV2 | None = None


class RouteScopeV3(RouteScope):
    authorized_scope_grant_ref: AuthorizedScopeGrantRefV3 | None = None


class PolicySummary(ContractModel):
    semantic_confidence: float = Field(ge=0.0, le=1.0)
    deterministic_rule_hits: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=64)
    candidate_conflicts: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=64)
    missing_requirements: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=32)
    authorization_reason_codes: tuple[NonEmptyStr, ...] = Field(
        default_factory=tuple,
        max_length=32,
    )
    goal_registry_version: NonEmptyStr
    slot_schema_version: NonEmptyStr
    policy_snapshot_version: NonEmptyStr


class SubjectChoiceOptionV1(ContractModel):
    option_id: ContractId
    label: str = Field(min_length=2, max_length=256)


class SubjectChoiceViewV1(ContractModel):
    schema_version: Literal["subject-choice.v1"] = "subject-choice.v1"
    question: NonEmptyStr
    options: tuple[SubjectChoiceOptionV1, ...] = Field(default=(), max_length=16)
    all_option_id: ContractId | None = None

    @model_validator(mode="after")
    def _unique(self):
        ids = [option.option_id for option in self.options]
        if len(set(ids)) != len(ids) or self.all_option_id in ids:
            raise ValueError("subject choice IDs must be distinct")
        if self.all_option_id is not None and len(ids) < 2:
            raise ValueError("all requires multiple subject choices")
        return self


class ClarificationRequest(ContractModel):
    metric_choice_ref: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", exclude_if=lambda v: v is None
    )
    proposal_ref: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", exclude_if=lambda v: v is None
    )
    clarification_id: ContractId
    pending_route_state_ref: ContractId
    missing_requirements: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=32)
    safe_question: NonEmptyStr
    safe_options: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=16)
    attempt: int = Field(ge=1)
    max_attempts: int = Field(ge=1)
    expires_at: datetime
    resume_token: NonEmptyStr
    subject_choice: "SubjectChoiceViewV1 | None" = None

    @field_validator("expires_at")
    @classmethod
    def _expires_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("expires_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _attempt_is_bounded(self) -> "ClarificationRequest":
        if self.metric_choice_ref and (self.proposal_ref or self.subject_choice):
            raise ValueError("conflicting clarification references")
        if self.attempt > self.max_attempts:
            raise ValueError("clarification attempt cannot exceed max_attempts")
        return self


class RejectionDecision(ContractModel):
    rejection_code: NonEmptyStr
    safe_message_key: NonEmptyStr
    retryable: bool
    audit_ref: ContractId
    internal_reason_ref: ContractId


class RoutePlanLineage(ContractModel):
    caused_by_trace_id: ContractId | None = None
    resumes_pending_state_id: ContractId | None = None
    previous_route_plan_id: ContractId | None = None
    previous_route_plan_revision: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _previous_revision_reference_is_complete(self) -> "RoutePlanLineage":
        has_id = self.previous_route_plan_id is not None
        has_revision = self.previous_route_plan_revision is not None
        if has_id != has_revision:
            raise ValueError("previous route plan id and revision must be provided together")
        return self


class RoutePlan(ContractModel):
    schema_version: Literal[ROUTE_PLAN_SCHEMA_VERSION] = ROUTE_PLAN_SCHEMA_VERSION
    route_plan_id: ContractId
    revision: int = Field(ge=1)
    disposition: Literal["proceed", "clarify", "reject"]
    request_ref: RequestRef
    query_resolution: QueryResolution
    goals: tuple[GoalSpec, ...] = Field(default_factory=tuple, max_length=32)
    scope: RouteScope
    delivery_intent: DeliveryPreference
    policy_summary: PolicySummary
    clarification: ClarificationRequest | None = None
    rejection: RejectionDecision | None = None
    lineage: RoutePlanLineage = Field(default_factory=RoutePlanLineage)

    @model_validator(mode="after")
    def _validate_contract_invariants(self) -> "RoutePlan":
        self._validate_goal_graph()
        has_previous = self.lineage.previous_route_plan_id is not None
        if self.revision == 1 and has_previous:
            raise ValueError("first route plan revision cannot reference a previous revision")
        if self.revision > 1 and not has_previous:
            raise ValueError("later route plan revisions require previous revision lineage")

        if self.disposition == "proceed":
            if not self.goals:
                raise ValueError("proceed requires at least one goal")
            if self.scope.authorized_scope_grant_ref is None:
                raise ValueError("proceed requires an authorized scope grant")
            if self.scope.scope_outcome not in {"full", "partial"}:
                raise ValueError("proceed scope must be full or partial")
            if self.clarification is not None or self.rejection is not None:
                raise ValueError("proceed cannot include clarification or rejection")
            if self.policy_summary.missing_requirements:
                raise ValueError("proceed cannot include blocking missing requirements")
        elif self.disposition == "clarify":
            if self.clarification is None:
                raise ValueError("clarify requires a clarification payload")
            if self.rejection is not None:
                raise ValueError("clarify cannot include rejection")
            if not self.policy_summary.missing_requirements:
                raise ValueError("clarify requires blocking missing requirements")
            if self.clarification.missing_requirements != self.policy_summary.missing_requirements:
                raise ValueError("clarification requirements must match policy requirements")
        else:
            if self.rejection is None:
                raise ValueError("reject requires a rejection payload")
            if self.clarification is not None:
                raise ValueError("reject cannot include clarification")
        return self

    def _validate_goal_graph(self) -> None:
        goal_ids = [goal.goal_id for goal in self.goals]
        if len(goal_ids) != len(set(goal_ids)):
            raise ValueError("goal ids must be unique")

        ordinals = [goal.ordinal for goal in self.goals]
        if len(ordinals) != len(set(ordinals)):
            raise ValueError("goal ordinals must be unique")
        if ordinals != sorted(ordinals):
            raise ValueError("goals must be ordered by ordinal")

        known = set(goal_ids)
        dependencies: dict[str, tuple[str, ...]] = {}
        for goal in self.goals:
            unknown = set(goal.depends_on_goal_ids) - known
            if unknown:
                raise ValueError(f"goal {goal.goal_id} depends on unknown goal")
            dependencies[goal.goal_id] = goal.depends_on_goal_ids

        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(goal_id: str) -> None:
            if goal_id in visiting:
                raise ValueError("goal dependency graph must be acyclic")
            if goal_id in visited:
                return
            visiting.add(goal_id)
            for dependency_id in dependencies[goal_id]:
                visit(dependency_id)
            visiting.remove(goal_id)
            visited.add(goal_id)

        for goal_id in goal_ids:
            visit(goal_id)


class RoutePlanV2(RoutePlan):
    """Additive route contract for exact historical-analysis authorization."""

    schema_version: Literal[ROUTE_PLAN_V2_SCHEMA_VERSION] = ROUTE_PLAN_V2_SCHEMA_VERSION
    scope: RouteScopeV2

    @model_validator(mode="after")
    def _authorization_denial_is_not_clarification(self) -> "RoutePlanV2":
        if self.delivery_intent.mode != "report":
            raise ValueError("historical AnalysisOutput route requires report delivery")
        if self.disposition == "proceed":
            report_goal_count = sum(
                goal.goal_type == REPORT_REQUEST_GOAL_TYPE for goal in self.goals
            )
            if report_goal_count != 1:
                raise ValueError("proceed requires exactly one report request goal")
        if self.disposition == "clarify" and self.scope.scope_outcome == "denied":
            raise ValueError("historical AnalysisOutput authorization denial must reject")
        return self


class RequirementSpanRefV1(ContractModel):
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _ordered(self) -> "RequirementSpanRefV1":
        if self.end <= self.start:
            raise ValueError("requirement span must be non-empty")
        return self


class GoalSubjectRefV1(ContractModel):
    subject_id: ContractId
    display_label: NonEmptyStr
    resolved_entity_ref: ContractId | None = None


class GoalConstraintRefV1(ContractModel):
    kind: Literal["time", "version", "business_identifier", "entity", "comparison_basis", "metric"]
    resolved_ref: ContractId
    origin_requirement_id: ContractId


class GoalSpecV2(GoalSpec):
    analysis_answer: AnalysisAnswerV1 | None = Field(default=None, exclude_if=lambda v: v is None)
    analysis_binding: AnalysisBindingV1 | None = Field(default=None, exclude_if=lambda v: v is None)

    @property
    def threshold_reply_ref(self) -> str | None:
        return next(
            (ref for ref in self.resolved_slot_refs if ref.startswith("slot:threshold:")), None
        )

    @field_validator("analysis_binding", mode="before")
    @classmethod
    def _reject_explicit_null(cls, value):
        if value is None:
            raise ValueError("LF_ANALYTICS_BINDING_MISSING")
        return value

    overview_points: OverviewPoints = ()
    document_answer_purpose: DocumentAnswerPurpose | None = None
    requirement_id: ContractId
    requirement_span_ref: RequirementSpanRefV1
    subjects: tuple[GoalSubjectRefV1, ...] = Field(default_factory=tuple, max_length=16)
    constraint_refs: tuple[GoalConstraintRefV1, ...] = Field(default_factory=tuple, max_length=16)
    output_intent: GoalOutputIntent
    blocked_by_requirement_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)

    @model_serializer(mode="wrap")
    def _omit_absent_purpose(self, handler):
        values = handler(self)
        if self.document_answer_purpose is None:
            values.pop("document_answer_purpose", None)
        if not self.overview_points:
            values.pop("overview_points", None)
        return values

    @model_validator(mode="after")
    def _overview_scope(self):
        if self.overview_points and (
            self.goal_type != "knowledge.question_answer"
            or self.output_intent not in {"answer", "summary"}
            or len(set(self.overview_points)) != len(self.overview_points)
            or not is_subject_overview(
                self.standalone_query, tuple(s.display_label for s in self.subjects)
            )
        ):
            raise ValueError("KNOWLEDGE_OVERVIEW_SCOPE_MISMATCH")
        return self


class UnmappedRequirementRefV1(ContractModel):
    requirement_id: ContractId
    ordinal: int = Field(ge=1, le=32)
    requirement_span_ref: RequirementSpanRefV1
    safe_reason_code: Literal[
        "UNREGISTERED_GOAL",
        "CAPABILITY_NOT_AVAILABLE",
        "CANCELLED_BY_USER",
        "SEMANTIC_UNCERTAIN",
    ]
    blocked_by_requirement_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)


class RoutePlanV3(RoutePlan):
    """Single route graph with one source-backed entry per requirement instance."""

    schema_version: Literal[ROUTE_PLAN_V3_SCHEMA_VERSION] = ROUTE_PLAN_V3_SCHEMA_VERSION
    goals: tuple[GoalSpecV2, ...] = Field(default_factory=tuple, max_length=32)
    unmapped_requirements: tuple[UnmappedRequirementRefV1, ...] = Field(
        default_factory=tuple, max_length=32
    )
    scope: RouteScopeV3

    @model_validator(mode="after")
    def _complete_requirement_ordinals(self) -> "RoutePlanV3":
        if self.schema_version != ROUTE_PLAN_V6_SCHEMA_VERSION and any(
            goal.analysis_binding is not None
            or goal.analysis_answer is not None
            or any(ref.kind == "metric" for ref in goal.constraint_refs)
            or any(ref.startswith("slot:metric:") for ref in goal.resolved_slot_refs)
            for goal in self.goals
        ):
            raise ValueError("legacy plan cannot carry analysis bindings")
        requirements = [*self.goals, *self.unmapped_requirements]
        if not requirements or len(requirements) > 32:
            raise ValueError("v3 requires 1-32 requirement instances")
        ids = [item.requirement_id for item in requirements]
        if len(ids) != len(set(ids)):
            raise ValueError("v3 requirement ids must be unique")
        if sorted(item.ordinal for item in requirements) != list(range(1, len(requirements) + 1)):
            raise ValueError("v3 requirement ordinals must be contiguous")
        if self.disposition == "proceed" and any(
            goal.blocked_by_requirement_ids for goal in self.goals
        ):
            raise ValueError("proceed cannot contain a blocked goal")
        return self


class RoutePlanV6(RoutePlanV3):
    """Ordinary multi-goal routes with mandatory typed LF execution inputs."""

    schema_version: Literal[ROUTE_PLAN_V6_SCHEMA_VERSION]

    @model_validator(mode="after")
    def _analysis_scope(self):
        if not any(goal.goal_type in ANALYSIS_GOALS for goal in self.goals):
            raise ValueError("LF_ANALYTICS_GOAL_REQUIRED")
        for goal in self.goals:
            if goal.analysis_answer:
                binding = goal.analysis_binding
                if goal.goal_type == "business.comparison":
                    if (
                        len(self.goals) != 1
                        or self.unmapped_requirements
                        or not binding
                        or binding.origin != "explicit"
                        or not binding.comparison_period
                        or binding.metric_id not in SALES_METRICS
                        or not goal.analysis_answer.is_comparison_display(goal.standalone_query)
                    ):
                        raise ValueError("LF_ANSWER_SCOPE_INVALID")
                elif goal.goal_type != "business.descriptive_analysis" or (
                    binding and (binding.origin != "explicit" or binding.comparison_period)
                ):
                    raise ValueError("LF_ANSWER_SCOPE_INVALID")
                if binding and (
                    goal.analysis_answer.needs_threshold
                    or goal.analysis_answer.threshold is not None
                ):
                    goal.analysis_answer.limit(
                        goal.standalone_query, binding.metric_id, reply_ref=goal.threshold_reply_ref
                    )
            if goal.goal_type not in ANALYSIS_GOALS:
                if (
                    goal.analysis_binding
                    or any(r.kind == "metric" for r in goal.constraint_refs)
                    or any(ref.startswith("slot:metric:") for ref in goal.resolved_slot_refs)
                ):
                    raise ValueError("LF_ANALYTICS_BINDING_SCOPE_INVALID")
            elif goal.analysis_binding is not None:
                goal.analysis_binding.verify_goal(goal)
            elif self.disposition == "proceed":
                raise ValueError("LF_ANALYTICS_BINDING_MISSING")
        return self
