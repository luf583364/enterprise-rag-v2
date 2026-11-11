from __future__ import annotations

import pytest

from app.application.knowledge_base.knowledge_base_profile_index_builder import (
    OpenedProfileIndexArtifact,
    ProfileIndexSemanticRecord,
)
from app.application.knowledge_base.knowledge_base_profile_semantic_index import (
    FileSystemKnowledgeBaseProfileSemanticIndex,
    ProfileSemanticIndexError,
)
from app.domain.knowledge_base.profile_routing import build_profile_routing_document
from app.tests.test_knowledge_base_profile_semantic_index import _FakeEmbedding, _approved_profiles


class _Reader:
    def __init__(self) -> None:
        self.opened: list[str] = []

    def open_semantic(self, *, profile_index_version_id: str):
        self.opened.append(profile_index_version_id)
        return OpenedProfileIndexArtifact(
            artifact_hash="a" * 64,
            embedding_fingerprint=_FakeEmbedding.fingerprint,
            records=tuple(
                ProfileIndexSemanticRecord(
                    document=build_profile_routing_document(
                        profile.model_copy(update={"kb_id": kb_id})
                    ),
                    embedding=(1.0, 0.0, 1.0),
                )
                for profile, kb_id in zip(_approved_profiles(), ("知识库", "kb-english"))
            ),
        )


@pytest.mark.parametrize("snapshot", [False, True])
def test_unicode_logical_kb_ids_are_valid_in_both_semantic_readers(snapshot: bool) -> None:
    reader = _Reader()
    index = FileSystemKnowledgeBaseProfileSemanticIndex(
        artifact_store=reader, embedding_provider=_FakeEmbedding()
    )
    if snapshot:
        matches = index.search_snapshot(
            profile_index_version_ids_by_kb={"知识库": "profile-index-v1"},
            expected_profile_version_ids_by_kb={
                "知识库": _approved_profiles()[0].profile_version_id
            },
            query="policy",
            top_k=3,
        )
    else:
        matches = index.search(
            profile_index_version_id="profile-index-v1",
            allowed_kb_ids=("知识库",),
            query="policy",
            top_k=3,
        )

    assert [item.kb_id for item in matches] == ["知识库"]
    assert reader.opened == ["profile-index-v1"]


@pytest.mark.parametrize("artifact_id", ["../outside", "..\\outside", "C:/outside", "/outside"])
def test_unicode_support_does_not_relax_physical_artifact_path_validation(artifact_id) -> None:
    reader = _Reader()
    embedding = _FakeEmbedding()
    index = FileSystemKnowledgeBaseProfileSemanticIndex(
        artifact_store=reader, embedding_provider=embedding
    )

    with pytest.raises(ProfileSemanticIndexError, match="PROFILE_SEMANTIC_INDEX_UNAVAILABLE"):
        index.search_snapshot(
            profile_index_version_ids_by_kb={"知识库": artifact_id},
            expected_profile_version_ids_by_kb={"知识库": "profile-v1"},
            query="policy",
            top_k=3,
        )

    assert reader.opened == []
    assert embedding.query_calls == []
