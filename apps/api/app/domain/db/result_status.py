"""One interpretation of governed DB outcomes at all execution adapters."""

from dataclasses import dataclass
from typing import Literal

from app.domain.db.models import DbResultDTO

DB_RECORD_SOURCE_TIMESTAMP_UNKNOWN = "DB_RECORD_SOURCE_TIMESTAMP_UNKNOWN"

_DENIAL_CODES = frozenset(
    {
        "access_denied",
        "query_not_allowed",
        "no_db_slots",
        "driver_waybill_lookup_disabled",
        "governed_database_access_denied",
        "governed_database_policy_unresolved",
        "governed_database_query_mismatch",
    }
)
_NON_FATAL_CODES = frozenset({"no_rows", "result_truncated"})
_PRE_EXECUTION_FAILURES = frozenset(
    {
        "query_not_registered",
        "db_slot_not_configured",
        "governed_database_query_not_registered",
        "governed_database_executor_unavailable",
    }
)
_FAILURE_CODES = _PRE_EXECUTION_FAILURES | frozenset(
    {
        "executor_failure",
        "database_error",
        "database_unavailable",
        "mysql_execution_failed",
        "oracle_bind_mismatch",
        "oracle_byte_budget_exceeded",
        "oracle_cancelled",
        "oracle_catalog_rejected",
        "oracle_execution_failed",
        "oracle_field_not_allowed",
        "oracle_network_unreachable",
        "oracle_query_budget_exceeded",
        "oracle_query_rejected",
        "oracle_row_limit_exceeded",
        "oracle_row_limit_invalid",
        "oracle_statement_timeout",
        "audit_persistence_unavailable",
        "governed_database_security_unavailable",
        "order_range_quality_proof_missing",
        "order_range_quality_proof_conflict",
        "order_range_date_or_join_invalid",
        "order_range_row_budget_exceeded",
        "order_range_empty_proof_invalid",
        "order_range_result_incomplete",
        "order_range_duplicate_item",
        "order_range_header_conflict",
    }
)


@dataclass(frozen=True)
class DbResultDisposition:
    status: Literal["ok", "empty", "denied", "failed"]
    data_access_count: int
    error_code: str | None = None
    limitation_codes: tuple[str, ...] = ()


def classify_db_result(result: DbResultDTO) -> DbResultDisposition:
    warnings = set(result.warnings)
    terminal_codes = warnings - _NON_FATAL_CODES
    if terminal_codes:
        if terminal_codes <= _DENIAL_CODES:
            return DbResultDisposition("denied", 0, sorted(terminal_codes)[0].upper())
        # Unknown provider warnings must not become success or expose raw text.
        code = (
            sorted(terminal_codes - _DENIAL_CODES)[0]
            if terminal_codes <= _FAILURE_CODES | _DENIAL_CODES
            else "db_query_failed"
        )
        return DbResultDisposition(
            "failed", 0 if code in _PRE_EXECUTION_FAILURES else 1, code.upper()
        )
    if "no_rows" in warnings and result.rows:
        return DbResultDisposition("failed", 1, "DB_RESULT_STATUS_CONFLICT")
    return DbResultDisposition(
        "ok" if result.rows else "empty",
        1,
        limitation_codes=("RESULT_TRUNCATED",) if "result_truncated" in warnings else (),
    )
