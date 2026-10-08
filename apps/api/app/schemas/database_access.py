"""Strict, connection-detail-free database authorization API contracts."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.knowledge_base.access_grants import GrantStatus, GrantSubjectType


class DatabaseSourceResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str
    display_name: str
    status: Literal["draft", "enabled", "disabled"]
    source_kind: Literal["query_connection", "analytics_source"]
    capabilities: tuple[str, ...]


class DatabaseQueryGrantResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)
    grant_id: str
    resource_type: Literal["DATABASE_SOURCE"] = "DATABASE_SOURCE"
    resource_id: str
    subject_type: GrantSubjectType
    subject_id: str
    capability: Literal["QUERY"] = "QUERY"
    status: GrantStatus
    valid_from: datetime | None
    valid_until: datetime | None
    grant_reason: str | None
    revoked_at: datetime | None
    revoked_by: str | None
    revision: int
    created_at: datetime
    created_by: str
    updated_at: datetime
    updated_by: str


class UpsertDatabaseQueryGrantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject_type: GrantSubjectType
    subject_id: str = Field(min_length=1, max_length=64)
    status: GrantStatus = GrantStatus.ACTIVE
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    grant_reason: str = Field(min_length=3, max_length=256)

    @model_validator(mode="after")
    def validate_window(self):
        for value in (self.valid_from, self.valid_until):
            if value is not None and (value.tzinfo is None or value.utcoffset() is None):
                raise ValueError("validity timestamps must include timezone")
        if self.subject_type is GrantSubjectType.USER and self.valid_until is None:
            raise ValueError("user grant requires valid_until")
        if self.valid_from and self.valid_until and self.valid_until <= self.valid_from:
            raise ValueError("valid_until must be later than valid_from")
        return self
