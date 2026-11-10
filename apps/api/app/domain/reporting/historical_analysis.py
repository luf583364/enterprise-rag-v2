"""Durable, hash-closed historical Analysis output selected by ad-hoc reports."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.domain.agent_run.delivery_v2 import DeliveryContentInventoryV2, DeliveryPlanV2
from app.domain.agent_run.evidence_v3 import CitationCatalog, revalidate_citation_catalog
from app.domain.agent_run.governed_analytics_query_spec import (
    GovernedAnalyticsQuerySpecV1,
    GovernedAnalyticsQuerySpecV2,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel

HISTORICAL_ANALYSIS_ARTIFACT_V1 = "historical-analysis-artifact.v1"


class FrozenHistoricalAnalysisScopeV1(ContractModel):
    """Frozen lower bound intersected with current authorization on every read."""

    primary_department_id: ContractId | None = None
    source_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=64)
    entity_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=128)
    row_policy_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=64)
    field_policy_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=64)
    data_profile_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=32)
    source_binding_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=64)
    source_binding_versions: tuple[str, ...] = Field(min_length=1, max_length=64)
    release_id: str = Field(min_length=1)
    capability_registry_version: str = Field(min_length=1)
    policy_snapshot_version: str = Field(min_length=1)

    @classmethod
    def from_output(
        cls,
        output: AnalysisOutputEnvelopeV2,
        *,
        primary_department_id: str | None,
    ) -> "FrozenHistoricalAnalysisScopeV1":
        if output.verified_snapshot is None:
            raise ValueError("historical scope requires an embedded Verified Snapshot")
        specs = output.verified_snapshot.analysis_input.evidence.query_specs
        source_ids: set[str] = set()
        entity_ids: set[str] = set()
        for spec in specs:
            if isinstance(spec, GovernedAnalyticsQuerySpecV2):
                source_ids.add(spec.source_id)
                entity_ids.add(spec.entity_id)
            elif isinstance(spec, GovernedAnalyticsQuerySpecV1):
                for (
                    envelope
                ) in output.verified_snapshot.analysis_input.evidence.execution_batch.results:
                    source_ids.update(envelope.policy_proof.authorized_source_ids)
                    entity_ids.update(envelope.policy_proof.authorized_entity_refs)
        runtime = output.runtime_ref
        return cls(
            primary_department_id=primary_department_id,
            source_ids=tuple(sorted(source_ids)),
            entity_ids=tuple(sorted(entity_ids)),
            row_policy_refs=_unique_refs(spec.row_policy_refs for spec in specs),
            field_policy_refs=_unique_refs(spec.field_policy_refs for spec in specs),
            data_profile_refs=_unique_refs(spec.data_profile_refs for spec in specs),
            source_binding_refs=_unique_refs(spec.source_binding_refs for spec in specs),
            source_binding_versions=runtime.source_binding_versions,
            release_id=runtime.release_id,
            capability_registry_version=runtime.capability_registry_version,
            policy_snapshot_version=runtime.policy_snapshot_version,
        )

    @model_validator(mode="after")
    def _scope_sets_are_unique(self) -> "FrozenHistoricalAnalysisScopeV1":
        for values, label in (
            (self.source_ids, "source ids"),
            (self.entity_ids, "entity ids"),
            (self.source_binding_versions, "source binding versions"),
        ):
            if len(values) != len(set(values)):
                raise ValueError(f"historical Analysis {label} must be unique")
        for refs, label in (
            (self.row_policy_refs, "row policy refs"),
            (self.field_policy_refs, "field policy refs"),
            (self.data_profile_refs, "DataProfile refs"),
            (self.source_binding_refs, "SourceBinding refs"),
        ):
            keys = tuple((item.artifact_id, item.revision, item.artifact_hash) for item in refs)
            if len(keys) != len(set(keys)):
                raise ValueError(f"historical Analysis {label} must be unique")
        return self


class _HistoricalAnalysisArtifactPayloadV1(ContractModel):
    organization_id: ContractId
    owner_actor_id: ContractId
    analysis_output: AnalysisOutputEnvelopeV2
    citation_catalog: CitationCatalog
    delivery_plan: DeliveryPlanV2
    frozen_scope: FrozenHistoricalAnalysisScopeV1
    stored_at: datetime

    @field_validator("citation_catalog", mode="before")
    @classmethod
    def _revalidate_catalog(cls, value: object) -> object:
        return revalidate_citation_catalog(value)

    @field_validator("stored_at")
    @classmethod
    def _stored_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("historical Analysis stored_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _closure_is_complete(self) -> "_HistoricalAnalysisArtifactPayloadV1":
        output = self.analysis_output
        if output.outcome not in {"deliverable", "deliverable_with_limitations"}:
            raise ValueError("only deliverable Analysis output may be stored")
        if output.verified_snapshot is None:
            raise ValueError("historical Analysis requires an embedded Verified Snapshot")
        if output.request_ref.actor_id != self.owner_actor_id:
            raise ValueError("historical Analysis owner must match the producing actor")
        expected_inventory = DeliveryContentInventoryV2.from_sources(
            snapshot=output.verified_snapshot,
            analysis_output=output,
            citation_catalog=self.citation_catalog,
        )
        if self.delivery_plan.analysis_output_ref != output.to_ref():
            raise ValueError("historical Delivery plan must select the exact Analysis output")
        if self.delivery_plan.content_inventory != expected_inventory:
            raise ValueError("historical Delivery plan inventory closure mismatch")
        if self.stored_at < self.delivery_plan.created_at:
            raise ValueError("historical Analysis cannot be stored before Delivery")
        expected_scope = FrozenHistoricalAnalysisScopeV1.from_output(
            output,
            primary_department_id=self.frozen_scope.primary_department_id,
        )
        if self.frozen_scope != expected_scope:
            raise ValueError("historical Analysis frozen authorization projection mismatch")
        return self


class HistoricalAnalysisArtifactV1(_HistoricalAnalysisArtifactPayloadV1):
    schema_version: Literal[HISTORICAL_ANALYSIS_ARTIFACT_V1] = HISTORICAL_ANALYSIS_ARTIFACT_V1
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values: object) -> "HistoricalAnalysisArtifactV1":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _HistoricalAnalysisArtifactPayloadV1.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _hash_matches_payload(self) -> "HistoricalAnalysisArtifactV1":
        payload = _HistoricalAnalysisArtifactPayloadV1.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("historical Analysis artifact content hash mismatch")
        return self


class HistoricalAnalysisSummaryV1(ContractModel):
    analysis_output_id: ContractId
    revision: int = Field(ge=1)
    artifact_schema_version: Literal["analysis-output-envelope.v2"]
    artifact_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    metric_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=64)
    dimension_ids: tuple[ContractId, ...] = Field(default_factory=tuple, max_length=64)
    outcome: Literal["deliverable", "deliverable_with_limitations"]
    limitation_codes: tuple[str, ...] = Field(default_factory=tuple, max_length=64)
    data_as_of: datetime | None
    produced_at: datetime

    @classmethod
    def from_artifact(cls, artifact: HistoricalAnalysisArtifactV1) -> "HistoricalAnalysisSummaryV1":
        output = artifact.analysis_output
        assert output.verified_snapshot is not None
        directive = output.verified_snapshot.analysis_input.directive
        return cls(
            analysis_output_id=output.analysis_output_id,
            revision=output.revision,
            artifact_schema_version=output.schema_version,
            artifact_hash=output.content_hash,
            metric_ids=tuple(item.metric_id for item in directive.metric_refs),
            dimension_ids=tuple(item.dimension_id for item in directive.dimension_refs),
            outcome=output.outcome,
            limitation_codes=tuple(item.code for item in output.limitations),
            data_as_of=output.data_as_of,
            produced_at=output.produced_at,
        )


__all__ = [
    "FrozenHistoricalAnalysisScopeV1",
    "HISTORICAL_ANALYSIS_ARTIFACT_V1",
    "HistoricalAnalysisArtifactV1",
    "HistoricalAnalysisSummaryV1",
]


def _unique_refs(
    groups: Iterable[Iterable[VersionedArtifactRefV1]],
) -> tuple[VersionedArtifactRefV1, ...]:
    flattened = (item for group in groups for item in group)
    by_key = {(item.artifact_id, item.revision, item.artifact_hash): item for item in flattened}
    return tuple(by_key[key] for key in sorted(by_key))
