"""Approved, bounded natural-language preparation; a proposal grants no execution access."""

from typing import Literal

from pydantic import AwareDatetime, Field

from app.domain.query_routing.query_envelope import ContractModel
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.skill_runtime.manifest import SkillPinV1
from app.domain.skill_runtime.office import OfficeSourceV1
from app.domain.skill_runtime.workbook import OfficeWorkbookInputV1, OfficeWorkbookPlanV1


class WorkbookGoalKeyV1(ContractModel):
    source_name: str = Field(min_length=1, max_length=256)
    baseline_column: str = Field(min_length=1, max_length=256)
    source_column: str = Field(min_length=1, max_length=256)


class WorkbookGoalColumnV1(ContractModel):
    source_name: str = Field(min_length=1, max_length=256)
    source_column: str = Field(min_length=1, max_length=256)
    output_column: str = Field(min_length=1, max_length=256)
    baseline_column: str | None = Field(default=None, max_length=256)


class OfficeWorkbookGoalV1(ContractModel):
    schema_version: Literal["office-workbook-goal.v1"] = "office-workbook-goal.v1"
    operation: Literal["concat", "enrich", "reconcile"] | None = None
    baseline_name: str | None = Field(default=None, max_length=256)
    write_mode: Literal["append", "fill_empty", "overwrite"] | None = None
    output_mode: Literal["new_values", "baseline_copy"] | None = None
    keys: tuple[WorkbookGoalKeyV1, ...] = Field(default=(), max_length=128)
    columns: tuple[WorkbookGoalColumnV1, ...] = Field(default=(), max_length=128)
    clarifications: tuple[str, ...] = Field(default=(), max_length=8)


class OfficeWorkbookPreparationV1(ContractModel):
    schema_version: Literal["office-workbook-preparation.v1"] = "office-workbook-preparation.v1"
    pin: SkillPinV1
    publication_revision: int = Field(ge=1)
    kind: Literal["workbook_preparation"] = "workbook_preparation"
    sources: tuple[OfficeSourceV1, ...] = Field(min_length=2, max_length=16)
    selections: tuple[OfficeWorkbookInputV1, ...] = Field(min_length=2, max_length=15)
    goal: OfficeWorkbookGoalV1
    instruction_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    file_names: dict[str, str] = Field(max_length=15)
    elapsed_ms: int = Field(ge=0, lt=240000)
    model_calls_used: int = Field(ge=1, le=16)
    workbook_plan: None = None

    @property
    def content_hash(self) -> str:
        return canonical_sha256(self)


class WorkbookStructureV1(ContractModel):
    source_id: str
    source_version: str
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    selection: OfficeWorkbookInputV1
    columns: tuple[str, ...]


class OfficeWorkbookStructurePayloadV1(ContractModel):
    payload_kind: Literal["office_workbook_structure.v1"] = "office_workbook_structure.v1"
    invocation_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    structures: tuple[WorkbookStructureV1, ...]
    proposed_plan: OfficeWorkbookPlanV1 | None = None
    missing_slots: tuple[str, ...] = ()
    clarifications: tuple[str, ...] = ()


class OfficeWorkbookPreparationAnalysisV1(ContractModel):
    payload: OfficeWorkbookStructurePayloadV1
    verification: Literal["verified_plan_scope_not_execution"] = "verified_plan_scope_not_execution"


class OfficeWorkbookProposalV1(ContractModel):
    schema_version: Literal["office-workbook-plan-proposal.v1"] = "office-workbook-plan-proposal.v1"
    proposal_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    revision: int = Field(default=1, ge=1)
    request_id: str
    trace_id: str
    actor_id: str
    workspace_id: str
    session_id: str
    release_id: str
    runtime_data_profile_id: str
    skill_pin: SkillPinV1
    instruction_sha256: str
    structures: tuple[WorkbookStructureV1, ...]
    plan: OfficeWorkbookPlanV1 | None
    missing_slots: tuple[str, ...]
    clarifications: tuple[str, ...]
    elapsed_ms: int = Field(ge=0)
    model_calls_used: int = Field(ge=1, le=16)
    expires_at: AwareDatetime

    @property
    def content_hash(self) -> str:
        return canonical_sha256(self.model_dump(mode="json", exclude={"proposal_id"}))
