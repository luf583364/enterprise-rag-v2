"""DB query result DTO (P3, fix package 五).

The strict contract that stops the answer layer from guessing fields. A missing
column is reported in `missing_fields` (e.g. ["production_base"]) so the answer
layer degrades explicitly ("not found") instead of fabricating a value — the
`result_formatter` is forbidden from a second guess. `intent_to_slots →
sql_builder → result_formatter` produce/consume this; the real SQL + field
mapping (business truth) are the human/Codex part, this DTO is the boundary.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class DbPresentationSpec(BaseModel):
    """Owner-reviewed display semantics; contains no row values or credentials."""

    title: str | None = None
    field_labels: dict[str, str] = Field(default_factory=dict)
    field_formats: dict[str, str] = Field(default_factory=dict)


class DbResultDTO(BaseModel):
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    query_meta: dict[str, Any] = Field(default_factory=dict)
    presentation: DbPresentationSpec | None = None

    @property
    def is_empty(self) -> bool:
        return not self.rows
