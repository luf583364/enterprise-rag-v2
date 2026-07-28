from datetime import datetime, timedelta, timezone

from app.domain.agent_run.analysis_output import (
    AnalysisOutputEnvelopeV1,
    VerifiedDataCellV1,
    VerifiedDataColumnV1,
    VerifiedDataRowV1,
    VerifiedDataViewV1,
)
from app.domain.agent_run.delivery_v1 import (
    CitationCatalogItemV1,
    CitationCatalogV1,
    ContentBindingV1,
    DataTableOptionsV1,
    DeliveryPlanV1,
    DeliveryRequestV1,
    DeliverySectionSpecV1,
    SummaryOptionsV1,
)
from app.domain.agent_run.execution_result import (
    ArtifactRef,
    PlanRef,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
)

NOW = datetime(2026, 7, 26, 9, 0, tzinfo=timezone(timedelta(hours=8)))
SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64
SHA_D = "d" * 64


def request_ref() -> RequestRef:
    return RequestRef(
        request_id="request-1",
        trace_id="request-1",
        agent_run_id="run-1",
        actor_id="actor-1",
        workspace="business",
        query_envelope_hash=SHA_A,
        context_packet_id="context-1",
        context_packet_revision=3,
    )


def plan_ref() -> PlanRef:
    return PlanRef(
        route_plan_id="route-plan-1",
        route_plan_revision=1,
        route_plan_hash=SHA_B,
        execution_plan_id="execution-plan-1",
        execution_plan_revision=1,
        execution_plan_hash=SHA_C,
    )


def scope_ref() -> ScopeGrantRef:
    return ScopeGrantRef(
        grant_id="grant-1",
        grant_version="v1",
        grant_hash=SHA_D,
        scope_outcome="full",
        issued_at=NOW,
        expires_at=NOW + timedelta(hours=1),
    )


def runtime_ref() -> RuntimeRef:
    return RuntimeRef(
        release_id="release-1",
        runtime_data_profile_id="validation-snapshot",
        runtime_data_profile_version="v1",
        capability_registry_version="v1",
        source_binding_version="v1",
        policy_snapshot_version="v1",
    )


def data_view() -> VerifiedDataViewV1:
    return VerifiedDataViewV1.create(
        data_view_id="data-view-1",
        kind="record_set",
        title_key="delivery.order_details",
        subject_refs=("order-1",),
        columns=(
            VerifiedDataColumnV1(
                column_id="order-id",
                semantic_field_id="sales.order_id",
                label_key="field.order_id",
                value_type="string",
                sensitivity="internal",
            ),
            VerifiedDataColumnV1(
                column_id="amount",
                semantic_field_id="sales.amount",
                label_key="field.amount",
                value_type="currency",
                unit="CNY",
                sensitivity="internal",
            ),
        ),
        rows=(
            VerifiedDataRowV1(
                row_id="row-1",
                subject_ref="order-1",
                cells=(
                    VerifiedDataCellV1(
                        column_id="order-id",
                        value="RD3601803140042",
                        status="supported",
                        evidence_ids=("evidence-1",),
                    ),
                    VerifiedDataCellV1(
                        column_id="amount",
                        value=100,
                        status="supported",
                        evidence_ids=("evidence-2",),
                    ),
                ),
            ),
        ),
    )


def analysis_output() -> AnalysisOutputEnvelopeV1:
    return AnalysisOutputEnvelopeV1.create(
        analysis_output_id="analysis-output-1",
        request_ref=request_ref(),
        plan_ref=plan_ref(),
        scope_grant_ref=scope_ref(),
        runtime_ref=runtime_ref(),
        verified_snapshot_ref=ArtifactRef(
            artifact_id="snapshot-1",
            revision=1,
            artifact_hash=SHA_A,
        ),
        verified_snapshot_hash=SHA_A,
        outcome="deliverable",
        verified_data_views=(data_view(),),
        limitations=(),
        reason_codes=("ANALYSIS_VERIFIED",),
        data_as_of=NOW,
        produced_at=NOW,
    )


def delivery_request() -> DeliveryRequestV1:
    return DeliveryRequestV1(
        delivery_request_id="delivery-request-1",
        request_ref=request_ref(),
        surface="chat",
        format="view_model",
        detail_level="standard",
        locale="zh-CN",
        timezone="Asia/Shanghai",
        max_inline_rows=50,
        max_inline_blocks=16,
        requested_at=NOW,
    )


def citation_catalog() -> CitationCatalogV1:
    return CitationCatalogV1(
        evidence_bundle_ref=ArtifactRef(
            artifact_id="evidence-bundle-1",
            revision=1,
            artifact_hash=SHA_B,
        ),
        items=(
            CitationCatalogItemV1(
                evidence_id="evidence-1",
                citation_id="citation-1",
                source_type="db_row",
                table_id="sales-order",
                source_span="row:1",
            ),
            CitationCatalogItemV1(
                evidence_id="evidence-2",
                citation_id="citation-2",
                source_type="db_row",
                table_id="sales-order",
                source_span="row:1",
            ),
        ),
    )


def order_binding() -> ContentBindingV1:
    return ContentBindingV1(
        claim_ids=("claim-1",),
        data_view_ids=("data-view-1",),
        evidence_ids=("evidence-1", "evidence-2"),
    )


def delivery_plan() -> DeliveryPlanV1:
    output = analysis_output()
    return DeliveryPlanV1.create(
        delivery_plan_id="delivery-plan-1",
        analysis_output_ref=output.to_ref(),
        analysis_output_hash=output.content_hash,
        request_ref=request_ref(),
        surface="chat",
        format="view_model",
        detail_level="standard",
        locale="zh-CN",
        timezone="Asia/Shanghai",
        sections=(
            DeliverySectionSpecV1(
                section_id="section-summary",
                kind="summary",
                label_key="delivery.summary",
                order=0,
                binding=order_binding(),
                options=SummaryOptionsV1(),
            ),
            DeliverySectionSpecV1(
                section_id="section-table",
                kind="data_table",
                label_key="delivery.order_details",
                order=1,
                binding=order_binding(),
                options=DataTableOptionsV1(),
            ),
        ),
        citation_ids=("citation-1", "citation-2"),
        created_at=NOW,
    )
