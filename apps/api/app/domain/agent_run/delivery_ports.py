"""Framework-neutral ports for the Analysis -> Delivery -> Frontend boundary."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol, runtime_checkable

from app.domain.agent_run.analysis_handoff import AnalysisHandoffResultV2
from app.domain.agent_run.analysis_output import (
    AnalysisOutputEnvelopeV1,
    VerifiedDataViewV1,
)
from app.domain.agent_run.analysis_verification import AnalysisSnapshotBuildResultV2
from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.agent_run.claims import VerifiedAnalysisSnapshotV2
from app.domain.agent_run.delivery_v1 import (
    CitationCatalogItemV1,
    CitationCatalogV1,
    DeliveryPlanRequestV1,
    DeliveryPlanResultV1,
)
from app.domain.agent_run.evidence import GovernedEvidenceBundle
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.observability.delivery_shadow import DeliveryShadowProjectionV1
from app.domain.reporting.snapshot import ReportSnapshot
from app.domain.query_routing.hashing import canonical_sha256

SERVER_CITATION_RETENTION = timedelta(days=360)
SERVER_CITATION_CATALOG_SCHEMA_VERSION = "server-citation-catalog.v1"


@dataclass(frozen=True, slots=True)
class ServerCitationCatalogEntryV1:
    """Server-only binding between one public Citation and immutable KB lineage."""

    citation: CitationCatalogItemV1
    knowledge_base_lineage: KnowledgeBaseEvidenceLineageV1 | None

    def __post_init__(self) -> None:
        lineage = self.knowledge_base_lineage
        if lineage is None:
            return
        if self.citation.source_type != lineage.source_kind:
            raise ValueError("server Citation lineage source binding mismatch")
        if self.citation.file_id != lineage.document_id:
            raise ValueError("server Citation lineage document binding mismatch")


@dataclass(frozen=True, slots=True)
class ServerCitationCatalogV1:
    """Non-wire catalog retained on the server for final access enforcement."""

    public_catalog: CitationCatalogV1
    entries: tuple[ServerCitationCatalogEntryV1, ...]
    created_at: datetime
    retain_until: datetime
    schema_version: str = SERVER_CITATION_CATALOG_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.schema_version != SERVER_CITATION_CATALOG_SCHEMA_VERSION:
            raise ValueError("unsupported server Citation catalog schema")
        if tuple(entry.citation for entry in self.entries) != self.public_catalog.items:
            raise ValueError("server Citation catalog must exactly close the public catalog")
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("server Citation catalog created_at must be timezone-aware")
        if self.retain_until.tzinfo is None or self.retain_until.utcoffset() is None:
            raise ValueError("server Citation catalog retain_until must be timezone-aware")
        if self.retain_until < self.created_at + SERVER_CITATION_RETENTION:
            raise ValueError("server Citation catalog retention must be at least 360 days")

    def entry_for_evidence(self, evidence_id: str) -> ServerCitationCatalogEntryV1:
        for entry in self.entries:
            if entry.citation.evidence_id == evidence_id:
                return entry
        raise KeyError(evidence_id)

    @property
    def catalog_id(self) -> str:
        fingerprint = canonical_sha256(
            self.public_catalog.evidence_bundle_ref.model_dump(mode="json")
        )
        return f"server-citation-catalog-{fingerprint[:24]}"

    @property
    def catalog_hash(self) -> str:
        return canonical_sha256(
            {
                "schema_version": self.schema_version,
                "public_catalog": self.public_catalog.model_dump(mode="json"),
                "lineages": tuple(
                    {
                        "evidence_id": entry.citation.evidence_id,
                        "knowledge_base_lineage": (
                            entry.knowledge_base_lineage.model_dump(mode="json")
                            if entry.knowledge_base_lineage is not None
                            else None
                        ),
                    }
                    for entry in self.entries
                ),
                "created_at": self.created_at.isoformat(),
                "retain_until": self.retain_until.isoformat(),
            }
        )


ViewModelConsumerV1 = Callable[[AnswerViewModelV1], AnswerViewModelV1 | None]
ServerCatalogConsumerV1 = Callable[
    [AnswerViewModelV1, ServerCitationCatalogV1], AnswerViewModelV1 | None
]


@runtime_checkable
class ServerCitationCatalogStore(Protocol):
    """Private durable store; payloads never cross the public Evidence API."""

    def put(self, catalog: ServerCitationCatalogV1) -> None: ...

    def get(self, catalog_id: str) -> ServerCitationCatalogV1 | None: ...

    def get_for_evidence_bundle(
        self,
        evidence_bundle_ref: ArtifactRef,
    ) -> ServerCitationCatalogV1 | None: ...


@runtime_checkable
class AnalysisOutputAdapterPort(Protocol):
    """Close verified Analysis artifacts into the Delivery input envelope.

    ``verified_data_views`` are produced inside Analysis.  The adapter validates
    their references but never reconstructs business rows from Evidence.
    """

    def adapt(
        self,
        handoff: AnalysisHandoffResultV2,
        snapshot_result: AnalysisSnapshotBuildResultV2,
        *,
        verified_data_views: tuple[VerifiedDataViewV1, ...] = (),
        produced_at: datetime,
    ) -> AnalysisOutputEnvelopeV1: ...


@runtime_checkable
class DeliveryPlannerPort(Protocol):
    """Deterministically select presentation sections without performing IO."""

    def plan(
        self,
        request: DeliveryPlanRequestV1,
        snapshot: VerifiedAnalysisSnapshotV2,
    ) -> DeliveryPlanResultV1: ...


@runtime_checkable
class AnswerViewProjectorPort(Protocol):
    """Project a closed Delivery plan to the typed Frontend view model."""

    def project(
        self,
        result: DeliveryPlanResultV1,
        analysis_output: AnalysisOutputEnvelopeV1,
        snapshot: VerifiedAnalysisSnapshotV2,
        citation_catalog: CitationCatalogV1,
    ) -> AnswerViewModelV1: ...


@runtime_checkable
class ReportDeliverySnapshotProjectorPort(Protocol):
    """Freeze an already-governed Answer View without querying source data."""

    def project(
        self,
        view_model: AnswerViewModelV1,
        *,
        created_by: str,
        created_by_role: str,
        release_id: str | None = None,
    ) -> ReportSnapshot: ...


@runtime_checkable
class DeliveryShadowObserverPort(Protocol):
    """Optional passive observer; failures must never affect Legacy delivery."""

    def observe_best_effort(
        self,
        *,
        evidence: GovernedEvidenceBundle,
        handoff: AnalysisHandoffResultV2,
        snapshot_result: AnalysisSnapshotBuildResultV2,
        verified_data_views: tuple[VerifiedDataViewV1, ...] = (),
        locale: str,
        timezone: str,
        observed_at: datetime,
        view_model_consumer: ViewModelConsumerV1 | None = None,
        server_catalog_consumer: ServerCatalogConsumerV1 | None = None,
    ) -> DeliveryShadowProjectionV1: ...
