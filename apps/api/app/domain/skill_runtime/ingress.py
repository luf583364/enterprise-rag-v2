"""Untrusted source packages are separate from reviewed runtime declarations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from pathlib import PurePosixPath

from pydantic import AwareDatetime, Field, model_validator

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.skill_runtime.manifest import _SkillManifestPayloadV1

SKILL_PACKAGE_SCHEMA = "enterprise-skill-package.v1"
MAX_PACKAGE_FILES = 128
MAX_PACKAGE_BYTES = 10 * 1024 * 1024
MAX_SKILL_MD_BYTES = 256 * 1024


class SkillIngressError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class SkillPackageFileV1(ContractModel):
    path: str = Field(min_length=1, max_length=512)
    size: int = Field(ge=0, le=MAX_PACKAGE_BYTES)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _relative_path(self):
        path = PurePosixPath(self.path)
        if (
            path.is_absolute()
            or path.as_posix() != self.path
            or "\\" in self.path
            or ":" in self.path
            or any(part == ".." for part in path.parts)
        ):
            raise ValueError("package path must be canonical and relative")
        return self


class SkillPackageInspectionV1(ContractModel):
    schema_version: Literal["enterprise-skill-package-inspection.v1"] = (
        "enterprise-skill-package-inspection.v1"
    )
    package_ref: VersionedArtifactRefV1
    source_repository: str | None = None
    source_commit: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")
    name: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=1024)
    license: str | None = None
    compatibility: str | None = Field(default=None, max_length=500)
    metadata: dict[str, str] = Field(default_factory=dict)
    files: tuple[SkillPackageFileV1, ...] = Field(min_length=1, max_length=MAX_PACKAGE_FILES)
    format_status: Literal["compatible"] = "compatible"
    runtime_status: Literal["needs_review", "needs_adapter", "unsupported"]
    reason_codes: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _closed(self) -> "SkillPackageInspectionV1":
        paths = tuple(item.path for item in self.files)
        if paths != tuple(sorted(set(paths))) or "SKILL.md" not in paths:
            raise ValueError("package requires sorted unique files and SKILL.md")
        if len(set(path.casefold() for path in paths)) != len(paths):
            raise ValueError("package contains case-colliding paths")
        if sum(item.size for item in self.files) > MAX_PACKAGE_BYTES:
            raise ValueError("package byte budget exceeded")
        if (
            self.package_ref.artifact_schema_version != SKILL_PACKAGE_SCHEMA
            or self.package_ref.artifact_hash != skill_package_hash(self.files)
        ):
            raise ValueError("package file manifest hash mismatch")
        return self


def skill_package_hash(files: tuple[SkillPackageFileV1, ...]) -> str:
    return canonical_sha256([item.model_dump(mode="json") for item in files])


@dataclass(frozen=True, slots=True)
class InspectedSkillPackage:
    """Sealed bytes used for review; no runtime reads from the source directory."""

    inspection: SkillPackageInspectionV1
    files: tuple[tuple[str, bytes], ...]

    def __post_init__(self) -> None:
        from hashlib import sha256

        expected = self.inspection.files
        actual = tuple(
            SkillPackageFileV1(path=path, size=len(content), sha256=sha256(content).hexdigest())
            for path, content in self.files
        )
        if actual != expected:
            raise SkillIngressError("SKILL_PACKAGE_HASH_MISMATCH")


class _ReviewedBindingPayloadV1(_SkillManifestPayloadV1):
    origin: Literal["external_curated"] = "external_curated"
    source_package_ref: VersionedArtifactRefV1
    adapter_ref: VersionedArtifactRefV1
    supply_chain_review_ref: VersionedArtifactRefV1
    reviewer_id: str = Field(min_length=1, max_length=256)
    reviewed_at: AwareDatetime

    @model_validator(mode="after")
    def _package_schema(self) -> "_ReviewedBindingPayloadV1":
        if self.source_package_ref.artifact_schema_version != SKILL_PACKAGE_SCHEMA:
            raise ValueError("review requires a sealed source package")
        if self.reviewed_at < self.created_at:
            raise ValueError("review timestamp precedes declaration")
        if (
            self.adapter_ref not in self.tool_contract_refs
            or self.adapter_ref.artifact_schema_version != "skill-adapter.v1"
            or self.supply_chain_review_ref.artifact_schema_version != "supply-chain-review.v1"
        ):
            raise ValueError("review requires exact registered adapter and supply-chain artifacts")
        return self


class ReviewedSkillBindingV1(_ReviewedBindingPayloadV1):
    schema_version: Literal["enterprise-skill-reviewed-binding.v1"] = (
        "enterprise-skill-reviewed-binding.v1"
    )
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "ReviewedSkillBindingV1":
        payload = _ReviewedBindingPayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _sealed(self) -> "ReviewedSkillBindingV1":
        payload = _ReviewedBindingPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("reviewed binding hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=f"skill-review:{self.skill_id}",
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


SUPPLY_CHAIN_CHECKS = frozenset(
    {
        "publisher_identity",
        "integrity",
        "dependency_lock",
        "sbom",
        "static_analysis",
        "dependency_audit",
        "license",
        "secrets",
        "egress",
        "isolation",
        "revocation",
        "rollback",
    }
)


class SkillSupplyChainReviewV1(ContractModel):
    schema_version: Literal["supply-chain-review.v1"] = "supply-chain-review.v1"
    status: Literal["approved"] = "approved"
    publisher_id: str = Field(min_length=1, max_length=256)
    source_package_ref: VersionedArtifactRefV1
    adapter_ref: VersionedArtifactRefV1
    reviewer_id: str = Field(min_length=1, max_length=256)
    reviewed_at: AwareDatetime
    checks: dict[str, Literal["passed"]]

    @model_validator(mode="after")
    def _complete(self) -> "SkillSupplyChainReviewV1":
        if set(self.checks) != SUPPLY_CHAIN_CHECKS:
            raise ValueError("supply-chain review checks are incomplete")
        return self
