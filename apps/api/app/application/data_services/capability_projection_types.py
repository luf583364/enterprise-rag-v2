"""Payload-free internal projections shared by the governed primary path."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.query_routing.query_envelope import ContractId, ContractModel

PipelineResultStatus = Literal["completed", "partial", "denied", "failed", "cancelled"]
ProjectionStatus = Literal["observed", "not_applicable", "unavailable"]

_HASH_PATTERN = r"^[0-9a-f]{64}$"
_SAFE_TOKEN = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,127}$")


class SafeResultDimensionProjection(ContractModel):
    dimension: Literal[
        "db_projection",
        "analytics_projection",
        "rag_source_order",
        "citation_order",
        "result",
    ]
    status: ProjectionStatus
    fingerprint: str | None = Field(default=None, pattern=_HASH_PATTERN)
    item_count: int = Field(default=0, ge=0)
    semantic_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=128)

    @field_validator("semantic_ids")
    @classmethod
    def _semantic_ids_are_safe(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if any(_SAFE_TOKEN.fullmatch(item) is None for item in value):
            raise ValueError("projection semantic ids must be bounded identifiers")
        return value

    @model_validator(mode="after")
    def _status_controls_content(self) -> "SafeResultDimensionProjection":
        if self.status == "observed" and self.fingerprint is None:
            raise ValueError("observed projection requires a fingerprint")
        if self.status != "observed" and (
            self.fingerprint is not None or self.item_count or self.semantic_ids
        ):
            raise ValueError("non-observed projection cannot carry result metadata")
        if self.semantic_ids != tuple(sorted(set(self.semantic_ids))):
            raise ValueError("projection semantic ids must be sorted and unique")
        return self
