"""Current-session administrator routes for canonical departments."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.auth import require_authenticated
from app.application.department_membership_service import (
    DepartmentAdministrationForbidden,
    DepartmentMembershipService,
)
from app.core.config import Settings, get_settings
from app.domain.identity.departments import (
    DepartmentCodeConflictError,
    DepartmentIdentityError,
    DepartmentMembershipIntegrityError,
    DepartmentNotFoundError,
    DepartmentRevisionConflictError,
    DepartmentStatus,
    DepartmentUnavailableError,
    UserNotFoundError,
)
from app.domain.identity.models import IdentityPrincipal
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.department_membership_store import DepartmentMembershipStore
from app.schemas.departments import (
    CreateDepartmentRequest,
    DepartmentResponse,
    PrimaryDepartmentAssignmentResponse,
    SetPrimaryDepartmentRequest,
    UpdateDepartmentRequest,
)

router = APIRouter(prefix="/api/admin", tags=["department-admin"])


def get_department_membership_service(
    settings: Settings = Depends(get_settings),
) -> DepartmentMembershipService:
    return _department_membership_service(settings.database_url)


@lru_cache
def _department_membership_service(database_url: str) -> DepartmentMembershipService:
    if database_url.startswith("sqlite:///"):
        path = Path(database_url[len("sqlite:///") :])
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)
    engine = make_engine(database_url)
    init_db(engine)
    return DepartmentMembershipService(DepartmentMembershipStore(make_session_factory(engine)))


@router.get("/departments", response_model=list[DepartmentResponse])
def list_departments(
    department_status: DepartmentStatus | None = Query(default=None, alias="status"),
    principal: IdentityPrincipal = Depends(require_authenticated),
    service: DepartmentMembershipService = Depends(get_department_membership_service),
) -> list[DepartmentResponse]:
    try:
        return [
            DepartmentResponse.from_domain(item)
            for item in service.list_departments(actor=principal, status=department_status)
        ]
    except DepartmentAdministrationForbidden:
        raise _admin_required() from None


@router.post(
    "/departments",
    response_model=DepartmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_department(
    payload: CreateDepartmentRequest,
    principal: IdentityPrincipal = Depends(require_authenticated),
    service: DepartmentMembershipService = Depends(get_department_membership_service),
) -> DepartmentResponse:
    try:
        return DepartmentResponse.from_domain(
            service.create_department(actor=principal, **payload.model_dump())
        )
    except DepartmentAdministrationForbidden:
        raise _admin_required() from None
    except (DepartmentIdentityError, ValueError) as exc:
        raise _department_error(exc) from None


@router.patch("/departments/{department_id}", response_model=DepartmentResponse)
def update_department(
    department_id: str,
    payload: UpdateDepartmentRequest,
    principal: IdentityPrincipal = Depends(require_authenticated),
    service: DepartmentMembershipService = Depends(get_department_membership_service),
) -> DepartmentResponse:
    try:
        return DepartmentResponse.from_domain(
            service.update_department(
                department_id,
                actor=principal,
                **payload.model_dump(exclude_unset=True),
            )
        )
    except DepartmentAdministrationForbidden:
        raise _admin_required() from None
    except (DepartmentIdentityError, ValueError) as exc:
        raise _department_error(exc) from None


@router.put(
    "/users/{user_id}/primary-department",
    response_model=PrimaryDepartmentAssignmentResponse,
)
def set_primary_department(
    user_id: str,
    payload: SetPrimaryDepartmentRequest,
    principal: IdentityPrincipal = Depends(require_authenticated),
    service: DepartmentMembershipService = Depends(get_department_membership_service),
) -> PrimaryDepartmentAssignmentResponse:
    try:
        return PrimaryDepartmentAssignmentResponse.from_domain(
            service.set_primary_department(
                actor=principal,
                user_id=user_id,
                department_id=payload.department_id,
            )
        )
    except DepartmentAdministrationForbidden:
        raise _admin_required() from None
    except (DepartmentIdentityError, ValueError) as exc:
        raise _department_error(exc) from None


@router.delete(
    "/users/{user_id}/primary-department",
    response_model=PrimaryDepartmentAssignmentResponse,
)
def clear_primary_department(
    user_id: str,
    principal: IdentityPrincipal = Depends(require_authenticated),
    service: DepartmentMembershipService = Depends(get_department_membership_service),
) -> PrimaryDepartmentAssignmentResponse:
    try:
        return PrimaryDepartmentAssignmentResponse.from_domain(
            service.clear_primary_department(actor=principal, user_id=user_id)
        )
    except DepartmentAdministrationForbidden:
        raise _admin_required() from None
    except (DepartmentIdentityError, ValueError) as exc:
        raise _department_error(exc) from None


def _admin_required() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="session administrator required",
    )


def _department_error(exc: Exception) -> HTTPException:
    if isinstance(exc, (DepartmentNotFoundError, UserNotFoundError)):
        return HTTPException(status_code=404, detail=getattr(exc, "code", "not_found"))
    if isinstance(
        exc,
        (
            DepartmentCodeConflictError,
            DepartmentRevisionConflictError,
            DepartmentUnavailableError,
            DepartmentMembershipIntegrityError,
        ),
    ):
        return HTTPException(status_code=409, detail=getattr(exc, "code", "conflict"))
    return HTTPException(status_code=422, detail="invalid_department_request")
