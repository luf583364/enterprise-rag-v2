"""HTTP contracts for the formal Batch 2 RBAC control plane."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domain.authorization.capabilities import CapabilityDefinition
from app.domain.authorization.roles import Role, RoleStatus, RoleType, UserRoleAssignment
from app.domain.identity.models import UserStatus


class CapabilityDefinitionResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    key: str
    module: str
    name: str
    description: str
    risk_level: str
    builtin: bool

    @classmethod
    def from_domain(cls, value: CapabilityDefinition) -> "CapabilityDefinitionResponse":
        return cls(
            key=value.key,
            module=value.module,
            name=value.name,
            description=value.description,
            risk_level=value.risk_level.value,
            builtin=value.builtin,
        )


class RoleReferenceResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    id: str
    key: str
    name: str
    type: RoleType
    status: RoleStatus
    protected: bool

    @classmethod
    def from_domain(cls, value: Role) -> "RoleReferenceResponse":
        return cls(
            id=value.role_id,
            key=value.key,
            name=value.name,
            type=value.role_type,
            status=value.status,
            protected=value.protected,
        )


class RoleActionAvailabilityResponse(BaseModel):
    allowed: bool
    reason: str | None = None


class RoleResponse(RoleReferenceResponse):
    description: str
    version: int
    created_by: str
    created_at: datetime
    updated_at: datetime
    capability_count: int = 0
    member_count: int = 0
    archived_at: datetime | None = None
    actions: dict[str, RoleActionAvailabilityResponse] = Field(default_factory=dict)

    @classmethod
    def from_domain(
        cls,
        value: Role,
        *,
        capability_count: int = 0,
        member_count: int = 0,
        archive_enabled: bool = False,
    ) -> "RoleResponse":
        mutable = value.role_type is RoleType.CUSTOM and not value.protected
        archived = value.archived_at is not None
        decisions = {
            "edit": mutable and not archived,
            "set_capabilities": mutable and not archived,
            "activate": mutable and not archived and value.status is RoleStatus.DISABLED,
            "deactivate": mutable and not archived and value.status is RoleStatus.ACTIVE,
            "archive": archive_enabled
            and mutable
            and not archived
            and value.status is RoleStatus.DISABLED,
            "restore": archive_enabled and mutable and archived,
            "delete": archive_enabled and mutable and archived and member_count == 0,
        }
        return cls(
            **RoleReferenceResponse.from_domain(value).model_dump(),
            description=value.description,
            version=value.version,
            created_by=value.created_by,
            created_at=value.created_at,
            updated_at=value.updated_at,
            capability_count=capability_count,
            member_count=member_count,
            archived_at=value.archived_at,
            actions={
                key: RoleActionAvailabilityResponse(
                    allowed=allowed,
                    reason=None
                    if allowed
                    else (
                        "内置或受保护角色不可执行此操作。"
                        if not mutable
                        else "仍有成员分配，请在成员页撤销全部分配后删除。"
                        if key == "delete" and archived and member_count
                        else "请先停用角色，再归档。"
                        if key == "archive" and not archived and value.status is RoleStatus.ACTIVE
                        else "角色已归档，请先恢复。"
                        if archived
                        and key in {"edit", "set_capabilities", "activate", "deactivate"}
                        else "当前状态不支持此操作，或归档功能未开启。"
                    ),
                )
                for key, allowed in decisions.items()
            },
        )


class RoleListResponse(BaseModel):
    items: list[RoleResponse]
    archive_enabled: bool = False


class RoleCapabilitiesResponse(BaseModel):
    role: RoleResponse
    capabilities: list[CapabilityDefinitionResponse]


class RoleAssignmentResponse(BaseModel):
    assignment_id: str
    user_id: str
    role: RoleReferenceResponse
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    assigned_by: str
    reason: str
    created_at: datetime
    updated_at: datetime
    effective: bool

    @classmethod
    def from_domain(
        cls,
        value: UserRoleAssignment,
        *,
        role: Role,
        effective: bool,
    ) -> "RoleAssignmentResponse":
        return cls(
            assignment_id=value.assignment_id,
            user_id=value.user_id,
            role=RoleReferenceResponse.from_domain(role),
            valid_from=value.valid_from,
            valid_until=value.valid_until,
            assigned_by=value.assigned_by,
            reason=value.reason,
            created_at=value.created_at,
            updated_at=value.updated_at,
            effective=effective,
        )


class RoleMemberResponse(BaseModel):
    user_id: str
    username: str
    display_name: str
    status: UserStatus
    assignment: RoleAssignmentResponse


class RoleMembersResponse(BaseModel):
    items: list[RoleMemberResponse]
    total: int


class UserRolesResponse(BaseModel):
    user_id: str
    status: UserStatus
    roles: list[RoleReferenceResponse]
    assignments: list[RoleAssignmentResponse]
    capabilities: list[str]
    authorization_revision: int
    compatibility_role: Literal["admin", "analyst", "viewer"]


class CreateRoleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=2, max_length=64, pattern=r"^[a-z][a-z0-9._-]*$")
    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=512)
    capability_keys: list[str] = Field(default_factory=list, max_length=256)
    reason: str = Field(min_length=3, max_length=256)

    @field_validator("key", "name", "description", "reason")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("capability_keys")
    @classmethod
    def unique_capabilities(cls, value: list[str]) -> list[str]:
        normalized = [item.strip() for item in value]
        if any(not item for item in normalized) or len(normalized) != len(set(normalized)):
            raise ValueError("capability keys must be non-empty and unique")
        return normalized


class UpdateRoleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=512)
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=256)

    @field_validator("name", "description", mode="before")
    @classmethod
    def strip_optional_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("reason")
    @classmethod
    def strip_reason(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def require_change(self) -> "UpdateRoleRequest":
        if self.name is None and self.description is None:
            raise ValueError("name or description is required")
        return self


class RoleStatusChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=256)

    @field_validator("reason")
    @classmethod
    def meaningful_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("reason must contain at least three non-padding characters")
        return value


class DeleteArchivedRoleRequest(RoleStatusChangeRequest):
    confirm_key: str = Field(min_length=1, max_length=64)


class SetRoleCapabilitiesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capability_keys: list[str] = Field(max_length=256)
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=256)

    @field_validator("capability_keys")
    @classmethod
    def unique_capabilities(cls, value: list[str]) -> list[str]:
        normalized = [item.strip() for item in value]
        if any(not item for item in normalized) or len(normalized) != len(set(normalized)):
            raise ValueError("capability keys must be non-empty and unique")
        return normalized


class AssignRoleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_id: str = Field(min_length=1, max_length=64)
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    expected_role_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=256)

    @model_validator(mode="after")
    def validate_window(self) -> "AssignRoleRequest":
        if (
            self.valid_from is not None
            and self.valid_until is not None
            and self.valid_until <= self.valid_from
        ):
            raise ValueError("valid_until must be later than valid_from")
        return self


class UpdateRoleAssignmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    valid_from: datetime | None = None
    valid_until: datetime | None = None
    expected_role_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=256)

    @model_validator(mode="after")
    def validate_window(self) -> "UpdateRoleAssignmentRequest":
        if (
            self.valid_from is not None
            and self.valid_until is not None
            and self.valid_until <= self.valid_from
        ):
            raise ValueError("valid_until must be later than valid_from")
        return self


class RevokeRoleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_role_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=256)


class RoleChangePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["SET_CAPABILITIES", "DEACTIVATE"]
    capability_keys: list[str] | None = None

    @model_validator(mode="after")
    def validate_action_payload(self) -> "RoleChangePreviewRequest":
        if self.action == "SET_CAPABILITIES" and self.capability_keys is None:
            raise ValueError("capability_keys are required for SET_CAPABILITIES")
        if self.action == "DEACTIVATE" and self.capability_keys is not None:
            raise ValueError("capability_keys are not accepted for DEACTIVATE")
        return self


class AssignmentChangePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["REVOKE", "UPDATE_VALIDITY"]
    valid_from: datetime | None = None
    valid_until: datetime | None = None


class AuthorizationBlockerResponse(BaseModel):
    code: str
    message: str


class AuthorizationChangePreviewResponse(BaseModel):
    allowed: bool
    affected_users: int
    active_users: int
    inactive_users: int
    added_capabilities: list[str]
    removed_capabilities: list[str]
    affects_platform_manager: bool
    blockers: list[AuthorizationBlockerResponse]
