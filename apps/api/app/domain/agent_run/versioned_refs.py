"""Stable, provider-neutral references shared by versioned runtime contracts.

These value objects deliberately do not depend on an Execution envelope
version.  They can therefore cross Execution, Evidence, Analysis and Delivery
without inheriting a ``tool-result.v*`` literal from any one boundary.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

from pydantic import Field, model_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

VERSIONED_ARTIFACT_REF_V1_SCHEMA_VERSION = "versioned-artifact-ref.v1"
RUNTIME_LINEAGE_REF_V1_SCHEMA_VERSION = "runtime-lineage-ref.v1"
SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION = "single-source-data-profile.v1"
COMPOSITE_DATA_PROFILE_V1_SCHEMA_VERSION = "composite-data-profile.v1"
DATA_PROFILE_ARTIFACT_SCHEMA_VERSIONS = frozenset(
    {
        SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION,
        COMPOSITE_DATA_PROFILE_V1_SCHEMA_VERSION,
    }
)

_SHA256_PATTERN = r"^[0-9a-f]{64}$"

__all__ = [
    "RUNTIME_LINEAGE_REF_V1_SCHEMA_VERSION",
    "SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION",
    "COMPOSITE_DATA_PROFILE_V1_SCHEMA_VERSION",
    "DATA_PROFILE_ARTIFACT_SCHEMA_VERSIONS",
    "VERSIONED_ARTIFACT_REF_V1_SCHEMA_VERSION",
    "RuntimeLineageRefV1",
    "VersionedArtifactRefV1",
]


class VersionedArtifactRefV1(ContractModel):
    """Immutable identity of one exact revision of a versioned artifact."""

    schema_version: Literal[VERSIONED_ARTIFACT_REF_V1_SCHEMA_VERSION] = (
        VERSIONED_ARTIFACT_REF_V1_SCHEMA_VERSION
    )
    artifact_id: ContractId
    artifact_schema_version: NonEmptyStr
    revision: int = Field(ge=1)
    artifact_hash: str = Field(pattern=_SHA256_PATTERN)

    @property
    def ref_hash(self) -> str:
        """Return a deterministic fingerprint for the complete typed ref."""

        return canonical_sha256(self)


class RuntimeLineageRefV1(ContractModel):
    """Closed runtime provenance that is independent of envelope versions.

    The lineage hash covers the contract schema version and every member of
    the closure except the hash field itself.  Profile refs and source binding
    versions are ordered tuples: builders must preserve their governed order,
    and consumers can verify the exact same ordered closure deterministically.
    """

    schema_version: Literal[RUNTIME_LINEAGE_REF_V1_SCHEMA_VERSION] = (
        RUNTIME_LINEAGE_REF_V1_SCHEMA_VERSION
    )
    release_id: NonEmptyStr
    runtime_data_profile_refs: tuple[VersionedArtifactRefV1, ...] = Field(
        min_length=1,
        max_length=32,
    )
    capability_registry_version: NonEmptyStr
    source_binding_versions: tuple[NonEmptyStr, ...] = Field(
        min_length=1,
        max_length=64,
    )
    policy_snapshot_version: NonEmptyStr
    lineage_hash: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def build(
        cls,
        *,
        release_id: str,
        runtime_data_profile_refs: Iterable[VersionedArtifactRefV1],
        capability_registry_version: str,
        source_binding_versions: Iterable[str],
        policy_snapshot_version: str,
    ) -> "RuntimeLineageRefV1":
        """Build and seal one lineage closure with its canonical hash."""

        profile_refs = tuple(runtime_data_profile_refs)
        binding_versions = tuple(source_binding_versions)
        payload = {
            "schema_version": RUNTIME_LINEAGE_REF_V1_SCHEMA_VERSION,
            "release_id": release_id.strip(),
            "runtime_data_profile_refs": [
                ref.model_dump(mode="json", round_trip=True) for ref in profile_refs
            ],
            "capability_registry_version": capability_registry_version.strip(),
            "source_binding_versions": tuple(value.strip() for value in binding_versions),
            "policy_snapshot_version": policy_snapshot_version.strip(),
        }
        return cls(**payload, lineage_hash=canonical_sha256(payload))

    @property
    def computed_lineage_hash(self) -> str:
        """Recompute the canonical hash for verification and audit."""

        return canonical_sha256(
            self.model_dump(
                mode="json",
                exclude={"lineage_hash"},
                round_trip=True,
            )
        )

    @model_validator(mode="after")
    def _closure_is_complete_and_untampered(self) -> "RuntimeLineageRefV1":
        profile_ids = [ref.artifact_id for ref in self.runtime_data_profile_refs]
        if len(profile_ids) != len(set(profile_ids)):
            raise ValueError("runtime DataProfile refs must be unique by artifact_id")
        if len(self.source_binding_versions) != len(set(self.source_binding_versions)):
            raise ValueError("source binding versions must be unique")
        invalid_profile_schemas = {
            ref.artifact_schema_version
            for ref in self.runtime_data_profile_refs
            if ref.artifact_schema_version not in DATA_PROFILE_ARTIFACT_SCHEMA_VERSIONS
        }
        if invalid_profile_schemas:
            raise ValueError("runtime lineage refs must resolve to DataProfile artifacts")
        if self.lineage_hash != self.computed_lineage_hash:
            raise ValueError("runtime lineage hash mismatch")
        return self
