"""Deterministic schema inference (TM-1).

Reads a preprocessed `ParsedTable` and proposes a `TableSchemaMappingCandidate`
via the alias dictionary + structural rules. No scoring here (that's scoring.py)
and no LLM — unseen headers are TM-2's optional ranker.

Company source priority (never fabricate — falls through to "unknown"):
  1. a company column in the table          → "column"
  2. a company-like table title             → "table_title"
  3. a known company from document context  → "document_context"
  4. otherwise                              → "unknown"
"""

from __future__ import annotations

import re

from app.domain.ingestion.parsers.base import ParsedTable
from app.domain.table_facts.alias_dict import classify_header
from app.domain.table_facts.models import TableSchemaMappingCandidate
from app.domain.table_facts.normalize import normalize_header

_NUMERIC_RE = re.compile(r"^[\d.,%/\-±~ ]+$")
_TABLE_CAPTION_RE = re.compile(r"(?:数据|参数|性能|指标|对比|对照|一览|汇总|明细|统计)表:?$")


def _classified(headers: list[str]) -> list[tuple[str, str | None]]:
    return [(h, classify_header(normalize_header(h))) for h in headers]


def _first_field(classified: list[tuple[str, str | None]], field: str) -> str | None:
    return next((h for h, f in classified if f == field and h), None)


def is_company_like(text: str) -> bool:
    """Exclude field names and descriptive table captions from title inference."""
    value = normalize_header(text)
    if not value or _NUMERIC_RE.match(value) or len(value) > 20:
        return False
    return not _TABLE_CAPTION_RE.search(value.replace(" ", "")) and classify_header(value) is None


def infer_company_source(
    table: ParsedTable,
) -> tuple[str, str | None, str | None, list[str]]:
    classified = _classified(table.headers)
    reasons: list[str] = []

    company_col = _first_field(classified, "company")
    if company_col and _column_has_values(table, company_col):
        reasons.append(f"company column '{company_col}'")
        return "column", company_col, None, reasons

    for title in table.title_candidates:
        if is_company_like(title):
            reasons.append(f"company-like title '{title}'")
            return "table_title", None, normalize_header(title), reasons

    ctx = table.context
    if ctx and ctx.known_company:
        reasons.append(f"document context company '{ctx.known_company}'")
        return "document_context", None, ctx.known_company, reasons

    reasons.append("no company column / title / context — company unknown")
    return "unknown", None, None, reasons


def infer_product_model_column(table: ParsedTable) -> tuple[str | None, list[str]]:
    classified = _classified(table.headers)
    col = _first_field(classified, "product_model")
    if col:
        return col, [f"model column '{col}'"]
    return None, ["no product_model column matched"]


def infer_specification_columns(table: ParsedTable) -> list[str]:
    classified = _classified(table.headers)
    return [h for h, f in classified if f in {"spec_group", "spec_value"} and h]


def infer_schema(table: ParsedTable) -> TableSchemaMappingCandidate:
    company_source, company_col, company_val, reasons = infer_company_source(table)
    model_col, model_reasons = infer_product_model_column(table)
    spec_cols = infer_specification_columns(table)

    warnings: list[str] = []
    if model_col is None:
        warnings.append("product_model column not found")
    if company_source == "unknown":
        warnings.append("company source unresolved")

    return TableSchemaMappingCandidate(
        company_source=company_source,  # type: ignore[arg-type]
        company_column=company_col,
        company_value=company_val,
        product_model_column=model_col,
        specification_columns=spec_cols,
        warnings=warnings,
        reasons=reasons + model_reasons,
    )


def _column_has_values(table: ParsedTable, header: str) -> bool:
    return any(row.cells.get(header) for row in table.rows)
