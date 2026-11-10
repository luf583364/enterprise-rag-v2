"""Governed adapter for the candidate Oracle sales-item observation query."""

from __future__ import annotations

from datetime import datetime
from hashlib import sha256
import re
from typing import Annotated, Literal, Protocol, runtime_checkable
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator, model_validator

from app.domain.db.catalog import (
    ORACLE_SALES_ITEM_PROFILE_QUERY_ID,
    ORACLE_SALES_ITEM_PROFILE_RESULT_FIELDS,
    ORACLE_SALES_ITEM_PROFILE_SQL_TEMPLATE_HASH,
    QueryCatalog,
)
from app.domain.db.executor import SqlExecutor
from app.domain.db.sql_builder import compile_registered_readonly_query
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel

StrictCount = Annotated[int, Field(strict=True, ge=0)]

_APPROVED_DB_SLOT = "sales_db"
_SCHEMA_DESCRIPTOR_MAX_LENGTH = 4_000
_SCHEMA_RECORD_SEPARATOR = "\x1e"
_SCHEMA_FIELD_SEPARATOR = "\x1f"
_SCHEMA_COLUMN_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_$#]{0,127}$")
_SCHEMA_DATA_TYPE_RE = re.compile(r"^[A-Z][A-Z0-9_ ()]{0,127}$")
_SCHEMA_UNSIGNED_INTEGER_RE = re.compile(r"^(?:0|[1-9][0-9]*)$")
_SCHEMA_OPTIONAL_PRECISION_RE = re.compile(r"^(?:~|0|[1-9][0-9]*)$")
_SCHEMA_OPTIONAL_SCALE_RE = re.compile(r"^(?:~|-?(?:0|[1-9][0-9]*))$")


class OracleSalesItemProfileQueryError(ValueError):
    """Payload-free stable failure from the candidate observation boundary."""

    _SAFE_CODES = frozenset(
        {
            "ORACLE_SALES_ITEM_PROFILE_QUERY_NOT_APPROVED",
            "ORACLE_SALES_ITEM_PROFILE_READONLY_REQUIRED",
            "ORACLE_SALES_ITEM_PROFILE_RESULT_INVALID",
        }
    )

    def __init__(self, code: str) -> None:
        if code not in self._SAFE_CODES:
            code = "ORACLE_SALES_ITEM_PROFILE_RESULT_INVALID"
        self.code = code
        super().__init__(code)


class OracleSalesItemProfileObservationV1(ContractModel):
    """Candidate aggregate observation; it is not a published DataProfile."""

    query_id: Literal[ORACLE_SALES_ITEM_PROFILE_QUERY_ID]
    transaction_mode: Literal["read_only"]
    detail_rows_returned: Literal[False] = False
    row_count: StrictCount
    distinct_order_item_id_count: StrictCount
    null_order_item_id_count: StrictCount
    duplicate_order_item_id_count: StrictCount
    null_order_id_count: StrictCount
    parent_order_match_count: StrictCount
    orphan_order_id_count: StrictCount
    ambiguous_parent_match_count: StrictCount
    non_null_parent_order_date_count: StrictCount
    min_parent_order_date: datetime | None
    max_parent_order_date: datetime | None
    null_sale_count_count: StrictCount
    negative_sale_count_count: StrictCount
    data_as_of: datetime | None
    observed_at: datetime
    item_schema_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    parent_order_schema_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    content_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator(
        "min_parent_order_date",
        "max_parent_order_date",
        "data_as_of",
        "observed_at",
    )
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("sales-item observation timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _aggregate_counts_are_closed(self) -> "OracleSalesItemProfileObservationV1":
        if self.data_as_of is not None and self.data_as_of > self.observed_at:
            raise ValueError("data_as_of cannot follow observation time")
        if self.data_as_of != self.max_parent_order_date:
            raise ValueError("data_as_of must equal the observed parent ORDERDATE maximum")
        non_null_item_ids = self.row_count - self.null_order_item_id_count
        if non_null_item_ids < 0 or self.distinct_order_item_id_count > non_null_item_ids:
            raise ValueError("item ID counts exceed total rows")
        if self.duplicate_order_item_id_count != (
            non_null_item_ids - self.distinct_order_item_id_count
        ):
            raise ValueError("item ID duplicate count does not close")
        if (
            self.null_order_id_count + self.parent_order_match_count + self.orphan_order_id_count
            != self.row_count
        ):
            raise ValueError("parent relation counts do not close")
        if self.ambiguous_parent_match_count > self.parent_order_match_count:
            raise ValueError("ambiguous parent matches exceed all parent matches")
        unambiguous_parent_matches = (
            self.parent_order_match_count - self.ambiguous_parent_match_count
        )
        if self.non_null_parent_order_date_count > unambiguous_parent_matches:
            raise ValueError("dated parent matches exceed unambiguous parent matches")
        has_dates = self.non_null_parent_order_date_count > 0
        if has_dates != (
            self.min_parent_order_date is not None and self.max_parent_order_date is not None
        ):
            raise ValueError("parent ORDERDATE bounds do not match observed completeness")
        if (
            self.min_parent_order_date is not None
            and self.max_parent_order_date is not None
            and self.max_parent_order_date < self.min_parent_order_date
        ):
            raise ValueError("parent ORDERDATE maximum precedes minimum")
        if self.null_sale_count_count > self.row_count:
            raise ValueError("SALECOUNT null count exceeds total rows")
        if self.negative_sale_count_count > self.row_count - self.null_sale_count_count:
            raise ValueError("negative SALECOUNT count exceeds non-null rows")
        return self


@runtime_checkable
class GovernedOracleSalesItemProfileQuery(Protocol):
    """Injected seam for collecting an unpublished candidate observation."""

    def execute_profile_observation(
        self,
        *,
        query_id: str,
        readonly: bool,
        observed_at: datetime,
    ) -> OracleSalesItemProfileObservationV1: ...


class OracleSalesItemProfileQueryAdapter:
    """Compile and execute only the fixed aggregate observation query."""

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
            raise OracleSalesItemProfileQueryError(
                "ORACLE_SALES_ITEM_PROFILE_QUERY_NOT_APPROVED"
            ) from exc

    def execute_profile_observation(
        self,
        *,
        query_id: str,
        readonly: bool,
        observed_at: datetime,
    ) -> OracleSalesItemProfileObservationV1:
        if query_id != ORACLE_SALES_ITEM_PROFILE_QUERY_ID:
            raise OracleSalesItemProfileQueryError("ORACLE_SALES_ITEM_PROFILE_QUERY_NOT_APPROVED")
        if readonly is not True:
            raise OracleSalesItemProfileQueryError("ORACLE_SALES_ITEM_PROFILE_READONLY_REQUIRED")
        _require_aware(observed_at)
        try:
            item = self._catalog.resolve(query_id)
            query = compile_registered_readonly_query(self._catalog, query_id, {})
        except ValueError as exc:
            raise OracleSalesItemProfileQueryError(
                "ORACLE_SALES_ITEM_PROFILE_QUERY_NOT_APPROVED"
            ) from exc
        if (
            item.result_fields != ORACLE_SALES_ITEM_PROFILE_RESULT_FIELDS
            or item.required_slots
            or item.optional_slots
            or item.sensitive_fields
            or item.row_filters
            or item.role_fields
            or item.roles != ("system",)
            or item.max_rows != 1
            or item.db_slot != _APPROVED_DB_SLOT
            or query.params
            or query.columns != list(ORACLE_SALES_ITEM_PROFILE_RESULT_FIELDS)
            or query.db_slot != _APPROVED_DB_SLOT
            or query.result_limit != 1
            or query.timeout_ms <= 0
            or query.byte_budget <= 0
            or sha256(query.sql.encode("utf-8")).hexdigest()
            != ORACLE_SALES_ITEM_PROFILE_SQL_TEMPLATE_HASH
        ):
            raise OracleSalesItemProfileQueryError("ORACLE_SALES_ITEM_PROFILE_QUERY_NOT_APPROVED")

        rows = self._executor.execute(query)
        if not isinstance(rows, list) or len(rows) != 1:
            raise OracleSalesItemProfileQueryError("ORACLE_SALES_ITEM_PROFILE_RESULT_INVALID")
        row = rows[0]
        if not isinstance(row, (list, tuple)) or len(row) != len(
            ORACLE_SALES_ITEM_PROFILE_RESULT_FIELDS
        ):
            raise OracleSalesItemProfileQueryError("ORACLE_SALES_ITEM_PROFILE_RESULT_INVALID")
        count_indexes = (0, 1, 2, 3, 4, 5, 6, 7, 8, 11, 12)
        if any(
            isinstance(row[index], bool) or not isinstance(row[index], int)
            for index in count_indexes
        ):
            raise OracleSalesItemProfileQueryError("ORACLE_SALES_ITEM_PROFILE_RESULT_INVALID")
        try:
            minimum = self._coerce_source_datetime(row[9])
            maximum = self._coerce_source_datetime(row[10])
            if maximum is not None and maximum > observed_at:
                raise OracleSalesItemProfileQueryError("ORACLE_SALES_ITEM_PROFILE_RESULT_INVALID")
            item_schema_fingerprint = _fingerprint_schema_descriptor(row[13])
            parent_schema_fingerprint = _fingerprint_schema_descriptor(row[14])
            content = {
                field: row[index]
                for index, field in enumerate(ORACLE_SALES_ITEM_PROFILE_RESULT_FIELDS[:9])
            }
            content.update(
                {
                    "min_parent_order_date": minimum.isoformat() if minimum else None,
                    "max_parent_order_date": maximum.isoformat() if maximum else None,
                    "null_sale_count_count": row[11],
                    "negative_sale_count_count": row[12],
                    "item_schema_fingerprint": item_schema_fingerprint,
                    "parent_order_schema_fingerprint": parent_schema_fingerprint,
                }
            )
            return OracleSalesItemProfileObservationV1(
                query_id=ORACLE_SALES_ITEM_PROFILE_QUERY_ID,
                transaction_mode="read_only",
                row_count=row[0],
                distinct_order_item_id_count=row[1],
                null_order_item_id_count=row[2],
                duplicate_order_item_id_count=row[3],
                null_order_id_count=row[4],
                parent_order_match_count=row[5],
                orphan_order_id_count=row[6],
                ambiguous_parent_match_count=row[7],
                non_null_parent_order_date_count=row[8],
                min_parent_order_date=minimum,
                max_parent_order_date=maximum,
                null_sale_count_count=row[11],
                negative_sale_count_count=row[12],
                data_as_of=maximum,
                observed_at=observed_at,
                item_schema_fingerprint=item_schema_fingerprint,
                parent_order_schema_fingerprint=parent_schema_fingerprint,
                content_fingerprint=canonical_sha256(
                    {"query_id": ORACLE_SALES_ITEM_PROFILE_QUERY_ID, **content}
                ),
            )
        except OracleSalesItemProfileQueryError:
            raise
        except Exception as exc:
            raise OracleSalesItemProfileQueryError(
                "ORACLE_SALES_ITEM_PROFILE_RESULT_INVALID"
            ) from exc

    def _coerce_source_datetime(self, value: object) -> datetime | None:
        if value is None:
            return None
        if not isinstance(value, datetime):
            raise OracleSalesItemProfileQueryError("ORACLE_SALES_ITEM_PROFILE_RESULT_INVALID")
        if value.tzinfo is None or value.utcoffset() is None:
            return value.replace(tzinfo=self._source_timezone)
        return value


def _require_aware(value: datetime) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise OracleSalesItemProfileQueryError("ORACLE_SALES_ITEM_PROFILE_RESULT_INVALID")


def _fingerprint_schema_descriptor(value: object) -> str:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > _SCHEMA_DESCRIPTOR_MAX_LENGTH
        or any(character in value for character in ("\r", "\n", "\t", "\x00"))
    ):
        raise OracleSalesItemProfileQueryError("ORACLE_SALES_ITEM_PROFILE_RESULT_INVALID")
    records = value.split(_SCHEMA_RECORD_SEPARATOR)
    if not records or any(not record for record in records):
        raise OracleSalesItemProfileQueryError("ORACLE_SALES_ITEM_PROFILE_RESULT_INVALID")
    previous_column_id = 0
    for record in records:
        fields = record.split(_SCHEMA_FIELD_SEPARATOR)
        if len(fields) != 7:
            raise OracleSalesItemProfileQueryError("ORACLE_SALES_ITEM_PROFILE_RESULT_INVALID")
        column_id, column_name, data_type, data_length, precision, scale, nullable = fields
        if (
            not _SCHEMA_UNSIGNED_INTEGER_RE.fullmatch(column_id)
            or int(column_id) <= previous_column_id
            or not _SCHEMA_COLUMN_NAME_RE.fullmatch(column_name)
            or not _SCHEMA_DATA_TYPE_RE.fullmatch(data_type)
            or not _SCHEMA_UNSIGNED_INTEGER_RE.fullmatch(data_length)
            or int(data_length) <= 0
            or not _SCHEMA_OPTIONAL_PRECISION_RE.fullmatch(precision)
            or not _SCHEMA_OPTIONAL_SCALE_RE.fullmatch(scale)
            or nullable not in {"Y", "N"}
        ):
            raise OracleSalesItemProfileQueryError("ORACLE_SALES_ITEM_PROFILE_RESULT_INVALID")
        previous_column_id = int(column_id)
    return sha256(value.encode("utf-8")).hexdigest()
