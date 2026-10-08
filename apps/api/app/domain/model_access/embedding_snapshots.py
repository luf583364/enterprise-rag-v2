"""Neutral contracts for binding frozen embedding snapshots to KB indexes."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


Identifier = Annotated[str, StringConstraints(min_length=1, max_length=256)]


class EmbeddingSnapshotDTO(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ModelAccessEmbeddingSnapshotBindingV1(EmbeddingSnapshotDTO):
    schema_version: Literal["model-access-embedding-snapshot-binding.v1"] = (
        "model-access-embedding-snapshot-binding.v1"
    )
    model_access_snapshot_id: Identifier
    network_mode: Literal["intranet", "connected"]
    model_entry_id: Identifier
    model_revision: int = Field(ge=1)
    embedding_fingerprint: Identifier


class EmbeddingSnapshotActivationTargetV1(EmbeddingSnapshotDTO):
    kb_id: Identifier
    document_index_version_id: Identifier


class EmbeddingSnapshotReadinessError(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)
