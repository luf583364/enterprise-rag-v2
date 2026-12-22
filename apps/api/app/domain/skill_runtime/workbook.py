"""Legacy workbook request and event contracts; these confer no source access."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, StrictInt, model_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel

WorkbookName = Annotated[str, Field(min_length=1, max_length=256)]


class OfficeWorkbookSummaryV1(ContractModel):
    input_rows: StrictInt = Field(ge=0)
    output_rows: StrictInt = Field(ge=0)
    matched_count: StrictInt = Field(ge=0)
    changed_count: StrictInt = Field(ge=0)
    unresolved_count: StrictInt = Field(ge=0)


class OfficeWorkbookCsvOptionsV1(ContractModel):
    encoding: Literal["utf-8-sig", "utf-8", "gb18030"] = "utf-8-sig"
    delimiter: Literal["comma", "semicolon", "tab"] = "comma"


class OfficeWorkbookInputV1(ContractModel):
    source_id: WorkbookName
    role: Literal["baseline", "source"]
    sheet: WorkbookName
    header_row: StrictInt = Field(ge=1, le=10000)
    first_row: StrictInt = Field(ge=1, le=10000)
    last_row: StrictInt = Field(ge=1, le=10000)
    first_column: StrictInt = Field(ge=1, le=128)
    last_column: StrictInt = Field(ge=1, le=128)
    csv_options: OfficeWorkbookCsvOptionsV1 | None = None

    @model_validator(mode="after")
    def _area(self):
        if not (
            self.header_row < self.first_row <= self.last_row
            and self.first_column <= self.last_column
        ):
            raise ValueError("workbook_selection_invalid")
        return self

    @property
    def selection_sha256(self) -> str:
        return canonical_sha256(self.model_dump(mode="json"))


class OfficeWorkbookKeyV1(ContractModel):
    baseline_column: WorkbookName
    source_id: WorkbookName
    source_column: WorkbookName


class OfficeWorkbookColumnV1(ContractModel):
    source_id: WorkbookName
    source_column: WorkbookName
    output_column: WorkbookName
    baseline_column: WorkbookName | None = None


class OfficeWorkbookPlanV1(ContractModel):
    schema_version: Literal["office-workbook-plan.v1"] = "office-workbook-plan.v1"
    operation: Literal["concat", "enrich", "reconcile"]
    output_mode: Literal["new_values", "baseline_copy"] = "new_values"
    inputs: tuple[OfficeWorkbookInputV1, ...] = Field(min_length=2, max_length=16)
    keys: tuple[OfficeWorkbookKeyV1, ...] = Field(default=(), max_length=128)
    columns: tuple[OfficeWorkbookColumnV1, ...] = Field(default=(), max_length=2048)
    write_mode: Literal["append", "fill_empty", "overwrite"] = "append"
    normalization: Literal["none"] = "none"

    @model_validator(mode="after")
    def _closed_plan(self):
        if self.output_mode == "baseline_copy" and (
            self.operation != "enrich" or self.write_mode == "append"
        ):
            raise ValueError("workbook_copy_requires_existing_column_update")
        ids = {item.source_id for item in self.inputs}
        if len(ids) != len(self.inputs):
            raise ValueError("workbook_source_selection_duplicate")
        if any(item.source_id not in ids for item in (*self.keys, *self.columns)):
            raise ValueError("workbook_mapping_source_unknown")
        if self.operation != "enrich" and self.write_mode != "append":
            raise ValueError("workbook_write_mode_not_applicable")
        if self.operation == "enrich" and len({c.output_column for c in self.columns}) != len(
            self.columns
        ):
            raise ValueError("workbook_enrich_target_ambiguous")
        if self.operation == "concat":
            if self.keys or any(c.baseline_column is not None for c in self.columns):
                raise ValueError("workbook_concat_mapping_invalid")
        else:
            baseline = [i for i in self.inputs if i.role == "baseline"]
            source = [i for i in self.inputs if i.role == "source"]
            if (
                len(baseline) != 1
                or not source
                or not self.keys
                or not self.columns
                or (self.operation == "reconcile" and len(source) != 1)
            ):
                raise ValueError("workbook_binary_plan_invalid")
            source_ids = {s.source_id for s in source}
            if any(x.source_id not in source_ids for x in (*self.keys, *self.columns)):
                raise ValueError("workbook_binary_source_invalid")
            for source_id in source_ids:
                keys = [k for k in self.keys if k.source_id == source_id]
                if (
                    not keys
                    or not any(c.source_id == source_id for c in self.columns)
                    or len({k.baseline_column for k in keys}) != len(keys)
                    or len({k.source_column for k in keys}) != len(keys)
                ):
                    raise ValueError("workbook_key_duplicate_or_missing")
            if any(
                (c.baseline_column is not None) != (self.operation == "reconcile")
                for c in self.columns
            ):
                raise ValueError("workbook_comparison_column_invalid")
        for source_id in ids:
            columns = [c for c in self.columns if c.source_id == source_id]
            if len({c.source_column for c in columns}) != len(columns) or len(
                {c.output_column for c in columns}
            ) != len(columns):
                raise ValueError("workbook_column_mapping_duplicate")
        return self

    @property
    def content_hash(self) -> str:
        return canonical_sha256(self.model_dump(mode="json"))
