"""Current-session administrator routes for canonical departments."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.auth import require_session_capability
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.department_membership_service import (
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
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.department_membership_store import DepartmentMembershipStore
from app.schemas.departments import (
    CreateMembershipRequest,
    CreateDepartmentRequest,
    DepartmentResponse,
    MembershipWithDepartmentResponse,
    PrimaryDepartmentAssignmentResponse,
    SetPrimaryDepartmentRequest,
    UpdateMembershipRequest,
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
    actor: AuthorizationContext = Depends(require_session_capability("identity.department.read")),
    service: DepartmentMembershipService = Depends(get_department_membership_service),
) -> list[DepartmentResponse]:
    try:
        return [
            DepartmentResponse.from_domain(item)
            for item in service.list_departments(actor=actor, status=department_status)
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
    actor: AuthorizationContext = Depends(require_session_capability("identity.department.manage")),
    service: DepartmentMembershipService = Depends(get_department_membership_service),
) -> DepartmentResponse:
    try:
        return DepartmentResponse.from_domain(
            service.create_department(actor=actor, **payload.model_dump())
        )
    except DepartmentAdministrationForbidden:
        raise _admin_required() from None
    except (DepartmentIdentityError, ValueError) as exc:
        raise _department_error(exc) from None


@router.patch("/departments/{department_id}", response_model=DepartmentResponse)
def update_department(
    department_id: str,
    payload: UpdateDepartmentRequest,
    actor: AuthorizationContext = Depends(require_session_capability("identity.department.manage")),
    service: DepartmentMembershipService = Depends(get_department_membership_service),
) -> DepartmentResponse:
    try:
        return DepartmentResponse.from_domain(
            service.update_department(
                department_id,
                actor=actor,
                **payload.model_dump(exclude_unset=True),
                set_parent="parent_id" in payload.model_fields_set,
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
    actor: AuthorizationContext = Depends(require_session_capability("identity.department.assign")),
    service: DepartmentMembershipService = Depends(get_department_membership_service),
) -> PrimaryDepartmentAssignmentResponse:
    try:
        return PrimaryDepartmentAssignmentResponse.from_domain(
            service.set_primary_department(
                actor=actor,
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
    actor: AuthorizationContext = Depends(require_session_capability("identity.department.assign")),
    service: DepartmentMembershipService = Depends(get_department_membership_service),
) -> PrimaryDepartmentAssignmentResponse:
    try:
        return PrimaryDepartmentAssignmentResponse.from_domain(
            service.clear_primary_department(actor=actor, user_id=user_id)
        )
    except DepartmentAdministrationForbidden:
        raise _admin_required() from None
    except (DepartmentIdentityError, ValueError) as exc:
        raise _department_error(exc) from None


@router.get(
    "/users/{user_id}/memberships",
    response_model=list[MembershipWithDepartmentResponse],
)
def list_user_memberships(
    user_id: str,
    actor: AuthorizationContext = Depends(require_session_capability("identity.department.read")),
    service: DepartmentMembershipService = Depends(get_department_membership_service),
) -> list[MembershipWithDepartmentResponse]:
    try:
        references = {
            department.department_id: department
            for department in service.list_departments(actor=actor)
        }
        return [
            MembershipWithDepartmentResponse.from_domain(
                membership, references[membership.department_id]
            )
            for membership in service.list_memberships(actor=actor, user_id=user_id)
            if membership.department_id in references
        ]
    except DepartmentAdministrationForbidden:
        raise _admin_required() from None
    except (DepartmentIdentityError, ValueError) as exc:
        raise _department_error(exc) from None


@router.post(
    "/users/{user_id}/memberships",
    response_model=MembershipWithDepartmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_user_membership(
    user_id: str,
    payload: CreateMembershipRequest,
    actor: AuthorizationContext = Depends(require_session_capability("identity.department.assign")),
    service: DepartmentMembershipService = Depends(get_department_membership_service),
) -> MembershipWithDepartmentResponse:
    try:
        membership = service.assign_membership(
            actor=actor,
            user_id=user_id,
            **payload.model_dump(),
        )
        department = next(
            item
            for item in service.list_departments(actor=actor)
            if item.department_id == membership.department_id
        )
        return MembershipWithDepartmentResponse.from_domain(membership, department)
    except DepartmentAdministrationForbidden:
        raise _admin_required() from None
    except (DepartmentIdentityError, ValueError) as exc:
        raise _department_error(exc) from None


@router.patch(
    "/users/{user_id}/memberships/{membership_id}",
    response_model=MembershipWithDepartmentResponse,
)
def update_user_membership(
    user_id: str,
    membership_id: str,
    payload: UpdateMembershipRequest,
    actor: AuthorizationContext = Depends(require_session_capability("identity.department.assign")),
    service: DepartmentMembershipService = Depends(get_department_membership_service),
) -> MembershipWithDepartmentResponse:
    try:
        membership = service.update_membership(
            membership_id,
            actor=actor,
            **payload.model_dump(exclude_unset=True),
            valid_from_set="valid_from" in payload.model_fields_set,
            valid_until_set="valid_until" in payload.model_fields_set,
        )
        if membership.user_id != user_id:
            raise DepartmentNotFoundError()
        department = next(
            item
            for item in service.list_departments(actor=actor)
            if item.department_id == membership.department_id
        )
        return MembershipWithDepartmentResponse.from_domain(membership, department)
    except StopIteration:
        raise HTTPException(status_code=409, detail="membership_department_unavailable") from None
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
