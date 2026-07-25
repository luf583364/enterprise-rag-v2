"""Deterministic answer-facing presentation for already-governed DB results.

This module never reads a database and never changes authorization. It consumes
only the masked/projected result emitted by ``apply_result_policy``.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel, Field

from app.domain.db.models import DbResultDTO

_LABEL_SUFFIX = "_label"
_MASK = "***"


class PresentedTable(BaseModel):
    title: str | None = None
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)


def present_db_result(result: DbResultDTO) -> PresentedTable:
    """Prefer governed enum labels, then apply owner-reviewed labels/formats."""

    spec = result.presentation
    if spec is None:
        return PresentedTable(columns=result.columns, rows=result.rows)

    label_indexes = {
        column[: -len(_LABEL_SUFFIX)].upper(): index
        for index, column in enumerate(result.columns)
        if column.lower().endswith(_LABEL_SUFFIX)
    }
    value_columns = [
        (index, column)
        for index, column in enumerate(result.columns)
        if not column.lower().endswith(_LABEL_SUFFIX)
    ]
    columns = [spec.field_labels.get(column.upper(), column) for _index, column in value_columns]
    rows: list[list[Any]] = []
    for row in result.rows:
        presented_row: list[Any] = []
        for index, column in value_columns:
            value = row[index] if index < len(row) else None
            enum_index = label_indexes.get(column.upper())
            if enum_index is not None and enum_index < len(row):
                value = row[enum_index]
            presented_row.append(
                _format_value(value, spec.field_formats.get(column.upper(), "text"))
            )
        rows.append(presented_row)
    return PresentedTable(title=spec.title, columns=columns, rows=rows)


def _format_value(value: Any, format_name: str) -> Any:
    if value is None or value == _MASK:
        return value
    if format_name == "date":
        parsed = _parse_datetime(value)
        return parsed.date().isoformat() if parsed else value
    if format_name == "datetime":
        parsed = _parse_datetime(value)
        return parsed.strftime("%Y-%m-%d %H:%M:%S") if parsed else value
    if format_name == "decimal_2":
        try:
            return format(Decimal(str(value)), ",.2f")
        except (InvalidOperation, ValueError):
            return value
    return value


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    text = str(value).strip().replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None
