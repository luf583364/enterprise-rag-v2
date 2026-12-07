"""Mapping review API (TM-2).

This exposes the review-once loop for table mappings. Confirming a mapping only
saves it to the registry; re-indexing already ingested documents is left to a
future reindex endpoint or re-upload path.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.application.bootstrap.container import Container, get_container
from app.core.flags import require_flag
from app.domain.table_facts.models import ApprovedMapping, TableSchemaMappingCandidate
from app.domain.table_facts.review_store import PendingReview

router = APIRouter(tags=["mappings"], dependencies=[Depends(require_flag("table_facts"))])


@router.get("/api/mappings/review-queue", response_model=list[PendingReview])
def list_mapping_reviews(container: Container = Depends(get_container)) -> list[PendingReview]:
    return container.review_store.list_pending()


@router.post(
    "/api/mappings/review-queue/{signature_hash}/confirm",
    response_model=ApprovedMapping,
)
def confirm_mapping_review(
    signature_hash: str,
    candidate: TableSchemaMappingCandidate,
    reviewer: str = "",
    container: Container = Depends(get_container),
) -> ApprovedMapping:
    pending = container.review_store.get(signature_hash)
    if pending is None:
        raise HTTPException(
            status_code=404,
            detail=f"pending mapping review not found: {signature_hash}",
        )
    return container.mapping_resolution.confirm(
        signature_hash,
        candidate,
        reviewer=reviewer,
        parser_family=pending.parser_family,
    )


@router.get("/api/mappings", response_model=list[ApprovedMapping])
def list_approved_mappings(container: Container = Depends(get_container)) -> list[ApprovedMapping]:
    return container.mapping_registry.list_active()
