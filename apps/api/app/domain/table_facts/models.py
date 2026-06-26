"""Table Fact Index data model (P2 dispatch item 4, the D5 fix).

A `TableFact` is one *row-level* structured fact carrying its own provenance, so
a citation can point at exactly that row instead of a whole page (TF06). The
field list is fixed by the plan and pending human confirmation against real
business tables (dispatch item 1):
  kb_id / file_id / table_id / page / row_id / company / product_model /
  specification / row_text / source_span.

`TableSchemaMapping` is the anti-D5 mechanism: it declares *as data* where each
fact field comes from (which column, or a document-level constant for company).
The indexer applies a declared mapping deterministically and never guesses a
column — guessing is exactly what contaminated companies in V1."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

TABLE_FACT_SCHEMA_VERSION = 1


class TableFact(BaseModel):
    fact_id: str
    kb_id: str
    file_id: str
    table_id: str
    page: int | None = None
    row_id: str
    company: str | None = None
    product_model: str | None = None
    specification: str | None = None
    row_text: str = ""
    source_span: str | None = None
    schema_version: int = TABLE_FACT_SCHEMA_VERSION


class TableSchemaMapping(BaseModel):
    """Declares how a parsed table's columns map onto fact fields. Confirmed per
    table shape by a human / learned from fixtures — never inferred at runtime.

    `company_source`:
      - "column"   → company is read from `company_column`
      - "constant" → company is the document subject, taken from
                     `company_constant` (or the per-document value passed to the
                     indexer) — for tables that list one company's products only
    """

    company_source: Literal["column", "constant"] = "constant"
    company_column: str | None = None
    company_constant: str | None = None
    product_model_column: str | None = None
    specification_columns: list[str] = Field(default_factory=list)
