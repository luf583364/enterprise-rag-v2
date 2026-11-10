"""Evidence-owned proof for a bounded subject question, never answer facts."""

from datetime import datetime
import logging

from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.application.orchestration.orchestration_runtime import GoalExecutionOutcomeV1
from app.domain.evidence.goal_documents import GoalDocumentProcessingV1
from app.domain.evidence.goal_admission import GoalDocumentAdmissionResultV1
from app.domain.evidence.goal_governance import GoalDocumentGovernanceV1
from app.domain.evidence.subject_clarification import (
    SubjectChoiceOptionV1,
    SubjectChoiceSourceV1,
    SubjectClarificationEvidenceV1,
)
from app.domain.query_routing.hashing import canonical_sha256


def build_subject_clarification_evidence(
    handoff: MultiGoalRouteHandoffV1,
    outcome: GoalExecutionOutcomeV1,
    *,
    processing: GoalDocumentProcessingV1 | None,
    admission: GoalDocumentAdmissionResultV1 | None,
    governance: GoalDocumentGovernanceV1 | None,
    assessed_at: datetime,
) -> SubjectClarificationEvidenceV1 | None:
    if processing is None or admission is None or governance is None:
        return None
    # Revalidate the same admission/lineage chain as the ordinary terminal path.
    status = build_goal_evidence_status_batch(
        handoff.route,
        outcome.compilation,
        outcome.batch,
        handoff.grant,
        assessed_at=assessed_at,
        processing=processing,
        admission=admission,
        admission_context=outcome.admission_context,
        governance=governance,
        scopes=outcome.knowledge_scopes,
    )
    goals = {g.goal_id: g for g in handoff.route.goals}
    candidate_ids = {value: key for key, value in handoff.goal_ids.items()}
    interpretations = {g.candidate_id: g for g in handoff.resolved.candidate.goal_candidates}
    admitted = {
        d.candidate_id
        for d in admission.decisions
        if d.outcome in {"accepted", "accepted_with_limitation"}
    }
    for entry in status.entries:
        if entry.reason_code != "GOAL_EVIDENCE_SUBJECT_UNVERIFIED":
            continue
        goal = goals[entry.goal_id]
        if goal.goal_type != "knowledge.question_answer" or len(goal.subjects) != 1:
            continue
        subject = goal.subjects[0]
        if subject.resolved_entity_ref is not None:
            continue
        sources = {}
        for proposal in outcome.subject_name_proposals:
            for item in processing.candidates:
                text = item.content.text
                if (
                    item.goal_id != goal.goal_id
                    or item.node_id != proposal.node_id
                    or item.candidate_id not in admitted
                    or canonical_sha256(text) != proposal.excerpt_hash
                ):
                    continue
                if text[proposal.char_start : proposal.char_end] != proposal.label:
                    raise ValueError("SUBJECT_CHOICE_SPAN_MISMATCH")
                lineage = item.content.knowledge_base_lineage
                if lineage is None:
                    raise ValueError("SUBJECT_CHOICE_LINEAGE_MISSING")
                sources.setdefault(
                    proposal.label,
                    SubjectChoiceSourceV1(
                        option=SubjectChoiceOptionV1(
                            option_id="subject:"
                            + canonical_sha256(
                                [handoff.grant.request_id, goal.goal_id, proposal.label]
                            )[:24],
                            label=proposal.label,
                        ),
                        candidate_id=item.candidate_id,
                        proposal=proposal,
                        lineage=lineage,
                    ),
                )
        if len(sources) > 16:
            sources = {}  # No truncated "all" option.
        semantic = interpretations[candidate_ids[goal.goal_id]]
        needs_identity = any(
            s.subject_id == subject.subject_id and s.needs_identity_confirmation
            for s in semantic.subject_mentions
        )
        logging.getLogger(__name__).info(
            "subject clarification eligibility request_id=%s goal_id=%s needs_identity=%s "
            "semantic_subject_match=%s proposals=%s verified_options=%s exact_option=%s full_name=%s",
            handoff.grant.request_id,
            goal.goal_id,
            needs_identity,
            any(s.subject_id == subject.subject_id for s in semantic.subject_mentions),
            len(outcome.subject_name_proposals),
            len(sources),
            subject.display_label in sources,
            subject.display_label.endswith(("有限公司", "有限责任公司", "集团公司")),
        )
        if subject.display_label in sources or (not needs_identity and len(sources) < 2):
            continue
        # A missing answer for an already precise subject is not a choice request.
        if subject.display_label.endswith(("有限公司", "有限责任公司", "集团公司")):
            continue
        return SubjectClarificationEvidenceV1.build(
            request_id=handoff.grant.request_id,
            actor_id=handoff.grant.actor_id,
            session_id=handoff.envelope.conversation_context.conversation_session_id,
            goal_id=goal.goal_id,
            requirement_id=goal.requirement_id,
            subject_id=subject.subject_id,
            route_hash=canonical_sha256(handoff.route),
            grant_hash=handoff.grant.grant_hash,
            governance_hash=status.governance_hash,
            release_id=handoff.grant.release_id,
            reason="ambiguous_subject" if len(sources) > 1 else "unresolved_subject",
            sources=tuple(sources.values()),
            expires_at=min(
                filter(
                    None,
                    (
                        handoff.grant.expires_at,
                        handoff.grant.authorization_revalidate_at,
                    ),
                )
            ),
        )
    return None
