"""Bounded generated-table projections; these contracts confer no artifact access."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from app.domain.agent_run.attachment_analysis_draft import AttachmentDraftClaimV1
from app.domain.agent_run.attachment_document_proposal import AttachmentRecordSetV1
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr


_NEW_COLUMN_KIND_GUIDANCE = (
    "Exactly one kind per appended column, in new_columns order, not per selected row. "
    "Use source_bound only when every new cell in that column is supported by the source. "
    "If any cell proposes a new action or completion criterion, explicitly choose supplementary "
    "for that column; source wording may be used as a proposed target. "
    "All embedded facts and original cells still require verification. "
    "Do not take the first row's kind. "
)


class GeneratedTableBaseRowV1(ContractModel):
    values: tuple[NonEmptyStr, ...] = Field(min_length=2, max_length=8)
    record_title: NonEmptyStr
    source_refs: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    source_chunk_ids: tuple[ContractId, ...] | None = Field(
        default=None, min_length=1, max_length=256
    )
    statement_kind: Literal["fact", "recommendation"]
    source_type_column: int = Field(ge=0, le=7)
    supplementary_columns: tuple[Annotated[int, Field(strict=True, ge=0, le=7)], ...] = Field(
        default=(), max_length=8
    )


class GeneratedTableBaseV1(ContractModel):
    base_ref: ContractId
    sheet_name: str = Field(min_length=1, max_length=31)
    columns: tuple[NonEmptyStr, ...] = Field(min_length=2, max_length=8)
    rows: tuple[GeneratedTableBaseRowV1, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _closed(self):
        if any(char in self.sheet_name for char in "\\/*?:[]"):
            raise ValueError("generated table sheet name is invalid")
        for row in self.rows:
            AttachmentDraftClaimV1(
                source_refs=row.source_refs,
                source_chunk_ids=row.source_chunk_ids,
                statement_kind=row.statement_kind,
                source_type_column=row.source_type_column,
                record_set=AttachmentRecordSetV1(
                    title=row.record_title,
                    columns=self.columns,
                    rows=(row.values,),
                    supplementary_columns=row.supplementary_columns,
                ),
            )
        return self


class GeneratedTableEditV1(ContractModel):
    base_ref: ContractId
    row_numbers: tuple[Annotated[int, Field(strict=True, ge=1)], ...] = Field(
        min_length=1,
        description="Selected 1-based data rows, excluding the header. Output retains original row order; "
        "the order of these numbers does not request sorting.",
    )
    new_columns: tuple[NonEmptyStr, ...] = Field(
        default=(),
        max_length=6,
        description="Columns to append. Omit or use [] to filter rows without adding columns.",
    )
    new_values: tuple[tuple[NonEmptyStr, ...], ...] = Field(
        default=(),
        description="One array per selected row_numbers entry, in the same order; each array contains "
        "only the new_columns values, never existing cells or row labels. Selecting two rows and "
        'appending one column requires [["new value for first row"],["new value for second row"]]. '
        "For filtering without new columns, omit or use []; one empty array per selected row is also valid.",
    )
    new_column_kinds: tuple[Literal["source_bound", "supplementary"], ...] = Field(
        default=(),
        max_length=6,
        description=_NEW_COLUMN_KIND_GUIDANCE
        + "supplementary marks an explicitly proposed addition; the server prefixes its new cells "
        "with 补充建议： and independently verifies "
        "all facts and proposals. This cannot change existing columns or their source labels. "
        "Omit or use [] to preserve the previous source-bound behavior.",
    )

    @model_validator(mode="after")
    def _rectangular(self):
        if len(set(self.row_numbers)) != len(self.row_numbers):
            raise ValueError("generated table row selection must be unique")
        if len(set(self.new_columns)) != len(self.new_columns):
            raise ValueError("generated table new columns must be unique")
        if (self.new_columns or self.new_values) and (
            len(self.new_values) != len(self.row_numbers)
            or any(len(values) != len(self.new_columns) for values in self.new_values)
        ):
            raise ValueError(
                "generated table additions must match selected rows and columns: "
                f"expected {len(self.row_numbers)} rows with {len(self.new_columns)} new values each; "
                f"received {len(self.new_values)} rows with widths {[len(values) for values in self.new_values]}. "
                "Include only appended values, not original cells or row labels."
            )
        if self.new_column_kinds and len(self.new_column_kinds) != len(self.new_columns):
            raise ValueError(
                "new column kinds must match appended columns: "
                f"expected {len(self.new_columns)} kinds; received {len(self.new_column_kinds)}. "
                + _NEW_COLUMN_KIND_GUIDANCE
            )
        return self
