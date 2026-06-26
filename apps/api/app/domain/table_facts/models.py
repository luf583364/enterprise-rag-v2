"""Table Fact Index data model (P2 / TM-1, the D5 fix).

A `TableFact` is one *row-level* structured fact with its own provenance, so a
citation points at the exact row (TF06). `specification` is a **dict** (not a
single string) so 拉伸强度/模量/线密度 stay individually queryable instead of
collapsing into one blob.

Mappings are no longer hand-written per table. The pipeline infers a
`TableSchemaMappingCandidate` (with per-dimension scores), a `TableInferenceResult`
decides auto/review/fallback, and only human-approved candidates become an
`ApprovedMapping` in the registry, keyed by a table-shape signature so the same
shape is reused automatically. See docs/decisions/table_mapping_pipeline_plan.md.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

TABLE_FACT_SCHEMA_VERSION = 2

CompanySource = Literal["column", "table_title", "document_context", "unknown"]
Decision = Literal["auto_accept", "needs_review", "fallback_text", "rejected"]


class TableFact(BaseModel):
    fact_id: str
    kb_id: str
    file_id: str
    table_id: str
    page: int | None = None
    sheet_name: str | None = None
    row_id: str
    company: str | None = None
    company_source: CompanySource = "unknown"
    product_model: str | None = None
    specification: dict[str, str] = Field(default_factory=dict)
    normalized_specification: dict[str, str] = Field(default_factory=dict)
    row_text: str = ""
    source_span: str | None = None
    confidence: float = 0.0
    mapping_id: str | None = None
    schema_version: int = TABLE_FACT_SCHEMA_VERSION


class TableSchemaMappingCandidate(BaseModel):
    """What inference *proposes* for a table — never written straight to facts;
    the decision layer gates it. Per-dimension scores make the verdict auditable
    (cf. Camelot parsing report / Unstructured detection_class_prob)."""

    company_source: CompanySource = "unknown"
    company_column: str | None = None
    company_value: str | None = None  # for table_title / document_context
    product_model_column: str | None = None
    specification_columns: list[str] = Field(default_factory=list)

    score_header_match: float = 0.0
    score_company_source: float = 0.0
    score_model_column: float = 0.0
    score_row_consistency: float = 0.0
    score_merge_resolution: float = 0.0
    score_ocr_quality: float = 0.0
    overall_confidence: float = 0.0

    warnings: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)


class TableInferenceResult(BaseModel):
    table_id: str
    decision: Decision
    candidate: TableSchemaMappingCandidate | None = None
    approved_mapping_id: str | None = None
    hard_failures: list[str] = Field(default_factory=list)
    normalized_headers: list[str] = Field(default_factory=list)
    inferred_title: str | None = None
    inferred_company: str | None = None
    signature_hash: str | None = None
    created_facts: int = 0


class ApprovedMapping(BaseModel):
    """A human-confirmed mapping, the only thing the registry stores. Keyed by
    `signature_hash` (+ `parser_family`) so the same table shape reuses it."""

    mapping_id: str
    parser_family: str = "unknown"
    signature_hash: str
    candidate: TableSchemaMappingCandidate
    reviewer: str = ""
    created_at: str = ""
    is_active: bool = True
    hit_count: int = 0
