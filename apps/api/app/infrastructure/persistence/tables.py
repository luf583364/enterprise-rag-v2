"""ORM row models for the app-state store.

Complex pydantic sub-objects (the mapping candidate, the inference result, the
specification dicts) are stored as JSON columns; the queryable D5 keys
(kb_id / company / product_model) are denormalized into columns so
`query_by_company` stays an exact structured filter, never a JSON scan.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.persistence.db import Base


class ApprovedMappingRow(Base):
    __tablename__ = "approved_mappings"

    # one approved mapping per (parser_family, table-shape signature)
    parser_family: Mapped[str] = mapped_column(String(64), primary_key=True)
    signature_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    mapping_id: Mapped[str] = mapped_column(String(64))
    candidate_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    reviewer: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[str] = mapped_column(String(64), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    hit_count: Mapped[int] = mapped_column(Integer, default=0)


class PendingReviewRow(Base):
    __tablename__ = "pending_reviews"

    # a table *type* is queued once (keyed by signature), not once per table
    signature_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    parser_family: Mapped[str] = mapped_column(String(64), default="unknown")
    table_id: Mapped[str] = mapped_column(String(128))
    decision: Mapped[str] = mapped_column(String(32))
    result_json: Mapped[dict[str, Any]] = mapped_column(JSON)
    sample_headers_json: Mapped[list[Any]] = mapped_column(JSON, default=list)
    sample_title: Mapped[str | None] = mapped_column(String(256), nullable=True)
    preview_html: Mapped[str | None] = mapped_column(Text, nullable=True)
    occurrences: Mapped[int] = mapped_column(Integer, default=1)


class TableFactRow(Base):
    __tablename__ = "table_facts"

    fact_id: Mapped[str] = mapped_column(String(256), primary_key=True)
    kb_id: Mapped[str] = mapped_column(String(64), index=True)
    file_id: Mapped[str] = mapped_column(String(64), index=True)
    company: Mapped[str | None] = mapped_column(String(256), nullable=True, index=True)
    product_model: Mapped[str | None] = mapped_column(String(256), nullable=True)
    fact_json: Mapped[dict[str, Any]] = mapped_column(JSON)
