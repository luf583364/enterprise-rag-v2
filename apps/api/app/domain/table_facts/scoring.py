"""Confidence scoring + decision (TM-1).

Turns a `TableSchemaMappingCandidate` into a `TableInferenceResult` with a
weighted score and an explicit decision. Hard failures override the score: a
table with no model column can never become a high-confidence product fact (the
core D5 rule). Thresholds are starting values to calibrate on the gold set.
"""

from __future__ import annotations

from app.domain.ingestion.parsers.base import ParsedTable
from app.domain.table_facts.models import TableInferenceResult, TableSchemaMappingCandidate
from app.domain.table_facts.normalize import normalize_header

AUTO_ACCEPT_THRESHOLD = 0.85
NEEDS_REVIEW_THRESHOLD = 0.60

_WEIGHTS = {
    "header_match": 0.25,
    "company_source": 0.20,
    "model_column": 0.20,
    "row_consistency": 0.20,
    "merge_resolution": 0.10,
    "ocr_quality": 0.05,
}
_COMPANY_SOURCE_SCORE = {
    "column": 1.0,
    "table_title": 0.8,
    "document_context": 0.7,
    "unknown": 0.0,
}


def score_table(table: ParsedTable, candidate: TableSchemaMappingCandidate) -> TableInferenceResult:
    from app.domain.table_facts.alias_dict import classify_header

    n_headers = len([h for h in table.headers if h]) or 1
    matched = sum(1 for h in table.headers if h and classify_header(normalize_header(h)))

    s_header = matched / n_headers
    s_company = _COMPANY_SOURCE_SCORE.get(candidate.company_source, 0.0)
    s_model = 1.0 if candidate.product_model_column else 0.0
    s_rows = _row_consistency(table, candidate)
    s_merge = _merge_resolution(table, candidate)
    s_ocr = _ocr_quality(table)

    overall = (
        _WEIGHTS["header_match"] * s_header
        + _WEIGHTS["company_source"] * s_company
        + _WEIGHTS["model_column"] * s_model
        + _WEIGHTS["row_consistency"] * s_rows
        + _WEIGHTS["merge_resolution"] * s_merge
        + _WEIGHTS["ocr_quality"] * s_ocr
    )

    hard_failures = _hard_failures(candidate)
    scored = candidate.model_copy(
        update={
            "score_header_match": round(s_header, 4),
            "score_company_source": round(s_company, 4),
            "score_model_column": round(s_model, 4),
            "score_row_consistency": round(s_rows, 4),
            "score_merge_resolution": round(s_merge, 4),
            "score_ocr_quality": round(s_ocr, 4),
            "overall_confidence": round(overall, 4),
        }
    )

    decision = _decide(overall, candidate.company_source, hard_failures)
    return TableInferenceResult(
        table_id=table.table_id,
        decision=decision,
        candidate=scored,
        hard_failures=hard_failures,
        normalized_headers=[normalize_header(h) for h in table.headers],
        inferred_title=table.title_candidates[0] if table.title_candidates else None,
        inferred_company=candidate.company_value,
    )


def _hard_failures(candidate: TableSchemaMappingCandidate) -> list[str]:
    failures: list[str] = []
    if not candidate.product_model_column:
        failures.append("no_model_column")
    if (
        candidate.product_model_column
        and candidate.product_model_column in candidate.specification_columns
    ):
        failures.append("model_column_also_spec")
    return failures


def _decide(overall: float, company_source: str, hard_failures: list[str]) -> str:
    if "no_model_column" in hard_failures or "model_column_also_spec" in hard_failures:
        return "fallback_text"
    if overall >= AUTO_ACCEPT_THRESHOLD and company_source != "unknown":
        return "auto_accept"
    if overall >= NEEDS_REVIEW_THRESHOLD:
        return "needs_review"
    return "fallback_text"


def _row_consistency(table: ParsedTable, candidate: TableSchemaMappingCandidate) -> float:
    if not table.rows:
        return 0.0
    col = candidate.product_model_column
    if col:
        filled = sum(1 for r in table.rows if r.cells.get(col))
        return filled / len(table.rows)
    non_blank = sum(1 for r in table.rows if any(v for v in r.cells.values()))
    return non_blank / len(table.rows)


def _merge_resolution(table: ParsedTable, candidate: TableSchemaMappingCandidate) -> float:
    if not table.merged_ranges:
        return 1.0
    col = candidate.product_model_column
    if not col or not table.rows:
        return 1.0
    filled = sum(1 for r in table.rows if r.cells.get(col))
    return filled / len(table.rows)


def _ocr_quality(table: ParsedTable) -> float:
    total = 0
    garbled = 0
    for row in table.rows:
        for value in row.cells.values():
            total += len(value)
            garbled += value.count("�")
    if total == 0:
        return 1.0
    return max(0.0, 1.0 - garbled / total)
