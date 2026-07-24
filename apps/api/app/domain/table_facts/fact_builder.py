"""Build row-level TableFacts from a preprocessed table + a decided mapping
(TM-1, replaces the old indexer.index_table).

Pure. Applies the candidate deterministically: company per the declared source
(per-row for a column, constant otherwise — never guessed), product_model from
the model column, specification as a per-column dict (queryable, not a blob).
The caller (MappingResolutionService) decides whether to call this at all — it
only does so for auto_accept or an approved mapping, so low-confidence tables
never become facts.
"""

from __future__ import annotations

from app.domain.ingestion.parsers.base import ParsedTable, ParsedTableRow
from app.domain.table_facts.models import (
    TableFact,
    TableInferenceResult,
    TableSchemaMappingCandidate,
)
from app.domain.table_facts.normalize import split_header_name_and_unit


def build_table_facts(
    table: ParsedTable,
    result: TableInferenceResult,
    *,
    kb_id: str,
    file_id: str,
) -> list[TableFact]:
    candidate = result.candidate
    if candidate is None:
        return []

    sheet = table.context.sheet_name if table.context else None
    facts: list[TableFact] = []
    for row in table.rows:
        company = _resolve_company(candidate, row)
        spec = _specification(candidate, row)
        facts.append(
            TableFact(
                fact_id=f"{file_id}:{table.table_id}:{row.row_id}",
                kb_id=kb_id,
                file_id=file_id,
                table_id=table.table_id,
                page=row.page if row.page is not None else table.page,
                sheet_name=sheet,
                row_id=row.row_id,
                company=company,
                company_source=candidate.company_source,
                product_model=_cell(row, candidate.product_model_column),
                specification=spec,
                normalized_specification=_normalize_spec(spec),
                row_text="; ".join(f"{k}={v}" for k, v in row.cells.items()),
                source_span=row.source_span,
                confidence=candidate.overall_confidence,
                mapping_id=result.approved_mapping_id,
            )
        )
    return facts


def _resolve_company(candidate: TableSchemaMappingCandidate, row: ParsedTableRow) -> str | None:
    if candidate.company_source == "column":
        return _cell(row, candidate.company_column)
    if candidate.company_source in {"table_title", "document_context"}:
        return candidate.company_value
    return None


def _specification(candidate: TableSchemaMappingCandidate, row: ParsedTableRow) -> dict[str, str]:
    spec: dict[str, str] = {}
    for col in candidate.specification_columns:
        value = _cell(row, col)
        if value:
            spec[col] = value
    return spec


def _normalize_spec(spec: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, value in spec.items():
        base, unit = split_header_name_and_unit(name)
        out[base] = f"{value} {unit}".strip() if unit else value
    return out


def _cell(row: ParsedTableRow, column: str | None) -> str | None:
    if not column:
        return None
    value = row.cells.get(column)
    return value.strip() if isinstance(value, str) and value.strip() else None
