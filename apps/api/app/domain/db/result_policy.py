"""Result policy for governed DB queries."""

from __future__ import annotations

from app.domain.db.models import DbResultDTO
from app.domain.db.sql_builder import SqlQuery

_MASK = "***"


def apply_result_policy(result: DbResultDTO, query: SqlQuery) -> DbResultDTO:
    columns = list(result.columns)
    rows = [list(row) for row in result.rows]
    warnings = list(result.warnings)

    if query.result_limit and len(rows) > query.result_limit:
        rows = rows[: query.result_limit]
        warnings.append("result_truncated")

    sensitive_indexes = {
        index for index, column in enumerate(columns) if column in set(query.sensitive_fields)
    }
    if sensitive_indexes:
        rows = [
            [_MASK if index in sensitive_indexes else value for index, value in enumerate(row)]
            for row in rows
        ]

    return DbResultDTO(
        columns=columns,
        rows=rows,
        missing_fields=result.missing_fields,
        warnings=warnings,
        query_meta={
            **result.query_meta,
            "query_id": query.query_id,
            "db_slot": query.db_slot,
            "result_limit": query.result_limit,
        },
    )
