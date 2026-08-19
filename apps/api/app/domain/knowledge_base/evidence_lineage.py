"""Immutable knowledge-base lineage shared across runtime layers."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from app.domain.query_routing.query_envelope import ContractId, ContractModel


class KnowledgeBaseEvidenceLineageV1(ContractModel):
    """Exact immutable KB release lineage for one retrieved evidence atom.

    ``kb_release_id`` is deliberately distinct from the application runtime
    release carried by ``RuntimeRef.release_id``.
    """

    schema_version: Literal["knowledge-base-evidence-lineage.v1"] = (
        "knowledge-base-evidence-lineage.v1"
    )
    source_kind: Literal["chunk", "table_fact"]
    kb_id: ContractId
    kb_release_id: ContractId
    content_version_id: ContractId
    document_index_version_id: ContractId
    document_id: ContractId
    document_revision_id: ContractId
    chunk_id: ContractId | None = None
    table_fact_index_version_id: ContractId | None = None
    table_fact_id: ContractId | None = None
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _source_identity_is_exact(self) -> "KnowledgeBaseEvidenceLineageV1":
        if self.source_kind == "chunk":
            if self.chunk_id is None:
                raise ValueError("chunk lineage requires chunk_id")
            if self.table_fact_index_version_id is not None or self.table_fact_id is not None:
                raise ValueError("chunk lineage forbids table-fact identity")
        else:
            if self.chunk_id is not None:
                raise ValueError("table-fact lineage forbids chunk_id")
            if self.table_fact_index_version_id is None or self.table_fact_id is None:
                raise ValueError("table-fact lineage requires exact table-fact identity")
        return self
