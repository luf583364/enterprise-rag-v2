"""Turn a ParsedTable into row-level TableFacts via a *declared* mapping
(P2 dispatch item 4, the D5 fix).

The indexer is generic over `TableSchemaMapping`: it applies whatever the
mapping declares and resolves `company` from the declared source only. When a
field's source column is absent it records `None` — it never falls back to
another column or fabricates a value (fix-the-pattern-not-the-instance). The
hard problem of *choosing* the right mapping for an unfamiliar table shape is
deliberately out of scope here: that's the human/fixture seam (dispatch item 1
/ item 6)."""

from __future__ import annotations

from app.domain.ingestion.parsers.base import ParsedTable, ParsedTableRow
from app.domain.table_facts.models import TableFact, TableSchemaMapping


def _cell(row: ParsedTableRow, column: str | None) -> str | None:
    if not column:
        return None
    value = row.cells.get(column)
    return value.strip() if isinstance(value, str) and value.strip() else None


def _resolve_company(
    mapping: TableSchemaMapping, row: ParsedTableRow, doc_company: str | None
) -> str | None:
    if mapping.company_source == "column":
        return _cell(row, mapping.company_column)
    # constant: prefer an explicit per-document value, else the mapping default.
    return doc_company or mapping.company_constant


def index_table(
    table: ParsedTable,
    mapping: TableSchemaMapping,
    *,
    kb_id: str,
    file_id: str,
    doc_company: str | None = None,
) -> list[TableFact]:
    facts: list[TableFact] = []
    for row in table.rows:
        spec_parts = [_cell(row, col) for col in mapping.specification_columns if _cell(row, col)]
        facts.append(
            TableFact(
                fact_id=f"{file_id}:{table.table_id}:{row.row_id}",
                kb_id=kb_id,
                file_id=file_id,
                table_id=table.table_id,
                page=table.page,
                row_id=row.row_id,
                company=_resolve_company(mapping, row, doc_company),
                product_model=_cell(row, mapping.product_model_column),
                specification=" / ".join(spec_parts) or None,
                row_text="; ".join(f"{k}={v}" for k, v in row.cells.items()),
                source_span=row.source_span,
            )
        )
    return facts
