"""Managed Skills HTTP requests; exact pins and stored records retain domain names."""

from typing import Literal

from pydantic import AwareDatetime, ConfigDict, Field, computed_field, model_validator
from pydantic.alias_generators import to_camel

from app.domain.skill_runtime.managed import (
    ManagedSkillGrantV1,
    ManagedSkillRunV1,
    ManagedSkillV1,
    ManagedSkillVersionStateV1,
    ManagedSkillVersionV1,
    OfficeSkillKind,
    SkillModelUseScope,
    TrialReviewCheck,
)
from app.domain.skill_runtime.manifest import SkillPinV1
from app.domain.query_routing.query_envelope import AnalysisOutputArtifactRefV2
from app.schemas.console import CamelModel
from app.domain.skill_runtime.workbook import OfficeWorkbookPlanV1, OfficeWorkbookInputV1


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
    model_use_scope: SkillModelUseScope | None = None


class ReviewSkillTrialRequest(SkillPinRequest):
    run_id: str = Field(min_length=1, max_length=64)
    session_id: str = Field(min_length=1, max_length=128)
    expected_state_revision: int = Field(ge=1)
    case_id: str = Field(min_length=1, max_length=128)
    expected_result: str = Field(min_length=1, max_length=2000)
    decision: Literal["accepted", "rejected"]
    checks: tuple[TrialReviewCheck, ...] = Field(default=(), max_length=4)

    @model_validator(mode="after")
    def accepted_checks(self):
        if not self.case_id.strip() or not self.expected_result.strip():
            raise ValueError("case and expected result cannot be blank")
        if self.decision == "accepted" and set(self.checks) != {
            "goal",
            "values",
            "exceptions",
            "readability",
        }:
            raise ValueError("acceptance requires all four explicit checks")
        return self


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
    workbook_plan: OfficeWorkbookPlanV1 | None = None
    workbook_proposal_ref: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    workbook_proposal_revision: int | None = Field(default=None, ge=1)
    requested_analysis_output_ref: AnalysisOutputArtifactRefV2 | None = None
    session_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=16000)
    attachment_refs: tuple[str, ...] = Field(default=(), max_length=16)
    output_formats: tuple[Literal["docx", "xlsx", "pptx", "pdf"], ...] = Field(
        default=("docx",), min_length=1, max_length=4
    )
    idempotency_key: str = Field(min_length=1, max_length=128)


class PrepareWorkbookRequest(SkillPinRequest):
    session_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=16000)
    selections: tuple[OfficeWorkbookInputV1, ...] = Field(min_length=2, max_length=15)
    previous_proposal_ref: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class ManagedSkillVersionRead(CamelModel):
    version: ManagedSkillVersionV1
    state: ManagedSkillVersionStateV1
    acceptance_required: bool = False
    required_acceptance_cases: tuple[str, ...] = ()

    @computed_field
    @property
    def publication_policy(self) -> Literal["instruction_check", "office_trial"]:
        return "instruction_check" if self.version.adapter_kind == "instruction" else "office_trial"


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
    adapter_kind: OfficeSkillKind | Literal["instruction"]
    available: bool
    reason_codes: tuple[str, ...] = ()
    user_invocable: bool = True
    model_invocable: bool = False


class AvailableManagedSkillsRead(CamelModel):
    contract_version: Literal["available-managed-skills.v1"] = "available-managed-skills.v1"
    entries: tuple[AvailableManagedSkillRead, ...]


class ManagedSkillRunsRead(CamelModel):
    entries: tuple[ManagedSkillRunV1, ...]
