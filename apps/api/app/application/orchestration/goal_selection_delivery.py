"""Use the existing Evidence -> Analysis -> Delivery chain for selected Goal work."""

from dataclasses import dataclass

from app.application.analysis.goal_analysis_handoff import build_goal_analysis_request_v6
from app.application.delivery.goal_delivery_projection import (
    build_goal_delivery_request_v6,
    project_goal_delivery,
)
from app.application.analysis.goal_document_analysis import analyze_goal_documents
from app.application.evidence.goal_document_admission_context import (
    require_current_goal_business_dates,
    require_current_goal_topics,
)
from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
from app.domain.agent_run.goal_selection import GoalExecutionSelectionBatchV1
from app.domain.agent_run.goal_selection_analysis import (
    GoalDocumentEvidenceViewV6,
    GoalAnalysisRequestV6,
    GoalAnalysisBatchV4,
    GoalDeliveryRequestV5,
    GoalDeliveryProjectionV4,
)
from app.domain.evidence.goal_evidence_status import GoalEvidenceStatusBatchV2
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.goal_selection_coverage import require_selection_coverage
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.query_routing.route_plan import RoutePlanV3


@dataclass(frozen=True)
class SelectedKnowledgeDelivery:
    status: GoalEvidenceStatusBatchV2
    analysis_request: GoalAnalysisRequestV6 | None = None
    analysis: GoalAnalysisBatchV4 | None = None
    delivery_request: GoalDeliveryRequestV5 | None = None
    projection: GoalDeliveryProjectionV4 | None = None


def finish_selected_knowledge(
    handoff,
    outcome,
    *,
    assembler,
    strategy,
    verifier,
    budget,
    clock,
    check_active=None,
    business_date_reader=None,
    topic_review_reader=None,
    business_date_review_enabled=False,
    document_topics_enabled=False,
    quality_v1=False,
    document_synthesis_v1=False,
):
    """No Routing, data access or new proof: consume the original trusted outcome."""
    active = check_active or (lambda: None)
    active()
    if budget is None or strategy is None or verifier is None or assembler is None:
        raise ValueError("GOAL_SELECTION_ANALYSIS_UNAVAILABLE")
    if (
        type(handoff.route) is not RoutePlanV3
        or handoff.pending_state is not None
        or handoff.previous_pending_state is not None
        or outcome.continuation_checkpoint is not None
        or type(outcome.batch) is not GoalExecutionSelectionBatchV1
    ):
        raise ValueError("GOAL_SELECTION_DELIVERY_VERSION_UNSUPPORTED")
    context = require_selection_coverage(
        handoff.route,
        handoff.grant,
        outcome.selection_context,
        compilation=outcome.compilation,
        batch=outcome.batch,
        assessed_at=clock(),
    )
    selected = set(context.selected_goal_ids)
    if any(result.capability_id != "knowledge_search" for result in outcome.batch.results):
        raise ValueError("GOAL_SELECTION_EVIDENCE_CAPABILITY_UNSUPPORTED")
    if outcome.admission_context is None or any(
        scope.node_scope.goal_id not in selected for scope in outcome.knowledge_scopes
    ):
        raise ValueError("GOAL_SELECTION_EVIDENCE_PROOF_UNAVAILABLE")
    admission_context = outcome.admission_context
    if document_topics_enabled and getattr(admission_context, "topic_proofs", ()):
        if topic_review_reader is None:
            raise ValueError("GOAL_TOPIC_REVIEW_READER_UNAVAILABLE")
        require_current_goal_topics(admission_context, outcome.batch, topic_review_reader)
    if business_date_review_enabled and any(
        item.freshness.status == "known" for item in admission_context.items
    ):
        if business_date_reader is None:
            raise ValueError("GOAL_BUSINESS_DATE_READER_UNAVAILABLE")
        require_current_goal_business_dates(admission_context, outcome.batch, business_date_reader)
    assessed_at = clock()
    processing = assembler.ingest_goal_documents(
        outcome.batch,
        compilation=outcome.compilation,
        grant=handoff.grant,
        scopes=outcome.knowledge_scopes,
        assessed_at=assessed_at,
        admission_context=admission_context,
        route=handoff.route,
        selection_context=context,
    )
    admission = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=admission_context.runtime_ref.policy_snapshot_version,
        )
    ).admit_goal_documents(
        processing,
        admission_context=admission_context,
        batch=outcome.batch,
        grant=handoff.grant,
        route=handoff.route,
        scopes=outcome.knowledge_scopes,
        assessed_at=assessed_at,
    )
    governance = assembler.assemble_goal_governance(
        processing, admission, admission_context, handoff.route
    )
    status_args = dict(
        processing=processing,
        admission=admission,
        admission_context=admission_context,
        governance=governance,
        scopes=outcome.knowledge_scopes,
        selection_context=context,
    )
    preliminary = build_goal_evidence_status_batch(
        handoff.route,
        outcome.compilation,
        outcome.batch,
        handoff.grant,
        assessed_at=clock(),
        **status_args,
    )
    eligible = tuple(
        entry.goal_id for entry in preliminary.entries if entry.outcome == "covered_not_ready"
    )
    if not eligible or any(
        entry.outcome not in {"covered_not_ready", "failed", "blocked", "unsupported"}
        for entry in preliminary.entries
    ):
        return SelectedKnowledgeDelivery(preliminary)
    view = assembler._build_goal_document_evidence_view(
        processing,
        admission,
        admission_context,
        handoff.route,
        governance,
        handoff.grant,
        built_at=clock(),
        eligible_goal_ids=eligible,
        view_type=GoalDocumentEvidenceViewV6,
        selection_context=context,
    )
    status = build_goal_evidence_status_batch(
        handoff.route,
        outcome.compilation,
        outcome.batch,
        handoff.grant,
        assessed_at=clock(),
        view=view,
        **status_args,
    )
    active()
    request = build_goal_analysis_request_v6(
        handoff.route, handoff.grant, status, view, budget, handoff_at=clock()
    )
    analysis = analyze_goal_documents(
        request,
        strategy,
        verifier,
        check_active=active,
        quality_v1=quality_v1,
        document_synthesis_v1=document_synthesis_v1,
    )
    active()
    delivery_request = build_goal_delivery_request_v6(
        request, analysis, handoff.grant, requested_at=clock()
    )
    projection = project_goal_delivery(delivery_request)
    active()
    return SelectedKnowledgeDelivery(status, request, analysis, delivery_request, projection)
