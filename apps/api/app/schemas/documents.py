"""Document route request DTOs."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, StringConstraints

from app.domain.ingestion.models import IngestionJob


class DocumentWriteResponse(IngestionJob):
    """Backward-compatible ingestion projection for release-pipeline writes."""

    change_job_id: str | None = None
    content_version_id: str | None = None
    idempotency_key: str | None = None


class RenameFileRequest(BaseModel):
    file_name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=512),
    ]
