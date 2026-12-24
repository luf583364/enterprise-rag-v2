"""Governed DB QA orchestration.

Flow: extract slots -> Query Catalog -> access policy -> parameterized SQL ->
executor -> formatter/result policy. Free-form SQL generation is intentionally
not part of this service.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import asdict

from app.domain.db.catalog import QueryCatalog, build_query_catalog
from app.domain.db.executor import SqlExecutionError, SqlExecutor, SqlCancellationToken
from app.domain.db.models import DbResultDTO
from app.domain.db.access import DatabaseQueryAccess
from app.domain.db.policy import QueryPolicyError, enforce_query_policy
from app.domain.db.result_formatter import format_result
from app.domain.db.result_policy import apply_result_policy, missing_order_fields
from app.domain.db.slots import extract_slots
from app.domain.db.sql_builder import build_query
from app.domain.db.sql_builder import compile_lookup_parameters
from app.domain.db.order_range_query import OrderRangeQueryV1, ORDER_RANGE_QUERY_ID
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.observability.models import AuditRecord
from app.domain.observability.sink import (
    AuditPersistenceError,
    NullSink,
    ObservabilitySink,
    require_audit_sink,
)
from app.application.observability.outbox_worker import drain

logger = logging.getLogger(__name__)


class DbService:
    def __init__(
        self,
        executor: SqlExecutor,
        *,
        catalog: QueryCatalog | None = None,
        default_role: str = "system",
        observability_sink: ObservabilitySink | None = None,
        release_id: str | None = None,
        outbox: object | None = None,
        driver_waybill_lookup_enabled: bool = False,
    ) -> None:
        self._executor = executor
        self._catalog = catalog or build_query_catalog()
        self._default_role = default_role
        self._observability_sink = observability_sink or NullSink()
        self._release_id = release_id
        self._outbox = outbox
        self._driver_waybill_lookup_enabled = driver_waybill_lookup_enabled

    def query(
        self,
        user_input: str,
        *,
        requested_fields: list[str] | None = None,
        role: str | None = None,
        request_id: str | None = None,
        query_access: DatabaseQueryAccess | None = None,
        order_range: OrderRangeQueryV1 | None = None,
        cancellation_token: SqlCancellationToken | None = None,
    ) -> DbResultDTO:
        audit_request_id = request_id or str(uuid.uuid4())
        started = time.monotonic()
        slots = extract_slots(user_input)
        catalog_item = self._catalog.match(slots)
        if order_range is not None:
            order_range = OrderRangeQueryV1.model_validate(order_range.model_dump(mode="json"))
            if (
                query_access is None
                or getattr(query_access, "range_query", None) != order_range
                or order_range.query_hash != canonical_sha256(user_input)
            ):
                raise QueryPolicyError(
                    "governed_database_query_mismatch", "Range query requires its bound Goal proof"
                )
            catalog_item = self._catalog.resolve(ORDER_RANGE_QUERY_ID)
        active_role = role or self._default_role
        if slots.query_type == "express_by_driver" and not self._driver_waybill_lookup_enabled:
            result = DbResultDTO(
                warnings=["driver_waybill_lookup_disabled"],
                query_meta={
                    "reason": "driver_waybill_lookup_disabled",
                    "query_type": slots.query_type,
                    "query_id": catalog_item.id if catalog_item else "",
                    "db_slot": catalog_item.db_slot if catalog_item else "",
                },
            )
            self._record_audit(
                AuditRecord(
                    request_id=audit_request_id,
                    db_slot=catalog_item.db_slot if catalog_item else "",
                    query_id=catalog_item.id if catalog_item else "",
                    query_type=slots.query_type,
                    slot_keys=["driver_name"] if slots.driver_name else [],
                    row_count=0,
                    outcome="denied",
                    reason="driver_waybill_lookup_disabled",
                    latency_ms=_elapsed_ms(started),
                )
            )
            return result
        # Compile the exact item whose identity and policies are checked below.
        # Do not independently match a second mutable catalog snapshot.
        sql_query = (
            (
                compile_lookup_parameters(
                    catalog_item, order_range.sql_parameters(), role=active_role
                )
                if order_range is not None
                else build_query(slots, QueryCatalog((catalog_item,)), role=active_role)
            )
            if catalog_item is not None
            else None
        )
        if sql_query is None or catalog_item is None:
            reason = (
                "query_not_registered"
                if slots.has_valid_slot and catalog_item is None
                else "no_db_slots"
            )
            result = DbResultDTO(
                warnings=[reason],
                query_meta={
                    "reason": reason,
                    "query_type": slots.query_type,
                    "query_id": catalog_item.id if catalog_item else "",
                    "db_slot": catalog_item.db_slot if catalog_item else "",
                },
            )
            self._record_audit(
                AuditRecord(
                    request_id=audit_request_id,
                    db_slot=catalog_item.db_slot if catalog_item else "",
                    query_id=catalog_item.id if catalog_item else "",
                    query_type=slots.query_type,
                    slot_keys=[],
                    row_count=0,
                    outcome="denied",
                    reason=reason,
                    latency_ms=_elapsed_ms(started),
                )
            )
            return result

        try:
            if query_access is None:
                enforce_query_policy(catalog_item, role=active_role)
            else:
                query_access.require_current(
                    query_id=catalog_item.id,
                    db_slot=catalog_item.db_slot,
                    role=active_role,
                    request_id=audit_request_id,
                    catalog_fingerprint=canonical_sha256(asdict(catalog_item)),
                )
        except QueryPolicyError as exc:
            result = DbResultDTO(
                warnings=[exc.code],
                query_meta={
                    "reason": exc.code,
                    "query_type": slots.query_type,
                    "query_id": catalog_item.id,
                    "db_slot": catalog_item.db_slot,
                },
            )
            self._record_audit(
                AuditRecord(
                    request_id=audit_request_id,
                    db_slot=catalog_item.db_slot,
                    query_id=catalog_item.id,
                    query_type=slots.query_type,
                    slot_keys=list(catalog_item.required_slots),
                    row_count=0,
                    outcome="denied",
                    reason=exc.code,
                    latency_ms=_elapsed_ms(started),
                )
            )
            return result

        try:
            rows = self._executor.execute(
                sql_query,
                **(
                    {"cancellation_token": cancellation_token}
                    if cancellation_token is not None
                    else {}
                ),
            )
            if order_range is not None:
                from app.domain.db.order_range_result import validate_order_range_rows

                try:
                    validate_order_range_rows(rows)
                except ValueError as exc:
                    raise SqlExecutionError(
                        str(exc).lower(), "Range result quality check failed"
                    ) from exc
        except SqlExecutionError as exc:
            result = DbResultDTO(
                warnings=[exc.code],
                query_meta={
                    "reason": exc.code,
                    "query_type": slots.query_type,
                    "query_id": sql_query.query_id,
                    "db_slot": sql_query.db_slot,
                },
            )
            self._record_audit(
                AuditRecord(
                    request_id=audit_request_id,
                    db_slot=sql_query.db_slot,
                    query_id=sql_query.query_id,
                    query_type=slots.query_type,
                    slot_keys=list(catalog_item.required_slots),
                    row_count=0,
                    outcome="error",
                    reason=exc.code,
                    latency_ms=_elapsed_ms(started),
                )
            )
            return result
        except Exception:
            # Audit boundary: executors are contractually limited to
            # SqlExecutionError, but a driver bug must never become a
            # zero-trace failure (2026-07-07 smoke run: an unwrapped Oracle
            # connect error bypassed the audit entirely and surfaced as a
            # pipeline error). Log the stack, audit, degrade to a refusal.
            logger.exception("sql executor raised outside the SqlExecutionError contract")
            result = DbResultDTO(
                warnings=["executor_failure"],
                query_meta={
                    "reason": "executor_failure",
                    "query_type": slots.query_type,
                    "query_id": sql_query.query_id,
                    "db_slot": sql_query.db_slot,
                },
            )
            self._record_audit(
                AuditRecord(
                    request_id=audit_request_id,
                    db_slot=sql_query.db_slot,
                    query_id=sql_query.query_id,
                    query_type=slots.query_type,
                    slot_keys=list(catalog_item.required_slots),
                    row_count=0,
                    outcome="error",
                    reason="executor_failure",
                    latency_ms=_elapsed_ms(started),
                )
            )
            return result

        if query_access is not None:
            try:
                query_access.require_current(
                    query_id=catalog_item.id,
                    db_slot=catalog_item.db_slot,
                    role=active_role,
                    request_id=audit_request_id,
                    catalog_fingerprint=canonical_sha256(asdict(catalog_item)),
                )
            except QueryPolicyError as exc:
                self._record_audit(
                    AuditRecord(
                        request_id=audit_request_id,
                        db_slot=catalog_item.db_slot,
                        query_id=catalog_item.id,
                        query_type=slots.query_type,
                        slot_keys=list(catalog_item.required_slots),
                        row_count=len(rows),
                        outcome="denied",
                        reason=exc.code,
                        latency_ms=_elapsed_ms(started),
                    )
                )
                raise
        # A matched order can answer a named field only after role projection and masking.
        check_order = (
            sql_query.query_type == "sales_order" and bool(rows) and query_access is not None
        )
        result = format_result(
            sql_query, rows, requested_fields=None if check_order else requested_fields
        )
        protected = apply_result_policy(result, sql_query)
        if check_order and requested_fields:
            protected.missing_fields = missing_order_fields(requested_fields, protected, sql_query)
        self._record_audit(
            AuditRecord(
                request_id=audit_request_id,
                db_slot=sql_query.db_slot,
                query_id=sql_query.query_id,
                query_type=slots.query_type,
                slot_keys=list(catalog_item.required_slots),
                row_count=len(protected.rows),
                outcome="ok",
                reason="ok",
                latency_ms=_elapsed_ms(started),
            )
        )
        return protected

    def _record_audit(self, record: AuditRecord) -> None:
        # P6: every audit row carries the pipeline release it ran under; one
        # stamping point covers all four construction sites in query().
        if record.release_id is None:
            record.release_id = self._release_id
        if self._outbox is not None:
            try:
                self._outbox.enqueue("audit", record.model_dump(mode="json"))
            except Exception:
                logger.error(
                    "DB mandatory audit persistence failed request_id=%s", record.request_id
                )
                raise AuditPersistenceError() from None
            # enqueue commits before returning. Delivery may fail without losing
            # the retained record; a later drain retries the same outbox row.
            try:
                drain(self._outbox, self._observability_sink, batch=10)
            except Exception:
                logger.warning(
                    "DB audit delivery deferred; durable outbox retained request_id=%s",
                    record.request_id,
                )
            return
        try:
            require_audit_sink(self._observability_sink)
            self._observability_sink.record_audit(record)
        except Exception:
            logger.error("DB mandatory audit persistence failed request_id=%s", record.request_id)
            raise AuditPersistenceError() from None


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
