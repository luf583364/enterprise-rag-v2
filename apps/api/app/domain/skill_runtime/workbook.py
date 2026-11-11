"""Private workbook plan and inspection contracts; these confer no source access."""

from __future__ import annotations

from datetime import date, datetime, time
from math import isfinite
from typing import Annotated, Literal

from pydantic import Field, StrictBool, StrictFloat, StrictInt, StrictStr, model_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel

WorkbookName = Annotated[str, Field(min_length=1, max_length=256)]
WorkbookHash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
WORKBOOK_ISSUE_SHEET = "异常"
WORKBOOK_ISSUE_COLUMNS = (
    "问题编号",
    "类型",
    "位置",
    "来源",
    "工作表",
    "原行",
    "关联问题",
    "原因",
    "影响",
    "处理建议",
)
WORKBOOK_ISSUE_EXPLANATIONS = {
    "empty_key": ("匹配字段为空", "该记录未参与正常匹配", "补齐明确的匹配字段后重新处理"),
    "invalid_key_type": (
        "匹配字段类型不受支持",
        "无法可靠匹配该记录",
        "确认字段类型，保留原值后明确转换规则",
    ),
    "duplicate_key": (
        "相同匹配键出现多条记录",
        "保留原记录；来源重复时不自动选择或展开",
        "确认重复是否合理；来源重复需明确选择或聚合规则",
    ),
    "unmatched_key": (
        "未找到对应的来源记录",
        "保留基准记录，未填入该来源的补充数据",
        "检查编号和选区，补充来源或确认无需匹配",
    ),
    "source_conflict": (
        "来源中同一匹配键对应多条记录",
        "未用有歧义的来源覆盖基准数据",
        "查看关联重复组，明确选取、聚合或展开规则",
    ),
    "existing_column_preserved": (
        "目标字段已有值或与来源不同",
        "按当前规则保留基准值",
        "核对双方值；如需更新，明确仅补空值或覆盖指定字段",
    ),
    "left_only": (
        "记录仅存在于基准表",
        "对账未找到另一表对应记录",
        "核查选区及匹配键，确认是否遗漏或为合理差异",
    ),
    "right_only": (
        "记录仅存在于另一张表",
        "对账未找到基准表对应记录",
        "核查选区及匹配键，确认是否新增或为合理差异",
    ),
    "key_type_mismatch": (
        "匹配键的类型不同",
        "未将文本编号和数值编号自动视为同一记录",
        "确认编号含义与前导零，明确类型转换后重试",
    ),
    "type_mismatch": (
        "比较字段的数据类型不同",
        "未将类型差异视为数值相等",
        "核查日期、文本、数字及单位，明确转换规则",
    ),
    "value_difference": (
        "匹配记录的指定字段值不同",
        "差异已保留，未自动判定哪一方正确",
        "追溯双方原行，确认正确值及后续更新规则",
    ),
}


def workbook_issue_explanation(code: str) -> tuple[str, str, str]:
    return WORKBOOK_ISSUE_EXPLANATIONS[code]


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


class WorkbookCellV1(ContractModel):
    type: Literal[
        "none", "bool", "int", "float", "str", "date", "datetime", "time", "formula_expression"
    ]
    value: StrictBool | StrictInt | StrictFloat | StrictStr | None
    number_format: str = Field(default="General", max_length=1024)

    @model_validator(mode="before")
    @classmethod
    def _exact_value(cls, data):
        if isinstance(data, dict):
            kind, value = data.get("type"), data.get("value")
            expected = {
                "none": type(None),
                "bool": bool,
                "int": int,
                "float": float,
                "str": str,
                "date": str,
                "datetime": str,
                "time": str,
                "formula_expression": str,
            }.get(kind)
            if expected is None or type(value) is not expected:
                raise ValueError("workbook_cell_type_mismatch")
            if kind == "float" and not isfinite(value):
                raise ValueError("workbook_cell_nonfinite")
            if kind == "formula_expression" and not value.startswith("="):
                raise ValueError("workbook_formula_expression_invalid")
            if kind in {"date", "datetime", "time"}:
                parsed = {"date": date, "datetime": datetime, "time": time}[kind].fromisoformat(
                    value
                )
                if parsed.isoformat() != value:
                    raise ValueError("workbook_cell_date_not_canonical")
        return data

    @classmethod
    def from_value(cls, value: object, number_format: str = "General") -> "WorkbookCellV1":
        kind = {
            type(None): "none",
            bool: "bool",
            int: "int",
            float: "float",
            str: "str",
            date: "date",
            datetime: "datetime",
            time: "time",
        }.get(type(value))
        if kind is None:
            raise ValueError("workbook_cell_unsupported")
        return cls(
            type=kind,
            value=value.isoformat() if kind in {"date", "datetime", "time"} else value,
            number_format=number_format,
        )

    def python_value(self):
        if self.type == "formula_expression":
            raise ValueError("workbook_formula_has_no_verified_value")
        if self.type in {"date", "datetime", "time"}:
            return {"date": date, "datetime": datetime, "time": time}[self.type].fromisoformat(
                self.value
            )
        return self.value


class WorkbookRowV1(ContractModel):
    row_number: StrictInt = Field(ge=1, le=10001)
    cells: tuple[WorkbookCellV1, ...] = Field(max_length=128)
    physical_row_number: StrictInt | None = Field(default=None, ge=1)


class WorkbookTableV1(ContractModel):
    sheet: WorkbookName
    columns: tuple[WorkbookName, ...] = Field(min_length=1, max_length=128)
    first_column: StrictInt = Field(default=1, ge=1, le=128)
    rows: tuple[WorkbookRowV1, ...] = Field(max_length=10000)

    @model_validator(mode="after")
    def _rectangle(self):
        if (
            len(set(self.columns)) != len(self.columns)
            or any(len(r.cells) != len(self.columns) for r in self.rows)
            or len({r.row_number for r in self.rows}) != len(self.rows)
            or len(self.rows) * len(self.columns) > 100000
        ):
            raise ValueError("workbook_table_shape_invalid")
        return self


class WorkbookProjectionV1(ContractModel):
    source_id: WorkbookName
    source_ref: WorkbookName
    source_version: WorkbookName
    content_sha256: WorkbookHash
    selection_sha256: WorkbookHash
    table: WorkbookTableV1

    @property
    def projection_sha256(self) -> str:
        return canonical_sha256(self.model_dump(mode="json"))


def require_preservation_only_formulas(plan, source_id, table):
    """One scope rule for Execution and independent Analysis; never a calculation input."""
    formula_columns = {
        name
        for row in table.rows
        for name, cell in zip(table.columns, row.cells, strict=True)
        if cell.type == "formula_expression"
    }
    if not formula_columns:
        return
    baseline = next((item for item in plan.inputs if item.role == "baseline"), None)
    if plan.output_mode != "baseline_copy" or baseline is None or baseline.source_id != source_id:
        raise ValueError("workbook_formula_preservation_scope_invalid")
    value_columns = {key.baseline_column for key in plan.keys} | {
        column.output_column for column in plan.columns
    }
    if formula_columns & value_columns:
        raise ValueError("workbook_formula_operation_requires_verified_values")


class OfficeWorkbookInputBindingV1(ContractModel):
    source_id: WorkbookName
    source_ref: WorkbookName
    source_version: WorkbookName
    content_sha256: WorkbookHash
    selection_sha256: WorkbookHash
    projection_sha256: WorkbookHash


class OfficeWorkbookBindingV1(ContractModel):
    plan_sha256: WorkbookHash
    inputs: tuple[OfficeWorkbookInputBindingV1, ...] = Field(min_length=2, max_length=16)


class WorkbookRowRefV1(ContractModel):
    source_id: WorkbookName
    sheet: WorkbookName
    row_number: StrictInt = Field(ge=1, le=10000)


class WorkbookMatchV1(ContractModel):
    baseline: WorkbookRowRefV1
    source: WorkbookRowRefV1


class WorkbookChangeV1(ContractModel):
    baseline: WorkbookRowRefV1
    source: WorkbookRowRefV1
    target_column: WorkbookName
    source_column: WorkbookName
    old_value: WorkbookCellV1
    new_value: WorkbookCellV1


class WorkbookIssueV1(ContractModel):
    issue_id: WorkbookName
    code: Literal[
        "empty_key",
        "invalid_key_type",
        "duplicate_key",
        "unmatched_key",
        "source_conflict",
        "existing_column_preserved",
        "left_only",
        "right_only",
        "key_type_mismatch",
        "type_mismatch",
        "value_difference",
    ]
    side: Literal["base", "source", "left", "right", "both"]
    rows: tuple[WorkbookRowRefV1, ...] = Field(min_length=1, max_length=10000)
    fields: tuple[WorkbookName, ...] = Field(default=(), max_length=128)
    related_issue_id: WorkbookName | None = None


class OfficeWorkbookInspectionV1(ContractModel):
    inspection_version: Literal["office-workbook-inspection.v1"] = "office-workbook-inspection.v1"
    output_sha256: WorkbookHash
    expected_tables: tuple[WorkbookTableV1, ...] = Field(min_length=1, max_length=32)
    tables: tuple[WorkbookTableV1, ...] = Field(min_length=1, max_length=32)
    matches: tuple[WorkbookMatchV1, ...] = Field(default=(), max_length=160000)
    changes: tuple[WorkbookChangeV1, ...] = Field(default=(), max_length=100000)
    issues: tuple[WorkbookIssueV1, ...] = Field(default=(), max_length=100000)
    input_rows: StrictInt = Field(ge=0, le=160000)
    output_rows: StrictInt = Field(ge=0, le=10000)
    unmodified_region_checks: tuple[WorkbookTableV1, ...] = ()
