"""Inert P4-A1 contracts for future governed business effects.

The module is intentionally pure.  It defines sealed authority/approval
artifacts and a deterministic admission decision, but it cannot dispatch,
persist, retry, compensate, reconcile, or invoke a capability.
"""

from __future__ import annotations

from collections.abc import Mapping, Set
from datetime import datetime
from typing import Any, Literal, TypeAlias

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.execution_result import PlanRef, RequestRef, ScopeGrantRef
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

GOVERNED_EFFECT_INTENT_V1_SCHEMA_VERSION = "governed-effect-intent.v1"
EFFECT_APPROVAL_REQUEST_V1_SCHEMA_VERSION = "effect-approval-request.v1"
EFFECT_APPROVAL_RECEIPT_V1_SCHEMA_VERSION = "effect-approval-receipt.v1"
DURABLE_EFFECT_RECORD_V1_SCHEMA_VERSION = "durable-effect-record.v1"
EFFECT_ADMISSION_DECISION_V1_SCHEMA_VERSION = "effect-admission-decision.v1"
EFFECT_OPERATION_MANIFEST_V1_SCHEMA_VERSION = "effect-operation-manifest.v1"
EFFECT_APPROVAL_POLICY_V1_SCHEMA_VERSION = "effect-approval-policy.v1"
SKILL_MANIFEST_V1_SCHEMA_VERSION = "enterprise-skill-manifest.v1"

_SHA256_PATTERN = r"^[0-9a-f]{64}$"

EffectClassV1: TypeAlias = Literal[
    "E1_REVERSIBLE_USER_WRITE",
    "E2_SHARED_OR_EXTERNAL_WRITE",
]
EffectTargetKindV1: TypeAlias = Literal["user_owned", "shared", "external"]
ApproverModeV1: TypeAlias = Literal["requesting_actor", "independent_checker"]
DurableEffectStatusV1: TypeAlias = Literal[
    "prepared",
    "dispatching",
    "succeeded",
    "failed",
    "outcome_unknown",
    "compensation_required",
    "compensated",
    "reconciliation_required",
]
EffectAdmissionReasonCodeV1: TypeAlias = Literal[
    "EFFECT_ADMITTED",
    "EFFECT_CLASS_PROHIBITED",
    "EFFECT_CONTRACT_INVALID",
    "EFFECT_VERSION_NOT_EXACT",
    "EFFECT_REQUEST_MISMATCH",
    "EFFECT_PLAN_MISMATCH",
    "EFFECT_SCOPE_GRANT_MISMATCH",
    "EFFECT_SCOPE_GRANT_EXPIRED",
    "EFFECT_INTENT_EXPIRED",
    "EFFECT_RUNTIME_LINEAGE_MISMATCH",
    "EFFECT_TARGET_OWNERSHIP_MISMATCH",
    "EFFECT_BUDGET_NOT_RESERVED",
    "EFFECT_IDEMPOTENCY_CONFLICT",
    "EFFECT_APPROVAL_REQUIRED",
    "EFFECT_APPROVAL_MISMATCH",
    "EFFECT_APPROVAL_EXPIRED",
    "EFFECT_APPROVAL_REPLAYED",
]

__all__ = [
    "DURABLE_EFFECT_RECORD_V1_SCHEMA_VERSION",
    "EFFECT_ADMISSION_DECISION_V1_SCHEMA_VERSION",
    "EFFECT_APPROVAL_POLICY_V1_SCHEMA_VERSION",
    "EFFECT_APPROVAL_RECEIPT_V1_SCHEMA_VERSION",
    "EFFECT_APPROVAL_REQUEST_V1_SCHEMA_VERSION",
    "EFFECT_OPERATION_MANIFEST_V1_SCHEMA_VERSION",
    "GOVERNED_EFFECT_INTENT_V1_SCHEMA_VERSION",
    "DurableEffectRecordV1",
    "EffectAdmissionDecisionV1",
    "EffectApprovalReceiptV1",
    "EffectApprovalRequestV1",
    "EffectOperationRefV1",
    "EffectTargetBindingV1",
    "GovernedEffectIntentV1",
    "validate_governed_effect_admission",
]


def _validate_aware(value: datetime, *, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")
    return value


def _reject_latest(value: str, *, field_name: str) -> str:
    if value.strip().lower() == "latest":
        raise ValueError(f"{field_name} must be exact and cannot be latest")
    return value


class EffectOperationRefV1(ContractModel):
    """Exact server-published operation identity; never an executable command."""

    operation_id: ContractId
    operation_version: NonEmptyStr
    operation_manifest_ref: VersionedArtifactRefV1

    @field_validator("operation_version")
    @classmethod
    def _operation_version_is_exact(cls, value: str) -> str:
        return _reject_latest(value, field_name="operation_version")

    @model_validator(mode="after")
    def _manifest_matches_operation(self) -> "EffectOperationRefV1":
        if (
            self.operation_manifest_ref.artifact_id != self.operation_id
            or self.operation_manifest_ref.artifact_schema_version
            != EFFECT_OPERATION_MANIFEST_V1_SCHEMA_VERSION
        ):
            raise ValueError("operation manifest ref must match the exact operation")
        return self


class EffectTargetBindingV1(ContractModel):
    """Logical target precondition; it contains no physical endpoint."""

    target_kind: EffectTargetKindV1
    target_ref: ContractId
    target_version: NonEmptyStr
    owner_actor_id: ContractId | None = None
    target_snapshot_hash: str = Field(pattern=_SHA256_PATTERN)
    safe_target_summary: NonEmptyStr = Field(max_length=512)

    @field_validator("target_version")
    @classmethod
    def _target_version_is_exact(cls, value: str) -> str:
        return _reject_latest(value, field_name="target_version")

    @model_validator(mode="after")
    def _owner_matches_target_kind(self) -> "EffectTargetBindingV1":
        if self.target_kind == "user_owned" and self.owner_actor_id is None:
            raise ValueError("user_owned target requires owner_actor_id")
        if self.target_kind != "user_owned" and self.owner_actor_id is not None:
            raise ValueError("shared or external target cannot carry a user owner")
        return self


class _EffectAuthorityClosureV1(ContractModel):
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_lineage_ref: RuntimeLineageRefV1
    operation_ref: EffectOperationRefV1
    target_binding: EffectTargetBindingV1
    parameter_hash: str = Field(pattern=_SHA256_PATTERN)
    idempotency_key: NonEmptyStr = Field(max_length=256)


class _GovernedEffectIntentPayloadV1(_EffectAuthorityClosureV1):
    effect_intent_id: ContractId
    revision: int = Field(default=1, ge=1)
    requested_by_skill_ref: VersionedArtifactRefV1 | None = None
    execution_node_id: ContractId
    effect_class: EffectClassV1
    safe_effect_summary: NonEmptyStr = Field(max_length=1_024)
    requested_at: datetime
    expires_at: datetime

    @field_validator("requested_at", "expires_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        return _validate_aware(value, field_name="Effect intent timestamps")

    @model_validator(mode="after")
    def _authority_target_and_time_are_closed(self) -> "_GovernedEffectIntentPayloadV1":
        if self.expires_at <= self.requested_at:
            raise ValueError("Effect intent expires_at must be after requested_at")
        if not (
            self.scope_grant_ref.issued_at
            <= self.requested_at
            < self.expires_at
            <= self.scope_grant_ref.expires_at
        ):
            raise ValueError("Effect intent must remain inside ScopeGrant validity")
        if self.requested_by_skill_ref is not None and (
            self.requested_by_skill_ref.artifact_schema_version != SKILL_MANIFEST_V1_SCHEMA_VERSION
        ):
            raise ValueError("Effect intent Skill ref must be an exact Skill manifest v1")
        if self.effect_class == "E1_REVERSIBLE_USER_WRITE":
            if self.target_binding.target_kind != "user_owned":
                raise ValueError("E1 target must be user_owned")
            if self.target_binding.owner_actor_id != self.request_ref.actor_id:
                raise ValueError("E1 target owner must match the requesting actor")
        elif self.target_binding.target_kind not in {"shared", "external"}:
            raise ValueError("E2 target must be shared or external")
        return self


class GovernedEffectIntentV1(_GovernedEffectIntentPayloadV1):
    """Sealed candidate for the repository's future governed execution path."""

    schema_version: Literal[GOVERNED_EFFECT_INTENT_V1_SCHEMA_VERSION] = (
        GOVERNED_EFFECT_INTENT_V1_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def build(cls, **values: object) -> "GovernedEffectIntentV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _GovernedEffectIntentPayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_exact(self) -> "GovernedEffectIntentV1":
        payload = _GovernedEffectIntentPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Effect intent content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.effect_intent_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


class _EffectApprovalRequestPayloadV1(_EffectAuthorityClosureV1):
    approval_request_id: ContractId
    revision: int = Field(default=1, ge=1)
    effect_intent_ref: VersionedArtifactRefV1
    approval_policy_ref: VersionedArtifactRefV1
    approver_mode: ApproverModeV1
    requested_at: datetime
    expires_at: datetime

    @field_validator("requested_at", "expires_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        return _validate_aware(value, field_name="Effect approval request timestamps")

    @model_validator(mode="after")
    def _approval_policy_and_time_are_exact(self) -> "_EffectApprovalRequestPayloadV1":
        if (
            self.effect_intent_ref.artifact_schema_version
            != GOVERNED_EFFECT_INTENT_V1_SCHEMA_VERSION
        ):
            raise ValueError("approval request requires a governed Effect intent v1 ref")
        if (
            self.approval_policy_ref.artifact_schema_version
            != EFFECT_APPROVAL_POLICY_V1_SCHEMA_VERSION
            or self.approval_policy_ref.artifact_id
            != self.runtime_lineage_ref.policy_snapshot_version
        ):
            raise ValueError("approval policy ref must match the runtime policy snapshot")
        if self.expires_at <= self.requested_at:
            raise ValueError("approval request expires_at must be after requested_at")
        return self


class EffectApprovalRequestV1(_EffectApprovalRequestPayloadV1):
    schema_version: Literal[EFFECT_APPROVAL_REQUEST_V1_SCHEMA_VERSION] = (
        EFFECT_APPROVAL_REQUEST_V1_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def build(
        cls,
        *,
        approval_request_id: str,
        effect_intent: GovernedEffectIntentV1,
        approval_policy_ref: VersionedArtifactRefV1,
        approver_mode: ApproverModeV1,
        requested_at: datetime,
        expires_at: datetime,
        revision: int = 1,
    ) -> "EffectApprovalRequestV1":
        intent = GovernedEffectIntentV1.model_validate(effect_intent.model_dump())
        if requested_at < intent.requested_at or expires_at > intent.expires_at:
            raise ValueError("approval request must remain inside Effect intent validity")
        payload = _EffectApprovalRequestPayloadV1(
            approval_request_id=approval_request_id,
            revision=revision,
            effect_intent_ref=intent.to_ref(),
            approval_policy_ref=approval_policy_ref,
            approver_mode=approver_mode,
            requested_at=requested_at,
            expires_at=expires_at,
            **_effect_authority_dump(intent),
        )
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_exact(self) -> "EffectApprovalRequestV1":
        payload = _EffectApprovalRequestPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Effect approval request content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.approval_request_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


class _EffectApprovalReceiptPayloadV1(_EffectAuthorityClosureV1):
    approval_receipt_id: ContractId
    revision: int = Field(default=1, ge=1)
    approval_request_ref: VersionedArtifactRefV1
    effect_intent_ref: VersionedArtifactRefV1
    approval_policy_ref: VersionedArtifactRefV1
    approver_mode: ApproverModeV1
    approved_by_actor_id: ContractId
    decision: Literal["approved"] = "approved"
    one_shot: Literal[True] = True
    approved_at: datetime
    expires_at: datetime

    @field_validator("approved_at", "expires_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime) -> datetime:
        return _validate_aware(value, field_name="Effect approval receipt timestamps")

    @model_validator(mode="after")
    def _approver_and_time_are_exact(self) -> "_EffectApprovalReceiptPayloadV1":
        if (
            self.approval_request_ref.artifact_schema_version
            != EFFECT_APPROVAL_REQUEST_V1_SCHEMA_VERSION
        ):
            raise ValueError("approval receipt requires an approval request v1 ref")
        if (
            self.effect_intent_ref.artifact_schema_version
            != GOVERNED_EFFECT_INTENT_V1_SCHEMA_VERSION
        ):
            raise ValueError("approval receipt requires a governed Effect intent v1 ref")
        if (
            self.approval_policy_ref.artifact_schema_version
            != EFFECT_APPROVAL_POLICY_V1_SCHEMA_VERSION
            or self.approval_policy_ref.artifact_id
            != self.runtime_lineage_ref.policy_snapshot_version
        ):
            raise ValueError("approval receipt requires an approval policy v1 ref")
        if self.expires_at <= self.approved_at:
            raise ValueError("approval receipt expires_at must be after approved_at")
        if self.approver_mode == "requesting_actor":
            if self.approved_by_actor_id != self.request_ref.actor_id:
                raise ValueError("requesting_actor approval must be made by the requesting actor")
        elif self.approved_by_actor_id == self.request_ref.actor_id:
            raise ValueError("independent_checker approval requires a different actor")
        return self


class EffectApprovalReceiptV1(_EffectApprovalReceiptPayloadV1):
    schema_version: Literal[EFFECT_APPROVAL_RECEIPT_V1_SCHEMA_VERSION] = (
        EFFECT_APPROVAL_RECEIPT_V1_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def build(
        cls,
        *,
        approval_receipt_id: str,
        approval_request: EffectApprovalRequestV1,
        approved_by_actor_id: str,
        approved_at: datetime,
        expires_at: datetime,
        revision: int = 1,
    ) -> "EffectApprovalReceiptV1":
        request = EffectApprovalRequestV1.model_validate(approval_request.model_dump())
        if approved_at < request.requested_at or expires_at > request.expires_at:
            raise ValueError("approval receipt must remain inside approval request validity")
        payload = _EffectApprovalReceiptPayloadV1(
            approval_receipt_id=approval_receipt_id,
            revision=revision,
            approval_request_ref=request.to_ref(),
            effect_intent_ref=request.effect_intent_ref,
            approval_policy_ref=request.approval_policy_ref,
            approver_mode=request.approver_mode,
            approved_by_actor_id=approved_by_actor_id,
            approved_at=approved_at,
            expires_at=expires_at,
            **_effect_authority_dump(request),
        )
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_exact(self) -> "EffectApprovalReceiptV1":
        payload = _EffectApprovalReceiptPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Effect approval receipt content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.approval_receipt_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


class _DurableEffectRecordPayloadV1(ContractModel):
    effect_record_id: ContractId
    revision: int = Field(default=1, ge=1)
    effect_intent_ref: VersionedArtifactRefV1
    approval_receipt_ref: VersionedArtifactRefV1 | None = None
    effect_class: EffectClassV1
    status: DurableEffectStatusV1
    idempotency_key: NonEmptyStr = Field(max_length=256)
    admission_fingerprint: str = Field(pattern=_SHA256_PATTERN)
    attempt: int = Field(ge=0)
    provider_correlation_hash: str | None = Field(default=None, pattern=_SHA256_PATTERN)
    outcome_hash: str | None = Field(default=None, pattern=_SHA256_PATTERN)
    recorded_at: datetime

    @field_validator("recorded_at")
    @classmethod
    def _recorded_at_is_aware(cls, value: datetime) -> datetime:
        return _validate_aware(value, field_name="durable Effect recorded_at")

    @model_validator(mode="after")
    def _refs_are_exact(self) -> "_DurableEffectRecordPayloadV1":
        if (
            self.effect_intent_ref.artifact_schema_version
            != GOVERNED_EFFECT_INTENT_V1_SCHEMA_VERSION
        ):
            raise ValueError("durable Effect record requires a governed Effect intent v1 ref")
        if self.approval_receipt_ref is not None and (
            self.approval_receipt_ref.artifact_schema_version
            != EFFECT_APPROVAL_RECEIPT_V1_SCHEMA_VERSION
        ):
            raise ValueError("durable Effect record requires an approval receipt v1 ref")
        return self


class DurableEffectRecordV1(_DurableEffectRecordPayloadV1):
    """Lifecycle observation DTO; P4-A1 does not provide its durable store."""

    schema_version: Literal[DURABLE_EFFECT_RECORD_V1_SCHEMA_VERSION] = (
        DURABLE_EFFECT_RECORD_V1_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def build(cls, **values: object) -> "DurableEffectRecordV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _DurableEffectRecordPayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_exact(self) -> "DurableEffectRecordV1":
        payload = _DurableEffectRecordPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("durable Effect record content hash mismatch")
        return self


class _EffectAdmissionDecisionPayloadV1(ContractModel):
    decision: Literal["admitted", "denied"]
    reason_code: EffectAdmissionReasonCodeV1
    candidate_hash: str = Field(pattern=_SHA256_PATTERN)
    effect_intent_ref: VersionedArtifactRefV1 | None = None
    evaluated_at: datetime
    admission_fingerprint: str | None = Field(default=None, pattern=_SHA256_PATTERN)

    @field_validator("evaluated_at")
    @classmethod
    def _evaluated_at_is_aware(cls, value: datetime) -> datetime:
        return _validate_aware(value, field_name="Effect admission evaluated_at")

    @model_validator(mode="after")
    def _decision_shape_is_exact(self) -> "_EffectAdmissionDecisionPayloadV1":
        if self.decision == "admitted":
            if self.reason_code != "EFFECT_ADMITTED":
                raise ValueError("admitted Effect decision requires EFFECT_ADMITTED")
            if self.effect_intent_ref is None or self.admission_fingerprint is None:
                raise ValueError("admitted Effect decision requires exact ref and fingerprint")
        elif self.admission_fingerprint is not None:
            raise ValueError("denied Effect decision cannot carry an admission fingerprint")
        return self


class EffectAdmissionDecisionV1(_EffectAdmissionDecisionPayloadV1):
    schema_version: Literal[EFFECT_ADMISSION_DECISION_V1_SCHEMA_VERSION] = (
        EFFECT_ADMISSION_DECISION_V1_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def build(cls, **values: object) -> "EffectAdmissionDecisionV1":
        payload = _EffectAdmissionDecisionPayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_exact(self) -> "EffectAdmissionDecisionV1":
        payload = _EffectAdmissionDecisionPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Effect admission decision content hash mismatch")
        return self


def validate_governed_effect_admission(
    *,
    candidate: GovernedEffectIntentV1 | Mapping[str, Any],
    current_request_ref: RequestRef,
    current_plan_ref: PlanRef,
    current_scope_grant_ref: ScopeGrantRef,
    current_runtime_lineage_ref: RuntimeLineageRefV1,
    now: datetime,
    budget_reserved: bool,
    idempotency_bindings: Mapping[str, str] | None = None,
    approval_request: EffectApprovalRequestV1 | None = None,
    approval_receipt: EffectApprovalReceiptV1 | None = None,
    consumed_approval_receipt_ids: Set[str] | None = None,
) -> EffectAdmissionDecisionV1:
    """Return one fail-closed decision; this function has no execution port."""

    _validate_aware(now, field_name="Effect admission now")
    raw = (
        candidate.model_dump(mode="json")
        if isinstance(candidate, GovernedEffectIntentV1)
        else dict(candidate)
    )
    candidate_hash = canonical_sha256(raw)
    if raw.get("effect_class") not in {
        "E1_REVERSIBLE_USER_WRITE",
        "E2_SHARED_OR_EXTERNAL_WRITE",
    }:
        return _denied("EFFECT_CLASS_PROHIBITED", candidate_hash, now)
    if _contains_latest(raw):
        return _denied("EFFECT_VERSION_NOT_EXACT", candidate_hash, now)
    if _raw_e1_owner_mismatch(raw):
        return _denied("EFFECT_TARGET_OWNERSHIP_MISMATCH", candidate_hash, now)
    try:
        intent = GovernedEffectIntentV1.model_validate(raw)
    except ValueError:
        return _denied("EFFECT_CONTRACT_INVALID", candidate_hash, now)

    if current_request_ref != intent.request_ref:
        return _denied("EFFECT_REQUEST_MISMATCH", candidate_hash, now, intent)
    if current_plan_ref != intent.plan_ref:
        return _denied("EFFECT_PLAN_MISMATCH", candidate_hash, now, intent)
    if current_scope_grant_ref != intent.scope_grant_ref:
        return _denied("EFFECT_SCOPE_GRANT_MISMATCH", candidate_hash, now, intent)
    if not current_scope_grant_ref.issued_at <= now < current_scope_grant_ref.expires_at:
        return _denied("EFFECT_SCOPE_GRANT_EXPIRED", candidate_hash, now, intent)
    if not intent.requested_at <= now < intent.expires_at:
        return _denied("EFFECT_INTENT_EXPIRED", candidate_hash, now, intent)
    if current_runtime_lineage_ref != intent.runtime_lineage_ref:
        return _denied("EFFECT_RUNTIME_LINEAGE_MISMATCH", candidate_hash, now, intent)
    if _runtime_has_latest(current_runtime_lineage_ref):
        return _denied("EFFECT_VERSION_NOT_EXACT", candidate_hash, now, intent)
    if (
        intent.effect_class == "E1_REVERSIBLE_USER_WRITE"
        and intent.target_binding.owner_actor_id != intent.request_ref.actor_id
    ):
        return _denied("EFFECT_TARGET_OWNERSHIP_MISMATCH", candidate_hash, now, intent)
    if not budget_reserved:
        return _denied("EFFECT_BUDGET_NOT_RESERVED", candidate_hash, now, intent)

    bindings = idempotency_bindings or {}
    bound_hash = bindings.get(intent.idempotency_key)
    if bound_hash is not None and bound_hash != intent.content_hash:
        return _denied("EFFECT_IDEMPOTENCY_CONFLICT", candidate_hash, now, intent)

    if intent.effect_class == "E2_SHARED_OR_EXTERNAL_WRITE":
        if approval_request is None or approval_receipt is None:
            return _denied("EFFECT_APPROVAL_REQUIRED", candidate_hash, now, intent)
        try:
            approval_request = EffectApprovalRequestV1.model_validate(approval_request.model_dump())
            approval_receipt = EffectApprovalReceiptV1.model_validate(approval_receipt.model_dump())
        except ValueError:
            return _denied("EFFECT_APPROVAL_MISMATCH", candidate_hash, now, intent)
        if not _approval_request_matches_intent(approval_request, intent):
            return _denied("EFFECT_APPROVAL_MISMATCH", candidate_hash, now, intent)
        if not _approval_receipt_matches_request(approval_receipt, approval_request):
            return _denied("EFFECT_APPROVAL_MISMATCH", candidate_hash, now, intent)
        if not (
            approval_request.requested_at
            <= approval_receipt.approved_at
            <= now
            < approval_receipt.expires_at
            <= approval_request.expires_at
            <= intent.expires_at
        ):
            return _denied("EFFECT_APPROVAL_EXPIRED", candidate_hash, now, intent)
        consumed = consumed_approval_receipt_ids or set()
        if approval_receipt.approval_receipt_id in consumed:
            return _denied("EFFECT_APPROVAL_REPLAYED", candidate_hash, now, intent)

    admission_payload = {
        "effect_intent_ref": intent.to_ref().model_dump(mode="json"),
        "request_ref": current_request_ref.model_dump(mode="json"),
        "plan_ref": current_plan_ref.model_dump(mode="json"),
        "scope_grant_ref": current_scope_grant_ref.model_dump(mode="json"),
        "runtime_lineage_ref": current_runtime_lineage_ref.model_dump(mode="json"),
        "approval_receipt_ref": (
            approval_receipt.to_ref().model_dump(mode="json")
            if approval_receipt is not None
            else None
        ),
        "budget_reserved": True,
    }
    return EffectAdmissionDecisionV1.build(
        decision="admitted",
        reason_code="EFFECT_ADMITTED",
        candidate_hash=candidate_hash,
        effect_intent_ref=intent.to_ref(),
        evaluated_at=now,
        admission_fingerprint=canonical_sha256(admission_payload),
    )


def _effect_authority_dump(value: _EffectAuthorityClosureV1) -> dict[str, object]:
    return {
        "request_ref": value.request_ref,
        "plan_ref": value.plan_ref,
        "scope_grant_ref": value.scope_grant_ref,
        "runtime_lineage_ref": value.runtime_lineage_ref,
        "operation_ref": value.operation_ref,
        "target_binding": value.target_binding,
        "parameter_hash": value.parameter_hash,
        "idempotency_key": value.idempotency_key,
    }


def _approval_request_matches_intent(
    approval_request: EffectApprovalRequestV1,
    intent: GovernedEffectIntentV1,
) -> bool:
    return (
        approval_request.effect_intent_ref == intent.to_ref()
        and _effect_authority_dump(approval_request) == _effect_authority_dump(intent)
        and approval_request.approval_policy_ref.artifact_id
        == intent.runtime_lineage_ref.policy_snapshot_version
    )


def _approval_receipt_matches_request(
    receipt: EffectApprovalReceiptV1,
    request: EffectApprovalRequestV1,
) -> bool:
    return (
        receipt.approval_request_ref == request.to_ref()
        and receipt.effect_intent_ref == request.effect_intent_ref
        and receipt.approval_policy_ref == request.approval_policy_ref
        and receipt.approver_mode == request.approver_mode
        and receipt.one_shot is True
        and _effect_authority_dump(receipt) == _effect_authority_dump(request)
    )


def _runtime_has_latest(value: RuntimeLineageRefV1) -> bool:
    versions = (
        value.release_id,
        value.capability_registry_version,
        value.policy_snapshot_version,
        *value.source_binding_versions,
    )
    return any(item.strip().lower() == "latest" for item in versions)


def _contains_latest(value: object) -> bool:
    if isinstance(value, Mapping):
        return any(_contains_latest(child) for child in value.values())
    if isinstance(value, (tuple, list)):
        return any(_contains_latest(child) for child in value)
    return isinstance(value, str) and value.strip().lower() == "latest"


def _raw_e1_owner_mismatch(value: Mapping[str, Any]) -> bool:
    if value.get("effect_class") != "E1_REVERSIBLE_USER_WRITE":
        return False
    request_ref = value.get("request_ref")
    target_binding = value.get("target_binding")
    if not isinstance(request_ref, Mapping) or not isinstance(target_binding, Mapping):
        return False
    return target_binding.get("target_kind") != "user_owned" or target_binding.get(
        "owner_actor_id"
    ) != request_ref.get("actor_id")


def _denied(
    reason_code: EffectAdmissionReasonCodeV1,
    candidate_hash: str,
    now: datetime,
    intent: GovernedEffectIntentV1 | None = None,
) -> EffectAdmissionDecisionV1:
    return EffectAdmissionDecisionV1.build(
        decision="denied",
        reason_code=reason_code,
        candidate_hash=candidate_hash,
        effect_intent_ref=intent.to_ref() if intent is not None else None,
        evaluated_at=now,
        admission_fingerprint=None,
    )
