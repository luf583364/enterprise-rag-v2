"""Immutable Delivery effect receipts for the governed V3 AgentRun chain.

These artifacts describe accepted effects only.  They carry authority and
artifact references, never report facts, tables, narrative, or citations.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.answer_view_model_v2 import ANSWER_VIEW_MODEL_V2
from app.domain.agent_run.execution_result import RequestRef, ScopeGrantRef
from app.domain.agent_run.versioned_refs import (
    RuntimeLineageRefV1,
    VersionedArtifactRefV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.reporting.snapshot_v2 import REPORT_SNAPSHOT_V2_SCHEMA_VERSION

PERSISTED_DELIVERY_RECEIPT_V1_SCHEMA_VERSION = "persisted-delivery-receipt.v1"
DELIVERY_EMISSION_V1_SCHEMA_VERSION = "delivery-emission.v1"
REPORT_SNAPSHOT_STORE_CONTRACT_V1 = "report-snapshot-store.v1"
ANSWER_VIEW_EVENT_CONTRACT_V1 = "answer-view-event.v1"

_SHA256_PATTERN = r"^[0-9a-f]{64}$"

__all__ = [
    "ANSWER_VIEW_EVENT_CONTRACT_V1",
    "DELIVERY_EMISSION_V1_SCHEMA_VERSION",
    "PERSISTED_DELIVERY_RECEIPT_V1_SCHEMA_VERSION",
    "REPORT_SNAPSHOT_STORE_CONTRACT_V1",
    "DeliveryEmissionV1",
    "PersistedDeliveryReceiptV1",
]


class _PersistedDeliveryClosureV1(ContractModel):
    request_ref: RequestRef
    scope_grant_ref: ScopeGrantRef
    runtime_lineage_ref: RuntimeLineageRefV1
    report_snapshot_ref: VersionedArtifactRefV1
    store_contract: Literal[REPORT_SNAPSHOT_STORE_CONTRACT_V1] = REPORT_SNAPSHOT_STORE_CONTRACT_V1

    @model_validator(mode="after")
    def _report_schema_is_exact(self) -> "_PersistedDeliveryClosureV1":
        RequestRef.model_validate(self.request_ref.model_dump())
        ScopeGrantRef.model_validate(self.scope_grant_ref.model_dump())
        RuntimeLineageRefV1.model_validate(self.runtime_lineage_ref.model_dump())
        VersionedArtifactRefV1.model_validate(self.report_snapshot_ref.model_dump())
        if self.report_snapshot_ref.artifact_schema_version != REPORT_SNAPSHOT_V2_SCHEMA_VERSION:
            raise ValueError("persisted Delivery receipt requires a Report Snapshot v2 ref")
        return self


class _PersistedDeliveryReceiptPayloadV1(_PersistedDeliveryClosureV1):
    persisted_delivery_receipt_id: ContractId
    revision: Literal[1] = 1
    idempotency_key: NonEmptyStr
    closure_hash: str = Field(pattern=_SHA256_PATTERN)
    persisted_at: datetime

    @field_validator("persisted_at")
    @classmethod
    def _persisted_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("persisted Delivery timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _authority_and_closure_are_exact(self) -> "_PersistedDeliveryReceiptPayloadV1":
        if (
            not self.scope_grant_ref.issued_at
            <= self.persisted_at
            < self.scope_grant_ref.expires_at
        ):
            raise ValueError("persisted Delivery timestamp must be inside the ScopeGrant validity")
        if self.closure_hash != canonical_sha256(_persisted_delivery_closure(self)):
            raise ValueError("persisted Delivery receipt closure hash mismatch")
        return self


class PersistedDeliveryReceiptV1(_PersistedDeliveryReceiptPayloadV1):
    """Self-verifying receipt for one idempotently accepted report persistence."""

    schema_version: Literal[PERSISTED_DELIVERY_RECEIPT_V1_SCHEMA_VERSION] = (
        PERSISTED_DELIVERY_RECEIPT_V1_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def create(
        cls,
        *,
        persisted_delivery_receipt_id: str,
        request_ref: RequestRef,
        scope_grant_ref: ScopeGrantRef,
        runtime_lineage_ref: RuntimeLineageRefV1,
        report_snapshot_ref: VersionedArtifactRefV1,
        idempotency_key: str,
        persisted_at: datetime,
        store_contract: Literal[REPORT_SNAPSHOT_STORE_CONTRACT_V1] = (
            REPORT_SNAPSHOT_STORE_CONTRACT_V1
        ),
        revision: Literal[1] = 1,
    ) -> "PersistedDeliveryReceiptV1":
        closure = _PersistedDeliveryClosureV1(
            request_ref=request_ref,
            scope_grant_ref=scope_grant_ref,
            runtime_lineage_ref=runtime_lineage_ref,
            report_snapshot_ref=report_snapshot_ref,
            store_contract=store_contract,
        )
        payload = _PersistedDeliveryReceiptPayloadV1(
            **closure.model_dump(),
            persisted_delivery_receipt_id=persisted_delivery_receipt_id,
            revision=revision,
            idempotency_key=idempotency_key,
            closure_hash=canonical_sha256(closure),
            persisted_at=persisted_at,
        )
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_exact(self) -> "PersistedDeliveryReceiptV1":
        payload = _PersistedDeliveryReceiptPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("persisted Delivery receipt content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.persisted_delivery_receipt_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


class _DeliveryEmissionClosureV1(ContractModel):
    request_ref: RequestRef
    scope_grant_ref: ScopeGrantRef
    runtime_lineage_ref: RuntimeLineageRefV1
    report_snapshot_ref: VersionedArtifactRefV1
    answer_view_ref: VersionedArtifactRefV1
    persisted_delivery_ref: VersionedArtifactRefV1
    event_contract: Literal[ANSWER_VIEW_EVENT_CONTRACT_V1] = ANSWER_VIEW_EVENT_CONTRACT_V1
    persisted_at: datetime

    @field_validator("persisted_at")
    @classmethod
    def _persisted_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Delivery emission persisted_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _dependency_schemas_are_exact(self) -> "_DeliveryEmissionClosureV1":
        RequestRef.model_validate(self.request_ref.model_dump())
        ScopeGrantRef.model_validate(self.scope_grant_ref.model_dump())
        RuntimeLineageRefV1.model_validate(self.runtime_lineage_ref.model_dump())
        for ref in (
            self.report_snapshot_ref,
            self.answer_view_ref,
            self.persisted_delivery_ref,
        ):
            VersionedArtifactRefV1.model_validate(ref.model_dump())
        if self.report_snapshot_ref.artifact_schema_version != REPORT_SNAPSHOT_V2_SCHEMA_VERSION:
            raise ValueError("Delivery emission requires a Report Snapshot v2 ref")
        if self.answer_view_ref.artifact_schema_version != ANSWER_VIEW_MODEL_V2:
            raise ValueError("Delivery emission requires an Answer View Model v2 ref")
        if (
            self.persisted_delivery_ref.artifact_schema_version
            != PERSISTED_DELIVERY_RECEIPT_V1_SCHEMA_VERSION
        ):
            raise ValueError("Delivery emission requires a persisted Delivery receipt v1 ref")
        return self


class _DeliveryEmissionPayloadV1(_DeliveryEmissionClosureV1):
    emission_id: ContractId
    revision: Literal[1] = 1
    idempotency_key: NonEmptyStr
    closure_hash: str = Field(pattern=_SHA256_PATTERN)
    accepted_at: datetime

    @field_validator("accepted_at")
    @classmethod
    def _accepted_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Delivery emission accepted_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _authority_time_and_closure_are_exact(self) -> "_DeliveryEmissionPayloadV1":
        if self.accepted_at < self.persisted_at:
            raise ValueError("Delivery emission cannot predate persisted Delivery")
        if not self.scope_grant_ref.issued_at <= self.accepted_at < self.scope_grant_ref.expires_at:
            raise ValueError("Delivery emission timestamp must be inside the ScopeGrant validity")
        if self.closure_hash != canonical_sha256(_delivery_emission_closure(self)):
            raise ValueError("Delivery emission closure hash mismatch")
        return self


class DeliveryEmissionV1(_DeliveryEmissionPayloadV1):
    """Self-verifying record that an emission port accepted one exact view."""

    schema_version: Literal[DELIVERY_EMISSION_V1_SCHEMA_VERSION] = (
        DELIVERY_EMISSION_V1_SCHEMA_VERSION
    )
    content_hash: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def create(
        cls,
        *,
        emission_id: str,
        persisted_delivery: PersistedDeliveryReceiptV1,
        answer_view_ref: VersionedArtifactRefV1,
        idempotency_key: str,
        accepted_at: datetime,
        event_contract: Literal[ANSWER_VIEW_EVENT_CONTRACT_V1] = ANSWER_VIEW_EVENT_CONTRACT_V1,
        revision: Literal[1] = 1,
    ) -> "DeliveryEmissionV1":
        receipt = PersistedDeliveryReceiptV1.model_validate(persisted_delivery.model_dump())
        closure = _DeliveryEmissionClosureV1(
            request_ref=receipt.request_ref,
            scope_grant_ref=receipt.scope_grant_ref,
            runtime_lineage_ref=receipt.runtime_lineage_ref,
            report_snapshot_ref=receipt.report_snapshot_ref,
            answer_view_ref=answer_view_ref,
            persisted_delivery_ref=receipt.to_ref(),
            event_contract=event_contract,
            persisted_at=receipt.persisted_at,
        )
        payload = _DeliveryEmissionPayloadV1(
            **closure.model_dump(),
            emission_id=emission_id,
            revision=revision,
            idempotency_key=idempotency_key,
            closure_hash=canonical_sha256(closure),
            accepted_at=accepted_at,
        )
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_exact(self) -> "DeliveryEmissionV1":
        payload = _DeliveryEmissionPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Delivery emission content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.emission_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


def _persisted_delivery_closure(
    value: _PersistedDeliveryClosureV1,
) -> _PersistedDeliveryClosureV1:
    return _PersistedDeliveryClosureV1(
        request_ref=value.request_ref,
        scope_grant_ref=value.scope_grant_ref,
        runtime_lineage_ref=value.runtime_lineage_ref,
        report_snapshot_ref=value.report_snapshot_ref,
        store_contract=value.store_contract,
    )


def _delivery_emission_closure(value: _DeliveryEmissionClosureV1) -> _DeliveryEmissionClosureV1:
    return _DeliveryEmissionClosureV1(
        request_ref=value.request_ref,
        scope_grant_ref=value.scope_grant_ref,
        runtime_lineage_ref=value.runtime_lineage_ref,
        report_snapshot_ref=value.report_snapshot_ref,
        answer_view_ref=value.answer_view_ref,
        persisted_delivery_ref=value.persisted_delivery_ref,
        event_contract=value.event_contract,
        persisted_at=value.persisted_at,
    )
