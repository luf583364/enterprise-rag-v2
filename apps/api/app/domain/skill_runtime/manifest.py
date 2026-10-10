"""Immutable, built-in E0 Skill manifest contracts.

The manifest is a declaration of controlled capability use.  It is not a Tool,
an authorization grant, a provider implementation, or executable code.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

SKILL_MANIFEST_V1_SCHEMA_VERSION = "enterprise-skill-manifest.v1"

_SHA256_PATTERN = r"^[0-9a-f]{64}$"
_FORBIDDEN_SKILL_DEFINITION_FIELDS = frozenset(
    {
        "actor_id",
        "approval",
        "authorization",
        "capability_id",
        "connector",
        "connector_id",
        "credential",
        "document_id",
        "dsn",
        "execution_plan",
        "knowledge_base_id",
        "loop",
        "max_calls",
        "model",
        "model_name",
        "network",
        "parallelism",
        "policy",
        "prompt",
        "provider",
        "resource_id",
        "retry",
        "role",
        "script",
        "scope_grant",
        "scope_grant_hash",
        "scope_grant_id",
        "secret",
        "sql",
        "token",
        "tool",
        "tool_id",
        "tool_name",
    }
)


class SkillDefinitionValidationError(ValueError):
    """Stable fail-closed manifest validation error."""

    def __init__(self, code: str, *, path: str, detail: str) -> None:
        self.code = code
        self.path = path
        self.detail = detail
        super().__init__(f"{code} at {path}: {detail}")


class SkillBudgetCeilingV1(ContractModel):
    """Declared ceiling; effective runtime budget is decided later by Execution."""

    max_calls: int = Field(ge=1, le=64)
    max_elapsed_ms: int = Field(ge=100, le=120_000)


class SkillPinV1(ContractModel):
    """One exact immutable Skill revision."""

    skill_id: ContractId
    revision: int = Field(ge=1)
    skill_version: NonEmptyStr
    content_hash: str = Field(pattern=_SHA256_PATTERN)

    @field_validator("skill_id")
    @classmethod
    def _skill_id_is_namespaced(cls, value: str) -> str:
        _validate_skill_id(value)
        return value

    @field_validator("skill_version")
    @classmethod
    def _version_is_exact(cls, value: str) -> str:
        _validate_skill_version(value)
        return value


class _SkillManifestPayloadV1(ContractModel):
    skill_id: ContractId
    revision: int = Field(ge=1)
    skill_version: NonEmptyStr
    origin: Literal["builtin"] = "builtin"
    display_name: NonEmptyStr
    safe_description: NonEmptyStr = Field(max_length=1_024)
    owning_layer: Literal["execution"] = "execution"
    effect_class: Literal["E0_READ_ONLY"] = "E0_READ_ONLY"
    supported_goal_types: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    required_functional_permission_ids: tuple[ContractId, ...] = Field(
        min_length=1,
        max_length=32,
    )
    required_execution_capability_ids: tuple[ContractId, ...] = Field(
        min_length=1,
        max_length=32,
    )
    required_source_capability_ids: tuple[ContractId, ...] = Field(
        default_factory=tuple, max_length=64
    )
    tool_contract_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=32)
    input_schema_ref: VersionedArtifactRefV1
    output_schema_ref: VersionedArtifactRefV1
    plan_template_ref: VersionedArtifactRefV1
    budget_ceiling: SkillBudgetCeilingV1
    created_at: datetime

    @field_validator("skill_id")
    @classmethod
    def _skill_id_is_namespaced(cls, value: str) -> str:
        _validate_skill_id(value)
        return value

    @field_validator("skill_version")
    @classmethod
    def _version_is_exact(cls, value: str) -> str:
        _validate_skill_version(value)
        return value

    @field_validator(
        "supported_goal_types",
        "required_functional_permission_ids",
        "required_execution_capability_ids",
        "required_source_capability_ids",
    )
    @classmethod
    def _ids_are_sorted_and_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("Skill manifest id sets must be sorted and unique")
        return value

    @field_validator("tool_contract_refs")
    @classmethod
    def _tool_refs_are_sorted_and_unique(
        cls,
        value: tuple[VersionedArtifactRefV1, ...],
    ) -> tuple[VersionedArtifactRefV1, ...]:
        keys = tuple((item.artifact_id, item.revision, item.artifact_hash) for item in value)
        if len(keys) != len(set(keys)):
            raise ValueError("Skill manifest tool contract refs must be unique")
        if keys != tuple(sorted(keys)):
            raise ValueError("Skill manifest tool contract refs must be sorted")
        return value

    @field_validator("created_at")
    @classmethod
    def _created_at_is_aware(cls, value: datetime) -> datetime:
        _validate_aware_timestamp(value, field_name="created_at")
        return value


class SkillManifestV1(_SkillManifestPayloadV1):
    """Sealed, versioned manifest for a curated E0 Skill."""

    schema_version: Literal[SKILL_MANIFEST_V1_SCHEMA_VERSION] = SKILL_MANIFEST_V1_SCHEMA_VERSION
    content_hash: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def build(cls, **values: object) -> "SkillManifestV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        _assert_no_forbidden_definition_field(values)
        payload = _SkillManifestPayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "SkillManifestV1":
        payload = _SkillManifestPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Skill manifest content hash mismatch")
        return self

    def to_pin(self) -> SkillPinV1:
        return SkillPinV1(
            skill_id=self.skill_id,
            revision=self.revision,
            skill_version=self.skill_version,
            content_hash=self.content_hash,
        )

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.skill_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


class _SkillManifestPayloadV2(_SkillManifestPayloadV1):
    origin: Literal["external_curated"] = "external_curated"
    reviewed_binding_ref: VersionedArtifactRefV1
    source_package_ref: VersionedArtifactRefV1

    @model_validator(mode="after")
    def _external_refs(self) -> "_SkillManifestPayloadV2":
        if (
            self.reviewed_binding_ref.artifact_schema_version
            != "enterprise-skill-reviewed-binding.v1"
        ):
            raise ValueError("external skill requires a reviewed binding")
        if self.source_package_ref.artifact_schema_version != "enterprise-skill-package.v1":
            raise ValueError("external skill requires a sealed package")
        return self


class SkillManifestV2(_SkillManifestPayloadV2):
    """External source identity is explicit; no V1 literal or hash is changed."""

    schema_version: Literal["enterprise-skill-manifest.v2"] = "enterprise-skill-manifest.v2"
    content_hash: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def build(cls, **values: object) -> "SkillManifestV2":
        payload = _SkillManifestPayloadV2.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _sealed(self) -> "SkillManifestV2":
        payload = _SkillManifestPayloadV2.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Skill manifest content hash mismatch")
        return self

    def to_pin(self) -> SkillPinV1:
        return SkillPinV1(
            skill_id=self.skill_id,
            revision=self.revision,
            skill_version=self.skill_version,
            content_hash=self.content_hash,
        )

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.skill_id,
            revision=self.revision,
            artifact_schema_version=self.schema_version,
            artifact_hash=self.content_hash,
        )


def validate_skill_manifest_payload(
    candidate: SkillManifestV1 | Mapping[str, Any],
) -> SkillManifestV1:
    """Revalidate raw manifest data before it crosses a future publish boundary."""

    raw_payload = (
        candidate.model_dump(mode="json")
        if isinstance(candidate, SkillManifestV1)
        else dict(candidate)
    )
    _assert_no_forbidden_definition_field(raw_payload)
    return SkillManifestV1.model_validate(raw_payload)


def _validate_skill_id(value: str) -> None:
    parts = value.split(".")
    if len(parts) < 2 or any(not part for part in parts):
        raise ValueError(
            "skill_id must use a non-empty namespace, for example knowledge.answer-policy"
        )


def _validate_skill_version(value: str) -> None:
    if value.strip().lower() == "latest":
        raise ValueError("skill_version must be exact and cannot be latest")


def _validate_aware_timestamp(value: datetime, *, field_name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")


def _assert_no_forbidden_definition_field(value: Any) -> None:
    forbidden = _find_forbidden_field(value, _FORBIDDEN_SKILL_DEFINITION_FIELDS)
    if forbidden is not None:
        path, field = forbidden
        raise SkillDefinitionValidationError(
            "FORBIDDEN_SKILL_DEFINITION_FIELD",
            path=path,
            detail=f"Skill manifest cannot carry {field}",
        )


def _find_forbidden_field(
    value: Any,
    forbidden_fields: frozenset[str],
    *,
    path: str = "$",
) -> tuple[str, str] | None:
    if isinstance(value, Mapping):
        for raw_key, child in value.items():
            key = str(raw_key)
            normalized = key.strip().lower().replace("-", "_")
            child_path = f"{path}.{key}"
            if normalized in forbidden_fields:
                return child_path, key
            found = _find_forbidden_field(child, forbidden_fields, path=child_path)
            if found is not None:
                return found
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for index, child in enumerate(value):
            found = _find_forbidden_field(child, forbidden_fields, path=f"{path}[{index}]")
            if found is not None:
                return found
    return None
