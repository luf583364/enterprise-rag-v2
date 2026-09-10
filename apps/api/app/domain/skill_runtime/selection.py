"""Untrusted model selection and pure snapshot-closure validation contracts."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel
from app.domain.skill_runtime.catalog import AuthorizedSkillSnapshotV1
from app.domain.skill_runtime.manifest import SkillPinV1, _validate_aware_timestamp

SKILL_SELECTION_CANDIDATE_V1_SCHEMA_VERSION = "skill-selection-candidate.v1"
VALIDATED_SKILL_SELECTION_V1_SCHEMA_VERSION = "validated-skill-selection.v1"

_SHA256_PATTERN = r"^[0-9a-f]{64}$"
_FORBIDDEN_SKILL_SELECTION_FIELDS = frozenset(
    {
        "actor_id",
        "approval",
        "authorization",
        "capability_id",
        "connector",
        "connector_id",
        "document_id",
        "execution_plan",
        "kb_id",
        "knowledge_base_id",
        "loop",
        "max_calls",
        "model",
        "model_name",
        "network",
        "parallelism",
        "policy",
        "prompt",
        "provider",
        "resource_id",
        "retry",
        "role",
        "scope_grant_hash",
        "scope_grant_id",
        "scope_grant",
        "sql",
        "tool",
        "tool_id",
        "tool_name",
    }
)


class SkillSelectionValidationError(ValueError):
    """Stable candidate rejection before any ExecutionPlan exists."""

    def __init__(self, code: str, *, path: str, detail: str) -> None:
        self.code = code
        self.path = path
        self.detail = detail
        super().__init__(f"{code} at {path}: {detail}")


class GoalSkillSelectionV1(ContractModel):
    goal_id: ContractId
    skill_pin: SkillPinV1


class _SkillSelectionCandidatePayloadV1(ContractModel):
    candidate_id: ContractId
    request_id: ContractId
    trace_id: ContractId
    authorized_skill_snapshot_id: ContractId
    authorized_skill_snapshot_hash: str = Field(pattern=_SHA256_PATTERN)
    disposition: Literal["selected", "clarify", "no_match"]
    goal_skill_selections: tuple[GoalSkillSelectionV1, ...] = Field(
        default_factory=tuple, max_length=32
    )
    unresolved_input_names: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=32)
    confidence: float | None = Field(default=None, ge=0, le=1)

    @field_validator("unresolved_input_names")
    @classmethod
    def _unresolved_names_are_sorted_and_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("unresolved input names must be sorted and unique")
        return value

    @model_validator(mode="after")
    def _candidate_disposition_is_closed(self) -> "_SkillSelectionCandidatePayloadV1":
        if self.request_id != self.trace_id:
            raise ValueError("request_id must equal trace_id")
        goal_ids = tuple(item.goal_id for item in self.goal_skill_selections)
        if len(goal_ids) != len(set(goal_ids)):
            raise ValueError("each Goal can select at most one Skill")
        if goal_ids != tuple(sorted(goal_ids)):
            raise ValueError("Goal Skill selections must be sorted by goal id")
        if self.disposition == "selected":
            if not self.goal_skill_selections:
                raise ValueError("selected candidate requires at least one Skill")
            if self.unresolved_input_names:
                raise ValueError("selected candidate cannot carry unresolved inputs")
        elif self.disposition == "clarify":
            if self.goal_skill_selections:
                raise ValueError("clarify candidate cannot select a Skill")
            if not self.unresolved_input_names:
                raise ValueError("clarify candidate requires unresolved inputs")
        elif self.goal_skill_selections or self.unresolved_input_names:
            raise ValueError("no_match candidate cannot select a Skill or carry unresolved inputs")
        return self


class SkillSelectionCandidateV1(_SkillSelectionCandidatePayloadV1):
    """Model-proposed data only; it is never an execution command."""

    schema_version: Literal[SKILL_SELECTION_CANDIDATE_V1_SCHEMA_VERSION] = (
        SKILL_SELECTION_CANDIDATE_V1_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def build(cls, **values: object) -> "SkillSelectionCandidateV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        _assert_no_forbidden_selection_field(values)
        payload = _SkillSelectionCandidatePayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "SkillSelectionCandidateV1":
        payload = _SkillSelectionCandidatePayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Skill selection candidate content hash mismatch")
        return self


class _ValidatedSkillSelectionPayloadV1(ContractModel):
    validation_id: ContractId
    candidate_id: ContractId
    candidate_hash: str = Field(pattern=_SHA256_PATTERN)
    authorized_skill_snapshot_id: ContractId
    authorized_skill_snapshot_hash: str = Field(pattern=_SHA256_PATTERN)
    validation_stage: Literal["catalog_snapshot_closure"] = "catalog_snapshot_closure"
    decision: Literal["accepted", "clarify", "rejected"]
    accepted_goal_skill_selections: tuple[GoalSkillSelectionV1, ...] = Field(
        default_factory=tuple,
        max_length=32,
    )
    safe_reason_codes: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=16)
    validated_at: datetime

    @field_validator("safe_reason_codes")
    @classmethod
    def _reason_codes_are_sorted_and_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("safe reason codes must be sorted and unique")
        return value

    @field_validator("validated_at")
    @classmethod
    def _validated_at_is_aware(cls, value: datetime) -> datetime:
        _validate_aware_timestamp(value, field_name="validated_at")
        return value

    @model_validator(mode="after")
    def _decision_is_closed(self) -> "_ValidatedSkillSelectionPayloadV1":
        if self.decision == "accepted" and not self.accepted_goal_skill_selections:
            raise ValueError("accepted selection requires selected Skills")
        if self.decision != "accepted" and self.accepted_goal_skill_selections:
            raise ValueError("non-accepted selection cannot carry selected Skills")
        return self


class ValidatedSkillSelectionV1(_ValidatedSkillSelectionPayloadV1):
    """Snapshot-closure validation output, still not an ExecutionPlan."""

    schema_version: Literal[VALIDATED_SKILL_SELECTION_V1_SCHEMA_VERSION] = (
        VALIDATED_SKILL_SELECTION_V1_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def build(cls, **values: object) -> "ValidatedSkillSelectionV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _ValidatedSkillSelectionPayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "ValidatedSkillSelectionV1":
        payload = _ValidatedSkillSelectionPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Validated Skill selection content hash mismatch")
        return self


def validate_skill_selection_candidate(
    candidate: SkillSelectionCandidateV1 | Mapping[str, Any],
    snapshot: AuthorizedSkillSnapshotV1,
    *,
    now: datetime,
) -> ValidatedSkillSelectionV1:
    """Fail closed unless an untrusted candidate exactly matches the safe snapshot.

    This pure guard verifies only request/snapshot/catalog closure and expiry. It does not
    compile or execute a plan, and a later Execution validator must still check
    current ScopeGrant, budget, and deterministic business-slot bindings.
    """

    _validate_aware_timestamp(now, field_name="now")
    if now >= snapshot.expires_at:
        raise SkillSelectionValidationError(
            "AUTHORIZED_SKILL_SNAPSHOT_EXPIRED",
            path="expires_at",
            detail="authorized Skill snapshot has expired",
        )

    raw_payload = (
        candidate.model_dump(mode="json")
        if isinstance(candidate, SkillSelectionCandidateV1)
        else dict(candidate)
    )
    _assert_no_forbidden_selection_field(raw_payload)
    parsed = SkillSelectionCandidateV1.model_validate(raw_payload)
    if parsed.request_id != snapshot.request_id or parsed.trace_id != snapshot.trace_id:
        raise SkillSelectionValidationError(
            "REQUEST_SNAPSHOT_MISMATCH",
            path="request_id",
            detail="candidate request/trace must match the authorized snapshot",
        )
    if (
        parsed.authorized_skill_snapshot_id != snapshot.snapshot_id
        or parsed.authorized_skill_snapshot_hash != snapshot.content_hash
    ):
        raise SkillSelectionValidationError(
            "AUTHORIZED_SKILL_SNAPSHOT_MISMATCH",
            path="authorized_skill_snapshot_id",
            detail="candidate must reference the exact authorized snapshot",
        )

    summaries_by_pin = {_pin_key(item.skill_pin): item for item in snapshot.skills}
    for index, selection in enumerate(parsed.goal_skill_selections):
        summary = summaries_by_pin.get(_pin_key(selection.skill_pin))
        if summary is None:
            raise SkillSelectionValidationError(
                "SKILL_NOT_IN_AUTHORIZED_SNAPSHOT",
                path=f"goal_skill_selections[{index}].skill_pin",
                detail=selection.skill_pin.skill_id,
            )
        if selection.goal_id not in summary.supported_goal_types:
            raise SkillSelectionValidationError(
                "SKILL_GOAL_NOT_SUPPORTED",
                path=f"goal_skill_selections[{index}].goal_id",
                detail=selection.goal_id,
            )

    if parsed.disposition == "selected":
        decision: Literal["accepted", "clarify", "rejected"] = "accepted"
        accepted = parsed.goal_skill_selections
        reason_codes: tuple[str, ...] = ()
    elif parsed.disposition == "clarify":
        decision = "clarify"
        accepted = ()
        reason_codes = ("INPUT_REQUIRED",)
    else:
        decision = "rejected"
        accepted = ()
        reason_codes = ("SKILL_NO_MATCH",)

    return ValidatedSkillSelectionV1.build(
        validation_id=f"skill-selection-validation:{parsed.candidate_id}",
        candidate_id=parsed.candidate_id,
        candidate_hash=parsed.content_hash,
        authorized_skill_snapshot_id=snapshot.snapshot_id,
        authorized_skill_snapshot_hash=snapshot.content_hash,
        validation_stage="catalog_snapshot_closure",
        decision=decision,
        accepted_goal_skill_selections=accepted,
        safe_reason_codes=reason_codes,
        validated_at=now,
    )


def _pin_key(pin: SkillPinV1) -> tuple[str, int, str, str]:
    return (pin.skill_id, pin.revision, pin.skill_version, pin.content_hash)


def _assert_no_forbidden_selection_field(value: Any) -> None:
    forbidden = _find_forbidden_field(value, _FORBIDDEN_SKILL_SELECTION_FIELDS)
    if forbidden is not None:
        path, field = forbidden
        raise SkillSelectionValidationError(
            "FORBIDDEN_SKILL_SELECTION_FIELD",
            path=path,
            detail=f"Skill selection cannot carry {field}",
        )


def _find_forbidden_field(
    value: Any,
    forbidden_fields: frozenset[str],
    *,
    path: str = "$",
) -> tuple[str, str] | None:
    if isinstance(value, Mapping):
        for raw_key, child in value.items():
            key = str(raw_key)
            normalized = key.strip().lower().replace("-", "_")
            child_path = f"{path}.{key}"
            if normalized in forbidden_fields:
                return child_path, key
            found = _find_forbidden_field(child, forbidden_fields, path=child_path)
            if found is not None:
                return found
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for index, child in enumerate(value):
            found = _find_forbidden_field(child, forbidden_fields, path=f"{path}[{index}]")
            if found is not None:
                return found
    return None
