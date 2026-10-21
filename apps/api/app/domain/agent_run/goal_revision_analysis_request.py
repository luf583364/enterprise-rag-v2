"""Explicit full-revision Evidence view; indexed excerpts retain their original contract."""

from typing import Literal

from pydantic import model_validator

from app.domain.agent_run.goal_analysis_request import GoalAnalysisRequestV3
from app.domain.evidence.goal_evidence_view import (
    GoalDocumentEvidenceViewV1,
    GoalDocumentEvidenceViewV2,
    GoalDocumentEvidenceViewV3,
    GoalEvidenceDocumentItemV1,
)
from app.domain.evidence.goal_revision_full_text import (
    GoalRevisionBlobProofV3,
    GoalRevisionEvidenceDocumentV1,
    GoalRevisionFullTextEvidenceBatchV1,
)
from app.domain.evidence.document_content_policy import allows_undated_full_revision
from app.domain.query_routing.hashing import canonical_sha256


class GoalDocumentEvidenceViewV4(GoalDocumentEvidenceViewV3):
    schema_version: Literal["goal-document-evidence-view.v4"] = "goal-document-evidence-view.v4"
    context_hash: str | None = None
    governance_hash: str | None = None
    items: tuple[GoalEvidenceDocumentItemV1 | GoalRevisionEvidenceDocumentV1, ...]
    full_text_evidence: GoalRevisionFullTextEvidenceBatchV1
    chunk_view: (
        GoalDocumentEvidenceViewV1 | GoalDocumentEvidenceViewV2 | GoalDocumentEvidenceViewV3 | None
    ) = None

    @classmethod
    def build(cls, **values: object) -> "GoalDocumentEvidenceViewV4":
        payload = {"schema_version": "goal-document-evidence-view.v4", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _full_revision_and_chunk_sources_are_exact(self):
        full = self.full_text_evidence
        chunk = self.chunk_view
        expected = sorted(
            (*full.items, *(chunk.items if chunk is not None else ())),
            key=lambda item: (item.ordinal, item.evidence_id),
        )
        if (
            (
                full.request_id,
                full.trace_id,
                full.actor_id,
                full.release_id,
                full.route_hash,
                full.grant_hash,
            )
            != (
                self.request_id,
                self.trace_id,
                self.actor_id,
                self.release_id,
                self.route_hash,
                self.grant_hash,
            )
            or full.assessed_at > self.built_at
            or any(entry.outcome == "refused" for entry in full.entries)
            or tuple(expected) != self.items
            or (
                chunk is None
                and (self.context_hash is not None or self.governance_hash is not None)
            )
            or chunk is not None
            and (
                (
                    chunk.request_id,
                    chunk.trace_id,
                    chunk.actor_id,
                    chunk.release_id,
                    chunk.route_hash,
                    chunk.grant_hash,
                )
                != (
                    self.request_id,
                    self.trace_id,
                    self.actor_id,
                    self.release_id,
                    self.route_hash,
                    self.grant_hash,
                )
                or chunk.built_at > self.built_at
                or (chunk.context_hash, chunk.governance_hash)
                != (self.context_hash, self.governance_hash)
                or {item.goal_id for item in chunk.items} & {item.goal_id for item in full.items}
            )
        ):
            raise ValueError("Goal full-revision Evidence view proof mismatch")
        return self


class GoalAnalysisRequestV4(GoalAnalysisRequestV3):
    schema_version: Literal["goal-analysis-request.v4"] = "goal-analysis-request.v4"
    evidence_view: GoalDocumentEvidenceViewV4

    @classmethod
    def build(cls, **values: object) -> "GoalAnalysisRequestV4":
        payload = {"schema_version": "goal-analysis-request.v4", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _full_revision_execution_is_bound(self):
        full = self.evidence_view.full_text_evidence
        status = self.status_batch
        if (
            status.compilation_hash != full.compilation_hash
            or status.execution_batch_hash != full.batch_hash
        ):
            raise ValueError("Goal full-revision Analysis execution proof mismatch")
        goals = {goal.goal_id: goal for goal in self.route_plan.goals}
        for item in full.items:
            if isinstance(item.revision_blob_proof, GoalRevisionBlobProofV3) and not (
                item.goal_id in goals
                and allows_undated_full_revision(goals[item.goal_id], enabled=True)
                and all(
                    entry.directive.time_scope is None
                    for entry in self.entries
                    if entry.goal.goal_id == item.goal_id
                )
            ):
                raise ValueError("GOAL_FULLTEXT_CONTENT_PURPOSE_MISMATCH")
        return self
