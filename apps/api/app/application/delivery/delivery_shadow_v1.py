"""Best-effort Analysis -> Delivery -> Frontend shadow projection."""

from __future__ import annotations

from datetime import UTC, datetime
from time import perf_counter_ns

from app.application.analysis.analysis_output_adapter_v1 import AnalysisOutputAdapterV1
from app.domain.observability.operation_result_projection import stage_result
from app.application.delivery.answer_view_projector_v1 import (
    DeterministicAnswerViewProjectorV1,
)
from app.application.delivery.delivery_planner_v1 import DeterministicDeliveryPlannerV1
from app.application.evidence.evidence_citation_catalog_v1 import (
    EvidenceCitationCatalogBuilderV1,
)
from app.domain.agent_run.analysis_handoff import AnalysisHandoffResultV2
from app.domain.agent_run.analysis_output import VerifiedDataViewV1
from app.domain.agent_run.analysis_verification import AnalysisSnapshotBuildResultV2
from app.domain.agent_run.delivery_v1 import (
    DeliveryPlanRequestV1,
    DeliveryRequestV1,
)
from app.domain.agent_run.delivery_ports import (
    ServerCatalogConsumerV1,
    ViewModelConsumerV1,
)
from app.domain.agent_run.evidence import GovernedEvidenceBundle
from app.domain.observability.delivery_shadow import DeliveryShadowProjectionV1
from app.domain.observability.sink import ObservabilitySink, record_operation_stage
from app.domain.observability.span import SpanRecord
from app.domain.query_routing.hashing import canonical_sha256


class DeliveryShadowV1:
    """Observe sealed Analysis output without replacing the authoritative answer."""

    def __init__(
        self,
        *,
        observability_sink: ObservabilitySink,
        catalog_builder: EvidenceCitationCatalogBuilderV1 | None = None,
        output_adapter: AnalysisOutputAdapterV1 | None = None,
        planner: DeterministicDeliveryPlannerV1 | None = None,
        projector: DeterministicAnswerViewProjectorV1 | None = None,
        require_knowledge_base_lineage: bool = False,
    ) -> None:
        self._sink = observability_sink
        self._catalog_builder = catalog_builder or EvidenceCitationCatalogBuilderV1()
        self._output_adapter = output_adapter or AnalysisOutputAdapterV1()
        self._planner = planner or DeterministicDeliveryPlannerV1()
        self._projector = projector or DeterministicAnswerViewProjectorV1()
        self._require_knowledge_base_lineage = require_knowledge_base_lineage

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
    ) -> DeliveryShadowProjectionV1:
        started_at, started_ns = datetime.now(UTC), perf_counter_ns()
        try:
            projection = self._observe(
                evidence=evidence,
                handoff=handoff,
                snapshot_result=snapshot_result,
                verified_data_views=verified_data_views,
                locale=locale,
                timezone=timezone,
                observed_at=observed_at,
                started_ns=started_ns,
                view_model_consumer=view_model_consumer,
                server_catalog_consumer=server_catalog_consumer,
            )
        except Exception:
            projection = DeliveryShadowProjectionV1(
                outcome="failed",
                duration_ms=_elapsed_ms(started_ns),
                reason_codes=("DELIVERY_SHADOW_UNEXPECTED_FAILURE",),
            )
        self._record_best_effort(handoff, projection, observed_at)
        if view_model_consumer is not None:
            record_operation_stage(
                stage_result(
                    "delivery",
                    {
                        "projected": "ready",
                        "planned_degraded": "partial",
                        "not_deliverable": "blocked",
                    }.get(projection.outcome, projection.outcome),
                    (
                        ("delivery.section_count", projection.section_count),
                        ("delivery.block_count", projection.block_count),
                        ("delivery.citation_count", projection.citation_count),
                    ),
                ),
                started_at=started_at,
                duration_ms=projection.duration_ms,
            )
        return projection

    def _observe(
        self,
        *,
        evidence: GovernedEvidenceBundle,
        handoff: AnalysisHandoffResultV2,
        snapshot_result: AnalysisSnapshotBuildResultV2,
        verified_data_views: tuple[VerifiedDataViewV1, ...],
        locale: str,
        timezone: str,
        observed_at: datetime,
        started_ns: int,
        view_model_consumer: ViewModelConsumerV1 | None,
        server_catalog_consumer: ServerCatalogConsumerV1 | None,
    ) -> DeliveryShadowProjectionV1:
        output = self._output_adapter.adapt(
            handoff,
            snapshot_result,
            verified_data_views=verified_data_views,
            produced_at=observed_at,
        )
        snapshot = snapshot_result.snapshot
        if snapshot is None or output.outcome not in {
            "deliverable",
            "deliverable_with_limitations",
        }:
            outcome = "refused" if output.outcome == "refused" else "not_deliverable"
            return DeliveryShadowProjectionV1(
                outcome=outcome,
                analysis_output_hash=output.content_hash,
                duration_ms=_elapsed_ms(started_ns),
                reason_codes=output.reason_codes,
            )

        if view_model_consumer is not None and server_catalog_consumer is not None:
            raise ValueError("Delivery accepts only one view-model consumer")
        server_catalog = self._catalog_builder.build_server_catalog(
            evidence,
            require_knowledge_base_lineage=self._require_knowledge_base_lineage,
        )
        catalog = server_catalog.public_catalog
        surface = _delivery_surface(handoff)
        request_fingerprint = {
            "analysis_output_hash": output.content_hash,
            "catalog": catalog.model_dump(mode="json"),
            "surface": surface,
            "format": "view_model",
            "locale": locale,
            "timezone": timezone,
        }
        request_hash = canonical_sha256(request_fingerprint)
        delivery_request = DeliveryRequestV1(
            delivery_request_id=f"delivery-request-shadow-{request_hash[:24]}",
            request_ref=output.request_ref,
            surface=surface,
            format="view_model",
            detail_level="standard",
            locale=locale,
            timezone=timezone,
            requested_at=observed_at,
        )
        plan_request = DeliveryPlanRequestV1(
            idempotency_key=f"delivery-shadow:{request_hash}",
            analysis_output=output,
            analysis_output_ref=output.to_ref(),
            delivery_request=delivery_request,
            citation_catalog=catalog,
        )
        plan_result = self._planner.plan(plan_request, snapshot)
        if plan_result.plan is None:
            return DeliveryShadowProjectionV1(
                outcome=("refused" if plan_result.outcome == "refused" else "not_deliverable"),
                analysis_output_hash=output.content_hash,
                duration_ms=_elapsed_ms(started_ns),
                reason_codes=plan_result.reason_codes,
            )

        view_model = self._projector.project(
            plan_result,
            output,
            snapshot,
            catalog,
        )
        if server_catalog_consumer is not None:
            consumed_view = server_catalog_consumer(view_model, server_catalog)
        elif view_model_consumer is not None:
            consumed_view = view_model_consumer(view_model)
        else:
            consumed_view = None
        if consumed_view is not None and consumed_view != view_model:
            raise ValueError("Delivery consumer cannot rewrite the governed Answer View")
        published_view = view_model
        return DeliveryShadowProjectionV1(
            outcome=(
                "planned_degraded" if plan_result.outcome == "planned_degraded" else "projected"
            ),
            analysis_output_hash=output.content_hash,
            delivery_plan_hash=plan_result.plan.content_hash,
            view_model_hash=published_view.content_hash,
            section_count=len(plan_result.plan.sections),
            block_count=len(published_view.blocks),
            citation_count=len(published_view.citations),
            duration_ms=_elapsed_ms(started_ns),
            reason_codes=plan_result.reason_codes,
        )

    def _record_best_effort(
        self,
        handoff: AnalysisHandoffResultV2,
        projection: DeliveryShadowProjectionV1,
        observed_at: datetime,
    ) -> None:
        try:
            status = {
                "projected": "ok",
                "planned_degraded": "ok",
                "not_deliverable": "skipped",
                "refused": "denied",
                "failed": "error",
            }[projection.outcome]
            self._sink.record_span(
                SpanRecord(
                    trace_id=handoff.decision.request_ref.trace_id,
                    name="delivery.shadow",
                    start_ts=observed_at.isoformat(),
                    end_ts=observed_at.isoformat(),
                    duration_ms=projection.duration_ms,
                    status=status,
                    attributes={
                        "schema_version": projection.schema_version,
                        "outcome": projection.outcome,
                        "projection_hash": projection.projection_hash,
                        "section_count": projection.section_count,
                        "block_count": projection.block_count,
                        "citation_count": projection.citation_count,
                        "reason_codes": ",".join(projection.reason_codes),
                    },
                    release_id=handoff.decision.runtime_ref.release_id,
                )
            )
        except Exception:
            return None


def _elapsed_ms(started_ns: int) -> int:
    return max(0, (perf_counter_ns() - started_ns) // 1_000_000)


def _delivery_surface(handoff: AnalysisHandoffResultV2) -> str:
    directive = handoff.analysis_input.directive if handoff.analysis_input is not None else None
    if directive is not None and (
        directive.analysis_kind == "report" or "report" in directive.requested_output_shapes
    ):
        return "artifact"
    return "chat"
