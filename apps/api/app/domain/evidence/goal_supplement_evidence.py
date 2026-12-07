"""Versioned Evidence view for one bounded knowledge supplement attempt."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import Field, model_validator

from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.evidence.goal_evidence_view import (
    GoalDocumentEvidenceViewV1,
    GoalDocumentEvidenceViewV2,
    GoalDocumentEvidenceViewV3,
    GoalEvidenceDocumentItemV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel

if TYPE_CHECKING:
    from app.domain.agent_run.knowledge_supplement import GoalKnowledgeSupplementBatchV1


class GoalKnowledgeSupplementAttemptRefV1(ContractModel):
    """The server identity of one admitted supplement attempt."""

    schema_version: Literal["goal-knowledge-supplement-attempt-ref.v1"] = (
        "goal-knowledge-supplement-attempt-ref.v1"
    )
    action_ref: ArtifactRef
    parent_batch_ref: ArtifactRef
    attempt_batch_ref: ArtifactRef
    node_id: ContractId
    goal_id: ContractId
    result_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def from_batch(
        cls,
        batch: GoalKnowledgeSupplementBatchV1,
    ) -> "GoalKnowledgeSupplementAttemptRefV1":
        from app.domain.agent_run.knowledge_supplement import GoalKnowledgeSupplementBatchV1

        batch = GoalKnowledgeSupplementBatchV1.model_validate(
            batch.model_dump(mode="json")
        )
        if len(batch.results) != 1:
            raise ValueError("GOAL_SUPPLEMENT_ATTEMPT_RESULT_CARDINALITY")
        action = batch.supplement
        result = batch.results[0]
        parent_result = next(
            (
                item
                for item in action.parent_batch.results
                if item.node_id == action.node_id
            ),
            None,
        )
        if (
            result.node_id != action.node_id
            or result.goal_id != action.feedback.goal_id
            or result.status != "ok"
            or result.typed_payload is None
            or parent_result is None
            or parent_result.status != "ok"
            or parent_result.content_hash != action.original_result_hash
        ):
            raise ValueError("GOAL_SUPPLEMENT_ATTEMPT_BINDING_INVALID")
        values = {
            "schema_version": cls.model_fields["schema_version"].default,
            "action_ref": ArtifactRef(
                artifact_id="knowledge-supplement-request",
                revision=1,
                artifact_hash=action.content_hash,
            ),
            "parent_batch_ref": ArtifactRef(
                artifact_id="goal-execution-batch",
                revision=1,
                artifact_hash=action.parent_batch.content_hash,
            ),
            "attempt_batch_ref": ArtifactRef(
                artifact_id="goal-knowledge-supplement-batch",
                revision=1,
                artifact_hash=batch.content_hash,
            ),
            "node_id": result.node_id,
            "goal_id": result.goal_id,
            "result_hash": result.content_hash,
        }
        return cls(
            **values,
            content_hash=canonical_sha256(
                cls.model_construct(**values).model_dump(mode="json")
            ),
        )

    @model_validator(mode="after")
    def _closed(self) -> "GoalKnowledgeSupplementAttemptRefV1":
        if self.content_hash != canonical_sha256(
            self.model_dump(mode="json", exclude={"content_hash"})
        ):
            raise ValueError("GOAL_SUPPLEMENT_ATTEMPT_REF_HASH_MISMATCH")
        return self


class GoalDocumentEvidenceViewV8(GoalDocumentEvidenceViewV3):
    """A cumulative Goal Evidence view after one bounded supplement."""

    schema_version: Literal["goal-document-evidence-view.v8"] = (
        "goal-document-evidence-view.v8"
    )
    revision: int = Field(ge=2)
    parent_ref: ArtifactRef
    attempt_ref: GoalKnowledgeSupplementAttemptRefV1
    parent_evidence_ids: tuple[ContractId, ...] = Field(min_length=1)
    attempt_evidence_ids: tuple[ContractId, ...] = Field(min_length=1)

    @classmethod
    def build(cls, **values: object) -> "GoalDocumentEvidenceViewV8":
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _revision_is_closed(self) -> "GoalDocumentEvidenceViewV8":
        item_by_id = {item.evidence_id: item for item in self.items}
        citation_ids = {item.citation.citation_id for item in self.items}
        parent_ids = tuple(dict.fromkeys(self.parent_evidence_ids))
        attempt_ids = tuple(dict.fromkeys(self.attempt_evidence_ids))
        if (
            self.parent_ref.artifact_id != "goal-document-evidence-view"
            or self.parent_ref.revision != self.revision - 1
            or self.parent_ref.artifact_hash == self.content_hash
            or not parent_ids
            or not attempt_ids
            or len(parent_ids) != len(self.parent_evidence_ids)
            or len(attempt_ids) != len(self.attempt_evidence_ids)
            or set(parent_ids) & set(attempt_ids)
            or not set(parent_ids) <= set(item_by_id)
            or not set(attempt_ids) <= set(item_by_id)
            or len(item_by_id) != len(self.items)
            or len(citation_ids) != len(self.items)
            or self.attempt_ref.result_hash == ""
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("GOAL_SUPPLEMENT_EVIDENCE_REVISION_NOT_CLOSED")
        return self


GoalSupplementParentView = (
    GoalDocumentEvidenceViewV1
    | GoalDocumentEvidenceViewV2
    | GoalDocumentEvidenceViewV3
    | GoalDocumentEvidenceViewV8
)
