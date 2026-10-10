"""Immutable Catalog and safe request-scoped Skill snapshot contracts."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.skill_runtime.manifest import (
    SKILL_MANIFEST_V1_SCHEMA_VERSION,
    SkillManifestV1,
    SkillManifestV2,
    SkillPinV1,
    _validate_aware_timestamp,
)

SKILL_CATALOG_RELEASE_V1_SCHEMA_VERSION = "enterprise-skill-catalog-release.v1"
AUTHORIZED_SKILL_SNAPSHOT_V1_SCHEMA_VERSION = "authorized-skill-snapshot.v1"

_SHA256_PATTERN = r"^[0-9a-f]{64}$"


class SkillCatalogEntryV1(ContractModel):
    """Catalog metadata only; never an authorization grant or Tool definition."""

    skill_pin: SkillPinV1
    manifest_ref: VersionedArtifactRefV1
    display_name: NonEmptyStr
    safe_description: NonEmptyStr = Field(max_length=1_024)
    supported_goal_types: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    required_input_names: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)
    effect_class: Literal["E0_READ_ONLY"] = "E0_READ_ONLY"

    @field_validator("supported_goal_types", "required_input_names")
    @classmethod
    def _ids_are_sorted_and_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("Skill catalog entry id sets must be sorted and unique")
        return value

    @model_validator(mode="after")
    def _manifest_ref_matches_pin(self) -> "SkillCatalogEntryV1":
        if (
            self.manifest_ref.artifact_id != self.skill_pin.skill_id
            or self.manifest_ref.artifact_schema_version != SKILL_MANIFEST_V1_SCHEMA_VERSION
            or self.manifest_ref.revision != self.skill_pin.revision
            or self.manifest_ref.artifact_hash != self.skill_pin.content_hash
        ):
            raise ValueError("Skill catalog manifest ref must match the exact Skill pin")
        return self

    @classmethod
    def from_manifest(
        cls,
        manifest: SkillManifestV1,
        *,
        required_input_names: tuple[str, ...],
    ) -> "SkillCatalogEntryV1":
        return cls(
            skill_pin=manifest.to_pin(),
            manifest_ref=manifest.to_ref(),
            display_name=manifest.display_name,
            safe_description=manifest.safe_description,
            supported_goal_types=manifest.supported_goal_types,
            required_input_names=required_input_names,
        )

    def to_authorized_summary(self) -> "AuthorizedSkillSummaryV1":
        return AuthorizedSkillSummaryV1(
            skill_pin=self.skill_pin,
            display_name=self.display_name,
            safe_description=self.safe_description,
            supported_goal_types=self.supported_goal_types,
            required_input_names=self.required_input_names,
        )


class _SkillCatalogReleasePayloadV1(ContractModel):
    catalog_release_id: ContractId
    revision: int = Field(ge=1)
    application_release_id: NonEmptyStr
    policy_snapshot_version: NonEmptyStr
    entries: tuple[SkillCatalogEntryV1, ...] = Field(min_length=1, max_length=128)
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _created_at_is_aware(cls, value: datetime) -> datetime:
        _validate_aware_timestamp(value, field_name="created_at")
        return value

    @model_validator(mode="after")
    def _entries_are_exact_and_ordered(self) -> "_SkillCatalogReleasePayloadV1":
        skill_ids = tuple(entry.skill_pin.skill_id for entry in self.entries)
        if len(skill_ids) != len(set(skill_ids)):
            raise ValueError("Skill catalog entries require unique skill ids")
        if skill_ids != tuple(sorted(skill_ids)):
            raise ValueError("Skill catalog entries must be sorted by skill id")
        return self


class SkillCatalogReleaseV1(_SkillCatalogReleasePayloadV1):
    """Exact immutable Catalog release. Activation policy is deliberately external."""

    schema_version: Literal[SKILL_CATALOG_RELEASE_V1_SCHEMA_VERSION] = (
        SKILL_CATALOG_RELEASE_V1_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def build(cls, **values: object) -> "SkillCatalogReleaseV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _SkillCatalogReleasePayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "SkillCatalogReleaseV1":
        payload = _SkillCatalogReleasePayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Skill catalog content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.catalog_release_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


class SkillCatalogEntryV2(SkillCatalogEntryV1):
    @model_validator(mode="after")
    def _manifest_ref_matches_pin(self) -> "SkillCatalogEntryV2":
        ref, pin = self.manifest_ref, self.skill_pin
        if (ref.artifact_id, ref.revision, ref.artifact_hash) != (
            pin.skill_id,
            pin.revision,
            pin.content_hash,
        ) or ref.artifact_schema_version not in {
            SKILL_MANIFEST_V1_SCHEMA_VERSION,
            "enterprise-skill-manifest.v2",
        }:
            raise ValueError("Skill catalog manifest ref must match the exact Skill pin")
        return self

    @classmethod
    def from_manifest(
        cls, manifest: SkillManifestV1 | SkillManifestV2, *, required_input_names: tuple[str, ...]
    ) -> "SkillCatalogEntryV2":
        return cls(
            skill_pin=manifest.to_pin(),
            manifest_ref=manifest.to_ref(),
            display_name=manifest.display_name,
            safe_description=manifest.safe_description,
            supported_goal_types=manifest.supported_goal_types,
            required_input_names=required_input_names,
        )


class _SkillCatalogReleasePayloadV2(_SkillCatalogReleasePayloadV1):
    entries: tuple[SkillCatalogEntryV2, ...] = Field(min_length=1, max_length=128)


class SkillCatalogReleaseV2(_SkillCatalogReleasePayloadV2):
    schema_version: Literal["enterprise-skill-catalog-release.v2"] = (
        "enterprise-skill-catalog-release.v2"
    )
    content_hash: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def build(cls, **values: object) -> "SkillCatalogReleaseV2":
        payload = _SkillCatalogReleasePayloadV2.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _sealed(self) -> "SkillCatalogReleaseV2":
        payload = _SkillCatalogReleasePayloadV2.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Skill catalog content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.catalog_release_id,
            revision=self.revision,
            artifact_schema_version=self.schema_version,
            artifact_hash=self.content_hash,
        )


class AuthorizedSkillSummaryV1(ContractModel):
    """The only Catalog shape intended for model-facing request scope."""

    skill_pin: SkillPinV1
    display_name: NonEmptyStr
    safe_description: NonEmptyStr = Field(max_length=1_024)
    supported_goal_types: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    required_input_names: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)
    effect_class: Literal["E0_READ_ONLY"] = "E0_READ_ONLY"

    @field_validator("supported_goal_types", "required_input_names")
    @classmethod
    def _ids_are_sorted_and_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("Authorized Skill summary id sets must be sorted and unique")
        return value


class ModelSkillSnapshotViewV1(ContractModel):
    """Minimal prompt-safe projection; it deliberately omits request bindings."""

    authorized_skill_snapshot_id: ContractId
    authorized_skill_snapshot_hash: str = Field(pattern=_SHA256_PATTERN)
    skills: tuple[AuthorizedSkillSummaryV1, ...] = Field(default_factory=tuple, max_length=128)


class _AuthorizedSkillSnapshotPayloadV1(ContractModel):
    snapshot_id: ContractId
    request_id: ContractId
    trace_id: ContractId
    route_plan_id: ContractId
    route_plan_revision: int = Field(ge=1)
    route_plan_hash: str = Field(pattern=_SHA256_PATTERN)
    scope_grant_id: ContractId
    scope_grant_hash: str = Field(pattern=_SHA256_PATTERN)
    catalog_release_ref: VersionedArtifactRefV1
    capability_registry_version: NonEmptyStr
    skills: tuple[AuthorizedSkillSummaryV1, ...] = Field(default_factory=tuple, max_length=128)
    captured_at: datetime
    expires_at: datetime

    @field_validator("captured_at", "expires_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        _validate_aware_timestamp(value, field_name="snapshot timestamps")
        return value

    @model_validator(mode="after")
    def _snapshot_is_closed(self) -> "_AuthorizedSkillSnapshotPayloadV1":
        if self.request_id != self.trace_id:
            raise ValueError("request_id must equal trace_id")
        if self.expires_at <= self.captured_at:
            raise ValueError("expires_at must be after captured_at")
        skill_ids = tuple(item.skill_pin.skill_id for item in self.skills)
        if len(skill_ids) != len(set(skill_ids)):
            raise ValueError("Authorized Skill snapshot requires unique skill ids")
        if skill_ids != tuple(sorted(skill_ids)):
            raise ValueError("Authorized Skill snapshot skills must be sorted by skill id")
        return self


class AuthorizedSkillSnapshotV1(_AuthorizedSkillSnapshotPayloadV1):
    """Server-side request closure over one exact Catalog release."""

    schema_version: Literal[AUTHORIZED_SKILL_SNAPSHOT_V1_SCHEMA_VERSION] = (
        AUTHORIZED_SKILL_SNAPSHOT_V1_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def build(
        cls,
        *,
        catalog: SkillCatalogReleaseV1,
        summaries: tuple[AuthorizedSkillSummaryV1, ...],
        **values: object,
    ) -> "AuthorizedSkillSnapshotV1":
        catalog_by_pin = {
            _pin_key(entry.skill_pin): entry.to_authorized_summary() for entry in catalog.entries
        }
        for summary in summaries:
            expected = catalog_by_pin.get(_pin_key(summary.skill_pin))
            if expected is None:
                raise ValueError("Authorized Skill summary is not present in Catalog release")
            if summary != expected:
                raise ValueError(
                    "Authorized Skill summary must exactly match Catalog safe metadata"
                )
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _AuthorizedSkillSnapshotPayloadV1.model_validate(
            {
                **values,
                "catalog_release_ref": catalog.to_ref(),
                "skills": summaries,
            }
        )
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "AuthorizedSkillSnapshotV1":
        payload = _AuthorizedSkillSnapshotPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Authorized Skill snapshot content hash mismatch")
        return self

    def to_model_view(self) -> ModelSkillSnapshotViewV1:
        """Return the only prompt-safe projection of this server-side closure."""

        return ModelSkillSnapshotViewV1(
            authorized_skill_snapshot_id=self.snapshot_id,
            authorized_skill_snapshot_hash=self.content_hash,
            skills=self.skills,
        )


def _pin_key(pin: SkillPinV1) -> tuple[str, int, str, str]:
    return (pin.skill_id, pin.revision, pin.skill_version, pin.content_hash)
