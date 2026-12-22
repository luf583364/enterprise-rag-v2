"""Bounded Evidence revision handoff into Analysis and Delivery."""

from datetime import datetime

from app.application.delivery.goal_delivery_projection import _build_goal_delivery_request
from app.domain.agent_run.goal_analysis_request import (
    GoalAnalysisRequestV1,
    GoalAnalysisRequestV3,
)
from app.domain.agent_run.goal_analysis_result import GoalAnalysisBatchV1, GoalAnalysisBatchV2
from app.domain.agent_run.goal_supplement_analysis import (
    GoalAnalysisRequestV8,
    GoalDeliveryRequestV7,
)
from app.domain.evidence.goal_evidence_status import GoalEvidenceStatusBatchV1
from app.application.evidence.goal_evidence_status import (
    build_goal_supplement_evidence_status_batch,
)
from app.domain.evidence.goal_supplement_evidence import GoalDocumentEvidenceViewV8
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan import RoutePlanV3
from app.domain.query_routing.continuation_route_plan import RoutePlanV4, RoutePlanV5


def build_goal_supplement_analysis_request(
    parent_request: GoalAnalysisRequestV1 | GoalAnalysisRequestV3 | GoalAnalysisRequestV8,
    view: GoalDocumentEvidenceViewV8,
    *,
    route_plan: RoutePlanV3 | RoutePlanV4 | RoutePlanV5 | None = None,
    handoff_at: datetime,
) -> GoalAnalysisRequestV8:
    """Re-run Analysis against a new cumulative view without changing the Goal plan."""
    parent_route = getattr(parent_request, "route_plan", None) or route_plan
    if (
        type(parent_request)
        not in {GoalAnalysisRequestV1, GoalAnalysisRequestV3, GoalAnalysisRequestV8}
        or parent_route is None
        or handoff_at.tzinfo is None
        or handoff_at.utcoffset() is None
        or handoff_at < parent_request.handoff_at
        or parent_request.evidence_view.content_hash != view.parent_ref.artifact_hash
        or canonical_sha256(parent_route) != parent_request.route_hash
        or parent_route.route_plan_id != parent_request.route_plan_id
        or parent_route.revision != parent_request.route_plan_revision
    ):
        raise ValueError("GOAL_SUPPLEMENT_ANALYSIS_PARENT_MISMATCH")
    return GoalAnalysisRequestV8.build(
        request_id=parent_request.request_id,
        trace_id=parent_request.trace_id,
        actor_id=parent_request.actor_id,
        release_id=parent_request.release_id,
        route_plan_id=parent_request.route_plan_id,
        route_plan_revision=parent_request.route_plan_revision,
        route_hash=parent_request.route_hash,
        grant_hash=parent_request.grant_hash,
        route_plan=parent_route,
        status_batch=view_status_batch(parent_request.status_batch, view),
        evidence_view=view,
        entries=parent_request.entries,
        budget=parent_request.budget,
        handoff_at=handoff_at,
    )


def view_status_batch(
    parent_status: GoalEvidenceStatusBatchV1,
    view: GoalDocumentEvidenceViewV8,
):
    return build_goal_supplement_evidence_status_batch(parent_status, view)


def build_goal_supplement_delivery_request(
    analysis_request: GoalAnalysisRequestV8,
    analysis_batch: GoalAnalysisBatchV1 | GoalAnalysisBatchV2,
    grant: AuthorizedScopeGrantV3,
    *,
    requested_at: datetime,
) -> GoalDeliveryRequestV7:
    """Carry the revised Analysis request into the existing Delivery builder."""
    base = _build_goal_delivery_request(
        analysis_request,
        analysis_batch,
        grant,
        requested_at=requested_at,
    )
    payload = {
        name: getattr(base, name)
        for name in type(base).model_fields
        if name not in {"schema_version", "content_hash"}
    }
    return GoalDeliveryRequestV7.build(
        **payload,
        analysis_request=analysis_request,
    )
