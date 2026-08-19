"""Strict HTTP projections for canonical department administration."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.application.department_membership_service import PrimaryDepartmentAssignment
from app.domain.identity.departments import (
    Department,
    DepartmentReference,
    DepartmentStatus,
    MembershipStatus,
    UserDepartmentMembership,
)


class DepartmentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, use_enum_values=True)

    department_id: str
    department_code: str
    display_name: str
    status: DepartmentStatus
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

    @classmethod
    def from_domain(cls, value: DepartmentReference) -> "DepartmentReferenceResponse":
        return cls(
            department_id=value.department_id,
            department_code=value.department_code,
            display_name=value.display_name,
            status=value.status,
        )


class MembershipResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, use_enum_values=True)

    membership_id: str
    user_id: str
    department_id: str
    is_primary: bool
    status: MembershipStatus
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
            status=value.status,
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


class UpdateDepartmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0)
    department_code: str | None = Field(default=None, min_length=1, max_length=64)
    display_name: str | None = Field(default=None, min_length=1, max_length=128)
    status: DepartmentStatus | None = None

    @model_validator(mode="after")
    def require_change(self) -> "UpdateDepartmentRequest":
        if self.department_code is None and self.display_name is None and self.status is None:
            raise ValueError("at least one department field is required")
        return self


class SetPrimaryDepartmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    department_id: str = Field(min_length=1, max_length=64)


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
