"""Deterministic RoutePlan -> AnalysisDirective composition."""

from __future__ import annotations

from dataclasses import dataclass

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
from app.domain.query_routing.route_plan import RoutePlan

_GOAL_ANALYSIS_KIND: dict[str, AnalysisKind] = {
    "knowledge.question_answer": "grounded_answer",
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


class AnalysisDirectiveService:
    """Publish governed Analysis intent without reading Evidence or source data."""

    def build(self, plan: RoutePlan) -> AnalysisDirectiveBuildResult:
        supported = tuple(goal for goal in plan.goals if goal.goal_type in _GOAL_ANALYSIS_KIND)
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

        kinds = {_GOAL_ANALYSIS_KIND[goal.goal_type] for goal in supported}
        analysis_kind = next(kind for kind in _KIND_PRIORITY if kind in kinds)
        subjects = tuple(
            dict.fromkeys(entity_ref for goal in supported for entity_ref in goal.entity_refs)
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


def resolve_analysis_output_shapes(
    plan: RoutePlan,
    analysis_kind: AnalysisKind,
) -> tuple[AnalysisOutputShape, ...]:
    if plan.delivery_intent.mode == "report" or analysis_kind == "report":
        return ("report",)
    if analysis_kind in {"comparison", "descriptive_analysis"}:
        return ("answer", "table")
    return ("answer",)
