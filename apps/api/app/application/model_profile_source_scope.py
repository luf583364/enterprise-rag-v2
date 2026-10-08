"""Exact inputs of one profile generation call; this scope grants no permission."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Annotated, Literal

from pydantic import Field, model_validator

from app.domain.knowledge_base.documents import ContentVersionManifestItem, KnowledgeBaseId
from app.domain.query_routing.query_envelope import ContractId, ContractModel


Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class ProfileSourceExcerptV1(ContractModel):
    record_id: ContractId
    excerpt_hash: Sha256


class ProfileSourceDocumentV1(ContractModel):
    manifest_item: ContentVersionManifestItem
    excerpts: tuple[ProfileSourceExcerptV1, ...] = Field(default=(), max_length=3)

    @model_validator(mode="after")
    def _enabled(self):
        if not self.manifest_item.enabled:
            raise ValueError("profile source document must be enabled")
        return self


class ProfileModelInputSourcesV1(ContractModel):
    purpose: Literal["knowledge_base_profile"] = "knowledge_base_profile"
    kb_id: KnowledgeBaseId
    content_version_id: ContractId
    content_manifest_hash: Sha256
    # The KB name is additional server metadata, not inferred document content.
    kb_name_hash: Sha256
    prompt_hash: Sha256
    documents: tuple[ProfileSourceDocumentV1, ...] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def _unique_documents(self):
        ids = tuple(item.manifest_item.document_id for item in self.documents)
        if ids != tuple(sorted(set(ids))):
            raise ValueError("profile source documents must be sorted and unique")
        return self


_sources: ContextVar[ProfileModelInputSourcesV1 | None] = ContextVar(
    "model_profile_sources", default=None
)


def current_model_profile_sources() -> ProfileModelInputSourcesV1 | None:
    return _sources.get()


@contextmanager
def model_profile_source_scope(sources: ProfileModelInputSourcesV1) -> Iterator[None]:
    token = _sources.set(sources)
    try:
        yield
    finally:
        _sources.reset(token)
