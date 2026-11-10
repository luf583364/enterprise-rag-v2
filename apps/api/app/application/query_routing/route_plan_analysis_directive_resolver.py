"""Resolve governed RoutePlan facts into an AnalysisDirective candidate."""

from __future__ import annotations

from dataclasses import dataclass

from app.application.query_routing.analysis_directive_service import (
    analysis_kind_for_goal,
    resolve_analysis_output_shapes,
    temporary_attachment_subject_refs,
)
from app.application.evidence.evidence_bundle_reader import EvidenceBundleReader
from app.domain.agent_run.evidence import GovernedEvidenceBundle
from app.domain.query_routing.analysis_directive import (
    AnalysisDirective,
    AnalysisDirectiveDecision,
    AnalysisKind,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan import RoutePlan

_KIND_PRIORITY: tuple[AnalysisKind, ...] = (
    "report",
    "comparison",
    "descriptive_analysis",
    "document_analysis",
    "grounded_answer",
)


@dataclass(frozen=True)
class AnalysisDirectiveResolution:
    directive: AnalysisDirective | None
    reason_codes: tuple[str, ...]


class RoutePlanAnalysisDirectiveResolver:
    """Read only governed RoutePlan and admitted Evidence fields."""

    def resolve(
        self,
        route_plan: RoutePlan,
        evidence: GovernedEvidenceBundle,
        *,
        analysis_directive: AnalysisDirective | None = None,
        analysis_directive_decision: AnalysisDirectiveDecision | None = None,
    ) -> AnalysisDirectiveResolution:
        if analysis_directive_decision is not None:
            if analysis_directive_decision.outcome != "ready":
                return AnalysisDirectiveResolution(
                    directive=None,
                    reason_codes=analysis_directive_decision.reason_codes,
                )
            if (
                analysis_directive is None
                or analysis_directive_decision.route_plan_id != route_plan.route_plan_id
                or analysis_directive_decision.route_plan_revision != route_plan.revision
                or analysis_directive_decision.directive_ref != analysis_directive.to_ref()
            ):
                return AnalysisDirectiveResolution(
                    directive=None,
                    reason_codes=("ANALYSIS_ROUTING_DIRECTIVE_ARTIFACT_MISMATCH",),
                )
            return AnalysisDirectiveResolution(
                directive=analysis_directive,
                reason_codes=(
                    "ANALYSIS_DIRECTIVE_CONSUMED_FROM_ROUTING",
                    *analysis_directive.reason_codes,
                ),
            )

        reader = EvidenceBundleReader(evidence)
        kinds = {
            kind
            for goal in route_plan.goals
            if (kind := analysis_kind_for_goal(goal.goal_type)) is not None
        }
        if not kinds:
            return AnalysisDirectiveResolution(
                directive=None,
                reason_codes=("ANALYSIS_ROUTE_GOAL_NOT_SUPPORTED",),
            )
        analysis_kind = next(kind for kind in _KIND_PRIORITY if kind in kinds)
        subjects = reader.subject_refs()
        if analysis_kind == "document_analysis":
            subjects = temporary_attachment_subject_refs(route_plan)
            evidence_subjects = tuple(
                dict.fromkeys(
                    subject_ref
                    for requirement in evidence.requirements
                    if requirement.evidence_kind == "temporary_attachment"
                    for subject_ref in requirement.subject_refs
                )
            )
            if not subjects:
                return AnalysisDirectiveResolution(
                    directive=None,
                    reason_codes=("ANALYSIS_ROUTE_ATTACHMENT_SUBJECTS_MISSING",),
                )
            if set(subjects) != set(evidence_subjects):
                return AnalysisDirectiveResolution(
                    directive=None,
                    reason_codes=("ANALYSIS_ROUTE_ATTACHMENT_SUBJECT_SCOPE_MISMATCH",),
                )
        dimensions = reader.dimension_ids() if analysis_kind == "comparison" else ()
        if analysis_kind == "comparison" and len(subjects) < 2:
            return AnalysisDirectiveResolution(
                directive=None,
                reason_codes=("ANALYSIS_ROUTE_COMPARISON_SUBJECTS_MISSING",),
            )
        if analysis_kind == "comparison" and not dimensions:
            return AnalysisDirectiveResolution(
                directive=None,
                reason_codes=("ANALYSIS_ROUTE_COMPARISON_DIMENSIONS_MISSING",),
            )
        output_shapes = resolve_analysis_output_shapes(route_plan, analysis_kind)
        fingerprint = canonical_sha256(
            {
                "route_plan_id": route_plan.route_plan_id,
                "route_plan_revision": route_plan.revision,
                "analysis_kind": analysis_kind,
                "goal_refs": [goal.goal_id for goal in route_plan.goals],
                "subjects": subjects,
                "dimensions": dimensions,
                "output_shapes": output_shapes,
            }
        )
        reasons = ["ANALYSIS_DIRECTIVE_RESOLVED_FROM_GOVERNED_ROUTE"]
        if analysis_kind == "comparison":
            reasons.append("ANALYSIS_DIMENSIONS_INVENTORIED_FROM_ADMITTED_EVIDENCE")
        return AnalysisDirectiveResolution(
            directive=AnalysisDirective(
                directive_id=f"analysis-directive-{fingerprint[:24]}",
                analysis_kind=analysis_kind,
                resolved_query=route_plan.query_resolution.effective_query,
                goal_refs=tuple(goal.goal_id for goal in route_plan.goals),
                subject_refs=(
                    subjects if analysis_kind in {"comparison", "document_analysis"} else ()
                ),
                dimension_ids=dimensions,
                requested_output_shapes=output_shapes,
                derivation="legacy_fallback",
                reason_codes=tuple(reasons),
            ),
            reason_codes=tuple(reasons),
        )
