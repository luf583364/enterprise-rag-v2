"""Session-admin read API for the payload-free operations snapshot."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status

from app.api.auth import require_session_capability
from app.application.bootstrap.container import Container, get_container
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.observability.operation_snapshot_service import (
    OperationSnapshotNotFound,
    OperationSnapshotService,
    OperationSnapshotUnavailable,
)
from app.application.observability.operation_review_service import OperationReviewService
from app.core.flags import require_flag
from app.domain.observability.operation_snapshot import OperationSnapshotV1
from app.domain.observability.operation_review import OperationReviewV1

RequestIdPath = Annotated[
    str,
    Path(
        min_length=1,
        max_length=256,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:@+-]{0,255}$",
    ),
]


def require_operation_audit_reader(
    actor: AuthorizationContext = Depends(require_session_capability("system.audit.read")),
) -> AuthorizationContext:
    """Require an interactive formal audit reader, never a role projection."""

    return actor


router = APIRouter(
    prefix="/api/admin/operations",
    tags=["operations"],
    dependencies=[
        Depends(require_flag("ui")),
        Depends(require_flag("observability")),
        Depends(require_operation_audit_reader),
    ],
)


def get_operation_snapshot_service(
    container: Container = Depends(get_container),
) -> OperationSnapshotService:
    service = getattr(container, "operation_snapshot_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "operation_snapshot_unavailable",
                "message": "Operation snapshot is unavailable.",
            },
        )
    return service


def get_operation_review_service(
    container: Container = Depends(get_container),
) -> OperationReviewService:
    service = getattr(container, "operation_review_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "operation_review_unavailable",
                "message": "Operation review is unavailable.",
            },
        )
    return service


@router.get("/requests/{request_id}/review", response_model=OperationReviewV1)
def request_review(
    request_id: RequestIdPath,
    service: OperationReviewService = Depends(get_operation_review_service),
) -> OperationReviewV1:
    try:
        return service.detail(request_id)
    except OperationSnapshotNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "operation_review_not_found",
                "message": "Operation review is unavailable.",
            },
        ) from exc
    except OperationSnapshotUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "operation_review_unavailable",
                "message": "Operation review is unavailable.",
            },
        ) from exc


@router.get("/requests/{request_id}", response_model=OperationSnapshotV1)
def request_detail(
    request_id: RequestIdPath,
    service: OperationSnapshotService = Depends(get_operation_snapshot_service),
) -> OperationSnapshotV1:
    try:
        return service.detail(request_id)
    except OperationSnapshotNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "operation_snapshot_not_found",
                "message": "Operation snapshot is unavailable.",
            },
        ) from exc
    except OperationSnapshotUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "operation_snapshot_unavailable",
                "message": "Operation snapshot is unavailable.",
            },
        ) from exc
