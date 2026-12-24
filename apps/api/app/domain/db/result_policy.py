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

    if query.allowed_fields:
        allowed = set(query.allowed_fields)
        keep_indexes = [index for index, column in enumerate(columns) if column in allowed]
        columns = [columns[index] for index in keep_indexes]
        rows = [[row[index] for index in keep_indexes if index < len(row)] for row in rows]

    columns, rows = _apply_enum_labels(columns, rows, query)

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
        presentation=query.presentation or result.presentation,
    )


def missing_order_fields(
    requested_fields: list[str], result: DbResultDTO, query: SqlQuery
) -> list[str]:
    """Only uniquely identified, visible base columns can cover an order request."""
    labels = query.presentation.field_labels if query.presentation else {}
    available: dict[str, set[str]] = {}
    for column in query.columns:
        if column not in result.columns or column in query.sensitive_fields:
            continue
        for key in (column, labels.get(column.upper(), "")):
            if key:
                available.setdefault(key.strip().casefold(), set()).add(column)
    # A protected column can still be present as a mask. A missing field can't
    # reuse a returned column ID in BusinessRecordsPayload.
    return list(
        dict.fromkeys(
            field if field not in result.columns else f"{field}的可见值"
            for field in requested_fields
            if len(available.get(field.strip().casefold(), ())) != 1
        )
    )


def _apply_enum_labels(
    columns: list[str], rows: list[list], query: SqlQuery
) -> tuple[list[str], list[list]]:
    if not query.enum_labels or not rows:
        return columns, rows

    additions: list[tuple[int, str, dict[str, str]]] = []
    for index, column in enumerate(columns):
        labels = _labels_for_column(column, query)
        if labels:
            additions.append((index, f"{column}_label", labels))
    if not additions:
        return columns, rows

    labeled_columns = list(columns) + [label_column for _index, label_column, _labels in additions]
    labeled_rows: list[list] = []
    for row in rows:
        out = list(row)
        for index, _label_column, labels in additions:
            raw = row[index] if index < len(row) else ""
            out.append(_enum_label(raw, labels))
        labeled_rows.append(out)
    return labeled_columns, labeled_rows


def _labels_for_column(column: str, query: SqlQuery) -> dict[str, str] | None:
    normalized = column.upper()
    if normalized in query.enum_labels:
        return query.enum_labels[normalized]

    sql_upper = query.sql.upper()
    candidates = [
        labels
        for key, labels in query.enum_labels.items()
        if key.endswith(f".{normalized}") and key.split(".", 1)[0] in sql_upper
    ]
    if len(candidates) == 1:
        return candidates[0]
    return None


def _enum_label(value, labels: dict[str, str]):
    if value == _MASK:
        return _MASK
    return labels.get(str(value), value)
