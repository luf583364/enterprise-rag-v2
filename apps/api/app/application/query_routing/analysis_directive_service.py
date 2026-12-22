"""Deterministic RoutePlan -> AnalysisDirective composition."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib

from app.domain.analytics.time_model import TimeRange
from app.domain.query_routing.lf_metric_intent import (
    lf_chat_output_shapes,
    calendar_half_comparison_year,
)
from app.domain.db.slots import extract_slots
from app.domain.query_routing.analysis_directive import (
    AnalysisComparisonSpec,
    AnalysisDimensionRequirement,
    AnalysisDirective,
    AnalysisDirectiveDecision,
    AnalysisDirectiveDecisionOutcome,
    AnalysisKind,
    AnalysisOutputShape,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.knowledge_inventory import document_inventory_facets
from app.domain.query_routing.route_plan import (
    ROUTE_PLAN_V6_SCHEMA_VERSION,
    GoalSpecV2,
    RoutePlan,
    RoutePlanV3,
    RoutePlanV6,
)
from app.domain.query_routing.analysis_directive_v2 import (
    AnalysisDirectiveDecisionV2,
    AnalysisDirectiveV2,
    DimensionRefV2,
    MetricRefV2,
    StatusPolicyRefV1,
    TimeRoleRefV2,
)
from app.domain.analytics.metric_registry import lf_governed_metric_by_id
from app.application.data_services.lf_analytics_request import (
    LfAnalyticsRequestRejected,
    select_lf_analytics_request,
    select_lf_metric_request,
    LfAnalyticsRequestSelection,
)

_GOAL_ANALYSIS_KIND: dict[str, AnalysisKind] = {
    "web.search": "grounded_answer",
    "knowledge.question_answer": "grounded_answer",
    "knowledge.attachment_full_text_analysis": "document_analysis",
    "knowledge.attachment_targeted_question": "grounded_answer",
    "business.order.lookup": "grounded_answer",
    "business.descriptive_analysis": "descriptive_analysis",
    "business.comparison": "comparison",
    "delivery.report_request": "report",
}
_KIND_PRIORITY: tuple[AnalysisKind, ...] = (
    "report",
    "comparison",
    "descriptive_analysis",
    "document_analysis",
    "grounded_answer",
)


@dataclass(frozen=True)
class AnalysisDirectiveBuildResult:
    decision: AnalysisDirectiveDecision
    directive: AnalysisDirective | None


@dataclass(frozen=True)
class AnalysisDirectiveBuildResultV2:
    decision: AnalysisDirectiveDecisionV2
    directive: AnalysisDirectiveV2 | None


def select_bound_metric_request(goal: GoalSpecV2) -> LfAnalyticsRequestSelection:
    binding = goal.analysis_binding
    if binding is None:
        raise LfAnalyticsRequestRejected("LF_ANALYTICS_BINDING_MISSING")
    return select_lf_metric_request(
        binding.metric_id,
        trend=goal.output_intent in {"summary", "comparison", "report"},
        comparison_requested=binding.comparison_period is not None,
    )


class AnalysisDirectiveService:
    """Publish governed Analysis intent without reading Evidence or source data."""

    def build_for_knowledge_goal_v3(
        self,
        plan: RoutePlanV3,
        requirement_id: str,
        *,
        record_time_scope: TimeRange | None = None,
        allow_partial_facts: bool = False,
    ) -> AnalysisDirectiveBuildResult:
        """Bind one document Goal to its own Routing question, never the whole query."""
        plan = RoutePlanV3.model_validate(plan.model_dump(mode="json"))
        goals = tuple(goal for goal in plan.goals if goal.requirement_id == requirement_id)
        if (
            plan.disposition != "proceed"
            or len(goals) != 1
            or goals[0].goal_type not in {"knowledge.question_answer", "business.order.lookup"}
            or goals[0].output_intent not in {"answer", "list", "summary", "comparison"}
            or goals[0].output_intent == "comparison"
            and goals[0].goal_type != "knowledge.question_answer"
        ):
            raise ValueError("GOAL_ANALYSIS_ROUTING_UNSUPPORTED")
        goal = goals[0]
        if goal.goal_type == "business.order.lookup":
            if {req.evidence_kind for req in goal.evidence_requirements if req.required} != {
                "governed_document"
            }:
                raise ValueError("GOAL_RECORD_EVIDENCE_KIND_INVALID")
            if record_time_scope is not None:
                period = (
                    f"{record_time_scope.start.isoformat()}:{record_time_scope.end.isoformat()}"
                )
                ref = "slot:time_scope:" + hashlib.sha256(period.encode()).hexdigest()[:24]
                if ref not in goal.resolved_slot_refs:
                    raise ValueError("GOAL_RECORD_TIME_BINDING_INVALID")
            elif extract_slots(goal.standalone_query).is_record_range:
                raise ValueError("GOAL_RECORD_TIME_BINDING_MISSING")
        inventory_facets = document_inventory_facets(goal.standalone_query)
        completeness = "strict"
        if (
            allow_partial_facts
            and goal.goal_type == "knowledge.question_answer"
            and goal.output_intent == "answer"
        ):
            completeness = "allow_limited"
        fingerprint = canonical_sha256(
            {
                "route_hash": canonical_sha256(plan),
                "requirement_id": requirement_id,
                "goal_id": goal.goal_id,
                "question": goal.standalone_query,
                "output_intent": goal.output_intent,
                "subjects": tuple(subject.subject_id for subject in goal.subjects),
                "constraints": tuple(ref.model_dump(mode="json") for ref in goal.constraint_refs),
                **(
                    {"completeness_policy": completeness} if completeness == "allow_limited" else {}
                ),
            }
        )
        directive = AnalysisDirective(
            directive_id=f"goal-analysis-directive-{fingerprint[:24]}",
            analysis_kind="grounded_answer",
            resolved_query=goal.standalone_query,
            goal_refs=(goal.goal_id,),
            subject_refs=tuple(subject.subject_id for subject in goal.subjects),
            dimension_ids=inventory_facets,
            requested_output_shapes=("answer",),
            completeness_policy=completeness,
            time_scope=(
                f"{record_time_scope.start.isoformat()}/{record_time_scope.end.isoformat()}"
                if goal.goal_type == "business.order.lookup" and record_time_scope
                else None
            ),
            reason_codes=(
                "GOAL_ANALYSIS_ROUTING_READY",
                *(("KNOWLEDGE_DOCUMENT_INVENTORY_FACETS",) if inventory_facets else ()),
            ),
        )
        decision = AnalysisDirectiveDecision(
            decision_id=f"goal-analysis-decision-{fingerprint[:24]}",
            route_plan_id=plan.route_plan_id,
            route_plan_revision=plan.revision,
            outcome="ready",
            directive_ref=directive.to_ref(),
            reason_codes=("GOAL_ANALYSIS_ROUTING_READY",),
        )
        return AnalysisDirectiveBuildResult(decision=decision, directive=directive)

    def build(self, plan: RoutePlan) -> AnalysisDirectiveBuildResult:
        supported = tuple(
            goal for goal in plan.goals if analysis_kind_for_goal(goal.goal_type) is not None
        )
        if plan.disposition != "proceed":
            return self._terminal(
                plan,
                outcome="not_required",
                reason_codes=("ANALYSIS_DIRECTIVE_ROUTE_NOT_PROCEEDING",),
            )
        if not supported:
            return self._terminal(
                plan,
                outcome="not_required",
                reason_codes=("ANALYSIS_DIRECTIVE_GOAL_NOT_APPLICABLE",),
            )

        kinds = {
            kind
            for goal in supported
            if (kind := analysis_kind_for_goal(goal.goal_type)) is not None
        }
        analysis_kind = next(kind for kind in _KIND_PRIORITY if kind in kinds)
        attachment_subjects = temporary_attachment_subject_refs(plan)
        attachment_goal_present = any(
            goal.goal_type.startswith("knowledge.attachment_") for goal in supported
        )
        if attachment_goal_present and not attachment_subjects:
            return self._terminal(
                plan,
                outcome="rejected",
                reason_codes=("ANALYSIS_DIRECTIVE_ATTACHMENT_SUBJECTS_MISSING",),
            )
        subjects = (
            attachment_subjects
            if attachment_subjects
            else tuple(
                dict.fromkeys(entity_ref for goal in supported for entity_ref in goal.entity_refs)
            )
        )
        if analysis_kind == "document_analysis" and not subjects:
            return self._terminal(
                plan,
                outcome="rejected",
                reason_codes=("ANALYSIS_DIRECTIVE_ATTACHMENT_SUBJECTS_MISSING",),
            )
        if analysis_kind == "comparison" and len(subjects) < 2:
            return self._terminal(
                plan,
                outcome="clarify",
                missing_requirements=("comparison_subjects",),
                reason_codes=("ANALYSIS_DIRECTIVE_COMPARISON_SUBJECTS_MISSING",),
            )

        dimension_requirements: tuple[AnalysisDimensionRequirement, ...] = ()
        comparison_spec = None
        derivation = "routing_deterministic"
        reasons = ["ANALYSIS_DIRECTIVE_ROUTING_READY"]
        if analysis_kind == "comparison":
            requirement_fingerprint = canonical_sha256(
                {
                    "route_plan_id": plan.route_plan_id,
                    "route_plan_revision": plan.revision,
                    "selector": "shared_available",
                }
            )
            dimension_requirement = AnalysisDimensionRequirement(
                requirement_id=(f"analysis-dimension-requirement-{requirement_fingerprint[:24]}"),
                selector="shared_available",
            )
            dimension_requirements = (dimension_requirement,)
            comparison_spec = AnalysisComparisonSpec(
                subject_refs=subjects,
                dimension_requirement_refs=(dimension_requirement.requirement_id,),
            )
            derivation = "routing_governed_template"
            reasons.append("ANALYSIS_DIMENSIONS_USE_SHARED_AVAILABLE_POLICY")

        inventory_facets = ()
        if (
            analysis_kind == "grounded_answer"
            and len(supported) == 1
            and supported[0].goal_type == "knowledge.question_answer"
        ):
            inventory_facets = document_inventory_facets(supported[0].standalone_query)
            if inventory_facets:
                reasons.append("KNOWLEDGE_DOCUMENT_INVENTORY_FACETS")

        output_shapes = resolve_analysis_output_shapes(plan, analysis_kind)
        if "table" in output_shapes:
            reasons.append("ANALYSIS_TABLE_OUTPUT_REQUESTED")
        directive_fingerprint = canonical_sha256(
            {
                "route_plan_id": plan.route_plan_id,
                "route_plan_revision": plan.revision,
                "analysis_kind": analysis_kind,
                "goal_refs": [goal.goal_id for goal in supported],
                "subject_refs": subjects,
                **({"dimension_ids": inventory_facets} if inventory_facets else {}),
                "dimension_requirements": [
                    item.model_dump(mode="json") for item in dimension_requirements
                ],
                "comparison_spec": (
                    comparison_spec.model_dump(mode="json") if comparison_spec is not None else None
                ),
                "time_scope": plan.scope.scope_intent.time_scope,
                "requested_output_shapes": output_shapes,
                "derivation": derivation,
            }
        )
        directive = AnalysisDirective(
            directive_id=f"analysis-directive-{directive_fingerprint[:24]}",
            analysis_kind=analysis_kind,
            resolved_query=plan.query_resolution.effective_query,
            goal_refs=tuple(goal.goal_id for goal in supported),
            subject_refs=subjects,
            dimension_ids=inventory_facets,
            dimension_requirements=dimension_requirements,
            comparison_spec=comparison_spec,
            time_scope=plan.scope.scope_intent.time_scope,
            requested_output_shapes=output_shapes,
            completeness_policy="allow_limited",
            derivation=derivation,
            reason_codes=tuple(reasons),
        )
        decision_fingerprint = canonical_sha256(
            {
                "route_plan_id": plan.route_plan_id,
                "route_plan_revision": plan.revision,
                "directive_ref": directive.to_ref().model_dump(mode="json"),
                "reason_codes": reasons,
            }
        )
        decision = AnalysisDirectiveDecision(
            decision_id=f"analysis-directive-decision-{decision_fingerprint[:24]}",
            route_plan_id=plan.route_plan_id,
            route_plan_revision=plan.revision,
            outcome="ready",
            directive_ref=directive.to_ref(),
            reason_codes=tuple(reasons),
        )
        return AnalysisDirectiveBuildResult(decision=decision, directive=directive)

    def build_v2(
        self,
        plan: RoutePlan,
        *,
        selection: LfAnalyticsRequestSelection | None = None,
        compose_chat: bool = False,
    ) -> AnalysisDirectiveBuildResultV2:
        """Build one directive for exactly one owner-approved LF metric."""

        RoutePlan.model_validate(plan.model_dump())
        goal_type = plan.goals[0].goal_type if len(plan.goals) == 1 else None
        supported = plan.disposition == "proceed" and goal_type in {
            "business.descriptive_analysis",
            "business.comparison",
        }
        if selection is None:
            try:
                selection = select_lf_analytics_request(plan.query_resolution.effective_query)
            except LfAnalyticsRequestRejected:
                selection = None
        comparison_goal_mismatch = (
            goal_type == "business.comparison"
            and selection is not None
            and not selection.comparison_requested
        )
        if (
            not supported
            or selection is None
            or comparison_goal_mismatch
            or plan.scope.scope_intent.time_scope is None
        ):
            return _terminal_v2(plan, reason="ANALYSIS_DIRECTIVE_V2_ROUTE_UNSUPPORTED")
        goal = plan.goals[0]
        directive = AnalysisDirectiveV2(
            directive_id=_v2_directive_id(plan),
            analysis_kind="descriptive_analysis",
            resolved_query=plan.query_resolution.effective_query,
            goal_refs=(goal.goal_id,),
            subject_refs=(selection.subject_ref,),
            metric_refs=(
                MetricRefV2(
                    metric_id=selection.metric_id,
                    definition_version=lf_governed_metric_by_id(
                        selection.metric_id
                    ).definition_version,
                ),
            ),
            dimension_refs=(
                DimensionRefV2(
                    dimension_id=selection.dimension_id,
                    definition_version="v1",
                ),
            ),
            time_scope=plan.scope.scope_intent.time_scope,
            time_role_ref=TimeRoleRefV2(
                time_role_id=selection.time_role_id,
                definition_version="v1",
            ),
            filter_policy_refs=(
                StatusPolicyRefV1(
                    status_policy_id=selection.status_policy_id,
                    definition_version="v1",
                ),
            ),
            semantic_registry_version="sales-logistics-semantics.v1",
            period_comparison=(
                "calendar_halves"
                if compose_chat
                and calendar_half_comparison_year(plan.query_resolution.effective_query) is not None
                else None
            ),
            requested_output_shapes=(
                lf_chat_output_shapes(plan.query_resolution.effective_query)
                if compose_chat
                else selection.requested_output_shapes
            ),
            reason_codes=("ANALYSIS_DIRECTIVE_V2_LF_METRIC_READY",),
        )
        decision = AnalysisDirectiveDecisionV2(
            decision_id=_v2_decision_id(plan, directive),
            route_plan_id=plan.route_plan_id,
            route_plan_revision=plan.revision,
            outcome="ready",
            directive_ref=directive.to_ref(),
            reason_codes=("ANALYSIS_DIRECTIVE_V2_LF_METRIC_READY",),
        )
        validate_analysis_directive_v2_sidecar(plan, decision, directive)
        return AnalysisDirectiveBuildResultV2(decision=decision, directive=directive)

    def build_for_goal_v2(
        self,
        route: RoutePlanV3,
        *,
        goal,
        selection: LfAnalyticsRequestSelection,
        time_scope: str,
        compose_chat: bool = False,
    ) -> AnalysisDirectiveV2:
        """Build one governed AnalysisDirectiveV2 for a single multi-goal analytics Goal."""
        binding = goal.analysis_binding
        if type(route) is RoutePlanV6:
            if route.schema_version != ROUTE_PLAN_V6_SCHEMA_VERSION:
                raise LfAnalyticsRequestRejected("LF_ANALYTICS_VERSION_MISMATCH")
            if not binding or goal not in route.goals:
                raise LfAnalyticsRequestRejected("LF_ANALYTICS_BINDING_MISSING")
            binding.verify_goal(goal)
            expected = select_bound_metric_request(goal)
            if selection != expected or time_scope not in {
                period.directive_scope
                for period in (binding.primary_period, binding.comparison_period)
                if period
            }:
                raise LfAnalyticsRequestRejected("LF_ANALYTICS_BINDING_MISMATCH")
        elif binding is not None:
            raise LfAnalyticsRequestRejected("LF_ANALYTICS_VERSION_MISMATCH")

        return AnalysisDirectiveV2(
            directive_id=f"directive:v2:{canonical_sha256({'route': route.route_plan_id, 'goal': goal.goal_id, 'metric': selection.metric_id, 'time': time_scope})[:24]}",
            analysis_kind="descriptive_analysis",
            resolved_query=goal.standalone_query,
            goal_refs=(goal.goal_id,),
            subject_refs=(selection.subject_ref,),
            metric_refs=(
                MetricRefV2(
                    metric_id=selection.metric_id,
                    definition_version=lf_governed_metric_by_id(
                        selection.metric_id
                    ).definition_version,
                ),
            ),
            dimension_refs=(
                DimensionRefV2(
                    dimension_id=selection.dimension_id,
                    definition_version="v1",
                ),
            ),
            time_scope=time_scope,
            time_role_ref=TimeRoleRefV2(
                time_role_id=selection.time_role_id,
                definition_version="v1",
            ),
            filter_policy_refs=(
                StatusPolicyRefV1(
                    status_policy_id=selection.status_policy_id,
                    definition_version="v1",
                ),
            ),
            semantic_registry_version="sales-logistics-semantics.v1",
            period_comparison=(
                "calendar_halves"
                if compose_chat
                and binding is None
                and calendar_half_comparison_year(goal.standalone_query) is not None
                else None
            ),
            requested_output_shapes=(
                lf_chat_output_shapes(goal.standalone_query)
                if compose_chat and binding is None
                else selection.requested_output_shapes
            ),
            reason_codes=("ANALYSIS_DIRECTIVE_V2_LF_METRIC_READY",),
        )

    def _terminal(
        self,
        plan: RoutePlan,
        *,
        outcome: AnalysisDirectiveDecisionOutcome,
        reason_codes: tuple[str, ...],
        missing_requirements: tuple[str, ...] = (),
    ) -> AnalysisDirectiveBuildResult:
        fingerprint = canonical_sha256(
            {
                "route_plan_id": plan.route_plan_id,
                "route_plan_revision": plan.revision,
                "outcome": outcome,
                "missing_requirements": missing_requirements,
                "reason_codes": reason_codes,
            }
        )
        return AnalysisDirectiveBuildResult(
            decision=AnalysisDirectiveDecision(
                decision_id=f"analysis-directive-decision-{fingerprint[:24]}",
                route_plan_id=plan.route_plan_id,
                route_plan_revision=plan.revision,
                outcome=outcome,
                missing_requirements=missing_requirements,
                reason_codes=reason_codes,
            ),
            directive=None,
        )


def analysis_kind_for_goal(goal_type: str) -> AnalysisKind | None:
    """Resolve the single governed goal-to-Analysis-kind mapping."""

    return _GOAL_ANALYSIS_KIND.get(goal_type)


def temporary_attachment_subject_refs(plan: RoutePlan) -> tuple[str, ...]:
    """Close document Analysis scope over its temporary-attachment requirements."""

    return tuple(
        dict.fromkeys(
            subject_ref
            for goal in plan.goals
            if goal.goal_type.startswith("knowledge.attachment_")
            for requirement in goal.evidence_requirements
            if requirement.evidence_kind == "temporary_attachment"
            for subject_ref in requirement.subject_refs
        )
    )


def resolve_analysis_output_shapes(
    plan: RoutePlan,
    analysis_kind: AnalysisKind,
) -> tuple[AnalysisOutputShape, ...]:
    if plan.delivery_intent.mode == "report" or analysis_kind == "report":
        return ("report",)
    if analysis_kind in {"comparison", "descriptive_analysis"}:
        return ("answer", "table")
    return ("answer",)


def validate_analysis_directive_v2_sidecar(
    plan: RoutePlan,
    decision: AnalysisDirectiveDecisionV2,
    directive: AnalysisDirectiveV2 | None,
) -> None:
    """Close a V2 sidecar over its exact request-local RoutePlan."""

    if (decision.outcome == "ready") != (directive is not None):
        raise ValueError("ready V2 Analysis decision must carry its directive")
    if (
        decision.route_plan_id != plan.route_plan_id
        or decision.route_plan_revision != plan.revision
    ):
        raise ValueError("V2 Analysis decision RoutePlan mismatch")
    if directive is None:
        if decision.decision_id != _v2_terminal_decision_id(plan, decision.reason_codes[0]):
            raise ValueError("V2 terminal Analysis decision request binding mismatch")
        return
    if decision.directive_ref != directive.to_ref():
        raise ValueError("V2 Analysis Directive ref/hash mismatch")
    if directive.directive_id != _v2_directive_id(plan) or decision.decision_id != _v2_decision_id(
        plan, directive
    ):
        raise ValueError("V2 Analysis sidecar request/hash binding mismatch")
    if (
        directive.resolved_query != plan.query_resolution.effective_query
        or directive.time_scope != plan.scope.scope_intent.time_scope
        or directive.goal_refs != tuple(goal.goal_id for goal in plan.goals)
    ):
        raise ValueError("V2 Analysis sidecar query/goal/time binding mismatch")


def _terminal_v2(plan: RoutePlan, *, reason: str) -> AnalysisDirectiveBuildResultV2:
    return AnalysisDirectiveBuildResultV2(
        decision=AnalysisDirectiveDecisionV2(
            decision_id=_v2_terminal_decision_id(plan, reason),
            route_plan_id=plan.route_plan_id,
            route_plan_revision=plan.revision,
            outcome="rejected",
            reason_codes=(reason,),
        ),
        directive=None,
    )


def _v2_directive_id(plan: RoutePlan) -> str:
    fingerprint = canonical_sha256(
        {
            "route_plan_hash": canonical_sha256(plan),
            "request_ref": plan.request_ref.model_dump(mode="json"),
            "goal_refs": tuple(goal.goal_id for goal in plan.goals),
            "resolved_query": plan.query_resolution.effective_query,
            "time_scope": plan.scope.scope_intent.time_scope,
            "template": "lf-fixed-metric.v1",
        }
    )
    return f"analysis-directive-v2:{fingerprint[:24]}"


def _v2_decision_id(plan: RoutePlan, directive: AnalysisDirectiveV2) -> str:
    fingerprint = canonical_sha256(
        {
            "route_plan_hash": canonical_sha256(plan),
            "directive_ref": directive.to_ref().model_dump(mode="json"),
            "outcome": "ready",
        }
    )
    return f"analysis-directive-decision-v2:{fingerprint[:24]}"


def _v2_terminal_decision_id(plan: RoutePlan, reason: str) -> str:
    fingerprint = canonical_sha256(
        {
            "route_plan_hash": canonical_sha256(plan),
            "request_ref": plan.request_ref.model_dump(mode="json"),
            "outcome": "rejected",
            "reason": reason,
        }
    )
    return f"analysis-directive-decision-v2:{fingerprint[:24]}"
