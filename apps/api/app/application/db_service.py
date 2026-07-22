"""Governed DB QA orchestration.

Flow: extract slots -> Query Catalog -> access policy -> parameterized SQL ->
executor -> formatter/result policy. Free-form SQL generation is intentionally
not part of this service.
"""

from __future__ import annotations

import logging
import time
import uuid

from app.domain.db.catalog import QueryCatalog, build_query_catalog
from app.domain.db.executor import SqlExecutionError, SqlExecutor
from app.domain.db.models import DbResultDTO
from app.domain.db.policy import QueryPolicyError, enforce_query_policy
from app.domain.db.result_formatter import format_result
from app.domain.db.result_policy import apply_result_policy
from app.domain.db.slots import extract_slots
from app.domain.db.sql_builder import build_query
from app.domain.observability.models import AuditRecord
from app.domain.observability.sink import NullSink, ObservabilitySink
from app.application.outbox_worker import drain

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
    ) -> DbResultDTO:
        audit_request_id = request_id or str(uuid.uuid4())
        started = time.monotonic()
        slots = extract_slots(user_input)
        catalog_item = self._catalog.match(slots)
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
        sql_query = build_query(slots, self._catalog, role=active_role)
        if sql_query is None or catalog_item is None:
            result = DbResultDTO(
                warnings=["no_db_slots"],
                query_meta={
                    "reason": "no_db_slots",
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
                    reason="no_db_slots",
                    latency_ms=_elapsed_ms(started),
                )
            )
            return result

        try:
            enforce_query_policy(catalog_item, role=active_role)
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
            rows = self._executor.execute(sql_query)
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

        result = format_result(sql_query, rows, requested_fields=requested_fields)
        protected = apply_result_policy(result, sql_query)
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
                drain(self._outbox, self._observability_sink, batch=10)
            except Exception:
                return None
            return None
        try:
            self._observability_sink.record_audit(record)
        except Exception:
            return None


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)
