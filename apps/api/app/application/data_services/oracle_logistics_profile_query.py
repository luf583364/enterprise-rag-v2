"""Governed adapter for the fixed aggregate-only Oracle logistics profile query."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from typing import Annotated, Literal, Protocol, runtime_checkable
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator, model_validator

from app.application.data_services.oracle_sales_profile_query import _fingerprint_schema_descriptor
from app.domain.db.catalog import (
    ORACLE_LOGISTICS_PROFILE_QUERY_ID,
    ORACLE_LOGISTICS_PROFILE_RESULT_FIELDS,
    ORACLE_LOGISTICS_PROFILE_SQL_TEMPLATE_HASH,
    QueryCatalog,
)
from app.domain.db.executor import SqlExecutor
from app.domain.db.sql_builder import compile_registered_readonly_query
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel

StrictCount = Annotated[int, Field(strict=True, ge=0)]

_APPROVED_DB_SLOT = "express_db"
_STABLE_SOURCE_OFFSET_REFERENCE = datetime(2000, 1, 1)


class OracleLogisticsProfileQueryError(ValueError):
    """Payload-free stable failure from the governed logistics profile boundary."""

    _SAFE_CODES = frozenset(
        {
            "ORACLE_LOGISTICS_PROFILE_DATE_UNAVAILABLE",
            "ORACLE_LOGISTICS_PROFILE_EMPTY",
            "ORACLE_LOGISTICS_PROFILE_KEY_UNAVAILABLE",
            "ORACLE_LOGISTICS_PROFILE_QUERY_NOT_APPROVED",
            "ORACLE_LOGISTICS_PROFILE_READONLY_REQUIRED",
            "ORACLE_LOGISTICS_PROFILE_RESULT_INVALID",
        }
    )

    def __init__(self, code: str) -> None:
        if code not in self._SAFE_CODES:
            code = "ORACLE_LOGISTICS_PROFILE_RESULT_INVALID"
        self.code = code
        super().__init__(code)


class OracleLogisticsProfileObservationV1(ContractModel):
    """Validated shipment-grain aggregates without source detail rows."""

    query_id: Literal[ORACLE_LOGISTICS_PROFILE_QUERY_ID]
    transaction_mode: Literal["read_only"]
    detail_rows_returned: Literal[False] = False
    row_count: StrictCount
    distinct_shipment_id_count: StrictCount
    null_shipment_id_count: StrictCount
    duplicate_shipment_id_count: StrictCount
    non_null_leave_out_date_count: StrictCount
    min_leave_out_date: datetime | None
    max_leave_out_date: datetime | None
    non_null_transport_tonne_count: StrictCount
    min_transport_tonne: Decimal | None
    max_transport_tonne: Decimal | None
    data_as_of: datetime
    observed_at: datetime
    schema_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    content_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator(
        "min_leave_out_date",
        "max_leave_out_date",
        "data_as_of",
        "observed_at",
    )
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("profile observation timestamps must be timezone-aware")
        return value

    @field_validator("min_transport_tonne", "max_transport_tonne", mode="before")
    @classmethod
    def _transport_tonne_rejects_float(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError("transport-tonne profile values must not use float")
        return value

    @field_validator("min_transport_tonne", "max_transport_tonne")
    @classmethod
    def _transport_tonne_is_finite(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and not value.is_finite():
            raise ValueError("transport-tonne profile values must be finite")
        return value

    @model_validator(mode="after")
    def _aggregate_counts_are_closed(self) -> "OracleLogisticsProfileObservationV1":
        if self.data_as_of > self.observed_at:
            raise ValueError("data_as_of cannot follow observation time")
        if self.null_shipment_id_count > self.row_count:
            raise ValueError("EXPRESSORDERID null count cannot exceed total rows")
        non_null_ids = self.row_count - self.null_shipment_id_count
        if self.distinct_shipment_id_count > non_null_ids:
            raise ValueError("EXPRESSORDERID distinct count cannot exceed non-null rows")
        if self.duplicate_shipment_id_count != non_null_ids - self.distinct_shipment_id_count:
            raise ValueError(
                "EXPRESSORDERID duplicate count must equal non-null rows minus distinct IDs"
            )
        if self.non_null_leave_out_date_count > self.row_count:
            raise ValueError("actual-outbound count cannot exceed total shipment rows")
        has_outbound_dates = self.non_null_leave_out_date_count > 0
        if has_outbound_dates != (
            self.min_leave_out_date is not None and self.max_leave_out_date is not None
        ):
            raise ValueError("actual-outbound date bounds must match observed outbound rows")
        if (
            self.min_leave_out_date is not None
            and self.max_leave_out_date is not None
            and self.max_leave_out_date < self.min_leave_out_date
        ):
            raise ValueError("LEAVEOUTDATE maximum cannot precede minimum")
        if self.non_null_transport_tonne_count > self.non_null_leave_out_date_count:
            raise ValueError("transport-tonne count cannot exceed actual-outbound rows")
        has_transport_tonne = self.non_null_transport_tonne_count > 0
        if has_transport_tonne != (
            self.min_transport_tonne is not None and self.max_transport_tonne is not None
        ):
            raise ValueError("transport-tonne bounds must match observed non-null values")
        if (
            self.min_transport_tonne is not None
            and self.max_transport_tonne is not None
            and self.max_transport_tonne < self.min_transport_tonne
        ):
            raise ValueError("TRANSPORTTONNE maximum cannot precede minimum")
        return self


@runtime_checkable
class GovernedOracleLogisticsProfileQuery(Protocol):
    """Injected application seam used by the offline logistics profile builder."""

    def execute_profile_observation(
        self,
        *,
        query_id: str,
        readonly: bool,
        observed_at: datetime,
    ) -> OracleLogisticsProfileObservationV1: ...


class OracleLogisticsProfileQueryAdapter:
    """Compile through ``QueryCatalog`` and execute through the existing SQL seam."""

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
            reference_offset = _STABLE_SOURCE_OFFSET_REFERENCE.replace(
                tzinfo=self._source_timezone
            ).utcoffset()
            if reference_offset is None:
                raise ValueError("source timezone has no stable offset")
            offset_minutes = int(reference_offset.total_seconds() / 60)
            self._source_fixed_timezone = timezone(
                timedelta(minutes=offset_minutes),
                name=source_timezone,
            )
        except Exception as exc:
            raise OracleLogisticsProfileQueryError(
                "ORACLE_LOGISTICS_PROFILE_QUERY_NOT_APPROVED"
            ) from exc

    def execute_profile_observation(
        self,
        *,
        query_id: str,
        readonly: bool,
        observed_at: datetime,
    ) -> OracleLogisticsProfileObservationV1:
        if query_id != ORACLE_LOGISTICS_PROFILE_QUERY_ID:
            raise OracleLogisticsProfileQueryError("ORACLE_LOGISTICS_PROFILE_QUERY_NOT_APPROVED")
        if readonly is not True:
            raise OracleLogisticsProfileQueryError("ORACLE_LOGISTICS_PROFILE_READONLY_REQUIRED")
        _require_aware(observed_at)
        try:
            item = self._catalog.resolve(query_id)
            query = compile_registered_readonly_query(self._catalog, query_id, {})
        except ValueError as exc:
            raise OracleLogisticsProfileQueryError(
                "ORACLE_LOGISTICS_PROFILE_QUERY_NOT_APPROVED"
            ) from exc
        if (
            item.result_fields != ORACLE_LOGISTICS_PROFILE_RESULT_FIELDS
            or item.required_slots
            or item.optional_slots
            or item.sensitive_fields
            or item.row_filters
            or item.max_rows != 1
            or item.db_slot != _APPROVED_DB_SLOT
            or query.params
            or query.columns != list(ORACLE_LOGISTICS_PROFILE_RESULT_FIELDS)
            or query.db_slot != _APPROVED_DB_SLOT
            or query.timeout_ms <= 0
            or query.byte_budget <= 0
            or sha256(query.sql.encode("utf-8")).hexdigest()
            != ORACLE_LOGISTICS_PROFILE_SQL_TEMPLATE_HASH
        ):
            raise OracleLogisticsProfileQueryError("ORACLE_LOGISTICS_PROFILE_QUERY_NOT_APPROVED")

        rows = self._executor.execute(query)
        if not isinstance(rows, list) or len(rows) != 1:
            raise OracleLogisticsProfileQueryError("ORACLE_LOGISTICS_PROFILE_RESULT_INVALID")
        row = rows[0]
        if not isinstance(row, (list, tuple)) or len(row) != len(
            ORACLE_LOGISTICS_PROFILE_RESULT_FIELDS
        ):
            raise OracleLogisticsProfileQueryError("ORACLE_LOGISTICS_PROFILE_RESULT_INVALID")
        counts = (*row[:5], row[7])
        if any(isinstance(value, bool) or not isinstance(value, int) for value in counts):
            raise OracleLogisticsProfileQueryError("ORACLE_LOGISTICS_PROFILE_RESULT_INVALID")
        try:
            minimum_date = self._coerce_source_datetime(row[5])
            maximum_date = self._coerce_source_datetime(row[6])
            minimum_tonne = _coerce_decimal(row[8])
            maximum_tonne = _coerce_decimal(row[9])
            if maximum_date is not None and maximum_date > observed_at:
                raise OracleLogisticsProfileQueryError("ORACLE_LOGISTICS_PROFILE_RESULT_INVALID")
            schema_fingerprint = _fingerprint_schema_descriptor(row[10])
            content_fingerprint = canonical_sha256(
                {
                    "query_id": ORACLE_LOGISTICS_PROFILE_QUERY_ID,
                    "row_count": row[0],
                    "distinct_shipment_id_count": row[1],
                    "null_shipment_id_count": row[2],
                    "duplicate_shipment_id_count": row[3],
                    "non_null_leave_out_date_count": row[4],
                    "min_leave_out_date": (
                        minimum_date.isoformat() if minimum_date is not None else None
                    ),
                    "max_leave_out_date": (
                        maximum_date.isoformat() if maximum_date is not None else None
                    ),
                    "non_null_transport_tonne_count": row[7],
                    "min_transport_tonne": (
                        str(minimum_tonne) if minimum_tonne is not None else None
                    ),
                    "max_transport_tonne": (
                        str(maximum_tonne) if maximum_tonne is not None else None
                    ),
                }
            )
            return OracleLogisticsProfileObservationV1(
                query_id=ORACLE_LOGISTICS_PROFILE_QUERY_ID,
                transaction_mode="read_only",
                row_count=row[0],
                distinct_shipment_id_count=row[1],
                null_shipment_id_count=row[2],
                duplicate_shipment_id_count=row[3],
                non_null_leave_out_date_count=row[4],
                min_leave_out_date=minimum_date,
                max_leave_out_date=maximum_date,
                non_null_transport_tonne_count=row[7],
                min_transport_tonne=minimum_tonne,
                max_transport_tonne=maximum_tonne,
                data_as_of=maximum_date or observed_at,
                observed_at=observed_at,
                schema_fingerprint=schema_fingerprint,
                content_fingerprint=content_fingerprint,
            )
        except OracleLogisticsProfileQueryError:
            raise
        except Exception as exc:
            raise OracleLogisticsProfileQueryError(
                "ORACLE_LOGISTICS_PROFILE_RESULT_INVALID"
            ) from exc

    def _coerce_source_datetime(self, value: object) -> datetime | None:
        if value is None:
            return None
        if not isinstance(value, datetime):
            raise OracleLogisticsProfileQueryError("ORACLE_LOGISTICS_PROFILE_RESULT_INVALID")
        if value.tzinfo is None or value.utcoffset() is None:
            # Pydantic's ISO-8601 JSON contract preserves offsets only to the
            # minute. More importantly, Oracle DATE is a naive business wall
            # clock: applying ZoneInfo at the stored year would incorrectly
            # inject historical LMT (+08:05:43 for Shanghai in 1900). Retain
            # every wall-clock field and attach the approved source timezone's
            # deterministic modern fixed offset instead.
            return value.replace(tzinfo=self._source_fixed_timezone)
        return value


def _coerce_decimal(value: object) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool) or isinstance(value, float) or not isinstance(value, (Decimal, int)):
        raise OracleLogisticsProfileQueryError("ORACLE_LOGISTICS_PROFILE_RESULT_INVALID")
    resolved = Decimal(value)
    if not resolved.is_finite():
        raise OracleLogisticsProfileQueryError("ORACLE_LOGISTICS_PROFILE_RESULT_INVALID")
    return resolved


def _require_aware(value: datetime) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise OracleLogisticsProfileQueryError("ORACLE_LOGISTICS_PROFILE_RESULT_INVALID")
