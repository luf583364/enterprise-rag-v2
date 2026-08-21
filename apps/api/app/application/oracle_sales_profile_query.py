"""Governed adapter for the fixed aggregate-only Oracle sales profile query."""

from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from typing import Annotated, Literal, Protocol, runtime_checkable
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator, model_validator

from app.domain.db.catalog import (
    ORACLE_SALES_PROFILE_QUERY_ID,
    ORACLE_SALES_PROFILE_RESULT_FIELDS,
    ORACLE_SALES_PROFILE_SQL_TEMPLATE_HASH,
    QueryCatalog,
)
from app.domain.db.executor import SqlExecutor
from app.domain.db.sql_builder import compile_registered_readonly_query
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel

StrictCount = Annotated[int, Field(strict=True, ge=0)]

_APPROVED_RESULT_SCHEMA = (
    ("row_count", "non_negative_integer"),
    ("distinct_order_id_count", "non_negative_integer"),
    ("null_order_id_count", "non_negative_integer"),
    ("duplicate_order_id_count", "non_negative_integer"),
    ("non_null_order_date_count", "non_negative_integer"),
    ("min_order_date", "optional_timezone_aware_datetime"),
    ("max_order_date", "optional_timezone_aware_datetime"),
)
_APPROVED_DB_SLOT = "sales_db"


class OracleSalesProfileQueryError(ValueError):
    """Payload-free stable failure from the governed profile boundary."""

    _SAFE_CODES = frozenset(
        {
            "ORACLE_SALES_PROFILE_EMPTY",
            "ORACLE_SALES_PROFILE_KEY_UNAVAILABLE",
            "ORACLE_SALES_PROFILE_DATE_UNAVAILABLE",
            "ORACLE_SALES_PROFILE_QUERY_NOT_APPROVED",
            "ORACLE_SALES_PROFILE_READONLY_REQUIRED",
            "ORACLE_SALES_PROFILE_RESULT_INVALID",
        }
    )

    def __init__(self, code: str) -> None:
        if code not in self._SAFE_CODES:
            code = "ORACLE_SALES_PROFILE_RESULT_INVALID"
        self.code = code
        super().__init__(code)


class OracleSalesProfileObservationV1(ContractModel):
    """Validated aggregate observation; it never contains source detail rows."""

    query_id: Literal[ORACLE_SALES_PROFILE_QUERY_ID]
    transaction_mode: Literal["read_only"]
    detail_rows_returned: Literal[False] = False
    row_count: StrictCount
    distinct_order_id_count: StrictCount
    null_order_id_count: StrictCount
    duplicate_order_id_count: StrictCount
    non_null_order_date_count: StrictCount
    min_order_date: datetime | None
    max_order_date: datetime | None
    data_as_of: datetime
    observed_at: datetime
    schema_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    content_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator(
        "min_order_date",
        "max_order_date",
        "data_as_of",
        "observed_at",
    )
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("profile observation timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _aggregate_counts_are_closed(self) -> "OracleSalesProfileObservationV1":
        if self.data_as_of > self.observed_at:
            raise ValueError("data_as_of cannot follow observation time")
        if self.null_order_id_count > self.row_count:
            raise ValueError("ORDERID null count cannot exceed total rows")
        non_null_ids = self.row_count - self.null_order_id_count
        if self.distinct_order_id_count > non_null_ids:
            raise ValueError("ORDERID distinct count cannot exceed non-null rows")
        if self.duplicate_order_id_count != non_null_ids - self.distinct_order_id_count:
            raise ValueError("ORDERID duplicate count must equal non-null rows minus distinct IDs")
        if self.non_null_order_date_count > self.row_count:
            raise ValueError("ORDERDATE non-null count cannot exceed total rows")
        has_dates = self.non_null_order_date_count > 0
        if has_dates != (self.min_order_date is not None and self.max_order_date is not None):
            raise ValueError("ORDERDATE bounds must exist exactly when non-null dates exist")
        if (
            self.min_order_date is not None
            and self.max_order_date is not None
            and self.max_order_date < self.min_order_date
        ):
            raise ValueError("ORDERDATE maximum cannot precede minimum")
        return self


@runtime_checkable
class GovernedOracleSalesProfileQuery(Protocol):
    """Injected application seam used by the offline profile builder."""

    def execute_profile_observation(
        self,
        *,
        query_id: str,
        readonly: bool,
        observed_at: datetime,
    ) -> OracleSalesProfileObservationV1: ...


class OracleSalesProfileQueryAdapter:
    """Compile via ``QueryCatalog`` and execute via the existing SQL seam."""

    def __init__(
        self,
        *,
        catalog: QueryCatalog,
        executor: SqlExecutor,
        source_timezone: str = "Asia/Shanghai",
    ) -> None:
        self._catalog = catalog
        self._executor = executor
        try:
            self._source_timezone = ZoneInfo(source_timezone)
        except Exception as exc:
            raise OracleSalesProfileQueryError("ORACLE_SALES_PROFILE_QUERY_NOT_APPROVED") from exc

    def execute_profile_observation(
        self,
        *,
        query_id: str,
        readonly: bool,
        observed_at: datetime,
    ) -> OracleSalesProfileObservationV1:
        if query_id != ORACLE_SALES_PROFILE_QUERY_ID:
            raise OracleSalesProfileQueryError("ORACLE_SALES_PROFILE_QUERY_NOT_APPROVED")
        if readonly is not True:
            raise OracleSalesProfileQueryError("ORACLE_SALES_PROFILE_READONLY_REQUIRED")
        _require_aware(observed_at)
        try:
            item = self._catalog.resolve(query_id)
            query = compile_registered_readonly_query(self._catalog, query_id, {})
        except ValueError as exc:
            raise OracleSalesProfileQueryError("ORACLE_SALES_PROFILE_QUERY_NOT_APPROVED") from exc
        if (
            item.result_fields != ORACLE_SALES_PROFILE_RESULT_FIELDS
            or item.required_slots
            or item.optional_slots
            or item.sensitive_fields
            or item.row_filters
            or item.max_rows != 1
            or item.db_slot != _APPROVED_DB_SLOT
            or query.params
            or query.columns != list(ORACLE_SALES_PROFILE_RESULT_FIELDS)
            or query.db_slot != _APPROVED_DB_SLOT
            or query.timeout_ms <= 0
            or query.byte_budget <= 0
            or sha256(query.sql.encode("utf-8")).hexdigest()
            != ORACLE_SALES_PROFILE_SQL_TEMPLATE_HASH
        ):
            raise OracleSalesProfileQueryError("ORACLE_SALES_PROFILE_QUERY_NOT_APPROVED")

        rows = self._executor.execute(query)
        if not isinstance(rows, list) or len(rows) != 1:
            raise OracleSalesProfileQueryError("ORACLE_SALES_PROFILE_RESULT_INVALID")
        row = rows[0]
        if not isinstance(row, (list, tuple)) or len(row) != len(
            ORACLE_SALES_PROFILE_RESULT_FIELDS
        ):
            raise OracleSalesProfileQueryError("ORACLE_SALES_PROFILE_RESULT_INVALID")
        counts = row[:5]
        if any(isinstance(value, bool) or not isinstance(value, int) for value in counts):
            raise OracleSalesProfileQueryError("ORACLE_SALES_PROFILE_RESULT_INVALID")
        try:
            minimum = self._coerce_source_datetime(row[5])
            maximum = self._coerce_source_datetime(row[6])
            if maximum is not None and maximum > observed_at:
                raise OracleSalesProfileQueryError("ORACLE_SALES_PROFILE_RESULT_INVALID")
            schema_fingerprint = canonical_sha256(
                {
                    "query_id": ORACLE_SALES_PROFILE_QUERY_ID,
                    "approved_result_schema": _APPROVED_RESULT_SCHEMA,
                }
            )
            content_fingerprint = canonical_sha256(
                {
                    "query_id": ORACLE_SALES_PROFILE_QUERY_ID,
                    "row_count": counts[0],
                    "distinct_order_id_count": counts[1],
                    "null_order_id_count": counts[2],
                    "duplicate_order_id_count": counts[3],
                    "non_null_order_date_count": counts[4],
                    "min_order_date": minimum.isoformat() if minimum else None,
                    "max_order_date": maximum.isoformat() if maximum else None,
                }
            )
            return OracleSalesProfileObservationV1(
                query_id=ORACLE_SALES_PROFILE_QUERY_ID,
                transaction_mode="read_only",
                row_count=counts[0],
                distinct_order_id_count=counts[1],
                null_order_id_count=counts[2],
                duplicate_order_id_count=counts[3],
                non_null_order_date_count=counts[4],
                min_order_date=minimum,
                max_order_date=maximum,
                # The governed aggregate is the authority for the business-data
                # horizon; callers cannot self-report a fresher snapshot.
                data_as_of=maximum or observed_at,
                observed_at=observed_at,
                schema_fingerprint=schema_fingerprint,
                content_fingerprint=content_fingerprint,
            )
        except OracleSalesProfileQueryError:
            raise
        except Exception as exc:
            raise OracleSalesProfileQueryError("ORACLE_SALES_PROFILE_RESULT_INVALID") from exc

    def _coerce_source_datetime(self, value: object) -> datetime | None:
        if value is None:
            return None
        if not isinstance(value, datetime):
            raise OracleSalesProfileQueryError("ORACLE_SALES_PROFILE_RESULT_INVALID")
        if value.tzinfo is None or value.utcoffset() is None:
            return value.replace(tzinfo=self._source_timezone)
        return value


def _require_aware(value: datetime) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise OracleSalesProfileQueryError("ORACLE_SALES_PROFILE_RESULT_INVALID")
