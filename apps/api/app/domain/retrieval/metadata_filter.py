"""One metadata predicate for semantic search and bounded contextual reads."""

from __future__ import annotations

from typing import Any

from app.domain.retrieval.document_date import matches_document_date_range


def matches_vector_metadata(metadata: dict[str, Any], where: dict[str, Any] | None) -> bool:
    if not where:
        return True
    for key, value in where.items():
        if key == "file_id_in":
            if not isinstance(value, tuple) or not value or metadata.get("file_id") not in value:
                return False
            continue
        if key == "source_span_in":
            if (
                not isinstance(value, (list, tuple))
                or not value
                or metadata.get("source_span") not in value
            ):
                return False
            continue
        if key == "document_date_range":
            if not matches_document_date_range(metadata, value):
                return False
            continue
        if key == "enabled" and value is True and key not in metadata:
            continue
        if metadata.get(key) != value:
            return False
    return True
