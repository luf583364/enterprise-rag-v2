from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.domain.agent_run.versioned_refs import (
    SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION,
    RUNTIME_LINEAGE_REF_V1_SCHEMA_VERSION,
    VERSIONED_ARTIFACT_REF_V1_SCHEMA_VERSION,
    RuntimeLineageRefV1,
    VersionedArtifactRefV1,
)
from app.domain.query_routing.hashing import canonical_sha256


def _profile_ref(
    artifact_id: str = "data-profile.sales-oracle",
    *,
    artifact_hash: str = "a" * 64,
) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION,
        revision=3,
        artifact_hash=artifact_hash,
    )


def _lineage_payload() -> dict[str, object]:
    return {
        "schema_version": RUNTIME_LINEAGE_REF_V1_SCHEMA_VERSION,
        "release_id": "release-2026.08.21",
        "runtime_data_profile_refs": [_profile_ref().model_dump(mode="json")],
        "capability_registry_version": "capability-registry.17",
        "source_binding_versions": ("source-binding.sales.4",),
        "policy_snapshot_version": "policy-snapshot.9",
    }


def test_versioned_artifact_ref_freezes_schema_revision_and_hash() -> None:
    ref = _profile_ref()

    assert ref.schema_version == VERSIONED_ARTIFACT_REF_V1_SCHEMA_VERSION
    assert ref.artifact_schema_version == SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION
    assert ref.revision == 3
    assert ref.ref_hash == canonical_sha256(ref)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("artifact_schema_version", "   "),
        ("revision", 0),
        ("artifact_hash", "A" * 64),
        ("artifact_hash", "a" * 63),
    ],
)
def test_versioned_artifact_ref_rejects_invalid_closure_member(
    field: str,
    value: object,
) -> None:
    payload = _profile_ref().model_dump()
    payload[field] = value

    with pytest.raises(ValidationError):
        VersionedArtifactRefV1.model_validate(payload)


def test_runtime_lineage_builder_seals_complete_provider_neutral_closure() -> None:
    ref = RuntimeLineageRefV1.build(
        release_id=" release-2026.08.21 ",
        runtime_data_profile_refs=(_profile_ref(),),
        capability_registry_version=" capability-registry.17 ",
        source_binding_versions=(" source-binding.sales.4 ",),
        policy_snapshot_version=" policy-snapshot.9 ",
    )

    assert ref.schema_version == RUNTIME_LINEAGE_REF_V1_SCHEMA_VERSION
    assert ref.release_id == "release-2026.08.21"
    assert ref.lineage_hash == ref.computed_lineage_hash
    assert "contract_version" not in RuntimeLineageRefV1.model_fields
    assert "tool-result.v" not in ref.model_dump_json()


def test_runtime_lineage_accepts_multiple_distinct_profiles_and_bindings() -> None:
    ref = RuntimeLineageRefV1.build(
        release_id="release-2026.08.21",
        runtime_data_profile_refs=(
            _profile_ref(),
            _profile_ref("data-profile.logistics-oracle", artifact_hash="b" * 64),
        ),
        capability_registry_version="capability-registry.17",
        source_binding_versions=("source-binding.sales.4", "source-binding.logistics.2"),
        policy_snapshot_version="policy-snapshot.9",
    )

    assert len(ref.runtime_data_profile_refs) == 2
    assert ref.source_binding_versions == (
        "source-binding.sales.4",
        "source-binding.logistics.2",
    )


def test_runtime_lineage_hash_is_deterministic_and_covers_every_member() -> None:
    left = RuntimeLineageRefV1.build(
        release_id="release-2026.08.21",
        runtime_data_profile_refs=(_profile_ref(),),
        capability_registry_version="capability-registry.17",
        source_binding_versions=("source-binding.sales.4",),
        policy_snapshot_version="policy-snapshot.9",
    )
    right = RuntimeLineageRefV1.build(
        release_id="release-2026.08.21",
        runtime_data_profile_refs=(_profile_ref(),),
        capability_registry_version="capability-registry.17",
        source_binding_versions=("source-binding.sales.4",),
        policy_snapshot_version="policy-snapshot.9",
    )
    changed = RuntimeLineageRefV1.build(
        release_id="release-2026.08.21",
        runtime_data_profile_refs=(_profile_ref(),),
        capability_registry_version="capability-registry.18",
        source_binding_versions=("source-binding.sales.4",),
        policy_snapshot_version="policy-snapshot.9",
    )

    assert left.lineage_hash == right.lineage_hash
    assert left.lineage_hash != changed.lineage_hash


def test_runtime_lineage_rejects_hash_mismatch() -> None:
    payload = _lineage_payload()

    with pytest.raises(ValidationError, match="runtime lineage hash mismatch"):
        RuntimeLineageRefV1(**payload, lineage_hash="0" * 64)


def test_runtime_lineage_rejects_missing_profile() -> None:
    payload = _lineage_payload()
    payload["runtime_data_profile_refs"] = ()
    payload["lineage_hash"] = canonical_sha256(payload)

    with pytest.raises(ValidationError):
        RuntimeLineageRefV1.model_validate(payload)


def test_runtime_lineage_rejects_duplicate_profile_refs() -> None:
    profile = _profile_ref()
    payload = _lineage_payload()
    payload["runtime_data_profile_refs"] = (profile, profile)
    payload["lineage_hash"] = canonical_sha256(
        {
            **payload,
            "runtime_data_profile_refs": [
                profile.model_dump(mode="json"),
                profile.model_dump(mode="json"),
            ],
        }
    )

    with pytest.raises(ValidationError, match="DataProfile refs must be unique"):
        RuntimeLineageRefV1.model_validate(payload)


def test_runtime_lineage_rejects_duplicate_source_binding_versions() -> None:
    payload = _lineage_payload()
    payload["source_binding_versions"] = (
        "source-binding.sales.4",
        "source-binding.sales.4",
    )
    payload["lineage_hash"] = canonical_sha256(payload)

    with pytest.raises(ValidationError, match="source binding versions must be unique"):
        RuntimeLineageRefV1.model_validate(payload)


def test_runtime_lineage_rejects_non_data_profile_artifact_ref() -> None:
    wrong = _profile_ref().model_copy(
        update={"artifact_schema_version": "governed-analytics-query-spec.v1"}
    )

    with pytest.raises(ValidationError, match="DataProfile artifacts"):
        RuntimeLineageRefV1.build(
            release_id="release-2026.08.21",
            runtime_data_profile_refs=(wrong,),
            capability_registry_version="capability-registry.17",
            source_binding_versions=("source-binding.sales.4",),
            policy_snapshot_version="policy-snapshot.9",
        )


@pytest.mark.parametrize(
    "field",
    [
        "release_id",
        "capability_registry_version",
        "policy_snapshot_version",
    ],
)
def test_runtime_lineage_rejects_empty_scalar_version(field: str) -> None:
    payload = _lineage_payload()
    payload[field] = "   "
    payload["lineage_hash"] = canonical_sha256(payload)

    with pytest.raises(ValidationError):
        RuntimeLineageRefV1.model_validate(payload)


def test_runtime_lineage_rejects_empty_source_binding_version() -> None:
    payload = _lineage_payload()
    payload["source_binding_versions"] = (" ",)
    payload["lineage_hash"] = canonical_sha256(payload)

    with pytest.raises(ValidationError):
        RuntimeLineageRefV1.model_validate(payload)
