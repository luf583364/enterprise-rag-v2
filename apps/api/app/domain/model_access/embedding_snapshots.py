"""Neutral contracts for binding frozen embedding snapshots to KB indexes."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


Identifier = Annotated[str, StringConstraints(min_length=1, max_length=256)]


def intranet_embedding_candidate(draft: dict) -> dict:
    """Project only the intranet binding and its model and destination connection."""
    bindings = [
        item
        for item in draft["purpose_bindings"]
        if item["purpose_id"] == "embedding" and item["network_mode"] == "intranet"
    ]
    models = [
        item
        for item in draft["models"]
        if any(item["model_entry_id"] == binding["model_entry_id"] for binding in bindings)
    ]
    connections = [
        item
        for item in draft["connections"]
        if any(item["connection_id"] == model["connection_id"] for model in models)
    ]
    return {
        **draft,
        "connections": connections,
        "models": models,
        "purpose_bindings": bindings,
        "search_service": None,
    }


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
