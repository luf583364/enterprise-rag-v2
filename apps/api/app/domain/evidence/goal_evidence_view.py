"""Request-local, governed document content for the new Goal Analysis path."""

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.delivery_v1 import CitationCatalogItemV1
from app.domain.agent_run.execution_result import Freshness, SourceProvenance, TemporalScope
from app.domain.evidence.candidates import DocumentSupportContent
from app.domain.evidence.freshness import is_undated_document_content
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel


class GoalEvidenceDocumentItemV1(ContractModel):
    ordinal: int = Field(ge=1, le=32)
    goal_id: ContractId
    requirement_id: ContractId
    evidence_id: ContractId
    candidate_id: ContractId
    subject_refs: tuple[ContractId, ...]
    entity_refs: tuple[ContractId, ...] = ()
    content: DocumentSupportContent
    provenance: SourceProvenance
    freshness: Freshness
    temporal_scope: TemporalScope
    citation: CitationCatalogItemV1

    @property
    def evidence_hash(self) -> str:
        return canonical_sha256(self)

    @model_validator(mode="after")
    def _closed(self):
        if (
            self.citation.evidence_id != self.evidence_id
            or self.citation.file_id != self.content.file_id
            or self.citation.source_type != self.content.source_type
            or self.citation.page != self.content.page
            or self.citation.source_span != self.content.source_span
            or self.content.knowledge_base_lineage is None
            or self.provenance.document_id != self.content.file_id
            or (
                self.freshness.status == "unknown"
                and not is_undated_document_content(self.freshness, self.temporal_scope)
            )
        ):
            raise ValueError("Goal Evidence document citation or source mismatch")
        return self


class GoalDocumentEvidenceViewV1(ContractModel):
    """Only retained, fully sufficient items; never an old Evidence Bundle."""

    schema_version: Literal["goal-document-evidence-view.v1"] = "goal-document-evidence-view.v1"
    request_id: ContractId
    trace_id: ContractId
    actor_id: ContractId
    release_id: ContractId
    route_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    context_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    governance_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    items: tuple[GoalEvidenceDocumentItemV1, ...]
    built_at: datetime
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalDocumentEvidenceViewV1":
        payload = {"schema_version": "goal-document-evidence-view.v1", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _closed(self):
        if (
            self.request_id != self.trace_id
            or self.built_at.tzinfo is None
            or self.built_at.utcoffset() is None
            or not self.items
            or len({item.evidence_id for item in self.items}) != len(self.items)
            or len({item.citation.citation_id for item in self.items}) != len(self.items)
            or tuple(sorted(self.items, key=lambda item: (item.ordinal, item.evidence_id)))
            != self.items
            or any(item.provenance.release_id != self.release_id for item in self.items)
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("Goal Evidence view is not closed")
        return self


class GoalDocumentEvidenceViewV2(GoalDocumentEvidenceViewV1):
    """Only individually covered Goals from an independent, partially failed request."""

    schema_version: Literal["goal-document-evidence-view.v2"] = "goal-document-evidence-view.v2"
    eligible_goal_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=32)

    @classmethod
    def build(cls, **values: object) -> "GoalDocumentEvidenceViewV2":
        payload = {"schema_version": "goal-document-evidence-view.v2", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _eligible_items_are_closed(self):
        if (
            len(self.eligible_goal_ids) != len(set(self.eligible_goal_ids))
            or set(self.eligible_goal_ids) != {item.goal_id for item in self.items}
            or self.eligible_goal_ids != tuple(dict.fromkeys(item.goal_id for item in self.items))
        ):
            raise ValueError("Goal Evidence V2 eligible Goals mismatch")
        return self


class GoalDocumentEvidenceViewV3(GoalDocumentEvidenceViewV2):
    """Covered independent knowledge Goals; other requirements remain terminal."""

    schema_version: Literal["goal-document-evidence-view.v3"] = "goal-document-evidence-view.v3"

    @classmethod
    def build(cls, **values: object) -> "GoalDocumentEvidenceViewV3":
        payload = {"schema_version": "goal-document-evidence-view.v3", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))
