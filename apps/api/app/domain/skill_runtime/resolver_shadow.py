"""Immutable, non-executable audit contract for passive Skill Resolver Shadow."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel
from app.domain.skill_runtime.manifest import _validate_aware_timestamp
from app.domain.skill_runtime.selection import (
    VALIDATED_SKILL_SELECTION_V1_SCHEMA_VERSION,
    GoalSkillSelectionV1,
)

SKILL_RESOLVER_SHADOW_RECORD_V1_SCHEMA_VERSION = "skill-resolver-shadow-record.v1"
_SHA256_PATTERN = r"^[0-9a-f]{64}$"


class SkillSelectionValidationRefV1(ContractModel):
    validation_id: ContractId
    schema_version: Literal[VALIDATED_SKILL_SELECTION_V1_SCHEMA_VERSION] = (
        VALIDATED_SKILL_SELECTION_V1_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=_SHA256_PATTERN)


class _SkillResolverShadowRecordPayloadV1(ContractModel):
    shadow_id: ContractId
    request_id: ContractId
    trace_id: ContractId
    authorized_skill_snapshot_id: ContractId
    authorized_skill_snapshot_hash: str = Field(pattern=_SHA256_PATTERN)
    candidate_hash: str = Field(pattern=_SHA256_PATTERN)
    model_disposition: Literal["selected", "clarify", "no_match"] | None = None
    proposed_goal_skill_selections: tuple[GoalSkillSelectionV1, ...] = Field(
        default_factory=tuple,
        max_length=32,
    )
    validation_ref: SkillSelectionValidationRefV1 | None = None
    server_decision: Literal["accepted", "clarify", "rejected"]
    accepted_goal_skill_selections: tuple[GoalSkillSelectionV1, ...] = Field(
        default_factory=tuple,
        max_length=32,
    )
    safe_reason_codes: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=16)
    observed_at: datetime

    @field_validator("safe_reason_codes")
    @classmethod
    def _reason_codes_are_sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("Resolver Shadow reason codes must be sorted and unique")
        return value

    @field_validator("observed_at")
    @classmethod
    def _observed_at_is_aware(cls, value: datetime) -> datetime:
        _validate_aware_timestamp(value, field_name="observed_at")
        return value

    @model_validator(mode="after")
    def _record_is_closed(self) -> "_SkillResolverShadowRecordPayloadV1":
        if self.request_id != self.trace_id:
            raise ValueError("Resolver Shadow request_id must equal trace_id")
        if self.server_decision == "accepted":
            if self.validation_ref is None or not self.accepted_goal_skill_selections:
                raise ValueError("accepted Resolver Shadow requires validation and selections")
            if self.safe_reason_codes:
                raise ValueError("accepted Resolver Shadow cannot carry refusal reasons")
        elif self.accepted_goal_skill_selections:
            raise ValueError("non-accepted Resolver Shadow cannot carry accepted selections")
        if not set(self.accepted_goal_skill_selections) <= set(
            self.proposed_goal_skill_selections
        ):
            raise ValueError("Resolver Shadow accepted selections must be model-proposed")
        return self

class SkillResolverShadowRecordV1(_SkillResolverShadowRecordPayloadV1):
    """Safe audit projection; it cannot authorize, compile, schedule, or execute."""

    schema_version: Literal[SKILL_RESOLVER_SHADOW_RECORD_V1_SCHEMA_VERSION] = (
        SKILL_RESOLVER_SHADOW_RECORD_V1_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def build(cls, **values: object) -> "SkillResolverShadowRecordV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _SkillResolverShadowRecordPayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "SkillResolverShadowRecordV1":
        payload = _SkillResolverShadowRecordPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Resolver Shadow record content hash mismatch")
        return self
