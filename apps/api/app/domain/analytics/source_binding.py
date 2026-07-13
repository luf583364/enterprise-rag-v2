"""Pure production source-binding contracts; no I/O, driver, or SQL logic."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, field_validator, model_validator

from app.domain.analytics.sales_model import CanonicalSalesRecord


class SourceFieldMapping(BaseModel):
    canonical_field: str
    source_field: str | None = None
    transform: str | None = None
    confirmed_by_owner: bool = False

    @field_validator("canonical_field")
    @classmethod
    def _require_canonical_field(cls, value: str) -> str:
        if value not in CanonicalSalesRecord.model_fields:
            raise ValueError(f"unknown canonical sales field: {value}")
        return value


class SalesSourceBinding(BaseModel):
    binding_id: str
    source_kind: Literal["query_catalog_item", "readonly_view"]
    source_ref: str
    field_mappings: list[SourceFieldMapping]
    status: Literal["draft", "owner_confirmed", "enabled"]

    @model_validator(mode="after")
    def _validate_status_constraints(self) -> "SalesSourceBinding":
        canonical_fields = [mapping.canonical_field for mapping in self.field_mappings]
        if len(canonical_fields) != len(set(canonical_fields)):
            raise ValueError("canonical fields may only be mapped once")
        if set(canonical_fields) != set(CanonicalSalesRecord.model_fields):
            raise ValueError("binding must contain every CanonicalSalesRecord field")
        if self.status in {"owner_confirmed", "enabled"} and not all(
            mapping.confirmed_by_owner and mapping.source_field for mapping in self.field_mappings
        ):
            raise ValueError(
                "owner_confirmed/enabled bindings require every field to be mapped and confirmed"
            )
        return self


DRAFT_SALES_SOURCE_BINDING = SalesSourceBinding(
    binding_id="sales-production-draft",
    source_kind="readonly_view",
    source_ref="pending_owner_dba_survey",
    field_mappings=[
        SourceFieldMapping(canonical_field=field_name)
        for field_name in CanonicalSalesRecord.model_fields
    ],
    status="draft",
)
