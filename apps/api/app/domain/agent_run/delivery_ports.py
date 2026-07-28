"""Framework-neutral ports for the Analysis -> Delivery -> Frontend boundary."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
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
    CitationCatalogV1,
    DeliveryPlanRequestV1,
    DeliveryPlanResultV1,
)
from app.domain.agent_run.evidence import GovernedEvidenceBundle
from app.domain.observability.delivery_shadow import DeliveryShadowProjectionV1
from app.domain.reporting.snapshot import ReportSnapshot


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
        view_model_consumer: Callable[[AnswerViewModelV1], None] | None = None,
    ) -> DeliveryShadowProjectionV1: ...
