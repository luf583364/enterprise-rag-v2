"""Assess retained knowledge material only; never grant scope or assert corpus absence."""

from collections.abc import Mapping
from typing import Literal

from pydantic import Field, TypeAdapter, model_validator

from app.domain.agent_run.knowledge_coverage_feedback import KnowledgeCoverageFeedbackV1
from app.domain.evidence.goal_evidence_status import (
    GoalEvidenceStatusBatchV1,
    GoalEvidenceStatusBatchV2,
)
from app.domain.query_routing.continuation_route_plan import RoutePlanV4, RoutePlanV5
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import (
    ContractId,
    ContractModel,
    QueryEnvelope,
    QueryEnvelopeV2,
    QueryEnvelopeV3,
)
from app.domain.query_routing.route_plan import RoutePlanV3
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3


KnowledgeEvidenceAssessment = Literal["supported", "missing_in_retained_material", "unknown"]


class RetainedEvidenceAssessmentV1(ContractModel):
    assessment: KnowledgeEvidenceAssessment
    checked_evidence_ids: tuple[ContractId, ...]
    supporting_evidence_ids: tuple[ContractId, ...] = ()

    @model_validator(mode="after")
    def _closed(self):
        _require_assessment(
            self.assessment, self.checked_evidence_ids, self.supporting_evidence_ids
        )
        return self


class KnowledgeEvidenceGapV1(ContractModel):
    """An explicit assessment, not a conversion from answer coverage to missing evidence."""

    schema_version: Literal["knowledge-evidence-gap.v1"] = "knowledge-evidence-gap.v1"
    classification: KnowledgeEvidenceAssessment
    feedback_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    material_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    request_id: ContractId
    actor_id: ContractId
    release_id: ContractId
    route_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    goal_id: ContractId
    requirement_id: ContractId
    subject_id: ContractId | None = None
    checked_evidence_ids: tuple[ContractId, ...] = Field(min_length=1)
    supporting_evidence_ids: tuple[ContractId, ...] = ()
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(
        cls,
        feedback,
        snapshot,
        *,
        assessment: KnowledgeEvidenceAssessment,
        checked_evidence_ids,
        supporting_evidence_ids=(),
    ) -> "KnowledgeEvidenceGapV1":
        feedback = _validate_feedback(feedback)
        if not isinstance(snapshot, Mapping) or "content_hash" not in snapshot:
            raise ValueError("KNOWLEDGE_EVIDENCE_GAP_MATERIAL_INVALID")
        values = {
            "schema_version": cls.model_fields["schema_version"].default,
            "classification": assessment,
            "feedback_hash": feedback.content_hash,
            "material_hash": snapshot["content_hash"],
            **{
                name: getattr(feedback, name)
                for name in (
                    "request_id",
                    "actor_id",
                    "release_id",
                    "route_hash",
                    "grant_hash",
                    "goal_id",
                    "requirement_id",
                    "subject_id",
                )
            },
            "checked_evidence_ids": tuple(sorted(checked_evidence_ids)),
            "supporting_evidence_ids": tuple(sorted(supporting_evidence_ids)),
        }
        payload = cls.model_construct(**values).model_dump(mode="json")
        return cls(**values, content_hash=canonical_sha256(payload)).require_current(
            feedback, snapshot
        )

    @model_validator(mode="after")
    def _closed(self):
        _require_assessment(
            self.classification, self.checked_evidence_ids, self.supporting_evidence_ids
        )
        if self.content_hash != canonical_sha256(
            self.model_dump(mode="json", exclude={"content_hash"})
        ):
            raise ValueError("KNOWLEDGE_EVIDENCE_GAP_INVALID")
        return self

    def require_current(self, feedback, snapshot) -> "KnowledgeEvidenceGapV1":
        type(self).model_validate(self.model_dump(mode="json"))
        feedback = _validate_feedback(feedback)
        if (
            self.feedback_hash != feedback.content_hash
            or any(
                getattr(self, name) != getattr(feedback, name)
                for name in (
                    "request_id",
                    "actor_id",
                    "release_id",
                    "route_hash",
                    "grant_hash",
                    "goal_id",
                    "requirement_id",
                    "subject_id",
                )
            )
            or not isinstance(snapshot, Mapping)
            or self.material_hash != snapshot.get("content_hash")
        ):
            raise ValueError("KNOWLEDGE_EVIDENCE_GAP_BINDING_CHANGED")
        try:
            available = _available_evidence(feedback, snapshot)
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError("KNOWLEDGE_EVIDENCE_GAP_MATERIAL_INVALID") from exc
        if (
            set(self.checked_evidence_ids) != available
            or not set(feedback.evidence_ids) <= available
        ):
            raise ValueError("KNOWLEDGE_EVIDENCE_GAP_EVIDENCE_MISMATCH")
        return self


def _require_assessment(assessment, checked, supporting) -> None:
    if (
        len(set(checked)) != len(checked)
        or len(set(supporting)) != len(supporting)
        or not set(supporting) <= set(checked)
        or (assessment == "supported") != bool(supporting)
    ):
        raise ValueError("KNOWLEDGE_EVIDENCE_GAP_ASSESSMENT_INVALID")


def _validate_feedback(feedback) -> KnowledgeCoverageFeedbackV1:
    if isinstance(feedback, KnowledgeCoverageFeedbackV1):
        feedback = feedback.model_dump(mode="json")
    return KnowledgeCoverageFeedbackV1.model_validate(feedback)


def _available_evidence(feedback, snapshot) -> set[str]:
    if snapshot["schema_version"] not in {
        "knowledge-agent-material.v1",
        "knowledge-agent-material.v2",
    } or snapshot["content_hash"] != canonical_sha256(
        {key: value for key, value in snapshot.items() if key != "content_hash"}
    ):
        raise ValueError("KNOWLEDGE_EVIDENCE_GAP_MATERIAL_INVALID")
    handoff = snapshot["planning"]["multi_goal_handoff"]
    route = TypeAdapter(RoutePlanV3 | RoutePlanV4 | RoutePlanV5).validate_python(handoff["route"])
    grant = AuthorizedScopeGrantV3.model_validate(handoff["grant"])
    envelope = TypeAdapter(QueryEnvelope | QueryEnvelopeV2 | QueryEnvelopeV3).validate_python(
        handoff["envelope"]
    )
    material = snapshot["material"]
    status = TypeAdapter(GoalEvidenceStatusBatchV1 | GoalEvidenceStatusBatchV2).validate_python(
        material["status"]
    )
    binding = (
        feedback.request_id,
        feedback.actor_id,
        feedback.release_id,
        feedback.route_hash,
        feedback.grant_hash,
    )
    if (
        binding
        != (
            grant.request_id,
            grant.actor_id,
            grant.release_id,
            canonical_sha256(route),
            grant.grant_hash,
        )
        or binding
        != (
            status.request_id,
            status.actor_id,
            status.release_id,
            status.route_hash,
            status.grant_hash,
        )
        or (grant.request_id, grant.trace_id, grant.actor_id, grant.release_id)
        != (
            envelope.request_context.request_id,
            envelope.request_context.trace_id,
            envelope.actor_context.actor_id,
            envelope.runtime_snapshot.release_id,
        )
        or grant.scope_outcome != "full"
        or route.scope.authorized_scope_grant_ref != grant.to_route_ref_v3()
        or route.request_ref.query_envelope_hash != canonical_sha256(envelope)
        or grant.query_envelope_hash != canonical_sha256(envelope)
        or (route.request_ref.request_id, route.request_ref.trace_id)
        != (grant.request_id, grant.trace_id)
        or status.trace_id != grant.trace_id
        or status.outcome == "refused"
    ):
        raise ValueError("KNOWLEDGE_EVIDENCE_GAP_AUTHORITY_MISMATCH")
    goal = next((goal for goal in route.goals if goal.goal_id == feedback.goal_id), None)
    instance = next((item for item in grant.goal_grants if item.goal_id == feedback.goal_id), None)
    tasks = [
        task
        for task in material["tasks"]
        if (task["requirement_id"], task["subject_id"])
        == (feedback.requirement_id, feedback.subject_id)
    ]
    if (
        goal is None
        or instance is None
        or instance.outcome != "authorized"
        or goal.goal_type != "knowledge.question_answer"
        or instance.goal_type != goal.goal_type
        or goal.requirement_id != feedback.requirement_id
        or feedback.subject_id is not None
        and feedback.subject_id not in {subject.subject_id for subject in goal.subjects}
        or len(tasks) != 1
        or tasks[0]["question"] != goal.standalone_query
        or tasks[0]["subjects"] != [subject.model_dump(mode="json") for subject in goal.subjects]
        or tuple(tasks[0].get("overview_points", ())) != goal.overview_points
        or not set(feedback.missing_dimension_ids)
        <= (set(tasks[0]["dimensions"]) | set(goal.overview_points))
        or any(tasks[0]["question"].count(aspect) != 1 for aspect in feedback.missing_aspects)
    ):
        raise ValueError("KNOWLEDGE_EVIDENCE_GAP_GOAL_MISMATCH")
    ownership = {}
    for entry in status.entries:
        for evidence_id in entry.evidence_ids:
            if evidence_id in ownership:
                raise ValueError("KNOWLEDGE_EVIDENCE_GAP_EVIDENCE_MISMATCH")
            ownership[evidence_id] = (entry.goal_id, entry.requirement_id)
    available, seen = set(), set()
    for item in material["evidence"]:
        evidence_id = item["evidence_id"]
        owner = ownership.get(evidence_id)
        if (
            evidence_id in seen
            or owner is None
            or item["requirement_id"] != owner[1]
            or not isinstance(item["text"], str)
            or not item["text"].strip()
        ):
            raise ValueError("KNOWLEDGE_EVIDENCE_GAP_EVIDENCE_MISMATCH")
        seen.add(evidence_id)
        if owner == (feedback.goal_id, feedback.requirement_id) and (
            feedback.subject_id is None or feedback.subject_id in item["subject_refs"]
        ):
            available.add(evidence_id)
    expected = {
        evidence_id
        for evidence_id, owner in ownership.items()
        if owner == (feedback.goal_id, feedback.requirement_id)
    }
    if not expected <= seen:
        raise ValueError("KNOWLEDGE_EVIDENCE_GAP_EVIDENCE_MISMATCH")
    return available
