"""DB QA orchestration (P3): extract slots → guard → build → execute → format.

The three V1 layers, decoupled (fix package 五). The slot guard is enforced
here: no valid slot ⇒ a DbResultDTO carrying `no_db_slots` (refusal), never an
unfiltered query. The executor is injected (real MySQL is a Codex/owner seam);
everything above it is deterministic and testable.
"""

from __future__ import annotations

from app.domain.db.executor import SqlExecutor
from app.domain.db.models import DbResultDTO
from app.domain.db.result_formatter import format_result
from app.domain.db.slots import extract_slots
from app.domain.db.sql_builder import build_query


class DbService:
    def __init__(self, executor: SqlExecutor) -> None:
        self._executor = executor

    def query(self, user_input: str, *, requested_fields: list[str] | None = None) -> DbResultDTO:
        slots = extract_slots(user_input)
        sql_query = build_query(slots)
        if sql_query is None:
            return DbResultDTO(
                warnings=["no_db_slots"],
                query_meta={"reason": "no_db_slots", "query_type": slots.query_type},
            )
        rows = self._executor.execute(sql_query)
        return format_result(sql_query, rows, requested_fields=requested_fields)
