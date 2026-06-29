"""Governed DB QA orchestration.

Flow: extract slots -> Query Catalog -> access policy -> parameterized SQL ->
executor -> formatter/result policy. Free-form SQL generation is intentionally
not part of this service.
"""

from __future__ import annotations

from app.domain.db.catalog import QueryCatalog, build_query_catalog
from app.domain.db.executor import SqlExecutionError, SqlExecutor
from app.domain.db.models import DbResultDTO
from app.domain.db.policy import QueryPolicyError, enforce_query_policy
from app.domain.db.result_formatter import format_result
from app.domain.db.result_policy import apply_result_policy
from app.domain.db.slots import extract_slots
from app.domain.db.sql_builder import build_query


class DbService:
    def __init__(
        self,
        executor: SqlExecutor,
        *,
        catalog: QueryCatalog | None = None,
        default_role: str = "system",
    ) -> None:
        self._executor = executor
        self._catalog = catalog or build_query_catalog()
        self._default_role = default_role

    def query(
        self,
        user_input: str,
        *,
        requested_fields: list[str] | None = None,
        role: str | None = None,
    ) -> DbResultDTO:
        slots = extract_slots(user_input)
        catalog_item = self._catalog.match(slots)
        sql_query = build_query(slots, self._catalog)
        if sql_query is None or catalog_item is None:
            return DbResultDTO(
                warnings=["no_db_slots"],
                query_meta={
                    "reason": "no_db_slots",
                    "query_type": slots.query_type,
                    "query_id": catalog_item.id if catalog_item else "",
                    "db_slot": catalog_item.db_slot if catalog_item else "",
                },
            )

        active_role = role or self._default_role
        try:
            enforce_query_policy(catalog_item, role=active_role)
        except QueryPolicyError as exc:
            return DbResultDTO(
                warnings=[exc.code],
                query_meta={
                    "reason": exc.code,
                    "query_type": slots.query_type,
                    "query_id": catalog_item.id,
                    "db_slot": catalog_item.db_slot,
                },
            )

        try:
            rows = self._executor.execute(sql_query)
        except SqlExecutionError as exc:
            return DbResultDTO(
                warnings=[exc.code],
                query_meta={
                    "reason": exc.code,
                    "query_type": slots.query_type,
                    "query_id": sql_query.query_id,
                    "db_slot": sql_query.db_slot,
                },
            )

        result = format_result(sql_query, rows, requested_fields=requested_fields)
        return apply_result_policy(result, sql_query)
