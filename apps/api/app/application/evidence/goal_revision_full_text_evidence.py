"""Trusted server wiring for revision-blob Evidence; no Analysis or Delivery IO."""

from datetime import datetime
from collections.abc import Callable
from typing import Protocol

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.authorized_scope_service import GoalDocumentAuthorizationDecisionV2
from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.application.orchestration.orchestration_runtime import GoalExecutionOutcomeV1
from app.domain.evidence.decisions import EvidenceAdmissionPolicy
from app.domain.evidence.freshness import default_freshness_policy
from app.domain.evidence.goal_admission_context import (
    GoalAdmissionSubjectBindingV2,
    exact_document_subject_refs,
)
from app.domain.evidence.goal_revision_full_text import (
    GoalRevisionFullTextEvidenceBatchV1,
    govern_goal_revision_full_text,
)
from app.domain.evidence.provenance import default_provenance_policy
from app.domain.knowledge_base.business_date_review import DocumentBusinessDateReviewV1
from app.domain.knowledge_base.snapshots import (
    AuthorizedDocumentIdentityV1,
    KnowledgeBaseSnapshotRef,
)


class GoalRevisionDateReviewReader(Protocol):
    def active_date_review_for_identity(
        self,
        identity: AuthorizedDocumentIdentityV1,
        ref: KnowledgeBaseSnapshotRef,
    ) -> tuple[DocumentBusinessDateReviewV1, str] | None: ...


def build_goal_revision_full_text_evidence(
    handoff: MultiGoalRouteHandoffV1,
    outcome: GoalExecutionOutcomeV1,
    snapshots: AuthorizedKnowledgeBaseSnapshotService,
    date_reader: GoalRevisionDateReviewReader,
    assessed_at: datetime,
    *,
    policy: EvidenceAdmissionPolicy | None = None,
    clock: Callable[[], datetime] | None = None,
    undated_content_enabled: bool = False,
) -> GoalRevisionFullTextEvidenceBatchV1:
    grant, route = handoff.grant, handoff.route
    if outcome.batch is None or outcome.compilation is None:
        raise ExecutionScopeViolation("GOAL_FULLTEXT_EXECUTION_PROOF_MISSING")
    target_ids = tuple(
        sorted({source.kb_id for scope in outcome.knowledge_scopes for source in scope.sources})
    )
    capture = snapshots.capture(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        grant=grant,
        retrieval_target_ids=target_ids,
        include_document_identities=True,
    )
    pins = {ref.kb_id: ref for ref in capture.snapshot.knowledge_bases}
    selected_pairs = {
        (source.kb_id, doc)
        for scope in outcome.knowledge_scopes
        if scope.node_scope.capability_id == "knowledge_document_full_text"
        for source in scope.sources
        for doc in source.document_ids
    }
    dates = {key: None for key in selected_pairs}
    for identity in capture.document_identities:
        key = (identity.kb_id, identity.document_id)
        if key in dates:
            dates[key] = date_reader.active_date_review_for_identity(identity, pins[identity.kb_id])
    assessed_at = max(
        assessed_at,
        capture.snapshot.captured_at,
        clock() if clock is not None else capture.snapshot.captured_at,
    )
    bindings = []
    decision = handoff.document_decision
    if isinstance(decision, GoalDocumentAuthorizationDecisionV2):
        bindings = [
            GoalAdmissionSubjectBindingV2(
                goal_id=item.goal_id,
                subject_id=item.subject_binding.subject_id,
                binding=item.subject_binding.binding,
            )
            for item in decision.subject_bindings
        ]
    elif decision is not None:
        goals = {goal.goal_id: goal for goal in route.goals}
        for item in decision.document_bindings:
            for subject_id in exact_document_subject_refs(goals[item.goal_id], item.binding):
                bindings.append(
                    GoalAdmissionSubjectBindingV2(
                        goal_id=item.goal_id, subject_id=subject_id, binding=item.binding
                    )
                )
    if any(handoff.goal_ids.get(item.binding.candidate_id) != item.goal_id for item in bindings):
        raise ExecutionScopeViolation("GOAL_FULLTEXT_DOCUMENT_CANDIDATE_MISMATCH")
    policy = policy or EvidenceAdmissionPolicy(
        policy_id="knowledge-revision-blob-admission",
        policy_version="v1",
        required_policy_snapshot_version=route.policy_summary.policy_snapshot_version,
        maximum_data_classification="confidential",
        provenance_policy=default_provenance_policy(),
        freshness_policy=default_freshness_policy(),
    )
    return govern_goal_revision_full_text(
        route,
        grant,
        outcome.compilation,
        outcome.batch,
        outcome.knowledge_scopes,
        capture.snapshot,
        capture.document_identities,
        dates,
        receipts=outcome.revision_read_receipts,
        subject_bindings=tuple(bindings),
        policy=policy,
        assessed_at=assessed_at,
        undated_content_enabled=undated_content_enabled,
    )
