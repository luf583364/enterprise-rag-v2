from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.domain.agent_run.analysis_output import AnalysisOutputEnvelopeV1
from app.domain.agent_run.claims import EvidenceReferenceV2
from app.domain.agent_run.claims_v3 import VerifiedAnalysisSnapshotV3
from app.domain.agent_run.delivery_v1 import (
    ContentBindingV1,
    DeliveryPlanV1,
    DeliveryRequestV1,
    DeliverySectionSpecV1,
    SummaryOptionsV1,
)
from app.domain.agent_run.delivery_v2 import (
    DELIVERY_PLAN_RESULT_V2,
    DELIVERY_PLAN_V2,
    DeliveryContentInventoryV2,
    DeliveryPlanRefV2,
    DeliveryPlanRequestV2,
    DeliveryPlanResultV2,
    DeliveryPlanV2,
    DeliveryStateProjectionV2,
)
from app.domain.agent_run.evidence_v2 import EvidenceSafeCitationV2
from app.domain.agent_run.execution_result import ArtifactRef
from app.tests._delivery_contract_fixtures import analysis_output
from app.tests.test_analysis_output_contract_v2 import _output
from app.tests.test_evidence_bundle_contract_v2 import _citation_catalog
from app.tests.test_verified_analysis_snapshot_v3 import _fact_claim, _snapshot_values


def _case():
    catalog = _citation_catalog()
    governed_item = catalog.bundle.items[0]
    evidence_ref = EvidenceReferenceV2(
        evidence_id=governed_item.evidence_id,
        evidence_hash=governed_item.evidence_hash,
        requirement_id=governed_item.candidate.requirement_id,
    )
    snapshot = VerifiedAnalysisSnapshotV3.create(
        **_snapshot_values(
            evidence_bundle_ref=catalog.bundle_ref,
            verified_claims=(_fact_claim(evidence_ref),),
            evidence_refs=(evidence_ref,),
        )
    )
    output = _output(
        verified_snapshot=snapshot,
        verified_data_views=(),
    )
    inventory = DeliveryContentInventoryV2.from_sources(
        snapshot=snapshot,
        analysis_output=output,
        citation_catalog=catalog,
    )
    delivery_request = DeliveryRequestV1(
        delivery_request_id="delivery-request-sales-v2",
        request_ref=output.request_ref,
        surface="chat",
        format="view_model",
        detail_level="standard",
        locale="zh-CN",
        timezone="Asia/Shanghai",
        requested_at=output.produced_at,
    )
    request = DeliveryPlanRequestV2(
        idempotency_key="delivery-sales-v2",
        analysis_output=output,
        analysis_output_ref=output.to_ref(),
        delivery_request=delivery_request,
        citation_catalog=catalog,
        content_inventory=inventory,
    )
    sections = (
        DeliverySectionSpecV1(
            section_id="summary-sales-v2",
            kind="summary",
            label_key="delivery.summary",
            order=0,
            binding=ContentBindingV1(claim_ids=inventory.claim_ids),
            options=SummaryOptionsV1(),
        ),
    )
    plan = DeliveryPlanV2.create(
        delivery_plan_id="delivery-plan-sales-v2",
        revision=2,
        analysis_output_ref=output.to_ref(),
        analysis_output_hash=output.content_hash,
        request_ref=output.request_ref,
        content_inventory=inventory,
        surface=delivery_request.surface,
        format=delivery_request.format,
        detail_level=delivery_request.detail_level,
        locale=delivery_request.locale,
        timezone=delivery_request.timezone,
        sections=sections,
        citation_ids=inventory.citation_ids,
        created_at=output.produced_at,
    )
    return snapshot, output, catalog, inventory, request, plan


def test_v2_request_closes_analysis_snapshot_citation_and_runtime_lineage() -> None:
    snapshot, output, catalog, inventory, request, _ = _case()

    assert request.analysis_output_ref == output.to_ref()
    assert inventory.verified_snapshot_ref == snapshot.to_ref()
    assert inventory.evidence_bundle_ref == catalog.bundle_ref
    assert request.request_hash == request.request_hash
    payload = request.model_dump(mode="json")
    assert "runtime_ref" not in payload["content_inventory"]
    assert "runtime_lineage" not in payload["content_inventory"]


def test_v2_plan_reuses_v1_sections_and_selects_only_existing_ids() -> None:
    *_, inventory, _, plan = _case()

    assert plan.schema_version == DELIVERY_PLAN_V2
    assert plan.revision == 2
    assert plan.to_ref() == DeliveryPlanRefV2(
        artifact_id=plan.delivery_plan_id,
        artifact_schema_version=DELIVERY_PLAN_V2,
        revision=plan.revision,
        artifact_hash=plan.content_hash,
    )
    assert plan.sections[0].binding.claim_ids == inventory.claim_ids

    invented = plan.sections[0].model_copy(
        update={"binding": ContentBindingV1(claim_ids=("claim-invented",))}
    )
    with pytest.raises(ValidationError, match="undeclared Claim IDs"):
        DeliveryPlanV2.create(
            **{
                **plan.model_dump(exclude={"schema_version", "content_hash", "sections"}),
                "sections": (invented,),
            }
        )
    with pytest.raises(ValidationError, match="undeclared Citation IDs"):
        DeliveryPlanV2.create(
            **{
                **plan.model_dump(exclude={"schema_version", "content_hash", "citation_ids"}),
                "citation_ids": ("citation-invented",),
            }
        )


def test_v2_plan_and_result_hashes_are_self_verifying() -> None:
    *_, plan = _case()
    restored = DeliveryPlanV2.model_validate(plan.model_dump(mode="json"))
    assert restored == plan

    tampered_plan = plan.model_dump(mode="json")
    tampered_plan["content_hash"] = "0" * 64
    with pytest.raises(ValidationError, match="plan v2 content hash mismatch"):
        DeliveryPlanV2.model_validate(tampered_plan)

    result = DeliveryPlanResultV2.create(
        result_id="delivery-result-sales-v2",
        revision=3,
        outcome="planned",
        plan=plan,
        reason_codes=("DELIVERY_PLANNED",),
    )
    assert result.schema_version == DELIVERY_PLAN_RESULT_V2
    assert result.to_ref().artifact_schema_version == DELIVERY_PLAN_RESULT_V2
    tampered_result = result.model_dump(mode="json")
    tampered_result["content_hash"] = "0" * 64
    with pytest.raises(ValidationError, match="result v2 content hash mismatch"):
        DeliveryPlanResultV2.model_validate(tampered_result)


def test_v2_state_projection_uses_schema_explicit_result_and_plan_refs() -> None:
    *_, plan = _case()
    result = DeliveryPlanResultV2.create(
        result_id="delivery-result-sales-v2",
        outcome="planned_degraded",
        plan=plan,
        reason_codes=("DELIVERY_OPTIONAL_CHART_NOT_REPRESENTABLE",),
    )
    projection = DeliveryStateProjectionV2.from_result(
        idempotency_key="delivery-sales-v2",
        result=result,
    )

    assert projection.delivery_result_ref == result.to_ref()
    assert projection.delivery_plan_ref == plan.to_ref()
    assert projection.next_action == "project_frontend_degraded"
    assert projection.projection_hash == projection.projection_hash


def test_v1_refs_and_parsers_cannot_point_to_v2_artifacts() -> None:
    *_, output, _, _, request, plan = _case()
    v1_ref = ArtifactRef(
        artifact_id=plan.delivery_plan_id,
        revision=plan.revision,
        artifact_hash=plan.content_hash,
    )
    with pytest.raises(ValidationError):
        DeliveryPlanRefV2.model_validate(v1_ref.model_dump(mode="json"))
    with pytest.raises(ValidationError):
        DeliveryPlanV1.model_validate(plan.model_dump(mode="json"))

    v1_output = analysis_output()
    assert AnalysisOutputEnvelopeV1.model_validate(v1_output.model_dump(mode="json")) == v1_output
    assert request.analysis_output_ref.artifact_schema_version == output.schema_version


def test_v2_request_rejects_mismatched_analysis_ref_or_inventory() -> None:
    *_, inventory, request, _ = _case()
    wrong_ref = request.analysis_output_ref.model_copy(update={"artifact_hash": "f" * 64})
    with pytest.raises(ValidationError, match="Analysis output ref mismatch"):
        DeliveryPlanRequestV2.model_validate(
            {
                **request.model_dump(mode="json"),
                "analysis_output_ref": wrong_ref.model_dump(mode="json"),
            }
        )

    wrong_inventory = inventory.model_copy(update={"evidence_ids": ("evidence-invented",)})
    with pytest.raises(ValidationError, match="Evidence IDs mismatch"):
        DeliveryPlanRequestV2.model_validate(
            {
                **request.model_dump(mode="json"),
                "content_inventory": wrong_inventory.model_dump(mode="json"),
            }
        )


@pytest.mark.parametrize(
    "unsafe_field",
    ("preview_text", "file_name", "source_span", "db_row", "locator"),
)
def test_v2_safe_citation_rejects_pii_or_free_locator_fields(unsafe_field: str) -> None:
    payload = {
        "citation_id": "citation-safe",
        "evidence_id": "evidence-safe",
        "source_type": "analytics",
        "source_label_key": "sales_order_analytics",
        unsafe_field: "客户手机号 13800138000",
    }

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        EvidenceSafeCitationV2.model_validate(payload)
