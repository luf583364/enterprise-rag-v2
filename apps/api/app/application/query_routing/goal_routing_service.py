"""Governed semantic-goal routing inside the Query Routing layer.

This service stops at GoalSpec, ScopeIntent and AuthorizedScopeGrant. It does
not create an ExecutionPlan, select tools, retrieve data or compose an answer.
"""

from __future__ import annotations

import hashlib
import logging
import re
from app.domain.analytics.monthly_summary import SALES_METRICS
from app.domain.query_routing.metric_choice import MetricChoiceV1
from app.domain.query_routing.analysis_proposal import (
    offered_period,
    sales_review_slots,
    suggest_sales_review,
)
from app.domain.query_routing.analysis_binding import (
    ANALYSIS_GOALS,
    SALES_AMOUNT,
    AnalysisAnswerV1,
    AnalysisPeriodV1,
    unchanged_monthly_measure,
)
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import TYPE_CHECKING, Any, Literal
from types import MappingProxyType
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.application.access.authorized_scope_service import (
    AuthorizedScopeService,
    MultiGoalAuthorizationUnavailable,
    lf_authorization_source,
)
from app.domain.context.query_plan import (
    ATTACHMENT_SELECTION,
    ATTACHMENT_MONTH_RECALCULATION,
    CONTEXT_DEPENDENT_FALLBACK,
    CROSS_SESSION_ATTACHMENT,
)
from app.domain.query_routing.attachment_shipment import AttachmentShipmentSelection
from app.application.query_routing.sales_decision import SalesTurn, restatement_fields
from app.application.query_routing.eligible_knowledge_base_resolver import (
    EligibleKnowledgeBaseResolver,
    build_retrieval_targets,
)
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.historical_analysis_access import (
    HistoricalAnalysisRoutingAuthorizationUnavailable,
    HistoricalAnalysisRoutingAuthorizer,
)
from app.application.reporting.report_request_resolver import (
    REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE,
    ReportRequestResolution,
    ReportRequestResolver,
    report_request_version_error,
)
from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolver,
)
from app.application.access.resource_authorization_runtime_service import (
    ResourceAuthorizationRuntimeService,
    RuntimeResourceAuthorizationUnavailable,
)
from app.domain.query_routing.lf_metric_intent import (
    changes_metric_choice_scope,
    metric_condition_text,
    named_metrics,
    LfAnalyticsRequestRejected,
    analytical_metric_status,
    classify_lf_report_intent,
    is_metric_only_reply,
    select_lf_metric_intent,
    requests_lf_fixed_sales_monthly_report,
    report_response_mode,
)
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.agent_run.resolver import (
    DeterministicResolver,
    resolve_inline_sales_month,
    ResolvedGoalsV1,
    ResolvedGoalV1,
    is_business_identifier_mention,
    ResolvedUnderstanding,
    SourceBindingReference,
    validate_requirement_spans,
)
from app.domain.agent_run.understanding import (
    DeliverableSpec,
    GoalUnderstandingCandidate,
    GoalUnderstandingCandidateV2,
    MultiGoalUnderstandingError,
    RequirementSpanV1,
    SalesReviewWindow,
    requested_export_formats,
    SemanticUnderstanding,
    SlotCandidate,
    UnderstandingCandidate,
    UnderstandingCandidateV2,
)
from app.domain.context.temporary_attachment_scope import (
    NATIVE_ATTACHMENT_OUTPUT_INTENTS,
    TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
    TEMPORARY_ATTACHMENT_TARGETED_GOAL,
)
from app.domain.context.attachment_query_strategy import (
    attachment_blank_columns,
    attachment_execution_query,
    requests_document_summary,
    requires_attachment_only,
    select_attachment_query_strategy,
)
from app.domain.db.slots import DbQueryType, extract_slots
from app.domain.db.lf_order_detail import ORDER_GRADE_GOAL
from app.domain.analytics.time_model import (
    changes_calendar,
    contains_calendar_condition,
    contains_unscoped_month,
    proposal_month_edit,
    retains_primary_month,
    month_comparison_base,
    rebase_month_comparison,
    incomplete_month_expression,
    complete_month_expression,
    complete_time_expression,
    pending_month_subset,
    restated_month_range,
    resolve_time_expression,
)
from app.domain.observability.lineage import LineageProjection, TraceLineageRecorder
from app.domain.observability.sink import observe_stage
from app.domain.query.classifier import classify_query
from app.domain.context.resolver import introduces_named_topic
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.goal_adjudication import (
    adjudicate_business_identifier_candidate,
)
from app.domain.query_routing.hashing import canonical_sha256, resolved_slot_ref
from app.application.data_services.lf_analytics_request import select_lf_metric_request
from app.domain.query_routing.order_grade import ORDER_GRADE_REFERENCE, is_order_grade_request
from app.domain.query_routing.report_work_intent import (
    AttachmentSalesQuestion,
    attachment_sales_question,
)
from app.domain.query_routing.attachment_order_question import (
    OrderReviewWindow,
    OrderRoleLabels,
)
from app.domain.query_routing.query_envelope import (
    QueryEnvelope,
    QueryEnvelopeV3,
    has_historical_analysis_ref,
    RequestedResources,
)
from app.domain.query_routing.intent_taxonomy import mapped_goal_types
from app.domain.query_routing.query_handling_policy import (
    ExecutionCompatibility,
    GoalMappingFacts,
    PolicyAccessFacts,
    QueryHandlingAction,
    SEMANTIC_UNDERSTANDING_UNAVAILABLE,
    SlotResolutionFacts,
    decide_query_handling,
)
from app.domain.query_routing.routing_preference import (
    RoutingPreferenceDecision,
    RoutingPreferencePolicy,
    SelectionAwareRoutingPolicy,
)
from app.domain.query_routing.route_plan import (
    EvidenceRequirement,
    GoalSpec,
    ScopeIntent,
    ScopeIntentV2,
)
from app.domain.query_routing.scope_grant import (
    AuthorizedScopeGrant,
    KNOWLEDGE_RECORD_GOAL_TYPES,
    has_structured_file_lookup_binding,
)
from app.domain.reporting.request_plan_v1 import (
    AdHocReportRequestV1,
    StandardReportRequestV1,
)
from app.domain.reporting.request_plan_v2 import StandardReportRequestV2
from app.domain.query_routing.scope_registry_provider import ScopeRegistryProvider
from app.domain.query_routing.scope_registry_provider import (
    EntityResolvingScopeRegistryProvider,
    ScopeRegistryContext,
    ScopeRegistryVersionUnavailable,
    SourceBindingVersionedScopeRegistryProvider,
    source_binding_version as _source_binding_version,
)
from app.domain.agent_run.goal_execution_resolution import (
    execution_compatibility_for_goals as _execution_compatibility,
)

if TYPE_CHECKING:
    from app.domain.query_routing.original_goal_context import OriginalGoalRoutingContextV1

_FIXED_OFFSET_TIMEZONES: dict[str, tzinfo] = {
    "UTC": timezone.utc,
    "Etc/UTC": timezone.utc,
    "Asia/Shanghai": timezone(timedelta(hours=8), name="Asia/Shanghai"),
    "Asia/Singapore": timezone(timedelta(hours=8), name="Asia/Singapore"),
    "Asia/Tokyo": timezone(timedelta(hours=9), name="Asia/Tokyo"),
}
_COMPOSITE_INTENT_RE = re.compile(
    r"(?:并且|同时|以及|并(?=(?:解释|说明|分析|总结|生成|查询|检索|对比)))"
)
_ORDER_COMPARISON_RE = re.compile(r"核对|对账|比对|对照|对比")
_DOCUMENT_REFERENCE_RE = re.compile(
    r"[《【「“\"<]|\.[a-z][a-z0-9]{0,7}(?![a-z0-9])|全文|原文|通读|研读|阅读"
    r"|(?:这|那|该|此|上[述一]|前述|所选)(?:份|篇|本|书|文档|文件|资料|报告|制度|标准|合同)"
    r"|(?:依据|参照|对照|按照|根据)[^，,。！？!?；;\n]{0,40}?(?:报告|制度|标准|合同)(?:的规定|中|里|[，,])",
    re.IGNORECASE,
)
_DOCUMENT_SUBJECT_RE = re.compile(
    r"(?:文档|文件|附件|手册|报告|指南|说明书|表格|工作簿|课件|合同|纪要|文章|文献|书籍|文本)[。！？!?]?$"
)


class _RequestTimezoneUnavailable(ValueError):
    """The requested zone cannot be resolved without guessing DST rules."""


class GoalRoutingResult(BaseModel):
    """Internal QR-08 result; RoutePlan composition remains a later boundary."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: Literal["disabled", "proceed", "clarify", "reject"]
    handling_action: QueryHandlingAction | None = None
    candidate: UnderstandingCandidate | None = None
    resolved: ResolvedUnderstanding | None = None
    goals: tuple[GoalSpec, ...] = Field(default_factory=tuple, max_length=32)
    scope_intent: ScopeIntent | None = None
    grant: AuthorizedScopeGrant | None = None
    report_request: (
        StandardReportRequestV2 | StandardReportRequestV1 | AdHocReportRequestV1 | None
    ) = None
    reason_codes: tuple[str, ...] = Field(default_factory=tuple, max_length=32)
    missing_requirements: tuple[str, ...] = Field(default_factory=tuple, max_length=32)

    @model_validator(mode="after")
    def _validate_result_shape(self) -> "GoalRoutingResult":
        if self.status == "disabled" and any(
            (
                self.candidate,
                self.resolved,
                self.goals,
                self.scope_intent,
                self.grant,
                self.report_request,
            )
        ):
            raise ValueError("disabled routing cannot expose partial routing state")
        if self.status == "proceed":
            if not self.goals or self.scope_intent is None or self.grant is None:
                raise ValueError("proceed requires goals, scope intent and scope grant")
            if self.grant.scope_outcome not in {"full", "partial"}:
                raise ValueError("proceed requires full or partial authorization")
            if self.missing_requirements:
                raise ValueError("proceed cannot contain blocking requirements")
        if self.status == "clarify" and not self.missing_requirements:
            raise ValueError("clarify requires a missing requirement")
        rule_denied = (
            self.status == "reject"
            and self.handling_action is None
            and self.reason_codes == ("DATA_QUERY_RULE_FORBIDDEN",)
            and self.grant is None
            and not self.missing_requirements
        )
        if (
            self.status == "reject"
            and not rule_denied
            and self.handling_action
            not in {
                "unsupported",
                "unavailable",
            }
        ):
            if self.grant is None or self.grant.scope_outcome not in {"partial", "denied"}:
                raise ValueError("policy reject requires a limited or denied scope grant")
        if self.handling_action == "unsupported":
            if self.status != "reject" or self.grant is not None or self.missing_requirements:
                raise ValueError("unsupported routing must be a grant-free terminal reject")
        if self.handling_action == "unavailable":
            if (
                self.status != "reject"
                or self.grant is not None
                or self.missing_requirements
                or self.reason_codes
                not in {
                    (SEMANTIC_UNDERSTANDING_UNAVAILABLE,),
                    (REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE,),
                    ("DATA_QUERY_RULE_UNAVAILABLE",),
                }
            ):
                raise ValueError(
                    "unavailable routing must be a retryable grant-free terminal reject"
                )
        return self


@dataclass(frozen=True, slots=True)
class MultiGoalRoutingCandidateV1:
    """Request-local QR result; neither a Grant nor Execution permission."""

    resolved: ResolvedGoalsV1
    goal_ids: Mapping[str, str]
    requirement_ids: Mapping[str, str]
    goal_registry: GoalRegistry
    authorization: AuthorizedScopeService


class GoalRoutingService:
    """Turn one top-level context packet into governed semantic goals and scope."""

    def __init__(
        self,
        *,
        goal_registry: GoalRegistry,
        agent_registry: AgentRunRegistry,
        semantic_understanding: SemanticUnderstanding,
        reference_date: date,
        goal_routing_enabled: bool,
        authorized_scope_enabled: bool,
        multi_goal_route_entry_enabled: bool = False,
        goal_execution_feedback_enabled: bool = False,
        document_catalog_goal_enabled: bool = False,
        document_full_text_goal_enabled: bool = False,
        legacy_hybrid_enabled: bool = True,
        knowledge_record_enabled: bool = False,
        automatic_record_source_binding_enabled: bool = False,
        record_range_lookup_enabled: bool = False,
        semantic_task_context_enabled: bool = False,
        analysis_clarification_enabled: bool = False,
        registered_record_query_types: frozenset[DbQueryType] = frozenset(),
        record_query_source_bindings: dict[DbQueryType, str] | None = None,
        governed_order_range_lookup_enabled: bool = False,
        compact_date_range_enabled: bool = False,
        relative_time_enabled: bool = False,
        attachment_full_text_analysis_enabled: bool = False,
        attachment_targeted_retrieval_enabled: bool = False,
        sales_report_specialist_enabled: bool = False,
        order_calculation_enabled: bool = False,
        governed_standard_reports_v1_enabled: bool = False,
        sales_report_interaction_v1_enabled: bool = False,
        governed_logistics_reports_v1_enabled: bool = False,
        clock: Callable[[], datetime],
        grant_id_factory: Callable[[], str],
        routing_preference_policy: RoutingPreferencePolicy | None = None,
        scope_registry_provider: ScopeRegistryProvider | None = None,
        resource_authorization_runtime: ResourceAuthorizationRuntimeService | None = None,
        eligible_knowledge_base_resolver: EligibleKnowledgeBaseResolver | None = None,
        knowledge_snapshot_service: AuthorizedKnowledgeBaseSnapshotService | None = None,
        knowledge_base_semantic_selector: Any | None = None,
        knowledge_base_semantic_routing_enabled: bool = False,
        temporary_attachment_scope_resolver: TemporaryAttachmentScopeResolver | None = None,
        historical_analysis_authorizer: HistoricalAnalysisRoutingAuthorizer | None = None,
    ) -> None:
        self._goal_registry = goal_registry
        self._agent_registry = agent_registry
        self._understanding = semantic_understanding
        self._source_reference_date = reference_date
        self._compact_date_range_enabled = compact_date_range_enabled
        self._relative_time_enabled = relative_time_enabled
        self._attachment_full_text_analysis_enabled = attachment_full_text_analysis_enabled
        self._attachment_targeted_retrieval_enabled = attachment_targeted_retrieval_enabled
        self._sales_report_specialist_enabled = sales_report_specialist_enabled
        self._order_calculation_enabled = order_calculation_enabled
        self._governed_standard_reports_v1_enabled = governed_standard_reports_v1_enabled
        self._sales_report_interaction_enabled = sales_report_interaction_v1_enabled
        self._report_request_resolver = ReportRequestResolver(
            logistics_reports_enabled=governed_logistics_reports_v1_enabled,
            sales_interaction_enabled=sales_report_interaction_v1_enabled,
        )
        self._scope_registry_provider = scope_registry_provider
        self._goal_routing_enabled = goal_routing_enabled
        self._authorized_scope_enabled = authorized_scope_enabled
        self._multi_goal_route_entry_enabled = multi_goal_route_entry_enabled
        self._goal_execution_feedback_enabled = goal_execution_feedback_enabled
        self._document_catalog_goal_enabled = document_catalog_goal_enabled
        self._document_full_text_goal_enabled = document_full_text_goal_enabled
        self._legacy_hybrid_enabled = legacy_hybrid_enabled
        self._knowledge_record_enabled = knowledge_record_enabled
        self._automatic_record_source_binding_enabled = automatic_record_source_binding_enabled
        self._record_range_lookup_enabled = record_range_lookup_enabled
        self._semantic_task_context_enabled = semantic_task_context_enabled
        self._analysis_clarification_enabled = analysis_clarification_enabled
        self._registered_record_query_types = frozenset(registered_record_query_types)
        self._governed_order_range_lookup_enabled = governed_order_range_lookup_enabled
        self._record_query_source_bindings = (
            dict(record_query_source_bindings) if record_query_source_bindings is not None else None
        )
        self._clock = clock
        self._grant_id_factory = grant_id_factory
        self._routing_preference_policy = routing_preference_policy or SelectionAwareRoutingPolicy()
        self._resource_authorization_runtime = resource_authorization_runtime
        self._eligible_knowledge_base_resolver = eligible_knowledge_base_resolver
        self._knowledge_snapshot_service = knowledge_snapshot_service
        self._knowledge_base_semantic_selector = knowledge_base_semantic_selector
        self._knowledge_base_semantic_routing_enabled = knowledge_base_semantic_routing_enabled
        self._temporary_attachment_scope_resolver = temporary_attachment_scope_resolver
        self._historical_analysis_authorizer = historical_analysis_authorizer
        self._data_query_rule_guard = None
        self.lf_detail_rule_access = None
        self.product_linkage_enabled = False
        self.attachment_shipment_continuation_enabled = False
        self._single_lf_projection_enabled = False
        self._logistics_projection_enabled = False
        self._resumable_lf_slots = False

    def attach_data_query_rule_guard(
        self,
        guard: Callable[[QueryEnvelope, tuple[str, ...]], None],
        *,
        enable_single_lf_projection: bool = False,
        enable_logistics_projection: bool = False,
        goal_analytics_available: bool = False,
    ) -> None:
        self._data_query_rule_guard = guard
        self._single_lf_projection_enabled = enable_single_lf_projection
        self._logistics_projection_enabled = enable_logistics_projection
        self._resumable_lf_slots = self._semantic_task_context_enabled and goal_analytics_available

    def mixed_attachment_manifest(self, envelope, refs):
        if (
            not self.attachment_shipment_continuation_enabled
            or self._temporary_attachment_scope_resolver is None
        ):
            raise ValueError("MIXED_TASK_UNAVAILABLE")
        return self._temporary_attachment_scope_resolver.resolve(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            attachment_refs=refs,
        ).manifest_set_hash

    def _registry_for_envelope(self, envelope: QueryEnvelope) -> AgentRunRegistry:
        context = ScopeRegistryContext(
            actor_id=envelope.actor_context.actor_id,
            role=envelope.actor_context.role,
            workspace_preference=envelope.workspace_preference,
            authorization_revision=envelope.actor_context.authorization_revision,
            auth_session_id=envelope.actor_context.auth_session_id,
            identity_version=envelope.actor_context.identity_version,
            primary_department_id=envelope.actor_context.primary_department_id,
        )
        provider = self._scope_registry_provider
        if provider is None:
            return self._agent_registry
        if isinstance(provider, SourceBindingVersionedScopeRegistryProvider):
            return provider.snapshot_for_source_binding_version(
                envelope.runtime_snapshot.source_binding_version,
                context,
            )
        registry = provider.snapshot(context)
        expected = envelope.runtime_snapshot.source_binding_version
        actual = _source_binding_version(registry)
        if actual != expected:
            raise ScopeRegistryVersionUnavailable("source binding version is unavailable")
        return registry

    def route(
        self,
        *,
        packet: ContextPacket,
        envelope: QueryEnvelope,
        lineage: TraceLineageRecorder | None = None,
        attachment_capability: bool = False,
        attachment_candidate_verification: bool = False,
        verified_attachment_child: bool = False,
        after_reply: bool = False,
    ) -> GoalRoutingResult | MultiGoalRoutingCandidateV1 | AttachmentShipmentSelection:
        if attachment_candidate_verification and (
            not attachment_capability or not self._attachment_full_text_analysis_enabled
        ):
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                reason_codes=("ATTACHMENT_CANDIDATE_VERIFICATION_UNAVAILABLE",),
            )
        if attachment_capability:
            slots = extract_slots(envelope.query_input.raw_query)
            if (
                not envelope.requested_resources.attachment_refs
                or envelope.requested_resources.knowledge_base_ids
                or envelope.requested_resources.document_ids
                or (slots.order_number or slots.express_no or slots.driver_name)
                and (not self.attachment_shipment_continuation_enabled or verified_attachment_child)
                or isinstance(envelope, QueryEnvelopeV3)
                and envelope.network_context.answer_method == "web_search"
            ):
                return GoalRoutingResult(
                    status="reject",
                    handling_action="unsupported",
                    reason_codes=("ATTACHMENT_CAPABILITY_SCOPE_INVALID",),
                )
        if not self._goal_routing_enabled:
            return GoalRoutingResult(
                status="disabled",
                reason_codes=("GOAL_ROUTING_DISABLED",),
            )

        report_version_error = report_request_version_error(envelope)
        if report_version_error:
            return GoalRoutingResult(
                status="reject", handling_action="unsupported", reason_codes=(report_version_error,)
            )

        if packet.query_plan.action == "clarify" and not packet.query_plan.router_required:
            missing = "entity" if packet.query_plan.rule_hit == "ambiguous_pronoun" else "objective"
            if packet.query_plan.rule_hit in {
                ATTACHMENT_MONTH_RECALCULATION,
                CROSS_SESSION_ATTACHMENT,
            }:
                missing = packet.query_plan.rule_hit
            return GoalRoutingResult(
                status="clarify",
                handling_action="clarify",
                missing_requirements=(missing,),
                reason_codes=("CLARIFY_QUERY_PLAN",),
            )

        if self._multi_goal_route_entry_enabled and (
            has_historical_analysis_ref(envelope)
            or (
                isinstance(envelope, QueryEnvelopeV3)
                and envelope.network_context.answer_method == "web_search"
                and not self._goal_execution_feedback_enabled
            )
            or envelope.requested_resources.attachment_refs
            and (
                envelope.requested_resources.knowledge_base_ids
                or envelope.requested_resources.document_ids
            )
        ):
            # Mixed resources still lack a verified per-Goal binding. A pure
            # attachment request must prove its singleton semantics below.
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                reason_codes=("MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE",),
            )

        if (
            isinstance(envelope, QueryEnvelopeV3)
            and envelope.network_context.answer_method == "web_search"
        ):
            return self._route_web_search(packet=packet, envelope=envelope, lineage=lineage)

        raw = envelope.query_input.raw_query
        # A missing exclusive source cannot be substituted by a model-selected
        # business or knowledge goal, including the deterministic shortcuts below.
        if (
            self._multi_goal_route_entry_enabled
            and not envelope.requested_resources.attachment_refs
            and requires_attachment_only(raw)
        ):
            return GoalRoutingResult(
                status="clarify",
                handling_action="clarify",
                missing_requirements=(ATTACHMENT_SELECTION,),
                reason_codes=("ATTACHMENT_SELECTION_REQUIRED",),
            )
        grade_history = (
            packet.recent_window if packet.query_plan.rule_hit == ORDER_GRADE_REFERENCE else ()
        )
        if (
            self._multi_goal_route_entry_enabled
            and any(goal.goal_type == ORDER_GRADE_GOAL for goal in self._goal_registry.goals)
            and envelope.workspace_preference != "knowledge"
            and envelope.requested_resources.selection_mode in {"auto", "all_authorized"}
            and envelope.delivery_preference.mode != "report"
            and packet.effective_query == raw
            and is_order_grade_request(raw, grade_history)
        ):
            return self._prepare_multi_goal_v2(
                candidate=UnderstandingCandidateV2(
                    workspace_candidate="business",
                    task_candidate=ORDER_GRADE_GOAL,
                    intent_families=("business_lookup",),
                    confidence=1.0,
                    deliverable_spec=DeliverableSpec(response_mode="answer_only"),
                    goal_candidates=(
                        GoalUnderstandingCandidateV2(
                            candidate_id="order-grade",
                            ordinal=1,
                            goal_type=ORDER_GRADE_GOAL,
                            objective="查询销售订单登记的产品牌号",
                            standalone_query=raw,
                            requirement_span=RequirementSpanV1(
                                start=0,
                                end=len(raw),
                                text_sha256=hashlib.sha256(raw.encode()).hexdigest(),
                            ),
                            output_intent="answer",
                            confidence=1.0,
                        ),
                    ),
                ),
                packet=packet,
                envelope=envelope,
                lineage=lineage,
            )

        sales = None
        if (
            self._sales_report_specialist_enabled
            and self._attachment_full_text_analysis_enabled
            and len(envelope.requested_resources.attachment_refs) == 1
            and not (
                verified_attachment_child
                or attachment_candidate_verification
                or _has_unresolved_composite_intent(raw)
            )
            and not (
                envelope.requested_resources.knowledge_base_ids
                or envelope.requested_resources.document_ids
            )
        ):
            try:
                reference_date, _ = _time_reference_date(envelope)
            except _RequestTimezoneUnavailable:
                return GoalRoutingResult(
                    status="clarify",
                    handling_action="clarify",
                    reason_codes=("TIMEZONE_DATA_UNAVAILABLE",),
                    missing_requirements=("timezone",),
                )
            sales = attachment_sales_question(raw, reference_date)
        preference = self._routing_preference_policy.decide(
            packet=packet,
            envelope=envelope,
        )
        order_review = OrderReviewWindow()
        sales_turn = (
            SalesTurn(window=SalesReviewWindow(after_reply=after_reply))
            if self.review_enabled and self._semantic_task_context_enabled
            else None
        )
        try:
            prepared = self._prepare_candidate(
                packet,
                envelope,
                preference,
                lineage=lineage,
                sales=sales,
                order_review=order_review,
                sales_turn=sales_turn,
                attachment_capability=attachment_capability,
                attachment_candidate_verification=attachment_candidate_verification,
                verified_attachment_child=verified_attachment_child,
            )
        except MultiGoalUnderstandingError as exc:
            if not self._multi_goal_route_entry_enabled:
                raise
            return GoalRoutingResult(
                status="reject", handling_action="unsupported", reason_codes=(exc.code,)
            )
        if isinstance(
            prepared, (GoalRoutingResult, AttachmentShipmentSelection, MultiGoalRoutingCandidateV1)
        ):
            return prepared
        (
            candidate,
            fallback_reason,
            lf_subject_ref,
            fixed_report_scope,
            report_resolution,
        ) = prepared
        if (
            packet.query_plan.rule_hit == CONTEXT_DEPENDENT_FALLBACK
            and packet.analysis_anchor
            and (
                not isinstance(candidate, UnderstandingCandidateV2)
                or len(candidate.goal_candidates) != 1
                or candidate.unmapped_requirements
                or candidate.goal_candidates[0].analysis_followup != "replace_threshold"
            )
        ):
            return GoalRoutingResult(
                status="clarify",
                handling_action="clarify",
                missing_requirements=("objective",),
                reason_codes=("CLARIFY_QUERY_PLAN",),
            )
        if (
            isinstance(candidate, UnderstandingCandidateV2)
            and self._single_lf_projection_enabled
            and not self._resumable_lf_slots
            and self._multi_goal_route_entry_enabled
            and packet.query_plan.action != "memory_read"
            and preference.constraint not in {"knowledge", "business_identifier"}
            and not has_historical_analysis_ref(envelope)
            and not (
                envelope.requested_resources.knowledge_base_ids
                or envelope.requested_resources.document_ids
                or envelope.requested_resources.attachment_refs
            )
            and envelope.delivery_preference.mode != "report"
        ):
            try:
                projection_date, _ = _time_reference_date(envelope)
                lf_candidate = _single_lf_sales_v2_candidate(
                    candidate,
                    packet.effective_query,
                    reference_date=projection_date,
                    compact_date_ranges=self._compact_date_range_enabled,
                    relative_time=self._relative_time_enabled,
                    include_logistics=self._logistics_projection_enabled,
                    require_complete_slots=self._resumable_lf_slots,
                )
            except _RequestTimezoneUnavailable:
                lf_candidate = None
            if lf_candidate is not None:
                _record_candidate(lineage, candidate)
                candidate = lf_candidate
                metric = select_lf_metric_intent(packet.effective_query)
                lf_subject_ref = metric.subject_ref if metric is not None else None
                fallback_reason = ("LF_SINGLE_GOAL_V2_VERIFIED",)
        if isinstance(candidate, UnderstandingCandidateV2):
            if self._multi_goal_route_entry_enabled:
                direct_candidate = _single_social_v2_candidate(candidate, packet.effective_query)
                registered = {item.goal_type for item in self._goal_registry.goals}
                logging.getLogger(__name__).info(
                    "v2 routing candidate request_id=%s families=%s goals=%s unmapped=%s "
                    "direct_conversation=%s subjects=%s constraints=%s output=%s query_rewritten=%s "
                    "goal_outputs=%s document_purposes=%s",
                    envelope.request_context.request_id,
                    tuple(item.value for item in candidate.intent_families),
                    tuple(
                        item.goal_type if item.goal_type in registered else "<unregistered>"
                        for item in candidate.goal_candidates
                    ),
                    tuple(item.safe_reason_code for item in candidate.unmapped_requirements),
                    direct_candidate is not None,
                    sum(len(item.subject_mentions) for item in candidate.goal_candidates),
                    sum(len(item.per_goal_constraints) for item in candidate.goal_candidates),
                    candidate.desired_output,
                    packet.effective_query.strip() != envelope.query_input.raw_query.strip(),
                    tuple(item.output_intent for item in candidate.goal_candidates),
                    tuple(item.document_answer_purpose for item in candidate.goal_candidates),
                )
                if direct_candidate is None:
                    return self._prepare_multi_goal_v2(
                        candidate=_keep_knowledge_topic_as_answer(candidate, packet, envelope),
                        packet=packet,
                        envelope=envelope,
                        lineage=lineage,
                        sales_turn=sales_turn,
                    )
                _record_candidate(lineage, candidate)
                candidate = direct_candidate
                fallback_reason = ("SOCIAL_SINGLE_GOAL_V2_VERIFIED",)
            else:
                # Flag-off preserves the reviewed v1 compatibility boundary.
                return GoalRoutingResult(
                    status="reject",
                    handling_action="unsupported",
                    reason_codes=("MULTI_GOAL_ROUTE_PLAN_UNAVAILABLE",),
                )
        attachment_context_requested = bool(envelope.requested_resources.attachment_refs)
        mapping_origin: Literal["explicit_candidate", "taxonomy"] = "explicit_candidate"
        preference_reason = (
            () if attachment_context_requested else tuple(filter(None, (preference.reason_code,)))
        )
        if (
            not attachment_context_requested
            and preference.constraint == "business_identifier"
            and "REQUIREMENT_EXPLANATION_ONLY" not in fallback_reason
        ):
            if candidate.goal_candidates or not _has_unresolved_composite_intent(
                packet.effective_query
            ):
                candidate, constraint_reason = _apply_business_identifier_constraint(
                    candidate=candidate,
                    query=packet.effective_query,
                    business_identifier=preference.business_identifier or "",
                    registry=self._goal_registry,
                )
                adjudication = adjudicate_business_identifier_candidate(
                    candidate,
                    packet.effective_query,
                    business_identifier_present=True,
                )
                candidate = adjudication.candidate
                fallback_reason = (
                    constraint_reason,
                    *adjudication.reason_codes,
                )
        elif (
            not attachment_context_requested
            and preference.constraint == "knowledge"
            and _candidate_requests_business(
                candidate,
                self._goal_registry,
            )
        ):
            candidate = _knowledge_candidate(packet.effective_query)
            preference_reason = (
                *preference_reason,
                "EXPLICIT_KNOWLEDGE_GOAL_OVERRIDE",
            )
        if not candidate.goal_candidates:
            taxonomy_candidate = _taxonomy_candidate(candidate, packet.effective_query)
            if taxonomy_candidate is not None:
                candidate = taxonomy_candidate
                mapping_origin = "taxonomy"
            elif _is_classified_candidate(candidate):
                _record_candidate(lineage, candidate)
                decision = decide_query_handling(
                    candidate=candidate,
                    goal_mapping=GoalMappingFacts(
                        mapping_origin="none",
                        all_registered=True,
                        dag_valid=True,
                    ),
                    slot_resolution=SlotResolutionFacts(),
                    execution_compatibility=ExecutionCompatibility(outcome="not_applicable"),
                    policy_access=PolicyAccessFacts(outcome="not_evaluated"),
                )
                return GoalRoutingResult(
                    status="reject" if decision.action == "unsupported" else "clarify",
                    handling_action=decision.action,
                    candidate=candidate,
                    reason_codes=decision.reason_codes,
                    missing_requirements=decision.missing_requirements,
                )
            else:
                fallback_candidate = _deterministic_fallback(packet, envelope, preference)
                if fallback_candidate is None:
                    _record_candidate(lineage, candidate)
                    return GoalRoutingResult(
                        status="reject",
                        handling_action="unavailable",
                        reason_codes=(SEMANTIC_UNDERSTANDING_UNAVAILABLE,),
                    )
                candidate = fallback_candidate
                fallback_reason = ("DETERMINISTIC_GOAL_FALLBACK",)

        # Singleton recovery already recorded the authoritative V2 artifact;
        # the explicit native projection is not a second understanding stage.
        if not {
            "ATTACHMENT_SINGLE_GOAL_V2_VERIFIED",
            "SOCIAL_SINGLE_GOAL_V2_VERIFIED",
            "LF_SINGLE_GOAL_V2_VERIFIED",
        }.intersection(fallback_reason):
            _record_candidate(lineage, candidate)
        try:
            time_reference_date, timezone_reason = _time_reference_date(envelope)
        except _RequestTimezoneUnavailable:
            return GoalRoutingResult(
                status="clarify",
                handling_action="clarify",
                candidate=candidate,
                reason_codes=("TIMEZONE_DATA_UNAVAILABLE",),
                missing_requirements=("timezone",),
            )
        try:
            registry = self._registry_for_envelope(envelope)
        except ScopeRegistryVersionUnavailable:
            return GoalRoutingResult(
                status="clarify",
                handling_action="clarify",
                candidate=candidate,
                reason_codes=("SOURCE_BINDING_VERSION_UNAVAILABLE",),
                missing_requirements=("source_binding_version",),
            )
        record_source_id = None
        record_query = packet.effective_query
        record_knowledge_pair = (
            self._knowledge_record_enabled
            and tuple(sorted(goal.goal_type for goal in candidate.goal_candidates))
            == KNOWLEDGE_RECORD_GOAL_TYPES
        )
        if record_knowledge_pair:
            record_query = next(
                goal.standalone_query
                for goal in candidate.goal_candidates
                if goal.goal_type == "business.order.lookup"
            )
        if (
            self._record_query_source_bindings is not None
            and any(item.goal_type == "business.order.lookup" for item in candidate.goal_candidates)
            and (
                (record_knowledge_pair)
                or not (
                    envelope.requested_resources.knowledge_base_ids
                    or envelope.requested_resources.document_ids
                    or envelope.requested_resources.attachment_refs
                )
            )
        ):
            record_source_id = self._record_query_source_bindings.get(
                extract_slots(record_query).query_type
            )
        source_binding_registry = _SourceBindingAdapter(
            registry,
            source_id=record_source_id or lf_authorization_source(lf_subject_ref),
        )
        entity_registry = (
            self._scope_registry_provider.entity_resolver(registry)
            if isinstance(
                self._scope_registry_provider,
                EntityResolvingScopeRegistryProvider,
            )
            else registry
        )
        resolver = DeterministicResolver(
            entity_registry=entity_registry,
            source_binding_registry=source_binding_registry,
            reference_date=time_reference_date,
            compact_date_range_enabled=self._compact_date_range_enabled,
            relative_time_enabled=self._relative_time_enabled,
        )
        entity_projection = {}
        if record_knowledge_pair:
            try:
                entity_projection = _record_knowledge_entity_projection(
                    candidate,
                    packet.effective_query,
                    entity_registry,
                )
            except ValueError:
                return GoalRoutingResult(
                    status="clarify",
                    handling_action="clarify",
                    candidate=candidate,
                    reason_codes=("GOAL_REQUIREMENT_UNRESOLVED",),
                    missing_requirements=("entity",),
                )
            preference_reason = (*preference_reason, "KNOWLEDGE_RECORD_ENTITY_SCOPE_PARTITIONED")
        resolved = resolver.resolve(candidate, packet, **entity_projection)
        if fixed_report_scope:
            resolved = _bind_fixed_sales_monthly_report_scope(resolved)
        elif report_resolution is not None:
            resolved = _bind_governed_report_scope(resolved, report_resolution)
        if (
            candidate.workspace_candidate == "knowledge"
            and resolved.time_range is not None
            and time_reference_date != self._source_reference_date
        ):
            resolved = resolved.model_copy(
                update={
                    "deterministic_rule_hits": [
                        *resolved.deterministic_rule_hits,
                        "KNOWLEDGE_REQUEST_TIME_REFERENCE",
                        *([timezone_reason] if timezone_reason is not None else []),
                    ]
                }
            )
        _record_resolved(lineage, resolved)
        preserve_unresolved_knowledge_term = (
            "entity" in resolved.missing_slots
            and _can_preserve_unresolved_knowledge_term(
                candidate=candidate,
                envelope=envelope,
                registry=self._goal_registry,
            )
        )
        if "entity" in resolved.missing_slots and not preserve_unresolved_knowledge_term:
            return GoalRoutingResult(
                status="clarify",
                handling_action="clarify",
                candidate=candidate,
                resolved=resolved,
                reason_codes=("GOAL_REQUIREMENT_UNRESOLVED",),
                missing_requirements=("entity",),
            )
        if preserve_unresolved_knowledge_term:
            preference_reason = (
                *preference_reason,
                "UNRESOLVED_KNOWLEDGE_TERM_PRESERVED",
            )
        if (
            "LF_SINGLE_GOAL_V2_VERIFIED" in fallback_reason
            and analytical_metric_status(packet.effective_query) == "unconfirmed"
        ):
            return GoalRoutingResult(
                status="clarify",
                handling_action="clarify",
                candidate=candidate,
                resolved=resolved,
                reason_codes=("GOAL_REQUIREMENT_UNRESOLVED",),
                missing_requirements=("objective",),
            )
        goal_build = self._build_goals(
            request_id=envelope.request_context.request_id,
            candidate=candidate,
            resolved=resolved,
            attachment_refs=envelope.requested_resources.attachment_refs,
        )
        if isinstance(goal_build, tuple) and goal_build and isinstance(goal_build[0], str):
            if goal_build == ("registered_goal",):
                return GoalRoutingResult(
                    status="reject",
                    handling_action="unsupported",
                    candidate=candidate,
                    resolved=resolved,
                    reason_codes=("CAPABILITY_NOT_AVAILABLE",),
                )
            return GoalRoutingResult(
                status="clarify",
                handling_action="clarify",
                candidate=candidate,
                resolved=resolved,
                reason_codes=("GOAL_REQUIREMENT_UNRESOLVED",),
                missing_requirements=goal_build,
            )
        goals = goal_build
        if not goals:
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                candidate=candidate,
                resolved=resolved,
                reason_codes=("CAPABILITY_NOT_AVAILABLE",),
            )

        if sales is not None and sales.route_code in fallback_reason:
            if len(goals) != 1 or goals[0].goal_type != TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL:
                return GoalRoutingResult(
                    status="reject",
                    handling_action="unsupported",
                    reason_codes=("ATTACHMENT_SALES_GOAL_MISMATCH",),
                )
            goals = (goals[0].model_copy(update={"attachment_sales_question": sales}),)
        goal_types = tuple(goal.goal_type for goal in goals)
        goal_type_facts = tuple(dict.fromkeys(goal_types))
        direct_answer = goal_types == ("conversation.social_reply",)
        scope_intent = (
            _direct_answer_scope_intent(resolved)
            if direct_answer
            else _scope_intent(envelope, resolved)
        )
        if not self._authorized_scope_enabled:
            return GoalRoutingResult(
                status="clarify",
                handling_action="clarify",
                candidate=candidate,
                resolved=resolved,
                goals=goals,
                scope_intent=scope_intent,
                report_request=(
                    report_resolution.request if report_resolution is not None else None
                ),
                reason_codes=("AUTHORIZED_SCOPE_DISABLED",),
                missing_requirements=("authorized_scope",),
            )

        if (
            self._data_query_rule_guard is not None
            and lf_subject_ref in {"sales_order", "logistics_shipment"}
            and "business.descriptive_analysis" in goal_types
            and not has_historical_analysis_ref(envelope)
        ):
            from app.domain.db.catalog import P0_SALES_DEFAULT_METRIC_IDS

            report_request = report_resolution.request if report_resolution else None
            sales_report = (
                (
                    isinstance(report_request, StandardReportRequestV1)
                    and report_request.report_family_id == "sales_standard_v1"
                )
                or fixed_report_scope
                and report_request is None
            )
            metric = (
                None
                if report_resolution is not None or sales_report
                else select_lf_metric_intent(packet.effective_query)
            )
            rule_ids = (
                P0_SALES_DEFAULT_METRIC_IDS
                if sales_report
                else ((metric.metric_id,) if metric is not None else ())
            )
            if rule_ids:
                try:
                    self._data_query_rule_guard(envelope, tuple(rule_ids))
                except PermissionError:
                    return GoalRoutingResult(
                        status="reject",
                        reason_codes=("DATA_QUERY_RULE_FORBIDDEN",),
                    )
                except Exception:
                    return GoalRoutingResult(
                        status="reject",
                        handling_action="unavailable",
                        reason_codes=("DATA_QUERY_RULE_UNAVAILABLE",),
                    )

        # Use the same request-pinned registry as entity resolution. Creating a
        # static adapter prevents a concurrent publish from widening/narrowing
        # this request's ScopeGrant after the envelope was frozen.
        issued_at = self._clock()
        grant = self._authorization_service(registry).authorize(
            envelope=envelope,
            goal_types=goal_types,
            resolved=resolved,
            grant_id=self._grant_id_factory(),
            issued_at=issued_at,
            lf_subject_ref=lf_subject_ref,
            record_query_type=extract_slots(record_query).query_type,
        )
        if self._resource_authorization_runtime is not None:
            try:
                runtime_authorization = self._resource_authorization_runtime.decorate(
                    envelope=envelope,
                    grant=grant,
                    issued_at=issued_at,
                )
            except RuntimeResourceAuthorizationUnavailable as exc:
                denied_grant = grant.model_copy(
                    update={
                        "authorized_goal_types": (),
                        "authorized_capability_ids": (),
                        "authorized_source_ids": (),
                        "authorized_entity_ids": (),
                        "knowledge_base_ids": (),
                        "document_ids": (),
                        "attachment_refs": (),
                        "row_policy_refs": (),
                        "field_policy_refs": (),
                        "scope_outcome": "denied",
                        "limitation_codes": (),
                        "denied_reason_codes": (str(exc),),
                    }
                )
                return GoalRoutingResult(
                    status="reject",
                    handling_action="reject",
                    candidate=candidate,
                    resolved=resolved,
                    goals=goals,
                    scope_intent=scope_intent,
                    grant=denied_grant,
                    report_request=(
                        report_resolution.request if report_resolution is not None else None
                    ),
                    reason_codes=(str(exc),),
                )
            grant = runtime_authorization.grant
        if has_historical_analysis_ref(envelope):

            def unavailable_report() -> GoalRoutingResult:
                return GoalRoutingResult(
                    status="reject",
                    handling_action="unavailable",
                    candidate=candidate,
                    resolved=resolved,
                    goals=goals,
                    scope_intent=scope_intent,
                    reason_codes=(REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE,),
                )

            if self._historical_analysis_authorizer is None:
                return unavailable_report()
            try:
                grant, _artifact = self._historical_analysis_authorizer.authorize(
                    envelope=envelope,
                    base_grant=grant,
                )
            except HistoricalAnalysisRoutingAuthorizationUnavailable:
                return unavailable_report()
            report_resolution = self._report_request_resolver.resolve(
                envelope=envelope,
                authorized_scope_grant=grant,
            )
            if report_resolution.status != "resolved":
                return unavailable_report()
        if has_structured_file_lookup_binding(grant):
            # These are still draft Goals: the first RoutePlan is created only
            # after the original authorization has fixed the evidence source.
            goals = tuple(
                GoalSpec.model_validate(goal)
                for goal in self._build_goals(
                    request_id=envelope.request_context.request_id,
                    candidate=candidate,
                    resolved=resolved,
                    attachment_refs=envelope.requested_resources.attachment_refs,
                    structured_file_lookup=True,
                )
            )
        _record_grant(lineage, grant)
        if self._resource_authorization_runtime is not None:
            _record_shadow_authorization(
                lineage,
                grant=grant,
                comparison=runtime_authorization.shadow_comparison,
                error=runtime_authorization.shadow_error,
            )
        compatibility = _execution_compatibility(
            goal_types,
            legacy_hybrid_enabled=self._legacy_hybrid_enabled,
            knowledge_record_enabled=self._knowledge_record_enabled,
        )
        decision = decide_query_handling(
            candidate=candidate,
            goal_mapping=GoalMappingFacts(
                goal_types=goal_type_facts,
                mapping_origin=mapping_origin,
                all_registered=True,
                dag_valid=True,
            ),
            slot_resolution=SlotResolutionFacts(),
            execution_compatibility=compatibility,
            policy_access=PolicyAccessFacts(
                outcome=grant.scope_outcome,
                reason_codes=(
                    grant.denied_reason_codes
                    if grant.scope_outcome == "denied"
                    else grant.limitation_codes
                ),
            ),
        )
        if decision.action in {"reject", "unsupported"}:
            return GoalRoutingResult(
                status="reject",
                handling_action=decision.action,
                candidate=candidate,
                resolved=resolved,
                goals=goals,
                scope_intent=scope_intent,
                grant=grant if decision.action == "reject" else None,
                report_request=(
                    report_resolution.request if report_resolution is not None else None
                ),
                reason_codes=decision.reason_codes,
            )
        if (
            self._order_calculation_enabled
            and not attachment_candidate_verification
            and not verified_attachment_child
            and len(goals) == 1
            and goals[0].goal_type == TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL
            and goals[0].attachment_sales_question is None
            and len(envelope.requested_resources.attachment_refs) == 1
            and grant.attachment_refs == envelope.requested_resources.attachment_refs
            and not (
                envelope.requested_resources.knowledge_base_ids
                or envelope.requested_resources.document_ids
            )
            and goals[0].standalone_query == packet.effective_query
            and packet.effective_query.strip()
            == attachment_execution_query(packet, envelope).strip()
        ):
            replacement = packet.effective_query.strip() != raw.strip()
            proposal = None if replacement else candidate.goal_candidates[0].order_intent
            question = order_review.resolve(
                packet.effective_query,
                replacement=replacement,
                proposal=proposal,
            )
            if order_review.unclear_scope:
                if isinstance(proposal, OrderRoleLabels):
                    intent = proposal.semantics
                    logging.getLogger(__name__).info(
                        "attachment scope unresolved request_id=%s scope=%s roles=%s "
                        "source=%s measure=%s operation=%s filters=%s unresolved=%s",
                        envelope.request_context.request_id,
                        proposal.row_scope,
                        proposal.roles,
                        intent.source if intent else None,
                        intent.measure if intent else None,
                        intent.operation if intent else None,
                        len(intent.filters) if intent else None,
                        len(intent.unresolved) if intent else None,
                    )
                return GoalRoutingResult(
                    status="clarify",
                    handling_action="clarify",
                    candidate=candidate,
                    resolved=resolved,
                    goals=goals,
                    scope_intent=scope_intent,
                    grant=grant,
                    reason_codes=("ATTACHMENT_ORDER_SCOPE_UNCERTAIN",),
                    missing_requirements=("attachment_order_scope",),
                )
            if question is not None:
                goals = (goals[0].model_copy(update={"attachment_order_question": question}),)
        return GoalRoutingResult(
            status="proceed",
            handling_action=decision.action,
            candidate=candidate,
            resolved=resolved,
            goals=goals,
            scope_intent=scope_intent,
            grant=grant,
            report_request=(report_resolution.request if report_resolution is not None else None),
            reason_codes=tuple(
                dict.fromkeys(
                    [
                        *fallback_reason,
                        *preference_reason,
                        *resolved.deterministic_rule_hits,
                        *resolved.candidate_conflicts,
                        *grant.limitation_codes,
                        *decision.reason_codes,
                    ]
                )
            ),
        )

    def _authorization_service(self, registry: AgentRunRegistry) -> AuthorizedScopeService:
        return AuthorizedScopeService(
            registry,
            temporary_attachment_scope_resolver=self._temporary_attachment_scope_resolver,
            attachment_full_text_analysis_enabled=self._attachment_full_text_analysis_enabled,
            attachment_targeted_retrieval_enabled=self._attachment_targeted_retrieval_enabled,
            automatic_record_source_binding_enabled=self._automatic_record_source_binding_enabled,
            registered_record_query_types=self._registered_record_query_types,
            record_query_source_bindings=self._record_query_source_bindings,
            governed_order_range_lookup_enabled=self._governed_order_range_lookup_enabled,
            lf_detail_rule_access=self.lf_detail_rule_access,
            product_linkage_enabled=self.product_linkage_enabled,
            knowledge_record_enabled=self._knowledge_record_enabled,
            document_catalog_goal_enabled=self._document_catalog_goal_enabled,
            document_full_text_goal_enabled=self._document_full_text_goal_enabled,
            upper_grant_decorator=lambda envelope, grant, issued_at: (
                self._decorate_multi_goal_grant(
                    envelope,
                    grant,
                    issued_at,
                    registry,
                )
            ),
            knowledge_scope_narrower=lambda envelope, grant, knowledge_queries: (
                self._narrow_multi_goal_knowledge_scope(
                    envelope,
                    grant,
                    knowledge_queries,
                    registry,
                )
            ),
        )

    def _narrow_multi_goal_knowledge_scope(
        self,
        envelope: QueryEnvelope,
        grant: AuthorizedScopeGrant,
        knowledge_queries: tuple[str, ...],
        registry: AgentRunRegistry,
    ) -> AuthorizedScopeGrant:
        if (
            not self._knowledge_base_semantic_routing_enabled
            or self._knowledge_base_semantic_selector is None
            or self._knowledge_snapshot_service is None
            or len(grant.knowledge_base_ids) <= 1
        ):
            return grant
        query = "\n".join(part for part in knowledge_queries if part.strip()).strip()
        if not query:
            return grant
        capture = self._knowledge_snapshot_service.capture(
            request_id=grant.request_id,
            trace_id=grant.trace_id,
            grant=grant,
            retrieval_target_ids=grant.knowledge_base_ids,
            include_document_identities=False,
        )
        refs_by_kb = {item.kb_id: item for item in capture.snapshot.knowledge_bases}
        allowed_kb_ids = tuple(kb for kb in grant.knowledge_base_ids if kb in refs_by_kb)
        if len(allowed_kb_ids) <= 1:
            return grant
        from app.application.query_routing.knowledge_base_semantic_selector import (
            KnowledgeBaseSemanticSelectorError,
        )

        top_k = min(3, len(allowed_kb_ids))
        with observe_stage(
            "routing.knowledge_base_semantic_selection",
            eligible_count=len(allowed_kb_ids),
            top_k=top_k,
        ) as attributes:
            try:
                matches = self._knowledge_base_semantic_selector.select(
                    profile_index_version_ids_by_kb={
                        kb_id: refs_by_kb[kb_id].profile_index_version_id
                        for kb_id in allowed_kb_ids
                    },
                    query=query,
                    allowed_kb_ids=allowed_kb_ids,
                    top_k=top_k,
                    expected_profile_version_ids_by_kb={
                        kb_id: refs_by_kb[kb_id].profile_version_id for kb_id in allowed_kb_ids
                    },
                )
            except KnowledgeBaseSemanticSelectorError as exc:
                if exc.code == "KNOWLEDGE_BASE_SEMANTIC_SELECTION_UNAVAILABLE":
                    attributes.update(semantic_degraded=True, reason_code=exc.code)
                    return grant
                raise MultiGoalAuthorizationUnavailable(exc.code) from exc
            selected_kbs = tuple(
                sorted({match.kb_id for match in matches if match.kb_id in allowed_kb_ids})
            )
            if not selected_kbs:
                attributes.update(selected_count=0)
                return grant
            attributes.update(selected_count=len(selected_kbs))
        knowledge_sources = registry.enabled_sources("knowledge")
        excluded_sources = {
            source.source_id
            for source in knowledge_sources
            if not set(source.knowledge_base_ids).intersection(selected_kbs)
        }
        return type(grant).model_validate(
            grant.model_dump(mode="json")
            | {
                "knowledge_base_ids": selected_kbs,
                "authorized_source_ids": tuple(
                    source
                    for source in grant.authorized_source_ids
                    if source not in excluded_sources
                ),
            }
        )

    def _decorate_multi_goal_grant(
        self,
        envelope: QueryEnvelope,
        grant: AuthorizedScopeGrant,
        issued_at: datetime,
        registry: AgentRunRegistry,
    ) -> AuthorizedScopeGrant:
        if self._resource_authorization_runtime is not None:
            grant = self._resource_authorization_runtime.decorate(
                envelope=envelope,
                grant=grant,
                issued_at=issued_at,
            ).grant
        requested = envelope.requested_resources
        if (
            self._multi_goal_route_entry_enabled
            and self._eligible_knowledge_base_resolver is not None
            and grant.scope_outcome == "full"
            and (
                "knowledge.question_answer" in grant.authorized_goal_types
                or self._record_range_lookup_enabled
                and has_structured_file_lookup_binding(grant)
            )
            and not (
                requested.knowledge_base_ids or requested.document_ids or requested.attachment_refs
            )
        ):
            with observe_stage(
                "routing.knowledge_base_eligibility", authorized_count=len(grant.knowledge_base_ids)
            ) as attributes:
                eligible = self._eligible_knowledge_base_resolver.resolve(grant=grant)
                attributes.update(
                    runnable_count=len(eligible.knowledge_base_ids),
                    excluded_count=len(eligible.exclusions),
                    deleted_document_exclusions=sum(
                        item.reason_code == "RELEASE_CONTAINS_DELETED_DOCUMENTS"
                        for item in eligible.exclusions
                    ),
                )
            if (
                eligible.scope_grant_id != grant.grant_id
                or eligible.scope_grant_hash != grant.grant_hash
            ):
                raise MultiGoalAuthorizationUnavailable("KNOWLEDGE_BASE_ELIGIBILITY_SCOPE_MISMATCH")
            if not eligible.knowledge_base_ids:
                raise MultiGoalAuthorizationUnavailable("KNOWLEDGE_BASE_ELIGIBILITY_EMPTY")
            if not set(eligible.knowledge_base_ids).issubset(grant.knowledge_base_ids):
                raise MultiGoalAuthorizationUnavailable("AUTHORIZATION_SCOPE_CHANGED")
            targets = build_retrieval_targets(eligible.knowledge_base_ids)
            if self._knowledge_snapshot_service is None:
                raise MultiGoalAuthorizationUnavailable(
                    "KNOWLEDGE_BASE_SNAPSHOT_SOURCE_UNAVAILABLE"
                )
            capture = self._knowledge_snapshot_service.capture(
                request_id=grant.request_id,
                trace_id=grant.trace_id,
                grant=grant,
                retrieval_target_ids=targets.knowledge_base_ids,
                include_document_identities=True,
                **(
                    {"allow_structured_business_lookup": True}
                    if has_structured_file_lookup_binding(grant)
                    else {}
                ),
            )
            active_docs = {item.document_id for item in capture.document_identities}
            document_ids = tuple(doc for doc in grant.document_ids if doc in active_docs)
            if grant.document_ids and not document_ids:
                raise MultiGoalAuthorizationUnavailable("KNOWLEDGE_BASE_ELIGIBILITY_EMPTY")
            knowledge_sources = registry.enabled_sources("knowledge")
            excluded_sources = {
                source.source_id
                for source in knowledge_sources
                if not set(source.knowledge_base_ids).intersection(targets.knowledge_base_ids)
            }
            grant = type(grant).model_validate(
                grant.model_dump(mode="json")
                | {
                    "knowledge_base_ids": targets.knowledge_base_ids,
                    "document_ids": document_ids,
                    "authorized_source_ids": tuple(
                        source
                        for source in grant.authorized_source_ids
                        if source not in excluded_sources
                    ),
                }
            )
        return grant

    def continuation_authorization(
        self,
        envelope: QueryEnvelope,
    ) -> tuple[AuthorizedScopeService, GoalRegistry]:
        """Rebind a follow-up to the current request-pinned authority."""

        return self._authorization_service(
            self._registry_for_envelope(envelope)
        ), self._goal_registry

    def resolve_subject_reply(
        self,
        *,
        candidate: UnderstandingCandidateV2,
        packet: ContextPacket,
        envelope: QueryEnvelope,
    ) -> GoalRoutingResult | MultiGoalRoutingCandidateV1:
        """Resolve a continuation candidate through the ordinary deterministic slots."""
        return self._prepare_multi_goal_v2(
            candidate=candidate, packet=packet, envelope=envelope, lineage=None
        )

    @property
    def semantic_task_context_enabled(self) -> bool:
        return self._semantic_task_context_enabled

    @property
    def review_enabled(self):
        return (
            self._analysis_clarification_enabled
            and self._resumable_lf_slots
            and self._data_query_rule_guard is not None
        )

    def check_metric_choice_access(
        self, choice: MetricChoiceV1, local: ResolvedGoalV1, envelope: QueryEnvelope
    ) -> None:
        """Recheck the complete menu before exposing any of its labels."""
        try:
            registry = self._registry_for_envelope(envelope)
            if (
                not self.review_enabled
                or not local.source_binding
                or any(
                    self._analysis_source(metric, registry) != local.source_binding.binding_id
                    for metric in choice.ids
                )
            ):
                raise ValueError("LF_METRIC_CHOICE_SOURCE_INVALID")
            self._data_query_rule_guard(envelope, choice.ids)
        except Exception as exc:
            raise ValueError("LF_METRIC_CHOICE_UNAVAILABLE") from exc

    def propose_review(self, routed, grant, envelope):
        """Issue one non-executable question from server-approved monthly conditions."""
        from dataclasses import replace

        resolved = routed.resolved
        if (
            not self.review_enabled
            or len(resolved.goal_resolutions) != 1
            or resolved.candidate.unmapped_requirements
            or resolved.candidate.shared_constraints
            or grant.workspace != "business"
            or len(grant.goal_grants) != 1
            or envelope.workspace_preference == "knowledge"
            or has_historical_analysis_ref(envelope)
        ):
            return routed
        (goal,) = resolved.candidate.goal_candidates
        (local,) = resolved.goal_resolutions
        (scope,) = grant.goal_grants
        if goal.metric_alternatives:
            if (
                goal.goal_type != "business.descriptive_analysis"
                or not local.analysis_version
                or changes_metric_choice_scope(envelope.query_input.raw_query)
                or local.missing_requirements != ("objective",)
                or not local.time_scope
                or local.comparison_period
                or local.metric_id
                or local.conflicts
                or local.entity_refs
                or scope.outcome != "authorized"
                or scope.authorized_entity_ids
                or scope.knowledge_base_ids
                or scope.document_ids
                or scope.attachment_refs
                or "descriptive_analytics" not in scope.authorized_capability_ids
                or not local.source_binding
                or scope.authorized_source_ids != (local.source_binding.binding_id,)
            ):
                raise ValueError("LF_METRIC_CHOICE_SCOPE_INVALID")
            choice = MetricChoiceV1(
                goal_id=scope.goal_id,
                period=AnalysisPeriodV1.from_range(local.time_scope),
                options=named_metrics(envelope.query_input.raw_query),
            )
            if choice.labels != goal.metric_alternatives:
                raise ValueError("LF_METRIC_CHOICE_SOURCE_INVALID")
            self.check_metric_choice_access(choice, local, envelope)
            return replace(routed, resolved=resolved.model_copy(update={"metric_choice": choice}))
        if (
            not goal.recent_business_review
            or goal.goal_type != "business.descriptive_analysis"
            or not local.analysis_version
            or local.time_scope
            or local.metric_id
            or local.conflicts
            or local.entity_refs
            or goal.subject_mentions
            or goal.slot_candidates
            or goal.per_goal_constraints
            or "objective" not in local.missing_requirements
            or not set(local.missing_requirements) <= {"objective", "time_scope", "time_range"}
            or contains_unscoped_month(goal.standalone_query)
            or scope.outcome != "authorized"
            or scope.authorized_entity_ids
            or scope.knowledge_base_ids
            or scope.document_ids
            or scope.attachment_refs
            or "descriptive_analytics" not in scope.authorized_capability_ids
        ):
            return routed
        try:
            selection = select_lf_metric_request(SALES_AMOUNT)
            if (
                scope.authorized_source_ids != (selection.source_id,)
                or not local.source_binding
                or local.source_binding.binding_id != selection.source_id
            ):
                return routed
            self._data_query_rule_guard(envelope, (selection.metric_id,))
            reference, _ = _time_reference_date(envelope)
            offer = suggest_sales_review(
                reference,
                goal_id=scope.goal_id,
                requirement_id=routed.requirement_ids[local.candidate_id],
            )
        except PermissionError:
            return replace(
                routed, resolved=resolved.model_copy(update={"review_followup": "explicit"})
            )
        except Exception as exc:
            raise ValueError("LF_ANALYTICS_PROPOSAL_UNAVAILABLE") from exc
        return replace(routed, resolved=resolved.model_copy(update={"analysis_proposal": offer}))

    def interpret_pending_reply(
        self,
        query: str,
        *,
        goal_types: tuple[str, ...],
        missing: tuple[str, ...],
        target_ordinal: int,
        choice_labels: tuple[str, ...] = (),
    ):
        from app.domain.query_routing.semantic_task_context import PendingReplyDecisionV1

        if not self._semantic_task_context_enabled:
            raise MultiGoalUnderstandingError("SEMANTIC_REPLY_UNAVAILABLE")
        if choice_labels:
            return self._understanding.interpret_reply(
                query,
                goal_types=goal_types,
                missing=missing,
                target_ordinal=target_ordinal,
                choice_labels=choice_labels,
            )
        if goal_types in {
            ("business.descriptive_analysis",),
            ("business.comparison",),
        } and introduces_named_topic(query):
            return PendingReplyDecisionV1(
                schema_version="pending-reply-decision.v1",
                action="new_question",
                target_ordinal=None,
                confidence=1.0,
            )
        if (
            "objective" in missing
            and goal_types in {("business.descriptive_analysis",), ("business.comparison",)}
            and is_metric_only_reply(query)
        ):
            return PendingReplyDecisionV1(
                schema_version="pending-reply-decision.v1",
                action="supplement",
                target_ordinal=target_ordinal,
                confidence=1.0,
            )
        return self._understanding.interpret_reply(
            query,
            goal_types=goal_types,
            missing=missing,
            target_ordinal=target_ordinal,
        )

    def resolve_slot_reply(
        self,
        *,
        source: OriginalGoalRoutingContextV1,
        candidate_id: str,
        requirement: str,
        envelope: QueryEnvelope,
        reply_text: str | None = None,
        correction: bool = False,
        original_source: OriginalGoalRoutingContextV1 | None = None,
        metric_id_candidate: str | None = None,
        metric_span=None,
        presentation=None,
        review_action=None,
        displayed=None,
        analysis_edit=None,
    ) -> tuple[MultiGoalRoutingCandidateV1, ContextPacket]:
        """Resolve one pinned reply using the existing deterministic resolver only."""

        from app.domain.query_routing.original_goal_context import OriginalGoalRoutingContextV1
        from app.domain.agent_run.understanding import RequirementSpanV1

        if not isinstance(source, OriginalGoalRoutingContextV1):
            raise ValueError("SLOT_CONTINUATION_SOURCE_INVALID")
        reply = (reply_text if reply_text is not None else envelope.query_input.raw_query).strip()
        if not reply:
            raise ValueError("SLOT_CONTINUATION_REPLY_EMPTY")
        saved = source.resolved_goals
        target = next(
            item for item in saved.candidate.goal_candidates if item.candidate_id == candidate_id
        )
        original_local = next(
            item for item in saved.goal_resolutions if item.candidate_id == candidate_id
        )
        if requirement not in original_local.missing_requirements and not (
            self._semantic_task_context_enabled and correction
        ):
            raise ValueError("SLOT_CONTINUATION_TARGET_CHANGED")
        typed = original_local.analysis_version is not None
        restatement = "complete_period" in original_local.missing_requirements
        if "analysis_restatement" in original_local.missing_requirements:
            raise ValueError("LF_ANALYTICS_SCOPE_UNSUPPORTED")
        if (
            restatement
            and review_action != "analysis_restatement"
            and (
                not typed
                or not self.review_enabled
                or correction
                or review_action
                or requirement != "complete_period"
                or len(saved.goal_resolutions) != 1
                or source.query_envelope.query_input.timezone != envelope.query_input.timezone
            )
        ):
            raise ValueError("LF_ANALYTICS_SCOPE_UNSUPPORTED")
        if typed and not self._resumable_lf_slots:
            raise ValueError("LF_ANALYTICS_VERSION_MISMATCH")
        if typed and (not correction or requirement in {"metric", "time_scope", "time_range"}):
            # A proposed span may omit another condition or truncate a calendar endpoint.
            reply = envelope.query_input.raw_query.strip()
        supplemental_query = target.standalone_query
        supplement_prefix = "\n本目标补充："
        pending_month = None
        previous_month = None
        prior_time_text = None
        if self._semantic_task_context_enabled:
            original_target = (
                next(
                    (
                        g
                        for g in original_source.resolved_goals.candidate.goal_candidates
                        if g.candidate_id == candidate_id
                    ),
                    None,
                )
                if original_source
                else None
            )
            saved_reply = (
                original_target is not None
                and target.standalone_query != original_target.standalone_query
                and source.query_envelope.request_context.request_id
                != original_source.query_envelope.request_context.request_id
            )
            if not correction and requirement in {"time_scope", "time_range"}:
                original = (
                    original_target.standalone_query if original_target else supplemental_query
                )
                prior = original_local.pending_time_text or original
                if saved_reply:
                    supplements = supplemental_query.split(supplement_prefix)[
                        original.count(supplement_prefix) + 1 :
                    ]
                    for supplement in supplements:
                        if supplement.startswith("时间条件："):
                            prior = supplement.removeprefix("时间条件：")
                        elif complete_time_expression(supplement, reply) != reply:
                            prior = supplement  # Resume a pending created by the previous implementation.
                prior_time_text = prior
                reply = complete_time_expression(
                    prior,
                    reply,
                    year_text=reply_text if typed and self.review_enabled else None,
                    reference_date=(
                        _time_reference_date(envelope)[0]
                        if typed and self.review_enabled and self._relative_time_enabled
                        else None
                    ),
                )
            if requirement in {"business_identifier", "order_identifier"}:
                old_slots, new_slots = extract_slots(supplemental_query), extract_slots(reply)
                if old_slots.brand_number and not new_slots.has_valid_slot:
                    new_slots = extract_slots("牌号 " + reply)
                old_id = (
                    old_slots.order_number
                    or old_slots.express_no
                    or old_slots.brand_number
                    or old_slots.driver_name
                )
                new_id = (
                    new_slots.order_number
                    or new_slots.express_no
                    or new_slots.brand_number
                    or new_slots.driver_name
                )
                if old_id and new_id:
                    import re

                    supplemental_query = re.sub(
                        re.escape(old_id), lambda _: new_id, supplemental_query, flags=re.IGNORECASE
                    )
                    reply = supplemental_query
                elif new_id:
                    reply = supplemental_query + "\n查询标识：" + reply
        if (
            requirement in {"time_scope", "time_range"}
            and target.goal_type == "business.order.lookup"
            and contains_unscoped_month(reply)
        ):
            request_date = self._order_range_request_date(target.standalone_query, envelope)
            if request_date is not None:
                period = resolve_time_expression(
                    reply,
                    reference_date=request_date,
                    unscoped_month_year=request_date.year,
                ).time_range
                if period is not None and period.period_type == "month":
                    reply = f"{period.start.year}年{period.start.month}月"
        if (
            self._record_range_lookup_enabled
            and not self._semantic_task_context_enabled
            and requirement in {"time_scope", "time_range"}
        ):
            base, separator, prior = supplemental_query.rpartition(supplement_prefix)
            # Original text is immutable; only a server-appended supplement may be reused.
            span = target.requirement_span
            original_text = source.packet.effective_query[span.start : span.end]
            if separator and base.startswith(original_text) and incomplete_month_expression(prior):
                supplemental_query = base
                previous_month = prior
                reply = complete_month_expression(prior, reply)
            pending_month = incomplete_month_expression(reply)
        metric_constraints = ()
        if saved.metric_choice and review_action != "select_metric":
            raise ValueError("LF_METRIC_CHOICE_REQUIRED")
        if metric_id_candidate is not None:
            from app.domain.agent_run.understanding import GoalConstraintCandidateV1

            if (
                not typed
                or not metric_span
                or (correction and requirement != "metric")
                or (not correction and "objective" not in original_local.missing_requirements)
            ):
                raise ValueError("LF_ANALYTICS_METRIC_SOURCE_INVALID")
            phrase = metric_span.text(envelope.query_input.raw_query)
            if not phrase.strip() or reply.count(phrase) != 1:
                raise ValueError("LF_ANALYTICS_METRIC_SOURCE_INVALID")
            start = reply.index(phrase)
            metric_constraints = (
                GoalConstraintCandidateV1(
                    kind="metric",
                    value_candidate=metric_id_candidate,
                    span=RequirementSpanV1(
                        start=start,
                        end=start + len(phrase),
                        text_sha256=hashlib.sha256(phrase.encode()).hexdigest(),
                    ),
                ),
            )
        single = target.model_copy(
            update={
                "ordinal": 1,
                "depends_on_candidate_ids": (),
                "standalone_query": reply,
                "requirement_span": RequirementSpanV1(
                    start=0,
                    end=len(reply),
                    text_sha256=hashlib.sha256(reply.encode()).hexdigest(),
                ),
                "subject_mentions": (),
                "analysis_answer": None,  # The signed original retains the answer contract.
                "analysis_followup": None,
                "per_goal_constraints": metric_constraints,
                "slot_candidates": (),
            }
        )
        candidate = type(saved.candidate).model_validate(
            saved.candidate.model_copy(
                update={
                    "goal_candidates": (single,),
                    "unmapped_requirements": (),
                    "shared_constraints": (),
                }
            ).model_dump(mode="json")
        )
        packet = ContextPacket(
            context_packet_id=f"context:slot-reply:{envelope.request_context.request_id}",
            envelope=source.packet.envelope.model_copy(
                update={
                    "request_id": envelope.request_context.request_id,
                    "agent_run_id": envelope.request_context.request_id,
                    "raw_query": envelope.query_input.raw_query,
                    "session_id": envelope.conversation_context.conversation_session_id,
                    "release_id": envelope.runtime_snapshot.release_id,
                }
            ),
            effective_query=reply,
            query_plan=source.packet.query_plan.model_copy(
                update={
                    "raw_query": envelope.query_input.raw_query,
                    "effective_query": reply,
                    "action": "rewrite"
                    if reply != envelope.query_input.raw_query.strip()
                    else source.packet.query_plan.action,
                }
            ),
            mode="clarification",
        )
        if review_action:
            if (
                not typed
                or len(saved.goal_resolutions) != 1
                or not (
                    target.goal_type == "business.descriptive_analysis"
                    or review_action in {"drop_comparison", "explain", "analysis_restatement"}
                    and target.goal_type == "business.comparison"
                )
            ):
                raise ValueError("LF_ANALYTICS_PROPOSAL_SCOPE")
            resolved = self._resolve_review_reply(
                review_action,
                source,
                envelope,
                original_local,
                displayed,
                analysis_edit,
            )
            return self._finish_slot_reply(
                resolved, source, packet, envelope, target, action=review_action
            )
        prepared = self._prepare_multi_goal_v2(
            candidate=candidate,
            packet=packet,
            envelope=envelope,
            lineage=None,
            typed_reply=typed,
        )
        if not isinstance(prepared, MultiGoalRoutingCandidateV1):
            raise ValueError(
                prepared.reason_codes[0] if prepared.reason_codes else "SLOT_REPLY_UNAVAILABLE"
            )
        parsed = prepared.resolved.goal_resolutions[0]
        slot_kind = {"order_identifier": "business_identifier", "time_range": "time_scope"}.get(
            requirement,
            requirement,
        )
        refs = tuple(
            ref for ref in parsed.resolved_slot_refs if ref.startswith(f"slot:{slot_kind}:")
        )
        if pending_month is not None:
            refs = ()
        if (
            (self._record_range_lookup_enabled or self._semantic_task_context_enabled)
            and slot_kind == "time_scope"
            and not (self._semantic_task_context_enabled and correction)
            and parsed.time_scope is not None
            and parsed.time_scope.period_type == "year"
        ):
            span = target.requirement_span
            original_text = source.packet.effective_query[span.start : span.end]
            if prior_time_text is not None:
                original_text = prior_time_text
            original_time = resolve_time_expression(
                original_text,
                reference_date=_time_reference_date(envelope)[0],
                compact_same_year_ranges=self._compact_date_range_enabled,
                relative_periods=self._relative_time_enabled,
            )
            if (
                previous_month is not None
                or "year" in original_time.missing_slots
                or contains_unscoped_month(original_text)
            ):
                refs = ()  # A bare year cannot silently widen an existing month/quarter.
        if typed:
            if displayed and metric_id_candidate and contains_calendar_condition(reply):
                # Only the unique visible offer can supply an omitted year. Recheck
                # the new metric against its original span and current access below.
                if not self.review_enabled or saved.analysis_proposal != displayed:
                    raise ValueError("LF_ANALYTICS_PROPOSAL_MISMATCH")
                period = proposal_month_edit(
                    reply,
                    offered_period(displayed),
                    reference_date=_time_reference_date(envelope)[0]
                    if self._relative_time_enabled
                    else None,
                )
                if (
                    period
                    and parsed.metric_id == metric_id_candidate
                    and not parsed.conflicts
                    and not parsed.comparison_period
                    and not parsed.entity_refs
                    and set(parsed.missing_requirements) <= {"time_range", "time_scope", "year"}
                ):
                    parsed = parsed.model_copy(
                        update={
                            "time_scope": period,
                            "resolved_slot_refs": tuple(
                                ref
                                for ref in parsed.resolved_slot_refs
                                if not ref.startswith("slot:time_scope:")
                            )
                            + (resolved_slot_ref("time_scope", f"{period.start}:{period.end}"),),
                        }
                    )
                    correction = False  # Both originally missing fields are now explicit.
            elif (
                slot_kind == "time_scope"
                and correction
                and original_local.time_scope
                and original_local.time_scope.period_type == "year"
                and contains_unscoped_month(reply)
            ):
                # A pinned reporting year can disambiguate a narrower date correction.
                period = proposal_month_edit(reply, original_local.time_scope)
                if period:
                    refs = (resolved_slot_ref("time_scope", f"{period.start}:{period.end}"),)
                    parsed = parsed.model_copy(
                        update={"time_scope": period, "resolved_slot_refs": refs}
                    )
            previous = original_local
            if restatement:
                # Never complete an open range from an old fragment or a bare month.
                period = restated_month_range(reply, _time_reference_date(envelope)[0])
                if (
                    period
                    and parsed.time_scope == period
                    and not parsed.comparison_period
                    and not parsed.entity_refs
                    and not parsed.conflicts
                    and parsed.metric_id in {None, previous.metric_id}
                    and set(parsed.missing_requirements) <= {"objective"}
                ):
                    previous = previous.model_copy(update={"missing_requirements": ("time_scope",)})
                    slot_kind = "time_scope"
                    refs = tuple(
                        ref
                        for ref in parsed.resolved_slot_refs
                        if ref.startswith("slot:time_scope:")
                    )
            changes = (
                {}
                if restatement and previous is original_local
                else _merge_analysis_reply(
                    previous,
                    parsed,
                    slot_kind,
                    correction=correction,
                    allow_time=slot_kind != "time_scope" or bool(refs),
                    reply=reply,
                    measure_text=metric_condition_text(target, envelope.query_input.raw_query),
                    prior_query=target.standalone_query,
                    reference_date=(
                        _time_reference_date(envelope)[0] if self._relative_time_enabled else None
                    ),
                    sales_clarification=self.review_enabled
                    and len(saved.goal_resolutions) == 1
                    and not saved.candidate.unmapped_requirements
                    and not saved.candidate.shared_constraints,
                )
            )
            merged_candidate = saved.candidate
            if presentation:
                if (
                    not self.review_enabled
                    or not displayed
                    or saved.analysis_proposal != displayed
                    or not metric_id_candidate
                    or changes.get("metric_id") != metric_id_candidate
                    or len(saved.goal_resolutions) != 1
                    or target.analysis_answer is not None
                ):
                    raise ValueError("LF_ANSWER_SCOPE_INVALID")
                answer = AnalysisAnswerV1(operation="total", presentation=presentation)
                merged_candidate = saved.candidate.model_copy(
                    update={
                        "goal_candidates": (target.model_copy(update={"analysis_answer": answer}),)
                    }
                )
        else:
            changes = {}
            slot_resolved = bool(refs) or slot_kind == "entity" and bool(parsed.entity_refs)
            if self._semantic_task_context_enabled and correction and not slot_resolved:
                changes["resolved_slot_refs"] = tuple(
                    ref
                    for ref in original_local.resolved_slot_refs
                    if not ref.startswith(f"slot:{slot_kind}:")
                )
                if slot_kind == "time_scope":
                    changes.update(time_scope=None, inherited_constraint_origins=())
                elif slot_kind == "entity":
                    changes["entity_refs"] = ()
            if slot_kind == "entity" and parsed.entity_refs:
                changes["entity_refs"] = parsed.entity_refs
            elif refs and slot_kind in {
                "business_identifier",
                "time_scope",
                "comparison_basis",
                "objective",
            }:
                changes["resolved_slot_refs"] = (
                    tuple(
                        ref
                        for ref in original_local.resolved_slot_refs
                        if not ref.startswith(f"slot:{slot_kind}:")
                    )
                    + refs
                )
                if slot_kind == "time_scope":
                    changes.update(time_scope=parsed.time_scope, inherited_constraint_origins=())
                elif slot_kind == "business_identifier":
                    changes["record_query_type"] = parsed.record_query_type
            if changes:
                resolved_requirements = {
                    "time_scope": {"time_scope", "time_range"},
                    "business_identifier": {"business_identifier", "order_identifier"},
                }.get(slot_kind, {requirement, slot_kind})
                changes["missing_requirements"] = (
                    tuple(
                        item
                        for item in original_local.missing_requirements
                        if item not in resolved_requirements
                    )
                    if slot_resolved
                    else tuple(dict.fromkeys((*original_local.missing_requirements, requirement)))
                )
                resolved_conflicts = {
                    "business_identifier": {"AMBIGUOUS_BUSINESS_IDENTIFIER"},
                    "time_scope": {"SHARED_TIME_CONFLICT"},
                }.get(slot_kind, set())
                changes["conflicts"] = tuple(
                    item for item in original_local.conflicts if item not in resolved_conflicts
                )
            supplement = (
                "时间条件：" + reply
                if self._semantic_task_context_enabled and slot_kind == "time_scope"
                else reply
            )
            if changes and slot_resolved and slot_kind == "time_scope":
                supplement = f"时间范围：{parsed.time_scope.start.isoformat()} 至 {parsed.time_scope.end.isoformat()}"
            elif changes and slot_resolved and slot_kind == "business_identifier":
                slots = extract_slots(reply)
                supplement = f"查询标识：{slots.order_number or slots.express_no or slots.brand_number or slots.driver_name}"
            elif changes and slot_resolved and slot_kind == "entity":
                supplement = "实体：" + "、".join(item.entity_id for item in parsed.entity_refs)
            merged_candidate = saved.candidate.model_copy(
                update={
                    "goal_candidates": tuple(
                        item.model_copy(
                            update={
                                "standalone_query": f"{supplemental_query}{supplement_prefix}{pending_month or supplement}"
                            }
                        )
                        if item.candidate_id == candidate_id
                        and (
                            changes
                            or pending_month is not None
                            or self._semantic_task_context_enabled
                        )
                        else item
                        for item in saved.candidate.goal_candidates
                    ),
                }
            )
        local = type(original_local).model_validate(
            original_local.model_copy(update=changes).model_dump(mode="json")
        )
        resolved = ResolvedGoalsV1(
            candidate=merged_candidate,
            goal_resolutions=tuple(
                local if item.candidate_id == candidate_id else item
                for item in saved.goal_resolutions
            ),
        )
        return self._finish_slot_reply(
            resolved, source, packet, envelope, target, prepared=prepared
        )

    def _finish_slot_reply(
        self,
        resolved: ResolvedGoalsV1,
        source: OriginalGoalRoutingContextV1,
        packet: ContextPacket,
        envelope: QueryEnvelope,
        target: GoalUnderstandingCandidateV2,
        *,
        action: str | None = None,
        prepared: MultiGoalRoutingCandidateV1 | None = None,
    ) -> tuple[MultiGoalRoutingCandidateV1, ContextPacket]:
        """Finish both verified edits and ordinary supplements on the merged request."""
        typed = any(
            item.analysis_version and item.candidate_id == target.candidate_id
            for item in resolved.goal_resolutions
        )
        sales_turn = (
            SalesTurn.for_reply(target.standalone_query, action)
            if typed and self.review_enabled
            else None
        )
        # The fragment has a pinned grant service. Its merged conditions still
        # need a fresh registry check inside the access failure boundary.
        registry = self._registry_for_envelope(envelope) if prepared is None else None
        if registry is not None or any(item.analysis_version for item in resolved.goal_resolutions):
            checked = self._adjudicate_analysis(
                resolved, envelope, registry, sales_turn, entry="review" if action else "slot"
            )
            if isinstance(checked, GoalRoutingResult):
                raise ValueError(checked.reason_codes[0])
            resolved = checked
        return MultiGoalRoutingCandidateV1(
            resolved=resolved,
            goal_ids=source.goal_ids,
            requirement_ids=source.requirement_ids,
            goal_registry=self._goal_registry,
            authorization=prepared.authorization
            if prepared
            else self._authorization_service(registry),
        ), packet.model_copy(
            update={
                "effective_query": source.packet.effective_query,
                "query_plan": source.packet.query_plan,
            }
        )

    def _resolve_review_reply(
        self, action, source, envelope, local, displayed, edit=None
    ) -> ResolvedGoalsV1:
        saved = source.resolved_goals
        candidate = saved.candidate
        changes = {}
        followup = None
        if action == "analysis_restatement":
            if not self.review_enabled or saved.metric_choice:
                raise ValueError("LF_ANALYTICS_SCOPE_UNSUPPORTED")
            changes = restatement_fields(candidate)
        elif action == "select_metric":
            choice = saved.metric_choice
            metric = choice.resolve(envelope.query_input.raw_query, edit) if choice else None
            if (
                not metric
                or not self.review_enabled
                or local.missing_requirements != ("objective",)
                or not local.time_scope
                or choice.period != AnalysisPeriodV1.from_range(local.time_scope)
            ):
                raise ValueError("LF_METRIC_CHOICE_INVALID")
            changes = dict(
                metric_id=metric,
                missing_requirements=(),
                resolved_slot_refs=(
                    *local.resolved_slot_refs,
                    resolved_slot_ref("objective", choice.goal_id),
                    resolved_slot_ref("metric", metric),
                ),
            )
        elif action == "condition_edit":
            target = candidate.goal_candidates[0]
            text = envelope.query_input.raw_query
            if (
                not self.review_enabled
                or not edit
                or saved.analysis_proposal
                or not local.metric_id
                or local.comparison_period
                or local.conflicts
                or local.entity_refs
                or source.query_envelope.query_input.timezone != envelope.query_input.timezone
                or source.query_envelope.workspace_preference != envelope.workspace_preference
            ):
                raise ValueError("LF_ANALYTICS_EDIT_SCOPE_INVALID")
            missing = set(local.missing_requirements)
            refs = local.resolved_slot_refs
            if edit.threshold_answer:
                if (
                    not target.analysis_answer
                    or not target.analysis_answer.needs_threshold
                    or missing != {"threshold"}
                    or not local.time_scope
                ):
                    raise ValueError("LF_THRESHOLD_UNEXPECTED")
                answer = edit.threshold_answer.model_copy(
                    update={"presentation": target.analysis_answer.presentation}
                )
                try:
                    rest = answer.verify_threshold_edit(text, local.metric_id)
                except ValueError:
                    rest = None  # Keep the original pending question and its scope.
                if (
                    rest is not None
                    and not changes_calendar(rest)
                    and not extract_slots(rest).has_valid_slot
                ):
                    changes = dict(
                        threshold_reply=answer,
                        missing_requirements=(),
                        resolved_slot_refs=(*refs, answer.threshold_ref),
                    )
            elif edit.month_subset:
                if (
                    not self._compact_date_range_enabled
                    or local.time_scope
                    or not missing <= {"time_scope", "time_range", "year"}
                ):
                    raise ValueError("LF_ANALYTICS_PERIOD_CONFLICT")
                period = pending_month_subset(
                    local.pending_time_text or target.standalone_query,
                    text,
                    year_span=edit.value_span.text(text),
                    position=edit.month_subset.position,
                    count=edit.month_subset.count,
                    reference_date=_time_reference_date(envelope)[0],
                )
                if (
                    period
                    and not extract_slots(text).has_valid_slot
                    and unchanged_monthly_measure(text, local.metric_id)
                ):
                    ref = resolved_slot_ref("time_scope", f"{period.start}:{period.end}")
                    changes = dict(
                        time_scope=period,
                        pending_time_text=None,
                        missing_requirements=(),
                        resolved_slot_refs=(*refs, ref),
                    )
        elif action == "drop_comparison":
            target = candidate.goal_candidates[0]
            text = envelope.query_input.raw_query
            primary = local.time_scope
            if (
                not self.review_enabled
                or saved.analysis_proposal
                or target.analysis_answer
                or not primary
                or primary.period_type != "month"
                or not local.metric_id
                or local.conflicts
                or local.entity_refs
                or local.comparison_period
                or set(local.missing_requirements) != {"comparison_basis"}
                or extract_slots(text).has_valid_slot
                or not unchanged_monthly_measure(text, local.metric_id)
                or not retains_primary_month(text, primary)
            ):
                raise ValueError("LF_ANALYTICS_PERIOD_CONFLICT")
            # Keep the original Goal and grant ceiling. The executable comparison
            # depends only on the authorized period pair, never the original prose.
            # The registered comparison Goal requires a decision on the basis.
            # Bind the explicit withdrawal for audit, never a synthetic date.
            refs = tuple(
                ref
                for ref in local.resolved_slot_refs
                if not ref.startswith("slot:comparison_basis:")
            )
            changes = dict(
                missing_requirements=(),
                comparison_direction=None,
                resolved_slot_refs=(
                    *refs,
                    resolved_slot_ref("comparison_basis", f"withdrawn:{text}"),
                ),
            )
        elif action in {"accept_proposal", "period_edit"}:
            if not self.review_enabled or not displayed or saved.analysis_proposal != displayed:
                raise ValueError("LF_ANALYTICS_PROPOSAL_MISSING")
            period = offered_period(displayed)
            text = envelope.query_input.raw_query
            # A semantic yes cannot override independently observed business conditions.
            compatible = not extract_slots(text).has_valid_slot and unchanged_monthly_measure(
                text, displayed.metric_id, implicit_only=action == "accept_proposal"
            )
            if action == "accept_proposal":
                if not compatible or contains_calendar_condition(text):
                    followup = "explicit"
            else:
                if not compatible:
                    raise ValueError("LF_ANALYTICS_METRIC_CONFLICT")
                period = proposal_month_edit(
                    text,
                    period,
                    reference_date=_time_reference_date(envelope)[0]
                    if self._relative_time_enabled
                    else None,
                )
                if not period:
                    followup = "year"
            if not followup:
                changes = sales_review_slots(
                    period,
                    confirmation=(displayed.binding_hash if action == "accept_proposal" else None),
                )
        elif action == "unsupported_metric":
            changes = dict(
                metric_id=None,
                missing_requirements=tuple(sorted(set(local.missing_requirements) | {"objective"})),
                resolved_slot_refs=tuple(
                    ref
                    for ref in local.resolved_slot_refs
                    if not ref.startswith(("slot:objective:", "slot:metric:"))
                ),
            )
            followup = action
        elif action == "explain":
            comparing = (
                local.metric_id
                and local.time_scope
                and local.missing_requirements == ("comparison_basis",)
            )
            followup = (
                "explain"
                if displayed or local.metric_id == SALES_AMOUNT or comparing
                else "explicit"
            )
        elif action == "explicit":
            followup = action
        else:
            raise ValueError("LF_ANALYTICS_PROPOSAL_ACTION")
        updated = ResolvedGoalV1.model_validate(local.model_copy(update=changes).model_dump())
        return ResolvedGoalsV1(
            candidate=candidate,
            goal_resolutions=(updated,),
            review_followup=followup,
            metric_choice=saved.metric_choice,
            metric_selection=edit if action == "select_metric" else None,
        )

    def _order_range_request_date(self, query: str, envelope: QueryEnvelope) -> date | None:
        requested = envelope.requested_resources
        if (
            not self._record_range_lookup_enabled
            or not self._governed_order_range_lookup_enabled
            or "order_by_brand" not in self._registered_record_query_types
            or (self._record_query_source_bindings or {}).get("order_by_brand") != "sales_db"
            or requested.knowledge_base_ids
            or requested.document_ids
            or requested.attachment_refs
            or not extract_slots(query).is_record_range
        ):
            return None
        source = self._agent_registry.enabled_source("sales_db")
        if source is None or "governed_database_lookup" not in source.capability_ids():
            return None
        # Only the registered operational range has an approved ORDERDATE basis.
        request_timezone, _ = _request_timezone(envelope.query_input.timezone)
        return envelope.request_context.received_at.astimezone(request_timezone).date()

    def _prepare_multi_goal_v2(
        self,
        *,
        candidate: UnderstandingCandidateV2,
        packet: ContextPacket,
        envelope: QueryEnvelope,
        lineage: TraceLineageRecorder | None,
        typed_reply: bool | None = None,
        report_period=None,
        sales_turn: SalesTurn | None = None,
    ) -> GoalRoutingResult | MultiGoalRoutingCandidateV1:
        if not self._authorized_scope_enabled:
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                reason_codes=("AUTHORIZED_SCOPE_DISABLED",),
            )
        # A knowledge preference may skip the fixed-report shortcut. A semantic
        # analytics goal still cannot silently turn rejected work into a total.
        if report_period is None and any(
            goal.goal_type in ANALYSIS_GOALS for goal in candidate.goal_candidates
        ):
            monthly = classify_lf_report_intent(packet.effective_query, fixed_monthly_only=True)
            if monthly.requested and monthly.reason_code:
                return GoalRoutingResult(
                    status="reject",
                    handling_action="unsupported",
                    reason_codes=(monthly.reason_code,),
                )
        if (
            envelope.requested_resources.attachment_refs
            and sum(
                item.goal_type == "knowledge.question_answer" for item in candidate.goal_candidates
            )
            > 1
        ):
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                reason_codes=("PER_GOAL_ATTACHMENT_BINDING_UNAVAILABLE",),
            )
        if any(g.metric_alternatives for g in candidate.goal_candidates) and (
            not self.review_enabled
            or typed_reply is not None
            or report_period
            or packet.effective_query != envelope.query_input.raw_query
            or packet.mode != "normal"
            or envelope.requested_resources.selection_mode != "auto"
        ):
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                reason_codes=("LF_METRIC_CHOICE_SCOPE_INVALID",),
            )
        if any(g.analysis_followup for g in candidate.goal_candidates) and (
            not self.review_enabled
            or typed_reply
            or not self._relative_time_enabled
            or packet.effective_query != envelope.query_input.raw_query
            or packet.mode != "normal"
            or envelope.requested_resources.selection_mode != "auto"
            or packet.analysis_anchor
            and packet.analysis_anchor.scope_hash != packet.analysis_anchor.digest(envelope)
        ):
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                reason_codes=("LF_FOLLOWUP_SCOPE_INVALID",),
            )
        if any(g.analysis_answer for g in candidate.goal_candidates) and not self.review_enabled:
            return GoalRoutingResult(
                status="reject", handling_action="unsupported", reason_codes=("LF_ANSWER_DISABLED",)
            )
        try:
            reference_date, _ = _time_reference_date(envelope)
            registry = self._registry_for_envelope(envelope)
            entity_registry = (
                self._scope_registry_provider.entity_resolver(registry)
                if isinstance(self._scope_registry_provider, EntityResolvingScopeRegistryProvider)
                else registry
            )
            with observe_stage(
                "routing.goal_resolution", goal_count=len(candidate.goal_candidates)
            ) as diagnosis:
                order_range_reference_date = None
                for goal in candidate.goal_candidates:
                    span = goal.requirement_span
                    original = packet.effective_query[span.start : span.end]
                    if goal.goal_type == "business.order.lookup" and contains_unscoped_month(
                        original
                    ):
                        order_range_reference_date = self._order_range_request_date(
                            original, envelope
                        )
                        if order_range_reference_date is not None:
                            break
                resolver = DeterministicResolver(
                    entity_registry=entity_registry,
                    source_binding_registry=_SourceBindingAdapter(registry),
                    reference_date=reference_date,
                    compact_date_range_enabled=self._compact_date_range_enabled,
                    relative_time_enabled=self._relative_time_enabled,
                    record_range_lookup_enabled=self._record_range_lookup_enabled,
                    order_range_reference_date=order_range_reference_date,
                )
                resolved = (
                    _resolve_monthly_goals(candidate, report_period)
                    if report_period
                    else resolver.resolve_goals(
                        candidate,
                        packet,
                        goal_registry=self._goal_registry,
                        bind_analysis=self._resumable_lf_slots
                        if typed_reply is None
                        else typed_reply,
                        sales_clarification=self.review_enabled,
                    )
                )
                if sales_turn and typed_reply is None and not report_period:
                    resolved, sales_turn = sales_turn.project_measure(
                        resolved, packet, envelope, resolver, self._goal_registry
                    )
                diagnosis["goal_types"] = "|".join(
                    sorted({goal.goal_type for goal in resolved.candidate.goal_candidates})
                )
                diagnosis["record_query_types"] = "|".join(
                    sorted({goal.record_query_type for goal in resolved.goal_resolutions})
                )
                diagnosis["unresolved_goal_count"] = sum(
                    bool(goal.missing_requirements) for goal in resolved.goal_resolutions
                )
                diagnosis["resolved_slot_count"] = sum(
                    len(goal.resolved_slot_refs) for goal in resolved.goal_resolutions
                )
                diagnosis["missing_requirement_count"] = sum(
                    len(goal.missing_requirements) for goal in resolved.goal_resolutions
                )
                for requirement in (
                    "business_identifier",
                    "time_scope",
                    "entity",
                    "version_basis",
                    "comparison_basis",
                ):
                    diagnosis[f"needs_{requirement}"] = any(
                        requirement in goal.missing_requirements
                        for goal in resolved.goal_resolutions
                    )
        except _RequestTimezoneUnavailable:
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                reason_codes=("TIMEZONE_DATA_UNAVAILABLE",),
            )
        except ScopeRegistryVersionUnavailable:
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                reason_codes=("SOURCE_BINDING_VERSION_UNAVAILABLE",),
            )
        except (MultiGoalUnderstandingError, LfAnalyticsRequestRejected) as exc:
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                reason_codes=(exc.code,),
            )
        # A parsed reply fragment has no authority. Only the merged request is adjudicated.
        if typed_reply is None and any(item.analysis_version for item in resolved.goal_resolutions):
            checked = self._adjudicate_analysis(
                resolved,
                envelope,
                registry,
                sales_turn,
                entry="request",
                report_query=packet.effective_query if report_period else None,
            )
            if isinstance(checked, GoalRoutingResult):
                return checked
            resolved = checked
        _record_candidate(lineage, resolved.candidate)
        if lineage is not None:
            slot_projection = tuple(
                (item.candidate_id, item.resolved_slot_refs, item.missing_requirements)
                for item in resolved.goal_resolutions
            )
            lineage.record(
                "slots.resolved",
                LineageProjection(
                    schema="resolved_slots",
                    hash=f"sha256:{canonical_sha256(slot_projection)}",
                    count=len(resolved.goal_resolutions),
                    reason="SLOTS_RESOLVED",
                ),
            )
        request_id = envelope.request_context.request_id
        return MultiGoalRoutingCandidateV1(
            resolved=resolved,
            goal_ids=MappingProxyType(
                {
                    item.candidate_id: _stable_id("goal", request_id, item.candidate_id)
                    for item in resolved.candidate.goal_candidates
                }
            ),
            requirement_ids=MappingProxyType(
                {
                    item.candidate_id: _stable_id("requirement", request_id, item.candidate_id)
                    for item in resolved.candidate.goal_candidates
                }
            ),
            goal_registry=self._goal_registry,
            authorization=self._authorization_service(registry),
        )

    def _analysis_source(self, metric_id, registry):
        selection = select_lf_metric_request(metric_id)
        if selection.subject_ref == "logistics_shipment" and not self._logistics_projection_enabled:
            raise PermissionError("LF_ANALYTICS_LOGISTICS_DISABLED")
        source = registry.enabled_source(selection.source_id)
        if source is None or "aggregate_query" not in source.capability_ids():
            raise PermissionError("LF_ANALYTICS_SOURCE_UNAVAILABLE")
        return selection.source_id

    def _adjudicate_analysis(
        self,
        resolved: ResolvedGoalsV1,
        envelope: QueryEnvelope,
        registry: AgentRunRegistry | None,
        sales_turn: SalesTurn | None,
        *,
        entry: Literal["request", "slot", "review"],
        report_query: str | None = None,
    ) -> ResolvedGoalsV1 | GoalRoutingResult:
        """The merged request must pass source and access checks before semantic review."""
        try:
            if registry is None:
                registry = self._registry_for_envelope(envelope)
            checked = self._check_analysis_access(resolved, envelope, registry)
            if report_query is not None:
                checked.validate_sources(report_query, envelope=envelope)
        except Exception as exc:
            # Preserve each access boundary's original public failure contract.
            if entry == "review":
                raise ValueError("LF_ANALYTICS_PROPOSAL_ACCESS_UNAVAILABLE") from exc
            if isinstance(exc, (PermissionError, LfAnalyticsRequestRejected)):
                return GoalRoutingResult(
                    status="reject", reason_codes=("DATA_QUERY_RULE_FORBIDDEN",)
                )
            if entry == "slot":
                raise
            if isinstance(exc, MultiGoalUnderstandingError):
                return GoalRoutingResult(
                    status="reject", handling_action="unsupported", reason_codes=(exc.code,)
                )
            return GoalRoutingResult(
                status="reject",
                handling_action="unavailable",
                reason_codes=("DATA_QUERY_RULE_UNAVAILABLE",),
            )
        # Model egress failures must reach the network policy boundary unchanged.
        if sales_turn is None:
            return checked
        try:
            return sales_turn.decide(
                checked,
                envelope.query_input.raw_query,
                reference_date=_time_reference_date(envelope)[0],
            )
        except MultiGoalUnderstandingError as exc:
            return GoalRoutingResult(
                status="reject", handling_action="unsupported", reason_codes=(exc.code,)
            )

    def _check_analysis_access(
        self, resolved: ResolvedGoalsV1, envelope: QueryEnvelope, registry: AgentRunRegistry
    ) -> ResolvedGoalsV1:
        locals_by_goal = []
        metrics = []
        for local in resolved.goal_resolutions:
            if local.metric_id:
                source_id = self._analysis_source(local.metric_id, registry)
                local = local.model_copy(
                    update={
                        "source_binding": SourceBindingReference(
                            binding_id=source_id, status="enabled"
                        )
                    }
                )
                metrics.append(local.metric_id)
            locals_by_goal.append(local)
        if metrics and self._data_query_rule_guard is not None:
            self._data_query_rule_guard(envelope, tuple(dict.fromkeys(metrics)))
        return resolved.model_copy(update={"goal_resolutions": tuple(locals_by_goal)})

    def _route_web_search(
        self,
        *,
        packet: ContextPacket,
        envelope: QueryEnvelopeV3,
        lineage: TraceLineageRecorder | None,
    ) -> GoalRoutingResult:
        candidate = _web_search_candidate(packet.effective_query)
        resolved = ResolvedUnderstanding(
            candidate=candidate,
            deterministic_rule_hits=["WEB_SEARCH_METHOD_SELECTED"],
        )
        _record_candidate(lineage, candidate)
        _record_resolved(lineage, resolved)

        goal_build = self._build_goals(
            request_id=envelope.request_context.request_id,
            candidate=candidate,
            resolved=resolved,
            attachment_refs=(),
        )
        if not goal_build or isinstance(goal_build[0], str):
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                candidate=candidate,
                resolved=resolved,
                reason_codes=("CAPABILITY_NOT_AVAILABLE",),
            )
        goals = goal_build
        scope_intent = ScopeIntent(
            requested_resource_refs=envelope.requested_resources,
            derivation="deterministic_slot",
        )
        if not self._authorized_scope_enabled:
            return GoalRoutingResult(
                status="clarify",
                handling_action="clarify",
                candidate=candidate,
                resolved=resolved,
                goals=goals,
                scope_intent=scope_intent,
                reason_codes=("AUTHORIZED_SCOPE_DISABLED",),
                missing_requirements=("authorized_scope",),
            )
        try:
            registry = self._registry_for_envelope(envelope)
        except ScopeRegistryVersionUnavailable:
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                candidate=candidate,
                resolved=resolved,
                reason_codes=("WEB_SEARCH_SOURCE_UNAVAILABLE",),
            )
        issued_at = self._clock()
        grant = AuthorizedScopeService(registry).authorize(
            envelope=envelope,
            goal_types=("web.search",),
            resolved=resolved,
            grant_id=self._grant_id_factory(),
            issued_at=issued_at,
        )
        if self._resource_authorization_runtime is not None:
            try:
                runtime_authorization = self._resource_authorization_runtime.decorate(
                    envelope=envelope,
                    grant=grant,
                    issued_at=issued_at,
                )
            except RuntimeResourceAuthorizationUnavailable as exc:
                return GoalRoutingResult(
                    status="reject",
                    handling_action="reject",
                    candidate=candidate,
                    resolved=resolved,
                    goals=goals,
                    scope_intent=scope_intent,
                    grant=grant,
                    reason_codes=(str(exc),),
                )
            grant = runtime_authorization.grant
            _record_shadow_authorization(
                lineage,
                grant=grant,
                comparison=runtime_authorization.shadow_comparison,
                error=runtime_authorization.shadow_error,
            )
        _record_grant(lineage, grant)
        if grant.scope_outcome == "denied":
            return GoalRoutingResult(
                status="reject",
                handling_action="reject",
                candidate=candidate,
                resolved=resolved,
                goals=goals,
                scope_intent=scope_intent,
                grant=grant,
                reason_codes=grant.denied_reason_codes,
            )
        return GoalRoutingResult(
            status="proceed",
            handling_action="route",
            candidate=candidate,
            resolved=resolved,
            goals=goals,
            scope_intent=scope_intent,
            grant=grant,
            reason_codes=("WEB_SEARCH_METHOD_SELECTED",),
        )

    def _single_attachment_v2_candidate(
        self,
        packet: ContextPacket,
        envelope: QueryEnvelope,
        lineage: TraceLineageRecorder | None,
        *,
        attachment_candidate_verification: bool,
        order_review: OrderReviewWindow,
    ) -> UnderstandingCandidate | GoalRoutingResult:
        query = envelope.query_input.raw_query
        slots = extract_slots(query)
        if (
            slots.order_number or slots.express_no or slots.driver_name
        ) and not self.attachment_shipment_continuation_enabled:
            # Preserve the existing protected business-slot boundary. Attachment
            # selection cannot erase an RD/other protected lookup identifier.
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                reason_codes=("MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE",),
            )
        # Project only the model input. Original native authorization and plan
        # construction retain their existing ContextPacket identity and hash.
        routing_packet = packet.model_copy(
            update={
                "effective_query": query,
                "selected_turns": [],
                "recent_window": [],
                "memory_summary": "",
            }
        )
        semantic_goals = None
        if self.attachment_shipment_continuation_enabled and self._semantic_task_context_enabled:
            semantic_goals = tuple(
                dict.fromkeys(
                    (
                        *(g.goal_type for g in self._goal_registry.goals),
                        TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
                        TEMPORARY_ATTACHMENT_TARGETED_GOAL,
                    )
                )
            )
        # A complete column count needs all rows even if the user names a
        # particular field. Only an entirely recognized, single-file operation
        # has deterministic semantics. Keep the same V2 and native grant gates.
        if (
            len(envelope.requested_resources.attachment_refs) == 1
            and envelope.delivery_preference.mode != "report"
            and not (slots.order_number or slots.express_no or slots.driver_name)
            and attachment_blank_columns(query)
        ):
            candidate = UnderstandingCandidateV2(
                workspace_candidate="knowledge",
                task_candidate=TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
                intent_families=("enterprise_knowledge",),
                desired_output="analysis",
                deliverable_spec=DeliverableSpec(response_mode="inline_analysis"),
                confidence=1.0,
                goal_candidates=(
                    GoalUnderstandingCandidateV2(
                        candidate_id="attachment-table",
                        ordinal=1,
                        goal_type=TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
                        objective="按所选附件的完整数据行分别统计指定列的空值",
                        standalone_query=query,
                        requirement_span=RequirementSpanV1(
                            start=0,
                            end=len(query),
                            text_sha256=hashlib.sha256(query.encode()).hexdigest(),
                        ),
                        output_intent="answer",
                        confidence=1.0,
                    ),
                ),
            )
        else:
            candidate = self._understanding.understand(
                routing_packet,
                semantic_goals=semantic_goals,
                attachment_context=True,
                order_review=order_review if self._order_calculation_enabled else None,
            )
        if not isinstance(candidate, UnderstandingCandidateV2):
            raise MultiGoalUnderstandingError("MULTI_GOAL_CANDIDATE_INVALID")
        candidate = UnderstandingCandidateV2.model_validate(candidate.model_dump(mode="json"))
        validate_requirement_spans(candidate, query)
        _record_candidate(lineage, candidate)
        if self.attachment_shipment_continuation_enabled:
            selection = AttachmentShipmentSelection.from_candidate(candidate, query)
            if selection is not None:
                return selection
            if slots.order_number or slots.express_no or slots.driver_name:
                return GoalRoutingResult(
                    status="reject",
                    handling_action="unsupported",
                    reason_codes=("MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE",),
                )
        if (
            len(candidate.goal_candidates) != 1
            or candidate.unmapped_requirements
            or candidate.shared_constraints
            or candidate.workspace_candidate != "knowledge"
        ):
            logging.getLogger(__name__).warning(
                "attachment candidate rejected request_id=%s gate=singleton goals=%s unmapped=%s shared=%s workspace_supported=%s",
                envelope.request_context.request_id,
                len(candidate.goal_candidates),
                len(candidate.unmapped_requirements),
                len(candidate.shared_constraints),
                candidate.workspace_candidate == "knowledge",
            )
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                reason_codes=("MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE",),
            )
        goal = candidate.goal_candidates[0]
        span = goal.requirement_span
        # Only leading/trailing Unicode whitespace may lie outside the span;
        # punctuation and every internal character remain part of the request.
        if (
            query[: span.start].strip()
            or query[span.end :].strip()
            or goal.depends_on_candidate_ids
            or goal.subject_mentions
            or goal.per_goal_constraints
            or goal.output_intent not in NATIVE_ATTACHMENT_OUTPUT_INTENTS
            or candidate.desired_output == "report"
            or candidate.deliverable_spec.response_mode in {"report_only", "analysis_and_report"}
            or candidate.deliverable_spec.report_mode != "none"
            or candidate.deliverable_spec.export_formats
        ):
            logging.getLogger(__name__).warning(
                "attachment candidate rejected request_id=%s gate=native_projection span_supported=%s dependencies=%s subjects=%s constraints=%s output_supported=%s report=%s",
                envelope.request_context.request_id,
                not (query[: span.start].strip() or query[span.end :].strip()),
                bool(goal.depends_on_candidate_ids),
                bool(goal.subject_mentions),
                bool(goal.per_goal_constraints),
                goal.output_intent in NATIVE_ATTACHMENT_OUTPUT_INTENTS,
                bool(
                    candidate.desired_output == "report"
                    or candidate.deliverable_spec.response_mode
                    in {"report_only", "analysis_and_report"}
                    or candidate.deliverable_spec.report_mode != "none"
                    or candidate.deliverable_spec.export_formats
                ),
            )
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                reason_codes=("MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE",),
            )
        if goal.goal_type not in {
            TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
            TEMPORARY_ATTACHMENT_TARGETED_GOAL,
        }:
            logging.getLogger(__name__).warning(
                "attachment candidate rejected request_id=%s gate=goal_type",
                envelope.request_context.request_id,
            )
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                reason_codes=("MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE",),
            )
        # A submitted draft already identifies its read ranges. Admit those
        # ranges through the full-text evidence profile instead of searching
        # again and asking the targeted profile to propose another answer.
        goal_type = (
            TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL
            if attachment_candidate_verification
            else goal.goal_type
        )
        try:
            self._goal_registry.require(goal_type)
        except KeyError:
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                reason_codes=("CAPABILITY_NOT_AVAILABLE",),
            )
        if (
            not self._attachment_full_text_analysis_enabled
            or goal_type == TEMPORARY_ATTACHMENT_TARGETED_GOAL
            and not self._attachment_targeted_retrieval_enabled
        ):
            return GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                reason_codes=("CAPABILITY_NOT_AVAILABLE",),
            )
        # The checked V2 artifact selects the approved native profile. Construct
        # its original candidate explicitly, retaining all representable fields;
        # unsupported V2-only semantics were rejected, never silently discarded.
        # Model rewrites cannot replace the original request used for execution.
        query = attachment_execution_query(packet, envelope)
        return UnderstandingCandidate(
            workspace_candidate=candidate.workspace_candidate,
            task_candidate=goal_type
            if attachment_candidate_verification
            else candidate.task_candidate,
            intent_families=candidate.intent_families,
            intent_subtypes=candidate.intent_subtypes,
            entity_mentions=list(candidate.entity_mentions),
            time_expression=candidate.time_expression,
            desired_output=candidate.desired_output,
            deliverable_spec=candidate.deliverable_spec,
            confidence=candidate.confidence,
            goal_candidates=(
                GoalUnderstandingCandidate(
                    candidate_id=goal.candidate_id,
                    ordinal=goal.ordinal,
                    goal_type=goal_type,
                    objective=goal.objective,
                    standalone_query=query,
                    entity_mentions=goal.entity_mentions,
                    time_expression=goal.time_expression,
                    slot_candidates=goal.slot_candidates,
                    order_intent=goal.order_intent,
                    confidence=goal.confidence,
                ),
            ),
        )

    def _prepare_candidate(
        self,
        packet: ContextPacket,
        envelope: QueryEnvelope,
        preference: RoutingPreferenceDecision,
        *,
        order_review: OrderReviewWindow,
        sales_turn: SalesTurn | None = None,
        sales: AttachmentSalesQuestion | None = None,
        lineage: TraceLineageRecorder | None = None,
        attachment_capability: bool = False,
        attachment_candidate_verification: bool = False,
        verified_attachment_child: bool = False,
    ) -> (
        tuple[
            UnderstandingCandidate,
            tuple[str, ...],
            str | None,
            bool,
            ReportRequestResolution | None,
        ]
        | GoalRoutingResult
        | MultiGoalRoutingCandidateV1
        | AttachmentShipmentSelection
    ):
        """Prepare semantic candidates; execution IDs never enter this boundary."""
        from app.domain.query_routing.intent_taxonomy import requests_requirement_explanation

        if requests_requirement_explanation(packet.effective_query):
            return (
                _conversation_candidate(packet.effective_query),
                ("REQUIREMENT_EXPLANATION_ONLY",),
                None,
                False,
                None,
            )
        if has_historical_analysis_ref(envelope) and not (
            self._governed_standard_reports_v1_enabled
        ):
            return GoalRoutingResult(
                status="reject",
                handling_action="unavailable",
                reason_codes=(REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE,),
            )
        attachment_context_requested = bool(envelope.requested_resources.attachment_refs)
        fallback_reason: tuple[str, ...] = ()
        fixed_report_scope = False
        report_resolution: ReportRequestResolution | None = None
        if attachment_context_requested:
            # Attachment ownership and session binding are validated by the
            # API before Query Routing. Keep temporary attachments out of the
            # governed KB/business scope. The disabled flag keeps the existing
            # no-tools answer path; the enabled flag emits the native temporary
            # attachment Goal without selecting a capability. The ContextPacket
            # may contain complete bounded attachment context, which is
            # intentionally larger than the routing candidate contract. Route
            # on the original user query so attachment bytes cannot overflow or
            # steer the Goal candidate; the full context remains available to
            # generation.
            lf_selection = None
            fixed_sales_report = None
            # The main Agent already planned a complete read for this exact
            # standalone request. Compound requests still need V2 routing.
            standalone_summary = attachment_candidate_verification and requests_document_summary(
                envelope.query_input.raw_query,
                multiple_sources=len(envelope.requested_resources.attachment_refs) > 1,
            )
            raw = envelope.query_input.raw_query
            # A complete text span cannot prove a single source covers both sides.
            # Check only the user's request, before either native or V2 selection.
            if (
                not verified_attachment_child
                and len(envelope.requested_resources.attachment_refs) == 1
                and (
                    _requests_system_order_reconciliation(raw)
                    or _requests_separate_knowledge_lookup(raw)
                )
            ):
                return GoalRoutingResult(
                    status="reject",
                    handling_action="unsupported",
                    reason_codes=("MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE",),
                )
            if (
                self._multi_goal_route_entry_enabled
                and not verified_attachment_child
                and (
                    not attachment_capability
                    or self.attachment_shipment_continuation_enabled
                    and not standalone_summary
                )
            ):
                candidate = self._single_attachment_v2_candidate(
                    packet,
                    envelope,
                    lineage,
                    order_review=order_review,
                    attachment_candidate_verification=attachment_candidate_verification,
                )
                if isinstance(candidate, (GoalRoutingResult, AttachmentShipmentSelection)):
                    return candidate
                fallback_reason = ("ATTACHMENT_SINGLE_GOAL_V2_VERIFIED",)
            else:
                candidate = _attachment_analysis_candidate(
                    attachment_execution_query(packet, envelope),
                    full_text_analysis_enabled=self._attachment_full_text_analysis_enabled,
                    targeted_retrieval_enabled=(
                        self._attachment_targeted_retrieval_enabled
                        and not attachment_candidate_verification
                    ),
                )
            if sales is not None:
                candidate = _attachment_analysis_candidate(
                    raw, full_text_analysis_enabled=True, targeted_retrieval_enabled=False
                )
                fallback_reason = (*fallback_reason, sales.route_code)
            fallback_reason = fallback_reason or (
                ("ATTACHMENT_TARGETED_RETRIEVAL_ROUTED",)
                if candidate.task_candidate == TEMPORARY_ATTACHMENT_TARGETED_GOAL
                else ("ATTACHMENT_FULL_TEXT_ANALYSIS_ROUTED",)
                if self._attachment_full_text_analysis_enabled
                else ("ATTACHMENT_CONTEXT_DIRECT_ANALYSIS",)
            )
        else:
            candidate = None
            lf_selection = None
            fixed_sales_report = None
            # An explicitly selected knowledge workspace owns the request's
            # resource scope.  Do not preselect an LF metric merely because a
            # document field happens to contain a label such as “销售总额”.
            # Otherwise the later knowledge-goal override leaves the LF
            # DataProfile/SourceBinding versions on the ScopeGrant, which
            # cannot match this request's knowledge-runtime snapshot.
            if (
                self._multi_goal_route_entry_enabled
                and self.review_enabled
                and packet.mode == "normal"
                and preference.constraint not in {"knowledge", "business_identifier"}
                and (
                    inline := resolve_inline_sales_month(
                        packet.effective_query,
                        envelope,
                        relative_periods=self._relative_time_enabled,
                    )
                )
            ):
                period, metrics = inline
                return self._prepare_multi_goal_v2(
                    candidate=_inline_monthly_goals(packet.effective_query, metrics),
                    packet=packet,
                    envelope=envelope,
                    lineage=lineage,
                    report_period=period,
                )
            if has_historical_analysis_ref(envelope):
                requested = VersionedArtifactRefV1.model_validate(
                    envelope.requested_analysis_output_ref.model_dump(mode="json")
                )
                request = AdHocReportRequestV1(authorized_analysis_output_ref=requested)
                report_resolution = ReportRequestResolution(
                    status="resolved",
                    request=request,
                    report_scope_ref=(f"slot:report_scope:{canonical_sha256(request)[:24]}"),
                    reason_code="GOVERNED_AD_HOC_REPORT_STRUCTURALLY_RESOLVED",
                )
                candidate = _ad_hoc_report_candidate(packet.effective_query)
                fallback_reason = ("GOVERNED_AD_HOC_REPORT_STRUCTURALLY_RESOLVED",)
            elif (
                (not self._multi_goal_route_entry_enabled or self._sales_report_interaction_enabled)
                and self._governed_standard_reports_v1_enabled
            ) and (preference.constraint != "knowledge" or has_historical_analysis_ref(envelope)):
                report_resolution = self._report_request_resolver.resolve(
                    envelope=envelope, context_query=packet.effective_query
                )
                if report_resolution.status == "clarify":
                    return GoalRoutingResult(
                        status="clarify",
                        handling_action="clarify",
                        reason_codes=tuple(filter(None, (report_resolution.reason_code,))),
                        missing_requirements=(
                            report_resolution.missing_requirement or "report_scope",
                        ),
                    )
                if report_resolution.status == "unsupported":
                    return GoalRoutingResult(
                        status="reject",
                        handling_action="unsupported",
                        reason_codes=(report_resolution.reason_code or "REPORT_NOT_SUPPORTED",),
                    )
                if report_resolution.status == "deferred":
                    return GoalRoutingResult(
                        status="reject",
                        handling_action="unavailable",
                        reason_codes=(
                            report_resolution.reason_code
                            or REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE,
                        ),
                    )
                if report_resolution.status == "not_report":
                    report_resolution = None
                elif report_resolution.status == "resolved":
                    request = report_resolution.request
                    if not isinstance(request, StandardReportRequestV1):
                        raise ValueError("ad hoc reports require an authorized V2 scope grant")
                    candidate = _governed_sales_report_candidate(
                        packet.effective_query,
                        request,
                    )
                    fallback_reason = (report_resolution.reason_code or "",)

            if (
                self._multi_goal_route_entry_enabled
                and self._resumable_lf_slots
                and preference.constraint not in {"knowledge", "business_identifier"}
                and not has_historical_analysis_ref(envelope)
                and not envelope.requested_resources.knowledge_base_ids
                and not envelope.requested_resources.document_ids
                and not envelope.requested_resources.attachment_refs
                and (
                    report_resolution is None
                    # The fixed path carries calendar dates only. Even on the last
                    # day, it must never replace the request's precise upper bound.
                    or (
                        isinstance(report_resolution.request, StandardReportRequestV1)
                        and report_resolution.request.period_mode in {"completed", "exact"}
                    )
                )
                and (
                    monthly := classify_lf_report_intent(
                        packet.effective_query, fixed_monthly_only=True
                    )
                ).requested
            ):
                if monthly.reason_code:
                    return GoalRoutingResult(
                        status="reject",
                        handling_action="unsupported",
                        reason_codes=(monthly.reason_code,),
                    )
                try:
                    reference_date, _ = _time_reference_date(envelope)
                except _RequestTimezoneUnavailable:
                    return GoalRoutingResult(
                        status="reject",
                        handling_action="unsupported",
                        reason_codes=("TIMEZONE_DATA_UNAVAILABLE",),
                    )
                period = resolve_time_expression(
                    packet.effective_query,
                    reference_date=reference_date,
                    compact_same_year_ranges=self._compact_date_range_enabled,
                ).time_range
                request = report_resolution.request if report_resolution else None
                if (
                    period
                    and period.period_type == "month"
                    and (
                        request is None
                        or (
                            request.report_family_id == "sales_standard_v1"
                            and request.main_period.period_type == "month"
                            and request.main_period.period_start == period.start
                            and request.main_period.period_end == period.end
                        )
                    )
                ):
                    report = (
                        candidate
                        if request
                        else _fixed_sales_monthly_candidate(packet.effective_query)
                    )
                    return self._prepare_multi_goal_v2(
                        candidate=_monthly_goals(report, packet.effective_query),
                        packet=packet,
                        envelope=envelope,
                        lineage=lineage,
                        report_period=period,
                    )
            if (
                candidate is None
                and not self._multi_goal_route_entry_enabled
                and preference.constraint == "knowledge"
                and (
                    preference.reason_code == "INTRODUCTION_KNOWLEDGE_QUERY"
                    or (
                        envelope.workspace_preference == "knowledge"
                        and classify_query(packet.effective_query).query_type == "introduction"
                    )
                )
                and not envelope.requested_resources.attachment_refs
                and envelope.requested_resources.selection_mode in {"auto", "all_authorized"}
            ):
                # SelectionAwareRoutingPolicy has already resolved this request to the
                # governed knowledge workspace (for example, an introduction query or
                # an explicit knowledge selection). Calling semantic understanding here
                # cannot broaden or change that governed scope; it only adds a remote
                # model round trip before the same knowledge goal is restored below.
                candidate = _knowledge_candidate(packet.effective_query)
                fallback_reason = (
                    "KNOWLEDGE_CONSTRAINT_FAST_PATH",
                    "DETERMINISTIC_GOAL_FALLBACK",
                    # Preserve the published diagnostic used by existing clients while
                    # the fast path replaces the previous post-model override.
                    "EXPLICIT_KNOWLEDGE_GOAL_OVERRIDE",
                )
            elif candidate is None:
                candidate = self._understanding.understand(
                    packet,
                    **(
                        {
                            # Attachment goals require the selected-resource path above.
                            "semantic_goals": tuple(
                                g.goal_type
                                for g in self._goal_registry.goals
                                if g.goal_type
                                not in {
                                    TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
                                    TEMPORARY_ATTACHMENT_TARGETED_GOAL,
                                }
                            ),
                            "knowledge_context": preference.reason_code
                            == "EXPLICIT_KNOWLEDGE_SCOPE_SELECTED",
                            "sales_review": sales_turn.window if sales_turn else None,
                        }
                        if self._semantic_task_context_enabled
                        else {}
                    ),
                )
                if sales_turn:
                    try:
                        sales_turn.check_candidate(
                            candidate,
                            packet,
                            envelope,
                            preference,
                            resumable=self._multi_goal_route_entry_enabled
                            and self._resumable_lf_slots,
                        )
                    except MultiGoalUnderstandingError as exc:
                        return GoalRoutingResult(
                            status="reject", handling_action="unsupported", reason_codes=(exc.code,)
                        )
            if (
                not isinstance(candidate, UnderstandingCandidateV2)
                and preference.constraint != "knowledge"
                and report_resolution is None
            ):
                try:
                    lf_selection = select_lf_metric_intent(packet.effective_query)
                except LfAnalyticsRequestRejected as exc:
                    return GoalRoutingResult(
                        status="reject",
                        handling_action="unsupported",
                        reason_codes=(exc.code,),
                    )
                fixed_sales_report = requests_lf_fixed_sales_monthly_report(packet.effective_query)
                if fixed_sales_report:
                    lf_selection = None
                    candidate = _fixed_sales_monthly_candidate(packet.effective_query)
                    fixed_report_scope = True
                elif lf_selection is not None:
                    candidate = _fallback_candidate(
                        goal_type="business.descriptive_analysis",
                        objective="Run one approved governed LF metric query",
                        query=packet.effective_query,
                        workspace="business",
                    )
        subject_ref = (
            lf_selection.subject_ref
            if lf_selection is not None
            else "sales_order"
            if fixed_sales_report or report_resolution is not None
            else None
        )
        return candidate, fallback_reason, subject_ref, fixed_report_scope, report_resolution

    def _build_goals(
        self,
        *,
        request_id: str,
        candidate: UnderstandingCandidate,
        resolved: ResolvedUnderstanding,
        attachment_refs: tuple[str, ...],
        structured_file_lookup: bool = False,
    ) -> tuple[GoalSpec, ...] | tuple[str, ...]:
        definitions: dict[str, GoalDefinition] = {}
        for item in candidate.goal_candidates:
            if item.confidence < 0.6:
                return ("semantic_understanding",)
            try:
                definitions[item.candidate_id] = self._goal_registry.require(item.goal_type)
            except KeyError:
                return ("registered_goal",)

        available_slot_types = {
            ref.split(":", maxsplit=2)[1]
            for ref in resolved.resolved_slot_refs
            if ref.startswith("slot:") and ref.count(":") == 2
        }
        missing = tuple(
            dict.fromkeys(
                slot_type
                for item in candidate.goal_candidates
                for slot_type in definitions[item.candidate_id].blocking_slot_types
                if slot_type not in available_slot_types
            )
        )
        if missing:
            return missing

        goal_ids = {
            item.candidate_id: _stable_id("goal", request_id, item.candidate_id)
            for item in candidate.goal_candidates
        }
        time_scope = _time_scope(resolved)
        goals: list[GoalSpec] = []
        record_knowledge_pair = (
            self._knowledge_record_enabled
            and tuple(sorted(goal.goal_type for goal in candidate.goal_candidates))
            == KNOWLEDGE_RECORD_GOAL_TYPES
        )
        for item in candidate.goal_candidates:
            definition = definitions[item.candidate_id]
            entity_refs = (
                ()
                if record_knowledge_pair and definition.domain == "knowledge"
                else tuple(entity.entity_id for entity in resolved.entity_refs)
            )
            requirements = tuple(
                EvidenceRequirement(
                    requirement_id=_stable_id(
                        "evidence-requirement",
                        goal_ids[item.candidate_id],
                        evidence_kind,
                    ),
                    evidence_kind=evidence_kind,
                    subject_refs=(
                        attachment_refs if evidence_kind == "temporary_attachment" else entity_refs
                    ),
                    time_scope=time_scope,
                )
                for evidence_kind in definition.required_kinds_for_source(
                    structured_file_lookup=structured_file_lookup,
                )
            )
            relevant_slots = tuple(
                ref
                for ref in resolved.resolved_slot_refs
                if ref.split(":", maxsplit=2)[1] in definition.blocking_slot_types
            )
            goals.append(
                GoalSpec(
                    goal_id=goal_ids[item.candidate_id],
                    ordinal=item.ordinal,
                    domain=definition.domain,
                    goal_type=item.goal_type,
                    objective=item.objective,
                    standalone_query=item.standalone_query,
                    entity_refs=entity_refs,
                    resolved_slot_refs=relevant_slots,
                    evidence_requirements=requirements,
                    depends_on_goal_ids=tuple(
                        goal_ids[dependency_id] for dependency_id in item.depends_on_candidate_ids
                    ),
                    confidence=item.confidence,
                    reason_codes=tuple(
                        dict.fromkeys(
                            [
                                *resolved.deterministic_rule_hits,
                                *resolved.candidate_conflicts,
                            ]
                        )
                    ),
                )
            )
        return tuple(goals)


class _SourceBindingAdapter:
    def __init__(self, registry: AgentRunRegistry, *, source_id: str | None = None) -> None:
        self._registry = registry
        self._source_id = source_id

    def resolve(self, workspace: str):
        if self._source_id is not None:
            source = self._registry.enabled_source(self._source_id)
            if workspace not in {"business", "hybrid"} or source is None:
                return None
            return SourceBindingReference(binding_id=self._source_id, status="enabled")
        return self._registry.analytics_binding(workspace)


def _single_lf_sales_v2_candidate(
    candidate: UnderstandingCandidateV2,
    query: str,
    *,
    reference_date: date,
    compact_date_ranges: bool = False,
    relative_time: bool = False,
    include_logistics: bool = False,
    require_complete_slots: bool = False,
) -> UnderstandingCandidate | None:
    """Project executable single-metric requests; keep pending slots on their resumable path."""
    if (
        candidate.workspace_candidate != "business"
        or len(candidate.goal_candidates) != 1
        or candidate.unmapped_requirements
        or candidate.shared_constraints
        or set(candidate.intent_families) != {"descriptive_analysis"}
        or candidate.intent_subtypes
        or candidate.entity_mentions
        or candidate.desired_output not in {"answer", "analysis"}
        or candidate.deliverable_spec.response_mode not in {"answer_only", "inline_analysis"}
        or candidate.deliverable_spec.report_mode != "none"
        or candidate.deliverable_spec.report_type is not None
        or candidate.deliverable_spec.export_formats
    ):
        return None
    goal = candidate.goal_candidates[0]
    slots = extract_slots(query)
    if (
        goal.goal_type != "business.descriptive_analysis"
        or goal.depends_on_candidate_ids
        or goal.subject_mentions
        or any(item.kind != "time" for item in goal.per_goal_constraints)
        or goal.entity_mentions
        or any(item.slot_type != "time_scope" for item in goal.slot_candidates)
        or goal.document_answer_purpose is not None
        or goal.output_intent not in {"answer", "summary", "list"}
        or query[: goal.requirement_span.start].strip()
        or query[goal.requirement_span.end :].strip()
        or any((slots.order_number, slots.express_no, slots.brand_number, slots.driver_name))
    ):
        return None
    validate_requirement_spans(candidate, query)
    try:
        metric = select_lf_metric_intent(query)
    except LfAnalyticsRequestRejected:
        return None
    if (metric is None and analytical_metric_status(query) != "unconfirmed") or (
        metric is not None and metric.subject_ref != "sales_order" and not include_logistics
    ):
        return None
    time_values = tuple(
        filter(
            None,
            (
                candidate.time_expression,
                goal.time_expression,
                *(item.value for item in goal.slot_candidates),
                *(item.value_candidate for item in goal.per_goal_constraints),
            ),
        )
    )
    query_time = resolve_time_expression(
        query,
        reference_date=reference_date,
        compact_same_year_ranges=compact_date_ranges,
        relative_periods=relative_time,
    )
    if require_complete_slots and (
        metric is None or query_time.time_range is None or query_time.missing_slots
    ):
        return None
    for value in time_values:
        proposed = resolve_time_expression(
            value,
            reference_date=reference_date,
            compact_same_year_ranges=compact_date_ranges,
            relative_periods=relative_time,
        )
        if (
            query_time.time_range is None
            or proposed.time_range != query_time.time_range
            or proposed.comparison_time_range != query_time.comparison_time_range
        ):
            return None
    payload = candidate.model_dump(include=set(UnderstandingCandidate.model_fields))
    payload["goal_candidates"] = [
        {
            **goal.model_dump(include=set(GoalUnderstandingCandidate.model_fields)),
            "standalone_query": query,
            "time_expression": goal.time_expression or (time_values[0] if time_values else None),
        }
    ]
    return UnderstandingCandidate.model_validate(payload)


def _keep_knowledge_topic_as_answer(
    candidate: UnderstandingCandidateV2, packet: ContextPacket, envelope: QueryEnvelope
) -> UnderstandingCandidateV2:
    """Use authorized knowledge retrieval for a topic described in summary form."""
    resources = envelope.requested_resources
    if (
        len(candidate.goal_candidates) != 1
        or candidate.unmapped_requirements
        or candidate.shared_constraints
        or candidate.desired_output != "answer"
        or candidate.deliverable_spec.response_mode != "answer_only"
        or candidate.deliverable_spec.export_formats
        or envelope.delivery_preference.mode != "answer"
        or envelope.workspace_preference not in {"auto", "knowledge"}
        or resources.document_ids
        or resources.attachment_refs
    ):
        return candidate
    goal = candidate.goal_candidates[0]
    if (
        goal.goal_type != "knowledge.question_answer"
        or goal.output_intent != "summary"
        or goal.document_answer_purpose != "document_content"
        or not goal.subject_mentions
        or goal.per_goal_constraints
        or goal.depends_on_candidate_ids
        or goal.standalone_query.strip() != packet.effective_query.strip()
    ):
        return candidate
    query = packet.effective_query.strip()
    if (
        _DOCUMENT_REFERENCE_RE.search(query)
        or _DOCUMENT_SUBJECT_RE.search(query)
        or any(
            subject.label not in query or _DOCUMENT_SUBJECT_RE.search(subject.label)
            for subject in goal.subject_mentions
        )
        or _has_unresolved_composite_intent(query)
        or classify_query(query).is_multi_entity
    ):
        return candidate
    return candidate.model_copy(
        update={
            "goal_candidates": (goal.model_copy(update={"output_intent": "answer"}),),
        }
    )


def _single_social_v2_candidate(
    candidate: UnderstandingCandidateV2,
    query: str,
) -> UnderstandingCandidate | None:
    """Preserve the zero-tool boundary for a complete, plain conversational goal."""
    if (
        candidate.workspace_candidate != "general_chat"
        or len(candidate.goal_candidates) != 1
        or candidate.unmapped_requirements
        or candidate.shared_constraints
        or candidate.desired_output != "answer"
        or candidate.deliverable_spec.response_mode != "answer_only"
        or candidate.deliverable_spec.report_mode != "none"
        or candidate.deliverable_spec.export_formats
    ):
        return None
    goal = candidate.goal_candidates[0]
    if (
        goal.goal_type != "conversation.social_reply"
        or goal.depends_on_candidate_ids
        or goal.subject_mentions
        or goal.per_goal_constraints
        or goal.output_intent != "answer"
        or query[: goal.requirement_span.start].strip()
        or query[goal.requirement_span.end :].strip()
    ):
        return None
    validate_requirement_spans(candidate, query)
    payload = candidate.model_dump(include=set(UnderstandingCandidate.model_fields))
    payload["goal_candidates"] = [
        goal.model_dump(include=set(GoalUnderstandingCandidate.model_fields))
    ]
    return UnderstandingCandidate.model_validate(payload)


def _deterministic_fallback(
    packet: ContextPacket,
    envelope: QueryEnvelope,
    preference: RoutingPreferenceDecision,
) -> UnderstandingCandidate | None:
    if packet.query_plan.action == "memory_read":
        return _fallback_candidate(
            goal_type="conversation.history_recall",
            objective="Recall selected conversation history",
            query=packet.effective_query,
            workspace="knowledge",
        )
    if preference.constraint == "knowledge":
        return _knowledge_candidate(packet.effective_query)
    if preference.constraint == "business_identifier":
        if _has_unresolved_composite_intent(packet.effective_query):
            return None
        return _business_identifier_candidate(
            packet.effective_query,
            preference.business_identifier or "",
        )

    # The UI's default is ``workspace_preference=auto``.  A transient semantic
    # provider failure must not turn an otherwise ordinary, unscoped knowledge
    # question into a terminal clarification.  Route it through the existing
    # knowledge Goal instead: AuthorizedScopeService will still intersect the
    # actor's role with the request-pinned enabled sources before any retrieval
    # can occur.  This does not manufacture a resource selection or widen a
    # previous grant.
    if envelope.workspace_preference == "auto":
        if "no_retrieval" in packet.query_plan.reason_tags:
            return _conversation_candidate(packet.effective_query)
        return _knowledge_candidate(packet.effective_query)

    slots = extract_slots(packet.effective_query)
    business_identifier = (
        slots.order_number or slots.express_no or slots.brand_number or slots.driver_name
    )
    if not business_identifier:
        requested = envelope.requested_resources
        explicit_knowledge_scope = envelope.workspace_preference == "knowledge" or bool(
            requested.knowledge_base_ids or requested.document_ids or requested.attachment_refs
        )
        if not explicit_knowledge_scope:
            return None
        return _knowledge_candidate(packet.effective_query)
    return _business_identifier_candidate(packet.effective_query, business_identifier)


def _is_classified_candidate(candidate: UnderstandingCandidate) -> bool:
    return candidate.confidence >= 0.6 and bool(candidate.intent_families)


def _can_preserve_unresolved_knowledge_term(
    *,
    candidate: UnderstandingCandidate,
    envelope: QueryEnvelope,
    registry: GoalRegistry,
) -> bool:
    """Keep unregistered words as retrieval text in a governed KB scope.

    Entity resolution remains fail-closed for business/conversation Goals. A
    pure knowledge Goal has no entity slot requirement. Its concrete selection,
    server-owned all-authorized scope, or governed automatic selection remains
    bounded by the actor's authorized knowledge sources, so an unregistered
    company/policy/product term cannot broaden the authorized read boundary.
    """

    requested = envelope.requested_resources
    has_concrete_scope = bool(
        requested.knowledge_base_ids or requested.document_ids or requested.attachment_refs
    )
    has_server_authorized_scope = requested.selection_mode == "all_authorized"
    has_governed_auto_scope = (
        requested.selection_mode == "auto"
        and envelope.workspace_preference in {"auto", "knowledge"}
    )
    if not (has_concrete_scope or has_server_authorized_scope or has_governed_auto_scope):
        return False
    if not candidate.goal_candidates:
        return False
    try:
        definitions = tuple(registry.require(goal.goal_type) for goal in candidate.goal_candidates)
    except KeyError:
        return False
    return all(
        definition.domain == "knowledge" and "entity" not in definition.blocking_slot_types
        for definition in definitions
    )


def _record_knowledge_entity_projection(candidate, effective_query, entity_registry):
    """Partition only this registered pair; preserve extra business constraints."""
    record = next(
        goal for goal in candidate.goal_candidates if goal.goal_type == "business.order.lookup"
    )
    knowledge = next(
        goal for goal in candidate.goal_candidates if goal.goal_type == "knowledge.question_answer"
    )
    original, local = extract_slots(effective_query), extract_slots(record.standalone_query)
    original_id = (
        original.order_number
        or original.express_no
        or original.brand_number
        or original.driver_name
    )
    local_id = local.order_number or local.express_no or local.brand_number or local.driver_name
    if not original_id or original_id != local_id or not local.has_valid_slot:
        raise ValueError("business identifier was not preserved")
    business_mentions = list(
        dict.fromkeys(
            (
                *record.entity_mentions,
                *(slot.value for slot in record.slot_candidates if slot.slot_type == "entity"),
            )
        )
    )
    knowledge_mentions = set(knowledge.entity_mentions) | {
        slot.value for slot in knowledge.slot_candidates if slot.slot_type == "entity"
    }
    for mention in candidate.entity_mentions:
        if is_business_identifier_mention(mention, original_id):
            continue
        in_business = mention in business_mentions or mention in record.standalone_query
        in_knowledge = mention in knowledge_mentions or mention in knowledge.standalone_query
        if not in_business and not in_knowledge:
            raise ValueError("unassigned top-level entity")
        if in_business:
            business_mentions.append(mention)
    if any(
        not is_business_identifier_mention(mention, original_id)
        and not entity_registry.resolve([mention])
        for mention in business_mentions
    ):
        raise ValueError("unresolved business entity")
    # A registered entity in the original request must occur in a declared
    # Goal. It must never disappear merely because the model omitted a mention.
    original_refs = {item.entity_id for item in entity_registry.resolve([effective_query])}
    local_refs = {
        item.entity_id
        for item in entity_registry.resolve(
            [
                record.standalone_query,
                knowledge.standalone_query,
                *business_mentions,
                *sorted(knowledge_mentions),
            ]
        )
    }
    if not original_refs <= local_refs:
        raise ValueError("unassigned registered entity")
    if original_refs:
        business_refs = {
            item.entity_id
            for item in entity_registry.resolve(
                [
                    record.standalone_query,
                    *business_mentions,
                ]
            )
        }
        clauses = _COMPOSITE_INTENT_RE.split(effective_query)
        record_clauses = []
        for clause in clauses:
            slots = extract_slots(clause)
            clause_identifier = (
                slots.order_number or slots.express_no or slots.brand_number or slots.driver_name
            )
            if clause_identifier == original_id:
                record_clauses.append(clause)
        if len(clauses) > 1 and len(record_clauses) == 1:
            protected = {item.entity_id for item in entity_registry.resolve(record_clauses)}
        else:
            # No deterministic clause anchor: an original registered condition
            # cannot be silently assigned exclusively to the knowledge branch.
            protected = original_refs
        if not protected <= business_refs:
            raise ValueError("original business entity condition was removed")
    return {
        "entity_query": record.standalone_query,
        "entity_mentions": list(dict.fromkeys(business_mentions)),
    }


def _taxonomy_candidate(
    candidate: UnderstandingCandidate | UnderstandingCandidateV2,
    query: str,
) -> UnderstandingCandidate | None:
    if isinstance(candidate, UnderstandingCandidateV2):
        # V1 fallback deduplicates by type and copies the whole query into
        # every goal. It cannot preserve v2 requirement instances.
        raise MultiGoalUnderstandingError("MULTI_GOAL_TAXONOMY_FALLBACK_FORBIDDEN")
    goal_types = mapped_goal_types(candidate.intent_families, candidate.intent_subtypes)
    if not goal_types:
        return None

    dependencies: tuple[str, ...] = ()
    goals: list[GoalUnderstandingCandidate] = []
    for ordinal, goal_type in enumerate(goal_types, start=1):
        candidate_id = f"taxonomy-{ordinal}"
        if goal_type == "delivery.report_request" and goals:
            dependencies = (goals[-1].candidate_id,)
        goals.append(
            GoalUnderstandingCandidate(
                candidate_id=candidate_id,
                ordinal=ordinal,
                goal_type=goal_type,
                objective=candidate.task_candidate,
                standalone_query=query,
                entity_mentions=tuple(candidate.entity_mentions),
                time_expression=candidate.time_expression,
                depends_on_candidate_ids=dependencies,
                confidence=candidate.confidence,
            )
        )
    return candidate.model_copy(update={"goal_candidates": tuple(goals)})


def _requests_separate_knowledge_lookup(query: str) -> bool:
    """An attachment-only candidate cannot satisfy an independent KB command."""
    if "知识库" not in query:
        return False
    text = re.sub(r'《[^》]*》|“[^”]*”|"[^"]*"', " ", query)
    if not re.search(r"附件|上传", text):
        return False
    for clause in re.split(r"[，,。；;！？!?\n]", text):
        lookup = re.search(
            r"(?:^|并且?|同时|另外|然后|另请)\s*(?:再)?(?:请|帮我)?(?:从|在|去|到)"
            r"知识库[中里内]?(?:检索|搜索|查询|查找|查一下)",
            clause,
        )
        if lookup and not re.search(
            r"不要|不用|无需|(?<!分)别|禁止|勿|如何|怎么", clause[: lookup.start()]
        ):
            return True
    return False


def _requests_system_order_reconciliation(query: str) -> bool:
    """Only explicit comparisons of two order sources in the same clause."""
    for clause in re.split(r"[，,。；;！？!?\n]", query):
        if "订单" not in clause or not _ORDER_COMPARISON_RE.search(clause):
            continue
        if re.search(
            r"(?:不(?:要|必|用)?|无需|禁止|(?:^|请|先)别|勿)(?:再|去|拿|把|将|与|和|跟|查|访问|读取|调用|对|比|核)"
            r"|两列|(?:订单号|金额|系统)列|系统[里中内]?(?:导出|下载)|如何|怎么",
            clause,
        ):
            continue
        attachment = re.search(r"附件|上传|表中|表里", clause)
        system = re.search(r"(?:正式|业务|销售|订单)系统|系统[里中内]", clause)
        if attachment and system:
            first, second = sorted((attachment, system), key=lambda match: match.start())
            between = clause[first.end() : second.start()]
            if re.search(r"[与和跟]", between) or _ORDER_COMPARISON_RE.search(between):
                return True
    return False


def _has_unresolved_composite_intent(query: str) -> bool:
    """Return whether a deterministic slot covers only part of the request.

    A governed identifier proves which business record is in scope, but it
    cannot prove what a second coordinated clause is asking the execution
    layer to do. When semantic understanding is unavailable, executing only
    the identifier lookup would be a silent partial success.
    """

    return bool(_COMPOSITE_INTENT_RE.search(query))


def _knowledge_candidate(query: str) -> UnderstandingCandidate:
    return _fallback_candidate(
        goal_type="knowledge.question_answer",
        objective="Answer from the explicitly selected governed knowledge scope",
        query=query,
        workspace="knowledge",
    )


def _conversation_candidate(query: str) -> UnderstandingCandidate:
    return _fallback_candidate(
        goal_type="conversation.social_reply",
        objective="Answer a no-retrieval general conversation turn",
        query=query,
        workspace="general_chat",
    )


def _attachment_analysis_candidate(
    query: str,
    *,
    full_text_analysis_enabled: bool,
    targeted_retrieval_enabled: bool,
) -> UnderstandingCandidate:
    strategy = select_attachment_query_strategy(query)
    targeted = (
        full_text_analysis_enabled
        and targeted_retrieval_enabled
        and strategy.strategy == "targeted"
    )
    return _fallback_candidate(
        goal_type=(
            TEMPORARY_ATTACHMENT_TARGETED_GOAL
            if targeted
            else TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL
            if full_text_analysis_enabled
            else "conversation.social_reply"
        ),
        objective=(
            "Answer a bounded question from the validated temporary chat attachment"
            if targeted
            else "Analyze the validated temporary chat attachment through governed evidence"
            if full_text_analysis_enabled
            else "Analyze the validated temporary chat attachment"
        ),
        query=query,
        workspace="knowledge",
    )


def _business_identifier_candidate(
    query: str,
    business_identifier: str,
) -> UnderstandingCandidate:
    return _fallback_candidate(
        goal_type="business.order.lookup",
        objective="Look up the explicitly identified business record",
        query=query,
        workspace="business",
        slot=SlotCandidate(
            slot_type="business_identifier",
            value=business_identifier,
        ),
    )


def _apply_business_identifier_constraint(
    *,
    candidate: UnderstandingCandidate,
    query: str,
    business_identifier: str,
    registry: GoalRegistry,
) -> tuple[UnderstandingCandidate, str]:
    """Protect the deterministic slot without discarding semantic goals.

    The identifier is authoritative, but it is not a top-level route. Compound
    requests may still contain knowledge, analysis or delivery goals. Replacing
    the complete semantic candidate here silently downgraded those requests to
    a single order lookup.
    """

    if not candidate.goal_candidates:
        return (
            _business_identifier_candidate(query, business_identifier),
            "DETERMINISTIC_GOAL_FALLBACK",
        )

    protected_slot = SlotCandidate(
        slot_type="business_identifier",
        value=business_identifier,
    )
    goals = list(candidate.goal_candidates)
    order_goal_index = next(
        (index for index, goal in enumerate(goals) if goal.goal_type == "business.order.lookup"),
        None,
    )
    if order_goal_index is not None:
        order_goal = goals[order_goal_index]
        goals[order_goal_index] = order_goal.model_copy(
            update={
                "slot_candidates": (
                    protected_slot,
                    *(
                        slot
                        for slot in order_goal.slot_candidates
                        if slot.slot_type != "business_identifier"
                    ),
                )
            }
        )
        reason = "DETERMINISTIC_SLOT_CONSTRAINED"
    else:
        candidate_id = "deterministic-business-identifier"
        existing_ids = {goal.candidate_id for goal in goals}
        suffix = 2
        while candidate_id in existing_ids:
            candidate_id = f"deterministic-business-identifier-{suffix}"
            suffix += 1
        goals = [
            GoalUnderstandingCandidate(
                candidate_id=candidate_id,
                ordinal=1,
                goal_type="business.order.lookup",
                objective="Look up the explicitly identified business record",
                standalone_query=query,
                slot_candidates=(protected_slot,),
                confidence=1.0,
            ),
            *[goal.model_copy(update={"ordinal": goal.ordinal + 1}) for goal in goals],
        ]
        reason = "DETERMINISTIC_GOAL_AUGMENTED"

    domains: set[str] = set()
    for goal in goals:
        try:
            domains.add(registry.require(goal.goal_type).domain)
        except KeyError:
            continue
    workspace = candidate.workspace_candidate
    if "business" in domains and "knowledge" in domains:
        workspace = "hybrid"
    elif domains == {"business"}:
        workspace = "business"

    return (
        candidate.model_copy(
            update={
                "workspace_candidate": workspace,
                "goal_candidates": tuple(goals),
            }
        ),
        reason,
    )


def _candidate_requests_business(
    candidate: UnderstandingCandidate,
    registry: GoalRegistry,
) -> bool:
    if candidate.workspace_candidate in {"business", "hybrid"}:
        return True
    goal_types = tuple(goal.goal_type for goal in candidate.goal_candidates)
    if not goal_types:
        goal_types = mapped_goal_types(
            candidate.intent_families,
            candidate.intent_subtypes,
        )
    for goal_type in goal_types:
        try:
            if registry.require(goal_type).domain == "business":
                return True
        except KeyError:
            continue
    return False


def _fallback_candidate(
    *,
    goal_type: str,
    objective: str,
    query: str,
    workspace: Literal["knowledge", "business", "general_chat"],
    slot: SlotCandidate | None = None,
) -> UnderstandingCandidate:
    return UnderstandingCandidate(
        workspace_candidate=workspace,
        task_candidate=goal_type,
        capability_candidates=[],
        goal_candidates=(
            GoalUnderstandingCandidate(
                candidate_id="deterministic-fallback",
                ordinal=1,
                goal_type=goal_type,
                objective=objective,
                standalone_query=query,
                slot_candidates=(slot,) if slot else (),
                confidence=1.0,
            ),
        ),
        desired_output="answer",
        deliverable_spec=DeliverableSpec(response_mode="answer_only"),
        confidence=1.0,
    )


def _sales_report_metrics():
    from app.domain.db.catalog import P0_SALES_DEFAULT_METRIC_IDS

    return zip(
        ("sales-order-count", "sales-amount-total", "sales-actual-payable"),
        ("销售订单数", "销售总额", "实际应付金额"),
        P0_SALES_DEFAULT_METRIC_IDS,
        strict=True,
    )


def _monthly_goals(candidate, query):
    span = RequirementSpanV1(
        start=0, end=len(query), text_sha256=hashlib.sha256(query.encode()).hexdigest()
    )
    return UnderstandingCandidateV2(
        workspace_candidate="business",
        task_candidate=candidate.task_candidate,
        desired_output="report",
        deliverable_spec=candidate.deliverable_spec.model_copy(
            update={"export_formats": list(requested_export_formats(query))}
        ),
        goal_candidates=tuple(
            GoalUnderstandingCandidateV2(
                **goal.model_dump(), requirement_span=span, output_intent="summary"
            )
            for goal in candidate.goal_candidates
        ),
        confidence=1.0,
    )


def _inline_monthly_goals(query: str, metrics: tuple[str, ...]) -> UnderstandingCandidateV2:
    catalog = {key: (candidate_id, label) for candidate_id, label, key in _sales_report_metrics()}
    span = RequirementSpanV1(
        start=0, end=len(query), text_sha256=hashlib.sha256(query.encode()).hexdigest()
    )
    return UnderstandingCandidateV2(
        workspace_candidate="business",
        task_candidate="sales_monthly_summary",
        deliverable_spec=DeliverableSpec(response_mode="answer_only"),
        goal_candidates=tuple(
            GoalUnderstandingCandidateV2(
                candidate_id=catalog[key][0],
                ordinal=i,
                goal_type="business.descriptive_analysis",
                objective=f"按月汇总{catalog[key][1]}",
                standalone_query=query,
                requirement_span=span,
                slot_candidates=(SlotCandidate(slot_type="metric", value=key),),
                output_intent="answer",
                analysis_answer=AnalysisAnswerV1(operation="total", presentation="brief"),
                confidence=1.0,
            )
            for i, key in enumerate(metrics, 1)
        ),
        confidence=1.0,
    )


def _resolve_monthly_goals(candidate, period):
    records = []
    goals = candidate.goal_candidates
    report = goals[-1].goal_type == "delivery.report_request"
    for item in goals[:-1] if report else goals:
        (slot,) = item.slot_candidates
        records.append(
            ResolvedGoalV1(
                candidate_id=item.candidate_id,
                metric_id=slot.value,
                analysis_version="analysis-binding.v1",
                time_scope=period,
                resolved_slot_refs=(
                    resolved_slot_ref("metric", slot.value),
                    resolved_slot_ref("time_scope", f"{period.start}:{period.end}"),
                ),
            )
        )
    if report:
        records.append(
            ResolvedGoalV1(
                candidate_id=goals[-1].candidate_id,
                resolved_slot_refs=(resolved_slot_ref("report_scope", candidate.task_candidate),),
            )
        )
    return ResolvedGoalsV1(
        candidate=candidate, goal_resolutions=tuple(records), sales_monthly_period=period
    )


def _fixed_sales_monthly_candidate(query: str) -> UnderstandingCandidate:
    goals = tuple(
        GoalUnderstandingCandidate(
            candidate_id=candidate_id,
            ordinal=ordinal,
            goal_type="business.descriptive_analysis",
            objective=f"按固定销售月报口径计算{label}",
            standalone_query=query,
            slot_candidates=(SlotCandidate(slot_type="metric", value=metric_id),),
            confidence=1.0,
        )
        for ordinal, (candidate_id, label, metric_id) in enumerate(_sales_report_metrics(), start=1)
    )
    dependency_ids = tuple(item.candidate_id for item in goals)
    return UnderstandingCandidate(
        workspace_candidate="business",
        task_candidate="fixed_sales_monthly_report",
        capability_candidates=[],
        goal_candidates=(
            *goals,
            GoalUnderstandingCandidate(
                candidate_id="sales-monthly-report",
                ordinal=4,
                goal_type="delivery.report_request",
                objective="从三个已验证销售指标生成固定销售月报",
                standalone_query=query,
                depends_on_candidate_ids=dependency_ids,
                confidence=1.0,
            ),
        ),
        desired_output="report",
        deliverable_spec=DeliverableSpec(
            response_mode=report_response_mode(query),
            inline_components=["summary", "kpi", "chart", "limitations"],
            report_mode="auto",
            report_type="sales_monthly_v1",
            report_detail="full",
            export_formats=["pdf", "xlsx"],
        ),
        confidence=1.0,
    )


def _governed_sales_report_candidate(
    query: str,
    request: StandardReportRequestV1,
) -> UnderstandingCandidate:
    """Build the phase-one sales report DAG from a resolved request."""

    labels = {
        "day": "日报",
        "week": "周报",
        "month": "月报",
        "quarter": "季报",
        "half_year": "半年报",
        "year": "年报",
        "custom": "期间报告",
    }
    label = labels[request.main_period.period_type]
    period_expression = (
        f"{request.main_period.period_start.isoformat()}至"
        f"{request.main_period.period_end.isoformat()}"
    )
    goals = tuple(
        GoalUnderstandingCandidate(
            candidate_id=candidate_id,
            ordinal=ordinal,
            goal_type="business.descriptive_analysis",
            objective=f"按治理销售{label}口径计算{metric_label}",
            standalone_query=query,
            slot_candidates=(SlotCandidate(slot_type="metric", value=metric_id),),
            time_expression=period_expression,
            confidence=1.0,
        )
        for ordinal, (candidate_id, metric_label, metric_id) in enumerate(
            _sales_report_metrics(), start=1
        )
    )
    dependency_ids = tuple(item.candidate_id for item in goals)
    return UnderstandingCandidate(
        workspace_candidate="business",
        task_candidate=f"governed_sales_{request.main_period.period_type}_report",
        capability_candidates=[],
        time_expression=period_expression,
        goal_candidates=(
            *goals,
            GoalUnderstandingCandidate(
                candidate_id="sales-standard-report",
                ordinal=4,
                goal_type="delivery.report_request",
                objective=f"从三个已验证销售指标生成治理销售{label}",
                standalone_query=query,
                depends_on_candidate_ids=dependency_ids,
                confidence=1.0,
            ),
        ),
        desired_output="report",
        deliverable_spec=DeliverableSpec(
            response_mode=report_response_mode(query),
            inline_components=["summary", "kpi", "chart", "limitations"],
            report_mode="auto",
            report_type=(f"{request.report_family_id}:{request.main_period.period_type}"),
            report_detail="full",
            export_formats=["pdf", "xlsx"],
        ),
        report_kind="standard",
        report_family=request.report_family_id,
        report_period=period_expression,
        period_mode="exact" if request.period_mode == "rolling" else request.period_mode,
        confidence=1.0,
    )


def _bind_fixed_sales_monthly_report_scope(
    resolved: ResolvedUnderstanding,
) -> ResolvedUnderstanding:
    """Bind the one report scope selected by the deterministic LF matcher."""

    scope_ref = _stable_id(
        "slot:report_scope",
        "fixed_sales_monthly",
        "sales_order",
    )
    return resolved.model_copy(
        update={
            "resolved_slot_refs": [*resolved.resolved_slot_refs, scope_ref],
            "deterministic_rule_hits": [
                *resolved.deterministic_rule_hits,
                "FIXED_SALES_MONTHLY_REPORT_SCOPE",
            ],
        }
    )


def _bind_governed_report_scope(
    resolved: ResolvedUnderstanding,
    resolution: ReportRequestResolution,
) -> ResolvedUnderstanding:
    """Bind the opaque scope emitted by the deterministic report resolver."""

    if resolution.status != "resolved" or resolution.report_scope_ref is None:
        raise ValueError("governed report scope requires a resolved report request")
    return resolved.model_copy(
        update={
            "resolved_slot_refs": [
                *resolved.resolved_slot_refs,
                resolution.report_scope_ref,
            ],
            "deterministic_rule_hits": [
                *resolved.deterministic_rule_hits,
                resolution.reason_code or "GOVERNED_REPORT_SCOPE_RESOLVED",
            ],
        }
    )


def _scope_intent(envelope: QueryEnvelope, resolved: ResolvedUnderstanding) -> ScopeIntent:
    requested = envelope.requested_resources
    explicitly_selected = bool(
        requested.knowledge_base_ids or requested.document_ids or requested.attachment_refs
    )
    derivation: Literal["explicit_user_selection", "deterministic_slot", "llm_candidate"] = (
        "explicit_user_selection"
        if explicitly_selected
        else "deterministic_slot"
        if resolved.resolved_slot_refs
        else "llm_candidate"
    )
    values = dict(
        requested_resource_refs=requested,
        inferred_entity_refs=tuple(entity.entity_id for entity in resolved.entity_refs),
        time_scope=_time_scope(resolved),
        metadata_filter_candidates=(),
        derivation=derivation,
    )
    if has_historical_analysis_ref(envelope):
        return ScopeIntentV2(
            **values,
            resolved_analysis_output_ref=envelope.requested_analysis_output_ref,
        )
    return ScopeIntent(**values)


def _ad_hoc_report_candidate(query: str) -> UnderstandingCandidate:
    return UnderstandingCandidate(
        workspace_candidate="business",
        task_candidate="governed_ad_hoc_report",
        capability_candidates=[],
        goal_candidates=(
            GoalUnderstandingCandidate(
                candidate_id="ad-hoc-report",
                ordinal=1,
                goal_type="delivery.report_request",
                objective="Create a governed report from one selected verified Analysis output",
                standalone_query=query,
                confidence=1.0,
            ),
        ),
        desired_output="report",
        deliverable_spec=DeliverableSpec(
            response_mode=report_response_mode(query),
            inline_components=["summary", "kpi", "chart", "limitations"],
            report_mode="auto",
            report_type="ad_hoc",
            report_detail="full",
            export_formats=["pdf", "xlsx"],
        ),
        report_kind="ad_hoc",
        analysis_reference_candidate="server_selected_exact_analysis_output",
        confidence=1.0,
    )


def _web_search_candidate(query: str) -> UnderstandingCandidate:
    return UnderstandingCandidate(
        workspace_candidate="knowledge",
        task_candidate="web_search",
        capability_candidates=[],
        goal_candidates=(
            GoalUnderstandingCandidate(
                candidate_id="web-search",
                ordinal=1,
                goal_type="web.search",
                objective="Search the authorized public web source",
                standalone_query=query,
                confidence=1.0,
            ),
        ),
        desired_output="answer",
        deliverable_spec=DeliverableSpec(response_mode="answer_only"),
        confidence=1.0,
    )


def _direct_answer_scope_intent(resolved: ResolvedUnderstanding) -> ScopeIntent:
    return ScopeIntent(
        requested_resource_refs=RequestedResources(),
        inferred_entity_refs=(),
        time_scope=None,
        metadata_filter_candidates=(),
        derivation="llm_candidate",
    )


def _time_scope(resolved: ResolvedUnderstanding) -> str | None:
    if resolved.time_range is None:
        return None
    return f"{resolved.time_range.start.isoformat()}/{resolved.time_range.end.isoformat()}"


def _time_reference_date(
    envelope: QueryEnvelope,
) -> tuple[date, str | None]:
    """Resolve user calendar intent from ingress time; data cutoff only limits evidence."""
    request_timezone, reason_code = _request_timezone(envelope.query_input.timezone)
    local_date = envelope.request_context.received_at.astimezone(request_timezone).date()
    return local_date, reason_code


def _request_timezone(name: str) -> tuple[tzinfo, str | None]:
    """Resolve an IANA zone without letting missing host tzdata crash routing.

    The packaged IANA database is authoritative. A fixed offset is safe only
    for the small set of configured zones that do not use DST. Other missing
    zones fail closed so Query Routing can request correction instead of
    silently calculating the wrong date.
    """

    try:
        return ZoneInfo(name), None
    except ZoneInfoNotFoundError as exc:
        fallback = _FIXED_OFFSET_TIMEZONES.get(name)
        if fallback is None:
            raise _RequestTimezoneUnavailable(name) from exc
        return fallback, "TIMEZONE_FIXED_OFFSET_FALLBACK"


def _stable_id(prefix: str, *values: str) -> str:
    digest = hashlib.sha256("\x1f".join(values).encode("utf-8")).hexdigest()[:24]
    return f"{prefix}:{digest}"


def _record_candidate(
    lineage: TraceLineageRecorder | None,
    candidate: UnderstandingCandidate | UnderstandingCandidateV2,
) -> None:
    if lineage is None:
        return
    lineage.record(
        "understanding.candidate.created",
        LineageProjection(
            schema="understanding_candidate",
            hash=f"sha256:{canonical_sha256(candidate)}",
            count=len(candidate.goal_candidates),
            reason="UNDERSTANDING_RESOLVED",
        ),
    )


def _record_resolved(
    lineage: TraceLineageRecorder | None,
    resolved: ResolvedUnderstanding,
) -> None:
    if lineage is None:
        return
    safe_projection = {
        "resolved_slot_refs": sorted(resolved.resolved_slot_refs),
        "deterministic_rule_hits": sorted(resolved.deterministic_rule_hits),
        "candidate_conflicts": sorted(resolved.candidate_conflicts),
        "entity_count": len(resolved.entity_refs),
    }
    lineage.record(
        "slots.resolved",
        LineageProjection(
            schema="resolved_slots",
            hash=f"sha256:{canonical_sha256(safe_projection)}",
            count=len(resolved.resolved_slot_refs),
            reason="SLOTS_RESOLVED",
        ),
    )


def _record_grant(
    lineage: TraceLineageRecorder | None,
    grant: AuthorizedScopeGrant,
) -> None:
    if lineage is None:
        return
    lineage.record(
        "scope.authorized",
        LineageProjection(
            schema="authorized_scope",
            hash=f"sha256:{grant.grant_hash}",
            ref=f"scope:{grant.grant_hash[:24]}",
            count=len(grant.authorized_goal_types),
            reason="SCOPE_AUTHORIZED",
            # A policy denial is a valid routing outcome, not a failed stage.
            # The final RoutePlan/Comparison records carry the disposition.
            status="ok",
        ),
    )


def _record_shadow_authorization(
    lineage: TraceLineageRecorder | None,
    *,
    grant: AuthorizedScopeGrant,
    comparison,
    error: str | None,
) -> None:
    if lineage is None or grant.authorization_mode != "shadow":
        return
    if error is not None:
        projection = LineageProjection(
            schema="route_shadow_comparison",
            hash=f"sha256:{grant.grant_hash}",
            ref="authorization:shadow-error",
            count=0,
            authorization_mode="shadow",
            authorization_revision=grant.authorization_revision,
            v1_resource_count=len(grant.knowledge_base_ids),
            difference_reason_codes="SHADOW_AUTHORIZATION_ERROR",
            reason="SHADOW_AUTHORIZATION_ERROR",
            status="ok",
        )
    else:
        assert comparison is not None
        differences = comparison.differences
        same = sum(1 for item in differences if item.kind.value == "SAME")
        v2_only = sum(1 for item in differences if item.kind.value == "V2_ONLY")
        legacy_only = sum(1 for item in differences if item.kind.value == "LEGACY_ONLY")
        reason_codes = ",".join(sorted({item.reason for item in differences}))
        projection = LineageProjection(
            schema="route_shadow_comparison",
            hash=f"sha256:{grant.grant_hash}",
            ref="authorization:shadow",
            count=len(differences),
            authorization_mode="shadow",
            authorization_revision=grant.authorization_revision,
            v1_resource_count=len(comparison.v1_knowledge_base_ids),
            v2_resource_count=len(comparison.v2.knowledge_base_ids()),
            same_count=same,
            v2_only_count=v2_only,
            legacy_only_count=legacy_only,
            difference_reason_codes=reason_codes or "NONE",
            reason="SHADOW_COMPARED",
            status="ok",
        )
    lineage.record("route.shadow.compared", projection)


def _merge_analysis_reply(
    previous,
    parsed,
    slot_kind,
    *,
    correction,
    allow_time,
    reply,
    measure_text,
    sales_clarification=False,
    prior_query=None,
    reference_date=None,
):
    """Only fill unresolved slots or one explicitly corrected slot on this Goal."""
    missing = set(previous.missing_requirements)
    refs = list(previous.resolved_slot_refs)
    changes = {}

    def replace_refs(*kinds):
        prefixes = tuple(f"slot:{kind}:" for kind in kinds)
        refs[:] = [ref for ref in refs if not ref.startswith(prefixes)]
        refs.extend(ref for ref in parsed.resolved_slot_refs if ref.startswith(prefixes))

    if correction and slot_kind not in {"time_scope", "metric", "comparison_basis"}:
        raise ValueError("LF_ANALYTICS_SCOPE_UNSUPPORTED")
    if slot_kind == "comparison_basis" and previous.time_scope:
        # Interpret an isolated date in the pending role before checking conflicts
        # with the primary. A relation is anchored to that primary, not the clock.
        pending_basis = (
            sales_clarification
            and missing == {"comparison_basis"}
            and previous.metric_id
            and select_lf_metric_request(previous.metric_id).subject_ref == "sales_order"
        )
        conflicting = parsed.metric_id or parsed.conflicts or parsed.entity_refs
        if pending_basis and (
            conflicting
            or parsed.version_intent
            or (parsed.comparison_period and parsed.time_scope != previous.time_scope)
            or extract_slots(reply).has_valid_slot
            or not unchanged_monthly_measure(reply, previous.metric_id)
        ):
            # No new condition is trusted. Preserve the primary and ask for
            # the baseline again instead of failing the whole continuation.
            return {}
        if not parsed.comparison_period and not conflicting:
            baseline = month_comparison_base(
                previous.time_scope,
                reply,
                explicit=parsed.time_scope if pending_basis else None,
                reference_date=reference_date if pending_basis else None,
            )
            if baseline:
                refs = [ref for ref in refs if not ref.startswith("slot:comparison_basis:")]
                refs.append(resolved_slot_ref("comparison_basis", reply))
                return dict(
                    comparison_period=baseline,
                    comparison_direction="primary_minus_comparison",
                    resolved_slot_refs=tuple(refs),
                    missing_requirements=tuple(sorted(missing - {"comparison_basis"})),
                )
            if pending_basis:
                return {}
    if "comparison_basis" in parsed.missing_requirements and not previous.comparison_period:
        missing.add("comparison_basis")
    if (
        parsed.metric_id
        and previous.metric_id
        and parsed.metric_id != previous.metric_id
        and not (correction and slot_kind == "metric")
    ):
        raise ValueError("LF_ANALYTICS_METRIC_CONFLICT")
    if (
        parsed.time_scope
        and previous.time_scope
        and parsed.time_scope != previous.time_scope
        and not (correction and slot_kind == "time_scope")
    ):
        raise ValueError("LF_ANALYTICS_PERIOD_CONFLICT")
    if (correction and slot_kind == "metric") or (not correction and "objective" in missing):
        replace_refs("metric", "objective")
        changes["metric_id"] = parsed.metric_id
        if parsed.metric_id:
            missing.discard("objective")
        else:
            missing.add("objective")
    if (correction and slot_kind in {"time_scope", "comparison_basis"}) or (
        not correction and missing.intersection({"time_scope", "time_range", "comparison_basis"})
    ):
        # A parsed date cannot stand in for the rest of a reply that changes the measure.
        if (
            sales_clarification
            and previous.metric_id in SALES_METRICS
            and not unchanged_monthly_measure(measure_text, previous.metric_id)
        ):
            return {}
        if parsed.time_scope and allow_time:
            replace_refs("time_scope", "comparison_basis")
            changes.update(
                time_scope=parsed.time_scope,
                comparison_period=parsed.comparison_period,
                comparison_direction=parsed.comparison_direction,
                inherited_constraint_origins=(),
                pending_time_text=None,
            )
            missing.difference_update({"time_scope", "time_range", "year"})
            if parsed.comparison_period:
                missing.discard("comparison_basis")
            elif (
                sales_clarification
                and correction
                and slot_kind == "time_scope"
                and previous.time_scope
                and previous.comparison_period
            ):
                # Never restore a superseded baseline from stale query text.
                origin = resolved_slot_ref("comparison_basis", prior_query) if prior_query else None
                base = (
                    rebase_month_comparison(
                        prior_query,
                        previous.time_scope,
                        previous.comparison_period,
                        parsed.time_scope,
                    )
                    if origin and origin in previous.resolved_slot_refs
                    else None
                )
                if base:
                    refs.append(origin)
                    changes.update(
                        comparison_period=base, comparison_direction=previous.comparison_direction
                    )
                else:
                    missing.add("comparison_basis")
        elif correction:
            raise ValueError("LF_ANALYTICS_PERIOD_CONFLICT")
        elif incomplete_month_expression(reply):
            changes["pending_time_text"] = reply
    changes.update(resolved_slot_refs=tuple(refs), missing_requirements=tuple(sorted(missing)))
    return changes
