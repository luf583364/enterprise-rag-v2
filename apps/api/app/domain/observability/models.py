"""Structured observability records.

These models are intentionally small and do not carry raw user queries,
evidence payloads, local paths, secrets, or DB slot values.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_validator

SCHEMA_VERSION = 1
QUERY_LOG_SCHEMA_VERSION = 5
ANSWER_PREVIEW_CHARS = 240
EVIDENCE_ANSWER_CONTRADICTION = "EVIDENCE_ANSWER_CONTRADICTION"
TraceStatus = Literal["ok", "error", "denied", "skipped"]

_PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_WINDOWS_ABS_PATH_RE = re.compile(r"[A-Za-z]:\\[^\s\"']+")
_POSIX_ABS_PATH_RE = re.compile(r"(?<!\w)/(?:home|Users|var|tmp|mnt|data)/[^\s\"']+")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def sanitize_answer_preview(text: str, *, max_chars: int = ANSWER_PREVIEW_CHARS) -> str:
    preview = text[:max_chars]
    preview = _PHONE_RE.sub("[phone]", preview)
    preview = _WINDOWS_ABS_PATH_RE.sub("[path]", preview)
    return _POSIX_ABS_PATH_RE.sub("[path]", preview)


class QueryLogRecord(BaseModel):
    request_id: str
    workspace_trace_id: str | None = None
    ts: str = Field(default_factory=utc_now_iso)
    route: str
    query_type: str
    kb_id: str | None = None
    db_query_id: str | None = None
    # P6 reproducibility spine: the pipeline release this request ran under
    # (None when no release snapshot exists — e.g. fresh dev environments).
    release_id: str | None = None
    latency_ms: int
    table_fact_hits: int = 0
    vector_hits: int = 0
    rerank_hits: int = 0
    semantic_query_type: str = ""
    working_memory_total_turns: int = 0
    working_memory_selected_turns: int = 0
    working_memory_selection_mode: str = ""
    working_memory_tokens: int = 0
    context_budget_schema: str = ""
    context_budget_shadow: bool = False
    context_model_limit_tokens: int = 0
    context_output_reserve_tokens: int = 0
    context_safety_margin_tokens: int = 0
    context_available_input_tokens: int = 0
    context_query_tokens: int = 0
    context_memory_budget_tokens: int = 0
    context_evidence_budget_tokens: int = 0
    context_estimated_input_tokens: int = 0
    context_budget_overflow: bool = False
    context_budget_reason_codes: list[str] = Field(default_factory=list)
    context_rollout_mode: str = ""
    context_selected_assembly: str = ""
    context_rollout_bucket: int = 0
    context_quality_gate_id: str = ""
    context_quality_gate_passed: bool = False
    context_rollout_fallback: bool = False
    context_rollout_reason_codes: list[str] = Field(default_factory=list)
    context_query_allocated_tokens: int = 0
    context_query_used_tokens: int = 0
    context_memory_allocated_tokens: int = 0
    context_memory_used_tokens: int = 0
    context_memory_dropped_blocks: int = 0
    context_memory_drop_reason_codes: list[str] = Field(default_factory=list)
    context_evidence_allocated_tokens: int = 0
    context_evidence_used_tokens: int = 0
    context_evidence_dropped_blocks: int = 0
    context_evidence_drop_reason_codes: list[str] = Field(default_factory=list)
    context_output_allocated_tokens: int = 0
    context_output_used_tokens: int = 0
    candidate_k: int = 0
    retrieved_count: int = 0
    rerank_top_n: int = 0
    rerank_input_count: int = 0
    rerank_output_count: int = 0
    context_default_top_n: int = 0
    context_selected_count: int = 0
    context_dropped_count: int = 0
    context_tokens: int = 0
    context_selection_mode: str = ""
    max_output_tokens: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    finish_reason: str = ""
    answer_strategy: str = ""
    map_groups: int = 0
    map_partials: int = 0
    refused: bool = False
    reason_codes: list[str] = Field(default_factory=list)
    # Unified terminal projection across proceed / clarify / reject.  These
    # fields describe whether downstream stages actually ran; a synthetic
    # zero-millisecond RetrievalEvent must never be read as real retrieval.
    disposition: Literal["proceed", "clarify", "reject"] = "proceed"
    terminal_stage: Literal[
        "routing",
        "authorization",
        "execution",
        "evidence",
        "analysis",
        "delivery",
    ] = "delivery"
    authorization_outcome: Literal[
        "full",
        "partial",
        "denied",
        "unavailable",
    ] = "unavailable"
    execution_invoked: bool = False
    retrieval_invoked: bool = False
    standalone_query: str = ""
    answer_preview: str = ""
    schema_version: int = QUERY_LOG_SCHEMA_VERSION

    @field_validator("standalone_query")
    @classmethod
    def _sanitize_query(cls, value: str) -> str:
        return sanitize_answer_preview(value, max_chars=1000)

    @field_validator("answer_preview")
    @classmethod
    def _sanitize_preview(cls, value: str) -> str:
        return sanitize_answer_preview(value)


class AuditRecord(BaseModel):
    request_id: str
    workspace_trace_id: str | None = None
    ts: str = Field(default_factory=utc_now_iso)
    db_slot: str
    query_id: str
    release_id: str | None = None  # P6: see QueryLogRecord.release_id
    source_version: str | None = None
    query_type: str
    slot_keys: list[str] = Field(default_factory=list)
    row_count: int = 0
    outcome: Literal["ok", "denied", "error"]
    reason: str
    latency_ms: int
    schema_version: int = SCHEMA_VERSION
