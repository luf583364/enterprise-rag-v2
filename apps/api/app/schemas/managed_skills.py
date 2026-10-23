"""Managed Skills HTTP requests; exact pins and stored records retain domain names."""

from typing import Literal

from pydantic import AwareDatetime, ConfigDict, Field
from pydantic.alias_generators import to_camel

from app.domain.skill_runtime.managed import (
    ManagedSkillGrantV1,
    ManagedSkillRunV1,
    ManagedSkillV1,
    ManagedSkillVersionStateV1,
    ManagedSkillVersionV1,
    OfficeSkillKind,
)
from app.domain.skill_runtime.manifest import SkillPinV1
from app.domain.query_routing.query_envelope import AnalysisOutputArtifactRefV2
from app.schemas.console import CamelModel


class ManagedSkillRequest(CamelModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class RegisterOfficialSkillRequest(ManagedSkillRequest):
    kind: OfficeSkillKind


class ImportGithubSkillRequest(ManagedSkillRequest):
    repository: str = Field(min_length=3, max_length=256)
    ref: str = Field(min_length=1, max_length=200)
    directory: str = Field(min_length=1, max_length=512)


class SkillPinRequest(ManagedSkillRequest):
    skill_pin: SkillPinV1


class BindSkillAdapterRequest(SkillPinRequest):
    kind: OfficeSkillKind


class CheckSkillRequest(SkillPinRequest):
    expected_revision: int = Field(ge=1)


class PublishSkillRequest(SkillPinRequest):
    expected_revision: int = Field(ge=1)
    expected_state_revision: int = Field(ge=1)


class SkillRevisionRequest(ManagedSkillRequest):
    expected_revision: int = Field(ge=1)


class SkillGrantInput(ManagedSkillRequest):
    subject_type: Literal["USER", "ROLE", "DEPARTMENT"]
    subject_id: str = Field(min_length=1, max_length=256)
    active: bool = True
    valid_from: AwareDatetime | None = None
    valid_until: AwareDatetime | None = None


class ReplaceSkillGrantsRequest(SkillRevisionRequest):
    subjects: tuple[SkillGrantInput, ...] = Field(default=(), max_length=256)


class SkillTrialRequest(SkillPinRequest):
    requested_analysis_output_ref: AnalysisOutputArtifactRefV2 | None = None
    session_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=16000)
    attachment_refs: tuple[str, ...] = Field(default=(), max_length=16)
    output_formats: tuple[Literal["docx", "xlsx", "pptx", "pdf"], ...] = Field(
        default=("docx",), min_length=1, max_length=4
    )
    idempotency_key: str = Field(min_length=1, max_length=128)


class ManagedSkillVersionRead(CamelModel):
    version: ManagedSkillVersionV1
    state: ManagedSkillVersionStateV1


class ManagedSkillRead(CamelModel):
    skill: ManagedSkillV1
    versions: tuple[ManagedSkillVersionRead, ...]
    grants: tuple[ManagedSkillGrantV1, ...]


class ManagedSkillsRead(CamelModel):
    contract_version: Literal["managed-skills.v1"] = "managed-skills.v1"
    entries: tuple[ManagedSkillRead, ...]


class AvailableManagedSkillRead(CamelModel):
    skill_pin: SkillPinV1
    display_name: str
    safe_description: str
    adapter_kind: OfficeSkillKind
    available: bool
    reason_codes: tuple[str, ...] = ()


class AvailableManagedSkillsRead(CamelModel):
    contract_version: Literal["available-managed-skills.v1"] = "available-managed-skills.v1"
    entries: tuple[AvailableManagedSkillRead, ...]


class ManagedSkillRunsRead(CamelModel):
    entries: tuple[ManagedSkillRunV1, ...]
