"""Validate a fully governed Goal Evidence handoff without starting Analysis."""

from datetime import datetime
from collections.abc import Mapping

from app.domain.agent_run.goal_product_analysis_request import (
    GoalAnalysisRequestV7,
    GoalDocumentEvidenceViewV7,
)
from app.domain.analytics.time_model import TimeRange
from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.analysis.claim_verifier_v2 import exact_document_excerpt_supported
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_candidates import CandidateClaimV1
from app.domain.agent_run.claims import (
    ClaimRejectionV2,
    EvidenceReferenceV2,
    VerifiedClaimV2,
)
from app.domain.agent_run.goal_analysis_request import (
    GoalAnalysisEntryV1,
    GoalAnalysisRequestV1,
    GoalAnalysisRequestV2,
    GoalAnalysisRequestV3,
    require_goal_analysis_request,
)
from app.domain.evidence.goal_evidence_status import GoalEvidenceStatusBatchV1
from app.domain.evidence.goal_evidence_view import (
    GoalDocumentEvidenceViewV1,
    GoalDocumentEvidenceViewV2,
    GoalDocumentEvidenceViewV3,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan import RoutePlanV3, RoutePlanV6
from app.domain.query_routing.continuation_route_plan import RoutePlanV4, RoutePlanV5
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.domain.agent_run.goal_revision_analysis_request import (
    GoalAnalysisRequestV4,
    GoalDocumentEvidenceViewV4,
)
from app.domain.agent_run.goal_catalog_analysis_request import (
    GoalAnalysisRequestV5,
    GoalDocumentEvidenceViewV5,
)
from app.domain.agent_run.goal_selection_analysis import (
    GoalAnalysisRequestV6,
    GoalDocumentEvidenceViewV6,
)
from app.domain.evidence.goal_evidence_status import GoalEvidenceStatusBatchV2
from app.domain.evidence.goal_selection_coverage import require_selection_coverage


def build_goal_analysis_request_v6(route, grant, status, view, budget, *, handoff_at):
    """Analyze only selected original requirements without changing the parent plan."""
    if (
        type(status) is not GoalEvidenceStatusBatchV2
        or type(view) is not GoalDocumentEvidenceViewV6
    ):
        raise ValueError("GOAL_SELECTION_ANALYSIS_VERSION_UNSUPPORTED")
    context = require_selection_coverage(
        route, grant, status.selection_context, assessed_at=handoff_at
    )
    expiry = min(filter(None, (grant.expires_at, grant.authorization_revalidate_at)))
    if (
        handoff_at.tzinfo is None
        or handoff_at.utcoffset() is None
        or not grant.issued_at <= handoff_at < expiry
        or grant.scope_outcome != "full"
    ):
        raise ValueError("GOAL_SELECTION_ANALYSIS_AUTHORIZATION_INVALID")
    directives = AnalysisDirectiveService()
    entries = []
    for goal in sorted(route.goals, key=lambda item: item.ordinal):
        if goal.goal_id not in view.eligible_goal_ids:
            continue
        built = directives.build_for_knowledge_goal_v3(route, goal.requirement_id)
        entries.append(
            GoalAnalysisEntryV1(goal=goal, directive=built.directive, decision=built.decision)
        )
    return GoalAnalysisRequestV6.build(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        actor_id=grant.actor_id,
        release_id=grant.release_id,
        route_plan_id=route.route_plan_id,
        route_plan_revision=route.revision,
        route_hash=canonical_sha256(route),
        grant_hash=grant.grant_hash,
        status_batch=status,
        evidence_view=view,
        route_plan=route,
        entries=tuple(entries),
        budget=budget,
        handoff_at=handoff_at,
        selection_context=context,
    )


def build_goal_analysis_request(
    route: RoutePlanV3,
    grant: AuthorizedScopeGrantV3,
    status: GoalEvidenceStatusBatchV1,
    view: GoalDocumentEvidenceViewV1,
    budget: AnalysisBudget,
    *,
    handoff_at: datetime,
    record_time_scopes: Mapping[str, TimeRange | None] | None = None,
    allow_partial_facts: bool = False,
) -> GoalAnalysisRequestV1:
    route = RoutePlanV3.model_validate(route.model_dump(mode="json"))
    grant = AuthorizedScopeGrantV3.model_validate(grant.model_dump(mode="json"))
    status = GoalEvidenceStatusBatchV1.model_validate(status.model_dump(mode="json"))
    view = GoalDocumentEvidenceViewV1.model_validate(view.model_dump(mode="json"))
    expiry = min(filter(None, (grant.expires_at, grant.authorization_revalidate_at)))
    if (
        handoff_at.tzinfo is None
        or handoff_at.utcoffset() is None
        or not grant.issued_at <= handoff_at < expiry
        or grant.scope_outcome != "full"
        or route.disposition != "proceed"
        or route.scope.authorized_scope_grant_ref != grant.to_route_ref_v3()
        or route.request_ref.request_id != grant.request_id
        or route.request_ref.trace_id != grant.trace_id
        or status.route_hash != canonical_sha256(route)
        or status.grant_hash != grant.grant_hash
        or status.outcome != "ready"
    ):
        raise ValueError("GOAL_ANALYSIS_HANDOFF_NOT_READY")
    directives = AnalysisDirectiveService()
    entries = []
    for goal in sorted(route.goals, key=lambda item: item.ordinal):
        built = directives.build_for_knowledge_goal_v3(
            route,
            goal.requirement_id,
            record_time_scope=(record_time_scopes or {}).get(goal.goal_id),
            allow_partial_facts=allow_partial_facts,
        )
        entries.append(
            GoalAnalysisEntryV1(
                goal=goal,
                directive=built.directive,
                decision=built.decision,
            )
        )
    return GoalAnalysisRequestV1.build(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        actor_id=grant.actor_id,
        release_id=grant.release_id,
        route_plan_id=route.route_plan_id,
        route_plan_revision=route.revision,
        route_hash=canonical_sha256(route),
        grant_hash=grant.grant_hash,
        status_batch=status,
        evidence_view=view,
        entries=tuple(entries),
        budget=budget,
        handoff_at=handoff_at,
    )


def build_goal_analysis_request_v2(
    route: RoutePlanV3,
    grant: AuthorizedScopeGrantV3,
    status: GoalEvidenceStatusBatchV1,
    view: GoalDocumentEvidenceViewV2,
    budget: AnalysisBudget,
    *,
    handoff_at: datetime,
) -> GoalAnalysisRequestV2:
    route = RoutePlanV3.model_validate(route.model_dump(mode="json"))
    grant = AuthorizedScopeGrantV3.model_validate(grant.model_dump(mode="json"))
    status = GoalEvidenceStatusBatchV1.model_validate(status.model_dump(mode="json"))
    view = GoalDocumentEvidenceViewV2.model_validate(view.model_dump(mode="json"))
    expiry = min(filter(None, (grant.expires_at, grant.authorization_revalidate_at)))
    if (
        handoff_at.tzinfo is None
        or handoff_at.utcoffset() is None
        or not grant.issued_at <= handoff_at < expiry
        or grant.scope_outcome != "full"
        or route.disposition != "proceed"
        or route.unmapped_requirements
        or route.scope.authorized_scope_grant_ref != grant.to_route_ref_v3()
        or (route.request_ref.request_id, route.request_ref.trace_id)
        != (grant.request_id, grant.trace_id)
        or status.route_hash != canonical_sha256(route)
        or status.grant_hash != grant.grant_hash
        or status.outcome != "not_ready"
        or len(route.goals) != len(status.entries)
        or any(
            goal.goal_type != "knowledge.question_answer" or goal.depends_on_goal_ids
            for goal in route.goals
        )
        or {item.outcome for item in status.entries} != {"ready", "failed"}
    ):
        raise ValueError("GOAL_ANALYSIS_PARTIAL_HANDOFF_NOT_READY")
    directives = AnalysisDirectiveService()
    ready, terminal = [], []
    for goal, item in zip(
        sorted(route.goals, key=lambda value: value.ordinal), status.entries, strict=True
    ):
        if (goal.goal_id, goal.requirement_id, goal.ordinal) != (
            item.goal_id,
            item.requirement_id,
            item.ordinal,
        ):
            raise ValueError("GOAL_ANALYSIS_PARTIAL_HANDOFF_GOAL_MISMATCH")
        if item.outcome == "failed":
            terminal.append(goal)
            continue
        built = directives.build_for_knowledge_goal_v3(route, goal.requirement_id)
        ready.append(
            GoalAnalysisEntryV1(
                goal=goal,
                directive=built.directive,
                decision=built.decision,
            )
        )
    if tuple(entry.goal.goal_id for entry in ready) != view.eligible_goal_ids:
        raise ValueError("GOAL_ANALYSIS_PARTIAL_HANDOFF_ELIGIBILITY_MISMATCH")
    return GoalAnalysisRequestV2.build(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        actor_id=grant.actor_id,
        release_id=grant.release_id,
        route_plan_id=route.route_plan_id,
        route_plan_revision=route.revision,
        route_hash=canonical_sha256(route),
        grant_hash=grant.grant_hash,
        status_batch=status,
        evidence_view=view,
        ready_entries=tuple(ready),
        terminal_goals=tuple(terminal),
        budget=budget,
        handoff_at=handoff_at,
    )


def build_goal_analysis_request_v3(
    route: RoutePlanV3 | RoutePlanV4 | RoutePlanV5,
    grant: AuthorizedScopeGrantV3,
    status: GoalEvidenceStatusBatchV1,
    view: GoalDocumentEvidenceViewV3,
    budget: AnalysisBudget,
    *,
    handoff_at: datetime,
    record_time_scopes: Mapping[str, TimeRange | None] | None = None,
) -> GoalAnalysisRequestV3:
    return _build_goal_analysis_request_v3(
        route,
        grant,
        status,
        view,
        budget,
        handoff_at=handoff_at,
        request_type=GoalAnalysisRequestV3,
        view_type=GoalDocumentEvidenceViewV3,
        record_time_scopes=record_time_scopes,
    )


def build_goal_analysis_request_v4(
    route: RoutePlanV3 | RoutePlanV4 | RoutePlanV5,
    grant: AuthorizedScopeGrantV3,
    status: GoalEvidenceStatusBatchV1,
    view: GoalDocumentEvidenceViewV4,
    budget: AnalysisBudget,
    *,
    handoff_at: datetime,
    record_time_scopes: Mapping[str, TimeRange | None] | None = None,
) -> GoalAnalysisRequestV4:
    return _build_goal_analysis_request_v3(
        route,
        grant,
        status,
        view,
        budget,
        handoff_at=handoff_at,
        request_type=GoalAnalysisRequestV4,
        view_type=GoalDocumentEvidenceViewV4,
        record_time_scopes=record_time_scopes,
    )


def build_goal_analysis_request_v5(
    route: RoutePlanV3,
    grant: AuthorizedScopeGrantV3,
    status: GoalEvidenceStatusBatchV1,
    view: GoalDocumentEvidenceViewV5,
    budget: AnalysisBudget,
    *,
    handoff_at: datetime,
) -> GoalAnalysisRequestV5:
    return _build_goal_analysis_request_v3(
        route,
        grant,
        status,
        view,
        budget,
        handoff_at=handoff_at,
        request_type=GoalAnalysisRequestV5,
        view_type=GoalDocumentEvidenceViewV5,
    )


def build_goal_analysis_request_v7(
    route: RoutePlanV3,
    grant: AuthorizedScopeGrantV3,
    status: GoalEvidenceStatusBatchV1,
    view: GoalDocumentEvidenceViewV7,
    budget: AnalysisBudget,
    *,
    handoff_at: datetime,
) -> GoalAnalysisRequestV7:
    return _build_goal_analysis_request_v3(
        route,
        grant,
        status,
        view,
        budget,
        handoff_at=handoff_at,
        request_type=GoalAnalysisRequestV7,
        view_type=GoalDocumentEvidenceViewV7,
    )


def _build_goal_analysis_request_v3(
    route,
    grant,
    status,
    view,
    budget,
    *,
    handoff_at,
    request_type,
    view_type,
    record_time_scopes: Mapping[str, TimeRange | None] | None = None,
):
    if type(route) not in {RoutePlanV3, RoutePlanV4, RoutePlanV5, RoutePlanV6}:
        raise ValueError("GOAL_ANALYSIS_ROUTE_VERSION_UNSUPPORTED")
    route = type(route).model_validate(route.model_dump(mode="json"))
    grant = AuthorizedScopeGrantV3.model_validate(grant.model_dump(mode="json"))
    status = GoalEvidenceStatusBatchV1.model_validate(status.model_dump(mode="json"))
    view = view_type.model_validate(view.model_dump(mode="json"))
    expiry = min(filter(None, (grant.expires_at, grant.authorization_revalidate_at)))
    if (
        handoff_at.tzinfo is None
        or handoff_at.utcoffset() is None
        or not grant.issued_at <= handoff_at < expiry
        or grant.scope_outcome != "full"
        or route.scope.authorized_scope_grant_ref != grant.to_route_ref_v3()
        or (route.request_ref.request_id, route.request_ref.trace_id)
        != (grant.request_id, grant.trace_id)
        or (status.request_id, status.trace_id, status.actor_id, status.release_id)
        != (grant.request_id, grant.trace_id, grant.actor_id, grant.release_id)
    ):
        raise ValueError("GOAL_ANALYSIS_V3_HANDOFF_NOT_READY")
    directives = AnalysisDirectiveService()
    entries = []
    for goal in sorted(route.goals, key=lambda item: item.ordinal):
        if goal.goal_id not in view.eligible_goal_ids:
            continue
        built = directives.build_for_knowledge_goal_v3(
            route,
            goal.requirement_id,
            record_time_scope=(record_time_scopes or {}).get(goal.goal_id),
        )
        entries.append(
            GoalAnalysisEntryV1(goal=goal, directive=built.directive, decision=built.decision)
        )
    return request_type.build(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        actor_id=grant.actor_id,
        release_id=grant.release_id,
        route_plan_id=route.route_plan_id,
        route_plan_revision=route.revision,
        route_hash=canonical_sha256(route),
        grant_hash=grant.grant_hash,
        status_batch=status,
        evidence_view=view,
        route_plan=route,
        entries=tuple(entries),
        budget=budget,
        handoff_at=handoff_at,
    )


def verify_goal_exact_excerpt_claim(
    request: GoalAnalysisRequestV1
    | GoalAnalysisRequestV2
    | GoalAnalysisRequestV3
    | GoalAnalysisRequestV4,
    requirement_id: str,
    claim: CandidateClaimV1,
) -> VerifiedClaimV2 | ClaimRejectionV2:
    """Reuse the old exact-excerpt rule for one sealed Goal; no model call."""
    request = require_goal_analysis_request(request)
    entries = tuple(
        item
        for item in (
            request.ready_entries if type(request) is GoalAnalysisRequestV2 else request.entries
        )
        if item.goal.requirement_id == requirement_id
    )
    if len(entries) != 1 or claim.verification_mode != "exact_excerpt":
        return _goal_claim_rejection(claim, "ANALYSIS_VERIFICATION_MODE_UNSUPPORTED")
    entry = entries[0]
    allowed = {
        item.evidence_id: item
        for item in request.evidence_view.items
        if item.goal_id == entry.goal.goal_id and item.requirement_id == requirement_id
    }
    if not claim.evidence_ids or not set(claim.evidence_ids) <= set(allowed):
        return _goal_claim_rejection(claim, "ANALYSIS_EVIDENCE_REFERENCE_MISSING")
    selected = tuple(allowed[evidence_id] for evidence_id in claim.evidence_ids)
    supported = any(
        exact_document_excerpt_supported(
            claim,
            content=item.content,
            subject_refs=item.subject_refs,
            entity_refs=item.entity_refs,
            temporal_scope=item.temporal_scope,
            freshness=item.freshness,
        )
        for item in selected
    )
    if not supported:
        return _goal_claim_rejection(claim, "ANALYSIS_EXCERPT_OR_SCOPE_NOT_BACKED")
    return VerifiedClaimV2(
        claim_id=claim.claim_id,
        statement_kind=claim.statement_kind,
        text=claim.text,
        dimension_id=claim.dimension_id,
        scope=claim.scope,
        evidence_refs=tuple(
            EvidenceReferenceV2(
                evidence_id=item.evidence_id,
                evidence_hash=item.evidence_hash,
                requirement_id=item.requirement_id,
            )
            for item in selected
        ),
        calculation_ref=claim.calculation_ref,
        comparison_matrix_ref=claim.comparison_matrix_ref,
        premise_claim_ids=claim.premise_claim_ids,
        verification_reason_code="ANALYSIS_EXACT_EXCERPT_VERIFIED",
    )


def _goal_claim_rejection(claim: CandidateClaimV1, reason: str) -> ClaimRejectionV2:
    return ClaimRejectionV2(
        claim_id=claim.claim_id,
        statement_kind=claim.statement_kind,
        text=claim.text,
        reason_code=reason,
        evidence_ids=claim.evidence_ids,
    )
