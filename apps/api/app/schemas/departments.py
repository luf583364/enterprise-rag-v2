"""Strict HTTP projections for canonical department administration."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.application.access.department_membership_service import PrimaryDepartmentAssignment
from app.domain.identity.departments import (
    Department,
    DepartmentReference,
    DepartmentStatus,
    MembershipStatus,
    MembershipType,
    UserDepartmentMembership,
)


class DepartmentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, use_enum_values=True)

    department_id: str
    department_code: str
    display_name: str
    status: DepartmentStatus
    parent_id: str | None
    sort_order: int
    revision: int
    created_at: datetime
    updated_at: datetime
    created_by: str
    updated_by: str

    @classmethod
    def from_domain(cls, value: Department) -> "DepartmentResponse":
        return (
            cls(**value.__dict__)
            if hasattr(value, "__dict__")
            else cls(
                department_id=value.department_id,
                department_code=value.department_code,
                display_name=value.display_name,
                status=value.status,
                parent_id=value.parent_id,
                sort_order=value.sort_order,
                revision=value.revision,
                created_at=value.created_at,
                updated_at=value.updated_at,
                created_by=value.created_by,
                updated_by=value.updated_by,
            )
        )


class DepartmentReferenceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, use_enum_values=True)

    department_id: str
    department_code: str
    display_name: str
    status: DepartmentStatus
    parent_id: str | None
    sort_order: int

    @classmethod
    def from_domain(cls, value: DepartmentReference) -> "DepartmentReferenceResponse":
        return cls(
            department_id=value.department_id,
            department_code=value.department_code,
            display_name=value.display_name,
            status=value.status,
            parent_id=value.parent_id,
            sort_order=value.sort_order,
        )


class MembershipResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, use_enum_values=True)

    membership_id: str
    user_id: str
    department_id: str
    is_primary: bool
    membership_type: MembershipType
    access_enabled: bool
    status: MembershipStatus
    valid_from: datetime | None
    valid_until: datetime | None
    assigned_by: str
    assign_reason: str
    revision: int
    created_at: datetime
    updated_at: datetime
    created_by: str
    updated_by: str

    @classmethod
    def from_domain(cls, value: UserDepartmentMembership) -> "MembershipResponse":
        return cls(
            membership_id=value.membership_id,
            user_id=value.user_id,
            department_id=value.department_id,
            is_primary=value.is_primary,
            membership_type=value.membership_type,
            access_enabled=value.access_enabled,
            status=value.status,
            valid_from=value.valid_from,
            valid_until=value.valid_until,
            assigned_by=value.assigned_by,
            assign_reason=value.assign_reason,
            revision=value.revision,
            created_at=value.created_at,
            updated_at=value.updated_at,
            created_by=value.created_by,
            updated_by=value.updated_by,
        )


class CreateDepartmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_code: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=1, max_length=128)
    status: DepartmentStatus = DepartmentStatus.ACTIVE
    parent_id: str | None = Field(default=None, min_length=1, max_length=64)
    sort_order: int = Field(default=0, ge=0)


class UpdateDepartmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0)
    department_code: str | None = Field(default=None, min_length=1, max_length=64)
    display_name: str | None = Field(default=None, min_length=1, max_length=128)
    status: DepartmentStatus | None = None
    parent_id: str | None = Field(default=None, min_length=1, max_length=64)
    sort_order: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def require_change(self) -> "UpdateDepartmentRequest":
        if not (
            {"department_code", "display_name", "status", "parent_id", "sort_order"}
            & self.model_fields_set
        ):
            raise ValueError("at least one department field is required")
        return self


class SetPrimaryDepartmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: str = Field(min_length=1, max_length=64)


class CreateMembershipRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: str = Field(min_length=1, max_length=64)
    membership_type: MembershipType
    access_enabled: bool = False
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    assign_reason: str = Field(min_length=1, max_length=256)


class UpdateMembershipRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0)
    membership_type: MembershipType | None = None
    access_enabled: bool | None = None
    status: MembershipStatus | None = None
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    assign_reason: str | None = Field(default=None, min_length=1, max_length=256)

    @model_validator(mode="after")
    def require_change(self) -> "UpdateMembershipRequest":
        if not (
            {
                "membership_type",
                "access_enabled",
                "status",
                "valid_from",
                "valid_until",
                "assign_reason",
            }
            & self.model_fields_set
        ):
            raise ValueError("at least one membership field is required")
        return self


class MembershipWithDepartmentResponse(MembershipResponse):
    department: DepartmentReferenceResponse

    @classmethod
    def from_domain(
        cls,
        value: UserDepartmentMembership,
        department: DepartmentReference,
    ) -> "MembershipWithDepartmentResponse":
        return cls(
            **MembershipResponse.from_domain(value).model_dump(),
            department=DepartmentReferenceResponse.from_domain(department),
        )


class PrimaryDepartmentAssignmentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    user_id: str
    primary_department: DepartmentReferenceResponse | None
    membership: MembershipResponse | None

    @classmethod
    def from_domain(
        cls, value: PrimaryDepartmentAssignment
    ) -> "PrimaryDepartmentAssignmentResponse":
        return cls(
            user_id=value.user_id,
            primary_department=(
                DepartmentReferenceResponse.from_domain(value.primary_department)
                if value.primary_department is not None
                else None
            ),
            membership=(
                MembershipResponse.from_domain(value.membership)
                if value.membership is not None
                else None
            ),
        )
