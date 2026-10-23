"""Managed catalog records; publication and grants never confer input access."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.skill_runtime.ingress import SkillPackageInspectionV1
from app.domain.skill_runtime.manifest import SkillPinV1
from app.domain.skill_runtime.office import OfficeSkillKind

SkillAdapterKind = OfficeSkillKind | Literal["unadapted"]
SkillRunStatus = Literal[
    "queued", "running", "verifying", "succeeded", "failed", "cancelling", "cancelled", "timed_out"
]
TERMINAL_SKILL_RUN_STATUSES = frozenset({"succeeded", "failed", "cancelled", "timed_out"})
SKILL_RUN_TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"running", "cancelling", "failed", "timed_out"}),
    "running": frozenset({"verifying", "cancelling", "failed", "timed_out"}),
    "verifying": frozenset({"succeeded", "cancelling", "failed", "timed_out"}),
    "cancelling": frozenset({"cancelled", "failed", "timed_out"}),
}
DSH_SDK_VERSION = "0.2.1rc2"


class ManagedSkillError(ValueError):
    def __init__(self, code: str, *, status_code: int = 400) -> None:
        self.code = code
        self.status_code = status_code
        super().__init__(code)


class ManagedSkillV1(ContractModel):
    skill_id: str
    active_revision: int | None = Field(default=None, ge=1)
    enabled: bool = False
    revision: int = Field(default=1, ge=1)
    updated_at: AwareDatetime


class ManagedSkillVersionV1(ContractModel):
    schema_version: Literal["managed-skill-version.v1"] = "managed-skill-version.v1"
    skill_pin: SkillPinV1
    display_name: str = Field(min_length=1, max_length=128)
    description: str = Field(min_length=1, max_length=1024)
    adapter_kind: SkillAdapterKind = "unadapted"
    origin: Literal["dsh_official", "github", "zip"]
    inspection: SkillPackageInspectionV1
    source_directory: str | None = Field(default=None, max_length=512)
    sdk_version: str | None = None
    runtime_version: str | None = None
    resource_hashes: dict[str, str] = Field(default_factory=dict, max_length=256)
    created_by: str = Field(min_length=1, max_length=256)
    created_at: AwareDatetime

    @classmethod
    def build(cls, *, skill_id: str, revision: int, skill_version: str, **values: object):
        pin = SkillPinV1(
            skill_id=skill_id, revision=revision, skill_version=skill_version, content_hash="0" * 64
        )
        candidate = cls.model_construct(skill_pin=pin, **values)
        payload = candidate.model_dump(mode="json", exclude={"schema_version", "skill_pin"})
        digest = canonical_sha256(
            {**payload, "skill_id": skill_id, "revision": revision, "skill_version": skill_version}
        )
        return cls(**values, skill_pin=pin.model_copy(update={"content_hash": digest}))

    @model_validator(mode="after")
    def _sealed(self):
        payload = self.model_dump(mode="json", exclude={"schema_version", "skill_pin"})
        pin = self.skill_pin
        expected = canonical_sha256(
            {
                **payload,
                "skill_id": pin.skill_id,
                "revision": pin.revision,
                "skill_version": pin.skill_version,
            }
        )
        if pin.content_hash != expected:
            raise ValueError("managed skill content hash mismatch")
        for name, digest in self.resource_hashes.items():
            if (
                not name
                or len(name) > 512
                or len(digest) != 64
                or any(c not in "0123456789abcdef" for c in digest)
            ):
                raise ValueError("resource hash must be an exact SHA256")
        if self.adapter_kind != "unadapted" and (
            self.sdk_version != DSH_SDK_VERSION or self.runtime_version != DSH_SDK_VERSION
        ):
            raise ValueError("office adapters require the pinned SDK and runtime")
        return self

    @property
    def package_ref(self) -> VersionedArtifactRefV1:
        return self.inspection.package_ref


class ManagedSkillVersionStateV1(ContractModel):
    skill_id: str
    version_revision: int = Field(ge=1)
    status: Literal["draft", "published", "disabled"] = "draft"
    compatibility: Literal["unchecked", "ready", "needs_adapter", "unavailable", "unsupported"] = (
        "unchecked"
    )
    reason_codes: tuple[str, ...] = ()
    trial_run_id: str | None = None
    revision: int = Field(default=1, ge=1)
    updated_at: AwareDatetime


class ManagedSkillGrantV1(ContractModel):
    grant_id: str = Field(min_length=1, max_length=64)
    subject_type: Literal["USER", "ROLE", "DEPARTMENT"]
    subject_id: str = Field(min_length=1, max_length=256)
    active: bool = True
    valid_from: AwareDatetime | None = None
    valid_until: AwareDatetime | None = None
    created_by: str
    created_at: AwareDatetime

    @model_validator(mode="after")
    def _period(self):
        if self.valid_from and self.valid_until and self.valid_until <= self.valid_from:
            raise ValueError("grant validity interval must be positive")
        return self

    def applies(
        self,
        *,
        actor_id: str,
        role_keys: frozenset[str],
        department_ids: frozenset[str],
        now: datetime,
    ) -> bool:
        if (
            not self.active
            or (self.valid_from and now < self.valid_from)
            or (self.valid_until and now >= self.valid_until)
        ):
            return False
        subjects = {"USER": frozenset({actor_id}), "ROLE": role_keys, "DEPARTMENT": department_ids}
        return self.subject_id in subjects[self.subject_type]


class ManagedSkillArtifactV1(ContractModel):
    artifact_id: str = Field(min_length=1, max_length=256)
    filename: str = Field(min_length=1, max_length=256)
    media_type: str = Field(min_length=1, max_length=128)
    size_bytes: int = Field(ge=1, le=50 * 1024 * 1024)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    verified_content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def _safe_name(self):
        if any(c in self.filename for c in ("/", "\\", ":", "\0", "\r", "\n")) or self.filename in {
            ".",
            "..",
        }:
            raise ValueError("artifact filename cannot contain a path")
        return self


class ManagedSkillRunEventV1(ContractModel):
    status: SkillRunStatus
    occurred_at: AwareDatetime
    error_code: str | None = Field(default=None, max_length=128)


class ManagedSkillRunV1(ContractModel):
    schema_version: Literal["managed-skill-run.v1"] = "managed-skill-run.v1"
    run_id: str = Field(min_length=1, max_length=64)
    actor_id: str = Field(min_length=1, max_length=256)
    workspace_id: str = Field(min_length=1, max_length=256)
    session_id: str = Field(min_length=1, max_length=128)
    skill_pin: SkillPinV1
    idempotency_key: str = Field(min_length=1, max_length=128)
    payload_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    mode: Literal["trial", "employee"] = "employee"
    status: SkillRunStatus = "queued"
    attempt: int = Field(default=1, ge=1)
    trace_id: str = Field(min_length=1, max_length=128)
    input_ref: str = Field(min_length=1, max_length=256)
    artifacts: tuple[ManagedSkillArtifactV1, ...] = Field(default=(), max_length=16)
    error_code: str | None = Field(default=None, max_length=128)
    events: tuple[ManagedSkillRunEventV1, ...] = Field(default=(), max_length=16)
    revision: int = Field(default=1, ge=1)
    created_at: AwareDatetime
    updated_at: AwareDatetime

    @model_validator(mode="after")
    def _artifacts_are_verified(self):
        if self.status == "succeeded" and (not self.artifacts or self.error_code):
            raise ValueError("successful run requires verified artifacts and no error")
        if self.status != "succeeded" and self.artifacts:
            raise ValueError("only successful runs expose artifacts")
        if len({item.artifact_id for item in self.artifacts}) != len(self.artifacts):
            raise ValueError("duplicate artifact ids")
        return self
