"""Owner-reviewed copy.v1 internal checks; no client-supplied authorization."""

from datetime import datetime
from typing import Literal

from pydantic import Field, StrictInt, model_validator

from app.domain.query_routing.query_envelope import ContractModel
from app.domain.skill_runtime.workbook import WorkbookCellV1, WorkbookHash, WorkbookName


class CopyCoordinateV1(ContractModel):
    sheet: WorkbookName
    row: StrictInt = Field(ge=1, le=10000)
    column: StrictInt = Field(ge=1, le=128)

    @property
    def key(self):
        return self.sheet, self.row, self.column


class CopyWriteV1(CopyCoordinateV1):
    before: WorkbookCellV1
    after: WorkbookCellV1
    source_ref: WorkbookName


class CopyRequirementV1(ContractModel):
    schema_version: Literal["office-copy-requirement.v1"] = "office-copy-requirement.v1"
    invocation_sha256: WorkbookHash
    plan_sha256: WorkbookHash
    source_ref: WorkbookName
    original_sha256: WorkbookHash
    selected_candidate_sha256: WorkbookHash
    writes: tuple[CopyWriteV1, ...] = Field(default=(), max_length=100000)

    @property
    def change_set_sha256(self):
        from app.domain.query_routing.hashing import canonical_sha256

        return canonical_sha256([w.model_dump(mode="json") for w in self.writes])


class CopyDeliveryBindingV1(ContractModel):
    schema_version: Literal["office-copy-delivery-binding.v1"] = "office-copy-delivery-binding.v1"
    actor_id: WorkbookName
    workspace_id: WorkbookName
    source_ref: WorkbookName
    source_version: WorkbookName
    original_sha256: WorkbookHash
    plan_sha256: WorkbookHash
    scope_grant_hash: WorkbookHash
    permission: Literal["entire_original_file"] = "entire_original_file"
    checked_at: datetime
    expires_at: datetime

    @model_validator(mode="after")
    def _time_bound(self):
        if (
            self.checked_at.tzinfo is None
            or self.expires_at.tzinfo is None
            or self.expires_at <= self.checked_at
        ):
            raise ValueError("copy_permission_time_invalid")
        return self


class CopyCacheChangeV1(CopyCoordinateV1):
    part: WorkbookName
    reason: Literal["dependent_values_changed"] = "dependent_values_changed"
    before_xml: str | None = Field(default=None, max_length=1000)
    after_xml: None = None
    action: Literal["clear"] = "clear"


class CopyRegionV1(ContractModel):
    sheet: WorkbookName
    first_row: StrictInt = Field(ge=1, le=10000)
    last_row: StrictInt = Field(ge=1, le=10000)
    first_column: StrictInt = Field(ge=1, le=128)
    last_column: StrictInt = Field(ge=1, le=128)
    excluded_writes: tuple[CopyCoordinateV1, ...] = Field(default=(), max_length=100000)
    materialized_cell_count: StrictInt = Field(ge=0, le=100000)
    unchanged_values_sha256: WorkbookHash
    unchanged_types_sha256: WorkbookHash
    unchanged_formulas_sha256: WorkbookHash
    unchanged_styles_sha256: WorkbookHash

    @model_validator(mode="after")
    def _bounds(self):
        if self.first_row > self.last_row or self.first_column > self.last_column:
            raise ValueError("copy_region_invalid")
        for c in self.excluded_writes:
            if (
                c.sheet != self.sheet
                or not self.first_row <= c.row <= self.last_row
                or not self.first_column <= c.column <= self.last_column
            ):
                raise ValueError("copy_exclusion_outside_region")
        return self


class CopyPackagePartV1(ContractModel):
    name: WorkbookName
    before_sha256: WorkbookHash
    after_sha256: WorkbookHash
    business_writes: tuple[CopyCoordinateV1, ...] = ()
    cache_clears: tuple[CopyCoordinateV1, ...] = ()
    unchanged_structure_sha256: WorkbookHash


class CopyCheckV1(ContractModel):
    schema_version: Literal["office-copy-check.v1"] = "office-copy-check.v1"
    profile: Literal["basic_xlsx.v1"] = "basic_xlsx.v1"
    format: Literal["xlsx"] = "xlsx"
    original_sha256: WorkbookHash
    candidate_sha256: WorkbookHash
    plan_sha256: WorkbookHash
    change_set_sha256: WorkbookHash
    status: Literal["checked", "no_changes"]
    writes: tuple[CopyWriteV1, ...] = Field(default=(), max_length=100000)
    cache_changes: tuple[CopyCacheChangeV1, ...] = Field(default=(), max_length=100000)
    regions: tuple[CopyRegionV1, ...] = Field(min_length=1, max_length=32)
    package_parts: tuple[CopyPackagePartV1, ...] = Field(min_length=1, max_length=10000)
    formula_count: StrictInt = Field(ge=0, le=100000)
    cache_result_state: Literal["not_applicable", "invalidated", "preserved_unaffected"]
    recalculated: Literal[False] = False

    @model_validator(mode="after")
    def _coverage(self):
        writes = [c.key for c in self.writes]
        excluded = [c.key for r in self.regions for c in r.excluded_writes]
        part_writes = [c.key for p in self.package_parts for c in p.business_writes]
        clears = [c.key for c in self.cache_changes]
        part_clears = [c.key for p in self.package_parts for c in p.cache_clears]
        if any(len(v) != len(set(v)) for v in (writes, excluded, part_writes, clears, part_clears)):
            raise ValueError("copy_duplicate_coverage")
        if (
            set(writes) != set(excluded)
            or set(writes) != set(part_writes)
            or set(clears) != set(part_clears)
        ):
            raise ValueError("copy_coverage_mismatch")
        if self.status == "no_changes" and (
            self.writes or self.cache_changes or self.original_sha256 != self.candidate_sha256
        ):
            raise ValueError("copy_no_changes_mismatch")
        for i, region in enumerate(self.regions):
            for previous in self.regions[:i]:
                if region.sheet == previous.sheet and not (
                    region.last_row < previous.first_row
                    or previous.last_row < region.first_row
                    or region.last_column < previous.first_column
                    or previous.last_column < region.first_column
                ):
                    raise ValueError("copy_regions_overlap")
        return self
