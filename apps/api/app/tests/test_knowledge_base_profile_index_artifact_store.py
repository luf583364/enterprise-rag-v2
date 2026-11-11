from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.application.knowledge_base.knowledge_base_profile_index_artifact_store import (
    FileSystemProfileIndexArtifactStore,
    ProfileIndexArtifactError,
)
from app.application.knowledge_base.knowledge_base_profile_index_builder import (
    ProfileIndexSemanticRecord,
)
from app.domain.knowledge_base.profile_routing import build_profile_routing_document
from app.domain.knowledge_base.releases import KnowledgeBaseProfileVersion


NOW = datetime(2026, 8, 16, 12, 0, tzinfo=UTC)


def _profile(
    kb_id: str, profile_id: str, *, name: str = "Knowledge"
) -> KnowledgeBaseProfileVersion:
    return KnowledgeBaseProfileVersion(
        profile_version_id=profile_id,
        kb_id=kb_id,
        version=1,
        name=name,
        description="Approved routing profile",
        routing_terms=("policy",),
        business_domains=("operations",),
        entity_types=("document",),
        approved_by="reviewer-1",
        approved_at=NOW,
        retain_until=NOW + timedelta(days=360),
    )


def test_publish_is_idempotent_and_restart_inspection_revalidates_exact_descriptor(
    tmp_path: Path,
) -> None:
    profiles = (_profile("kb-a", "profile-a"), _profile("kb-b", "profile-b"))
    store = FileSystemProfileIndexArtifactStore(tmp_path)

    published = store.publish(
        profile_index_version_id="profile-index-1",
        embedding_fingerprint="embed-v1",
        profiles=profiles,
    )
    repeated = store.publish(
        profile_index_version_id="profile-index-1",
        embedding_fingerprint="embed-v1",
        profiles=profiles,
    )
    restarted = FileSystemProfileIndexArtifactStore(tmp_path).inspect(
        profile_index_version_id="profile-index-1"
    )

    assert published == repeated == restarted
    assert published.embedded_member_count == 2
    assert tuple(member.profile_hash for member in published.members) == tuple(
        profile.profile_hash for profile in profiles
    )
    descriptor = json.loads((tmp_path / "profile" / "profile-index-1.json").read_text("utf-8"))
    assert "backend_ref" not in descriptor
    assert str(tmp_path) not in json.dumps(descriptor)


def test_publish_if_absent_rejects_conflict_and_path_traversal_without_path_leak(
    tmp_path: Path,
) -> None:
    store = FileSystemProfileIndexArtifactStore(tmp_path)
    store.publish(
        profile_index_version_id="profile-index-1",
        embedding_fingerprint="embed-v1",
        profiles=(_profile("kb-a", "profile-a"),),
    )

    with pytest.raises(ProfileIndexArtifactError) as conflict:
        store.publish(
            profile_index_version_id="profile-index-1",
            embedding_fingerprint="embed-v2",
            profiles=(_profile("kb-a", "profile-a"),),
        )
    with pytest.raises(ProfileIndexArtifactError) as traversal:
        store.inspect(profile_index_version_id="../secret")

    assert conflict.value.code == "PROFILE_INDEX_ARTIFACT_CONFLICT"
    assert traversal.value.code == "PROFILE_INDEX_ARTIFACT_ID_INVALID"
    assert str(tmp_path) not in str(conflict.value)
    assert "secret" not in str(traversal.value)


def test_inspect_fails_closed_on_member_hash_or_fingerprint_drift(tmp_path: Path) -> None:
    store = FileSystemProfileIndexArtifactStore(tmp_path)
    store.publish(
        profile_index_version_id="profile-index-1",
        embedding_fingerprint="embed-v1",
        profiles=(_profile("kb-a", "profile-a"),),
    )
    path = tmp_path / "profile" / "profile-index-1.json"
    payload = json.loads(path.read_text("utf-8"))
    payload["members"][0]["profile_hash"] = "f" * 64
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ProfileIndexArtifactError) as drift:
        store.inspect(profile_index_version_id="profile-index-1")

    assert drift.value.code == "PROFILE_INDEX_ARTIFACT_INVALID"
    assert str(tmp_path) not in str(drift.value)


def test_semantic_publish_rejects_multiple_profile_versions_for_one_kb(
    tmp_path: Path,
) -> None:
    profiles = (
        _profile("kb-a", "profile-a", name="First"),
        _profile("kb-a", "profile-b", name="Second"),
    )
    records = tuple(
        ProfileIndexSemanticRecord(
            document=build_profile_routing_document(profile),
            embedding=(float(index), 1.0),
        )
        for index, profile in enumerate(profiles, start=1)
    )
    store = FileSystemProfileIndexArtifactStore(tmp_path)

    with pytest.raises(ProfileIndexArtifactError) as duplicate:
        store.publish(
            profile_index_version_id="profile-index-duplicate-kb",
            embedding_fingerprint="embed-v1",
            profiles=profiles,
            semantic_records=records,
        )

    assert duplicate.value.code == "PROFILE_INDEX_ARTIFACT_INVALID"
    assert not (tmp_path / "profile" / "profile-index-duplicate-kb.json").exists()
