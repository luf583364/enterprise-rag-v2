"""Formal Batch 2 Role, Capability Catalog, and assignment administration API."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, status

from app.api.auth import get_identity_service, require_any_capability, require_capability
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.identity_service import IdentityService
from app.application.access.role_management_service import (
    ROLE_ASSIGN_CAPABILITY,
    ROLE_CONTROL_CAPABILITY,
    AuthorizationChangePreview,
    RoleManagementService,
    RoleSummary,
    UserRoleOverview,
)
from app.domain.authorization.roles import (
    Role,
    RoleLifecycleOperation,
    RoleStatus,
    UserRoleAssignment,
)
from app.core.config import get_settings
from app.infrastructure.persistence.role_store import RoleStoreConflict
from app.schemas.authorization import (
    AssignRoleRequest,
    AssignmentChangePreviewRequest,
    AuthorizationBlockerResponse,
    AuthorizationChangePreviewResponse,
    CapabilityDefinitionResponse,
    CreateRoleRequest,
    DeleteArchivedRoleRequest,
    RevokeRoleRequest,
    RoleAssignmentResponse,
    RoleCapabilitiesResponse,
    RoleChangePreviewRequest,
    RoleListResponse,
    RoleMemberResponse,
    RoleMembersResponse,
    RoleResponse,
    RoleStatusChangeRequest,
    SetRoleCapabilitiesRequest,
    UpdateRoleAssignmentRequest,
    UpdateRoleRequest,
    UserRolesResponse,
)

router = APIRouter(prefix="/api/admin", tags=["role-authorization"])

require_role_control = require_capability(ROLE_CONTROL_CAPABILITY)
require_role_assign = require_capability(ROLE_ASSIGN_CAPABILITY)
require_role_read_or_assign = require_any_capability(
    ROLE_CONTROL_CAPABILITY,
    ROLE_ASSIGN_CAPABILITY,
)


def get_role_management_service(
    identities: IdentityService = Depends(get_identity_service),
) -> RoleManagementService:
    return identities.roles


@router.get("/capabilities", response_model=list[CapabilityDefinitionResponse])
def list_capabilities(
    principal: AuthorizationContext = Depends(require_role_control),
    service: RoleManagementService = Depends(get_role_management_service),
) -> list[CapabilityDefinitionResponse]:
    return [
        CapabilityDefinitionResponse.from_domain(item) for item in service.catalog(actor=principal)
    ]


@router.get("/roles", response_model=RoleListResponse)
def list_roles(
    archived: bool = False,
    principal: AuthorizationContext = Depends(require_role_control),
    service: RoleManagementService = Depends(get_role_management_service),
) -> RoleListResponse:
    enabled = get_settings().flags.role_archive_v1
    if archived:
        _require_role_archive()
    return RoleListResponse(
        items=[
            _role_response(item)
            for item in service.list_roles(actor=principal)
            if bool(item.role.archived_at) == archived
        ],
        archive_enabled=enabled,
    )


@router.post("/roles", response_model=RoleResponse, status_code=status.HTTP_201_CREATED)
def create_role(
    payload: CreateRoleRequest,
    principal: AuthorizationContext = Depends(require_role_control),
    service: RoleManagementService = Depends(get_role_management_service),
) -> RoleResponse:
    try:
        role = service.create_role(
            actor=principal,
            key=payload.key,
            name=payload.name,
            description=payload.description,
            capability_keys=payload.capability_keys,
            reason=payload.reason,
        )
        return _role_response(service.get_role(actor=principal, role_id=role.role_id))
    except RoleStoreConflict as exc:
        raise _role_error(exc) from None


@router.get("/roles/{role_id}", response_model=RoleResponse)
def get_role(
    role_id: str,
    principal: AuthorizationContext = Depends(require_role_control),
    service: RoleManagementService = Depends(get_role_management_service),
) -> RoleResponse:
    try:
        return _role_response(service.get_role(actor=principal, role_id=role_id))
    except RoleStoreConflict as exc:
        raise _role_error(exc) from None


@router.patch("/roles/{role_id}", response_model=RoleResponse)
def update_role(
    role_id: str,
    payload: UpdateRoleRequest,
    principal: AuthorizationContext = Depends(require_role_control),
    service: RoleManagementService = Depends(get_role_management_service),
) -> RoleResponse:
    try:
        service.update_role(
            actor=principal,
            role_id=role_id,
            name=payload.name,
            description=payload.description,
            expected_version=payload.expected_version,
            reason=payload.reason,
        )
        return _role_response(service.get_role(actor=principal, role_id=role_id))
    except RoleStoreConflict as exc:
        raise _role_error(exc) from None


@router.post("/roles/{role_id}/activate", response_model=RoleResponse)
def activate_role(
    role_id: str,
    payload: RoleStatusChangeRequest,
    principal: AuthorizationContext = Depends(require_role_control),
    service: RoleManagementService = Depends(get_role_management_service),
) -> RoleResponse:
    return _set_role_status(
        role_id=role_id,
        payload=payload,
        target=RoleStatus.ACTIVE,
        principal=principal,
        service=service,
    )


@router.post("/roles/{role_id}/deactivate", response_model=RoleResponse)
def deactivate_role(
    role_id: str,
    payload: RoleStatusChangeRequest,
    principal: AuthorizationContext = Depends(require_role_control),
    service: RoleManagementService = Depends(get_role_management_service),
) -> RoleResponse:
    return _set_role_status(
        role_id=role_id,
        payload=payload,
        target=RoleStatus.DISABLED,
        principal=principal,
        service=service,
    )


def _require_role_archive() -> None:
    if not get_settings().flags.role_archive_v1:
        raise HTTPException(
            status_code=404,
            detail={"code": "ROLE_ARCHIVE_DISABLED", "message": "角色归档功能未开启。"},
        )


@router.post("/roles/{role_id}/archive", response_model=RoleResponse)
def archive_role(
    role_id: str,
    payload: RoleStatusChangeRequest,
    principal: AuthorizationContext = Depends(require_role_control),
    service: RoleManagementService = Depends(get_role_management_service),
) -> RoleResponse:
    _change_role_lifecycle(role_id, "archive", payload, principal, service)
    return _role_response(service.get_role(actor=principal, role_id=role_id))


@router.post("/roles/{role_id}/restore", response_model=RoleResponse)
def restore_role(
    role_id: str,
    payload: RoleStatusChangeRequest,
    principal: AuthorizationContext = Depends(require_role_control),
    service: RoleManagementService = Depends(get_role_management_service),
) -> RoleResponse:
    _change_role_lifecycle(role_id, "restore", payload, principal, service)
    return _role_response(service.get_role(actor=principal, role_id=role_id))


@router.delete("/roles/{role_id}", status_code=204)
def delete_archived_role(
    role_id: str,
    payload: DeleteArchivedRoleRequest,
    principal: AuthorizationContext = Depends(require_role_control),
    service: RoleManagementService = Depends(get_role_management_service),
) -> None:
    _change_role_lifecycle(role_id, "delete", payload, principal, service)


def _change_role_lifecycle(
    role_id: str,
    operation: RoleLifecycleOperation,
    payload: RoleStatusChangeRequest | DeleteArchivedRoleRequest,
    principal: AuthorizationContext,
    service: RoleManagementService,
) -> Role:
    _require_role_archive()
    try:
        return service.change_role_lifecycle(
            actor=principal,
            role_id=role_id,
            operation=operation,
            expected_version=payload.expected_version,
            reason=payload.reason,
            confirm_key=getattr(payload, "confirm_key", None),
        )
    except RoleStoreConflict as exc:
        raise _role_error(exc) from None


@router.get("/roles/{role_id}/capabilities", response_model=RoleCapabilitiesResponse)
def list_role_capabilities(
    role_id: str,
    principal: AuthorizationContext = Depends(require_role_control),
    service: RoleManagementService = Depends(get_role_management_service),
) -> RoleCapabilitiesResponse:
    try:
        _, capabilities = service.list_role_capabilities(actor=principal, role_id=role_id)
        summary = service.get_role(actor=principal, role_id=role_id)
        return RoleCapabilitiesResponse(
            role=_role_response(summary),
            capabilities=[CapabilityDefinitionResponse.from_domain(item) for item in capabilities],
        )
    except RoleStoreConflict as exc:
        raise _role_error(exc) from None


@router.put("/roles/{role_id}/capabilities", response_model=RoleCapabilitiesResponse)
def set_role_capabilities(
    role_id: str,
    payload: SetRoleCapabilitiesRequest,
    principal: AuthorizationContext = Depends(require_role_control),
    service: RoleManagementService = Depends(get_role_management_service),
) -> RoleCapabilitiesResponse:
    try:
        service.set_role_capabilities(
            actor=principal,
            role_id=role_id,
            capability_keys=payload.capability_keys,
            expected_version=payload.expected_version,
            reason=payload.reason,
        )
        return list_role_capabilities(role_id, principal, service)
    except RoleStoreConflict as exc:
        raise _role_error(exc) from None


@router.get("/roles/{role_id}/users", response_model=RoleMembersResponse)
def list_role_members(
    role_id: str,
    principal: AuthorizationContext = Depends(require_role_control),
    service: RoleManagementService = Depends(get_role_management_service),
) -> RoleMembersResponse:
    try:
        members = service.list_role_members(actor=principal, role_id=role_id)
        items = [
            RoleMemberResponse(
                user_id=item.user.user_id,
                username=item.user.username,
                display_name=item.user.display_name,
                status=item.user.status,
                assignment=RoleAssignmentResponse.from_domain(
                    item.assignment,
                    role=item.role,
                    effective=item.effective,
                ),
            )
            for item in members
        ]
        return RoleMembersResponse(items=items, total=len(items))
    except RoleStoreConflict as exc:
        raise _role_error(exc) from None


@router.get("/users/{user_id}/roles", response_model=UserRolesResponse)
def list_user_roles(
    user_id: str,
    principal: AuthorizationContext = Depends(require_role_read_or_assign),
    service: RoleManagementService = Depends(get_role_management_service),
) -> UserRolesResponse:
    try:
        return _user_roles_response(service.user_roles(actor=principal, user_id=user_id))
    except RoleStoreConflict as exc:
        raise _role_error(exc) from None


@router.post(
    "/users/{user_id}/roles",
    response_model=RoleAssignmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def assign_user_role(
    user_id: str,
    payload: AssignRoleRequest,
    principal: AuthorizationContext = Depends(require_role_assign),
    service: RoleManagementService = Depends(get_role_management_service),
) -> RoleAssignmentResponse:
    try:
        assignment = service.assign_role(
            actor=principal,
            user_id=user_id,
            role_id=payload.role_id,
            valid_from=payload.valid_from,
            valid_until=payload.valid_until,
            expected_role_version=payload.expected_role_version,
            reason=payload.reason,
        )
        return _assignment_response(service, principal, assignment)
    except RoleStoreConflict as exc:
        raise _role_error(exc) from None


@router.patch("/users/{user_id}/roles/{role_id}", response_model=RoleAssignmentResponse)
def update_user_role_assignment(
    user_id: str,
    role_id: str,
    payload: UpdateRoleAssignmentRequest,
    principal: AuthorizationContext = Depends(require_role_assign),
    service: RoleManagementService = Depends(get_role_management_service),
) -> RoleAssignmentResponse:
    try:
        assignment = _required_assignment(service, principal, user_id, role_id)
        updated = service.update_assignment(
            actor=principal,
            assignment_id=assignment.assignment_id,
            valid_from=payload.valid_from,
            valid_until=payload.valid_until,
            expected_role_version=payload.expected_role_version,
            reason=payload.reason,
        )
        return _assignment_response(service, principal, updated)
    except RoleStoreConflict as exc:
        raise _role_error(exc) from None


@router.delete("/users/{user_id}/roles/{role_id}", response_model=RoleAssignmentResponse)
def revoke_user_role(
    user_id: str,
    role_id: str,
    payload: RevokeRoleRequest = Body(...),
    principal: AuthorizationContext = Depends(require_role_assign),
    service: RoleManagementService = Depends(get_role_management_service),
) -> RoleAssignmentResponse:
    try:
        assignment = _required_assignment(service, principal, user_id, role_id)
        role = service.store.get_role(role_id)
        if role is None:
            raise RoleStoreConflict("ROLE_NOT_FOUND", "role not found")
        effective = _assignment_response(service, principal, assignment).effective
        removed = service.revoke_assignment(
            actor=principal,
            assignment_id=assignment.assignment_id,
            expected_role_version=payload.expected_role_version,
            reason=payload.reason,
        )
        return RoleAssignmentResponse.from_domain(removed, role=role, effective=effective)
    except RoleStoreConflict as exc:
        raise _role_error(exc) from None


@router.post(
    "/roles/{role_id}/change-preview",
    response_model=AuthorizationChangePreviewResponse,
)
def preview_role_change(
    role_id: str,
    payload: RoleChangePreviewRequest,
    principal: AuthorizationContext = Depends(require_role_control),
    service: RoleManagementService = Depends(get_role_management_service),
) -> AuthorizationChangePreviewResponse:
    try:
        return _preview_response(
            service.preview_role_change(
                actor=principal,
                role_id=role_id,
                action=payload.action,
                capability_keys=payload.capability_keys,
            )
        )
    except RoleStoreConflict as exc:
        raise _role_error(exc) from None


@router.post(
    "/users/{user_id}/roles/{role_id}/change-preview",
    response_model=AuthorizationChangePreviewResponse,
)
def preview_assignment_change(
    user_id: str,
    role_id: str,
    payload: AssignmentChangePreviewRequest,
    principal: AuthorizationContext = Depends(require_role_assign),
    service: RoleManagementService = Depends(get_role_management_service),
) -> AuthorizationChangePreviewResponse:
    try:
        return _preview_response(
            service.preview_assignment_change(
                actor=principal,
                user_id=user_id,
                role_id=role_id,
                action=payload.action,
                valid_from=payload.valid_from,
                valid_until=payload.valid_until,
            )
        )
    except RoleStoreConflict as exc:
        raise _role_error(exc) from None


def _set_role_status(
    *,
    role_id: str,
    payload: RoleStatusChangeRequest,
    target: RoleStatus,
    principal: AuthorizationContext,
    service: RoleManagementService,
) -> RoleResponse:
    try:
        service.set_role_status(
            actor=principal,
            role_id=role_id,
            status=target,
            expected_version=payload.expected_version,
            reason=payload.reason,
        )
        return _role_response(service.get_role(actor=principal, role_id=role_id))
    except RoleStoreConflict as exc:
        raise _role_error(exc) from None


def _role_response(value: RoleSummary) -> RoleResponse:
    return RoleResponse.from_domain(
        value.role,
        capability_count=value.capability_count,
        member_count=value.member_count,
        archive_enabled=get_settings().flags.role_archive_v1,
    )


def _user_roles_response(value: UserRoleOverview) -> UserRolesResponse:
    roles_by_id = {role.role_id: role for role in value.roles}
    effective_ids = {role.role_id for role in value.effective.roles}
    assignments = [
        RoleAssignmentResponse.from_domain(
            assignment,
            role=roles_by_id[assignment.role_id],
            effective=assignment.role_id in effective_ids,
        )
        for assignment in value.assignments
        if assignment.role_id in roles_by_id
    ]
    return UserRolesResponse(
        user_id=value.user.user_id,
        status=value.user.status,
        roles=[item.role for item in assignments],
        assignments=assignments,
        capabilities=sorted(value.effective.capability_keys),
        authorization_revision=value.effective.authorization_revision,
        compatibility_role=value.user.role.value,
    )


def _required_assignment(
    service: RoleManagementService,
    principal: AuthorizationContext,
    user_id: str,
    role_id: str,
) -> UserRoleAssignment:
    overview = service.user_roles(actor=principal, user_id=user_id)
    assignment = next(
        (item for item in overview.assignments if item.role_id == role_id),
        None,
    )
    if assignment is None:
        raise RoleStoreConflict("ASSIGNMENT_NOT_FOUND", "role assignment not found")
    return assignment


def _assignment_response(
    service: RoleManagementService,
    principal: AuthorizationContext,
    assignment: UserRoleAssignment,
) -> RoleAssignmentResponse:
    overview = service.user_roles(actor=principal, user_id=assignment.user_id)
    role = next((item for item in overview.roles if item.role_id == assignment.role_id), None)
    if role is None:
        raise RoleStoreConflict("ROLE_NOT_FOUND", "role not found")
    effective = assignment.role_id in {item.role_id for item in overview.effective.roles}
    return RoleAssignmentResponse.from_domain(assignment, role=role, effective=effective)


def _preview_response(value: AuthorizationChangePreview) -> AuthorizationChangePreviewResponse:
    return AuthorizationChangePreviewResponse(
        allowed=value.allowed,
        affected_users=value.affected_users,
        active_users=value.active_users,
        inactive_users=value.inactive_users,
        added_capabilities=list(value.added_capabilities),
        removed_capabilities=list(value.removed_capabilities),
        affects_platform_manager=value.affects_platform_manager,
        blockers=[
            AuthorizationBlockerResponse(code=item.code, message=item.message)
            for item in value.blockers
        ],
    )


def _role_error(exc: RoleStoreConflict) -> HTTPException:
    detail: dict[str, object] = {"code": exc.code, "message": str(exc)}
    if exc.current_version is not None:
        detail["current_version"] = exc.current_version
    if exc.code in {"ROLE_NOT_FOUND", "USER_NOT_FOUND", "ASSIGNMENT_NOT_FOUND"}:
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)
