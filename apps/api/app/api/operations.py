"""Session-admin read API for the payload-free operations snapshot."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status

from app.api.auth import require_admin, require_authenticated
from app.application.container import Container, get_container
from app.application.operation_snapshot_service import (
    OperationSnapshotNotFound,
    OperationSnapshotService,
    OperationSnapshotUnavailable,
)
from app.core.flags import require_flag
from app.domain.identity.models import IdentityPrincipal, UserRole
from app.domain.observability.operation_snapshot import OperationSnapshotV1

RequestIdPath = Annotated[
    str,
    Path(
        min_length=1,
        max_length=256,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:@+-]{0,255}$",
    ),
]


def require_operation_admin(
    principal: IdentityPrincipal = Depends(require_authenticated),
    _admin_gate: IdentityPrincipal = Depends(require_admin),
) -> IdentityPrincipal:
    """Require a real admin session; the legacy deployment key is insufficient."""

    if principal.role is not UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="administrator role required",
        )
    return principal


router = APIRouter(
    prefix="/api/admin/operations",
    tags=["operations"],
    dependencies=[
        Depends(require_flag("ui")),
        Depends(require_flag("observability")),
        Depends(require_operation_admin),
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
