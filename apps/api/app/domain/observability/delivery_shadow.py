"""Payload-free observability projection for the Delivery Shadow path."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.domain.query_routing.hashing import canonical_sha256

DELIVERY_SHADOW_PROJECTION_SCHEMA_VERSION = "delivery-shadow-projection.v1"


class DeliveryShadowProjectionV1(BaseModel):
    schema_version: Literal[DELIVERY_SHADOW_PROJECTION_SCHEMA_VERSION] = (
        DELIVERY_SHADOW_PROJECTION_SCHEMA_VERSION
    )
    outcome: Literal[
        "projected",
        "planned_degraded",
        "not_deliverable",
        "refused",
        "failed",
    ]
    analysis_output_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    delivery_plan_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    view_model_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    section_count: int = Field(default=0, ge=0, le=32)
    block_count: int = Field(default=0, ge=0, le=32)
    citation_count: int = Field(default=0, ge=0, le=2_048)
    duration_ms: int = Field(default=0, ge=0)
    reason_codes: tuple[str, ...] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def _projection_is_closed(self) -> "DeliveryShadowProjectionV1":
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("Delivery Shadow reason codes must be unique")
        projected = self.outcome in {"projected", "planned_degraded"}
        if projected != bool(self.delivery_plan_hash and self.view_model_hash):
            raise ValueError("projected Delivery Shadow requires plan and view hashes")
        if projected != bool(self.section_count and self.block_count):
            raise ValueError("projected Delivery Shadow requires sections and blocks")
        return self

    @property
    def projection_hash(self) -> str:
        return canonical_sha256(self)
