from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.domain.agent_run.evidence_v2 import (
    BoundedEvidenceDeltaV2,
    EvidenceCandidateV2,
    EvidenceCitationCatalogV2,
    EvidenceSafeCitationV2,
    EvidenceSufficiencyDecisionV2,
    GovernedEvidenceBundleV2,
    GovernedEvidenceItemV2,
    RequirementCoverageV2,
    _require_coverage_query_spec_closure,
)
from app.domain.agent_run.execution_result import RequirementBinding
from app.domain.agent_run.execution_result_v2 import AnalyticsDataViewPayloadV1
from app.domain.agent_run.state import NextAction
from app.domain.query_routing.analysis_directive_v2 import (
    AnalysisDirectiveRefV2,
    DimensionRefV2,
    FilterPolicyRefV2,
    TimeRoleRefV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.tests.test_execution_result_contract_v2 import (
    _batch,
    _field,
    _metric_definition,
    _query_spec,
    _raw_observation,
    _result,
    _semantic_closure,
)

NOW = datetime(2026, 8, 21, 9, 1, tzinfo=UTC)
HASH = "f" * 64


def _execution():
    envelope = _result(
        requirement_bindings=(
            RequirementBinding(
                requirement_id="sales-total-required",
                evidence_kind="analytics_observation",
                subject_refs=("sales-order",),
            ),
        ),
    )
    return _batch(envelope), envelope


def _candidate() -> EvidenceCandidateV2:
    batch, envelope = _execution()
    return EvidenceCandidateV2.from_execution(
        batch=batch,
        envelope=envelope,
        observation_id="obs-total",
        query_spec=_query_spec(),
        requirement_id="sales-total-required",
        candidate_id="candidate-sales-total",
    )


def _item(candidate: EvidenceCandidateV2 | None = None) -> GovernedEvidenceItemV2:
    return GovernedEvidenceItemV2(
        evidence_id="evidence-sales-total",
        candidate=candidate or _candidate(),
        admission_decision_ref="admission-sales-total",
        admission_decision_hash="1" * 64,
        provenance_assessment_ref="provenance-sales-total",
        provenance_assessment_hash="2" * 64,
        freshness_assessment_ref="freshness-sales-total",
        freshness_assessment_hash="3" * 64,
        admission_limitation_codes=("PARTIAL_EVIDENCE",),
    )


def _coverage(**updates: object) -> RequirementCoverageV2:
    base = RequirementCoverageV2.from_candidate(
        candidate=_candidate(),
        coverage_id="coverage-sales-total",
        required_period_start=date(2022, 6, 1),
        required_period_end=date(2022, 6, 30),
        required_timezone="Asia/Shanghai",
        status="limited",
        required_distinct_items=1,
        matching_item_ids=("evidence-sales-total",),
        limited_item_ids=("evidence-sales-total",),
        reason_codes=("PARTIAL_EVIDENCE",),
    )
    return RequirementCoverageV2.model_validate({**base.model_dump(), **updates})


def _directive_ref() -> AnalysisDirectiveRefV2:
    return AnalysisDirectiveRefV2.model_validate(_query_spec().analysis_directive_ref.model_dump())


def _bundle(
    *,
    item: GovernedEvidenceItemV2 | None = None,
    coverage: RequirementCoverageV2 | None = None,
) -> GovernedEvidenceBundleV2:
    batch, envelope = _execution()
    return GovernedEvidenceBundleV2(
        bundle_id="bundle-sales",
        execution_batch=batch,
        execution_batch_ref={
            "artifact_id": batch.batch_id,
            "artifact_schema_version": batch.schema_version,
            "revision": batch.revision,
            "artifact_hash": batch.batch_hash,
        },
        execution_envelope_hashes=(envelope.envelope_hash,),
        request_ref=batch.request_ref,
        plan_ref=batch.plan_ref,
        scope_grant_ref=batch.scope_grant_ref,
        runtime_lineage_ref=batch.runtime_lineage_ref,
        directive_ref=_directive_ref(),
        query_specs=(_query_spec(),),
        items=(item or _item(),),
        requirement_coverage=(coverage or _coverage(),),
        built_at=NOW,
    )


def test_normalization_preserves_execution_observation_and_exact_refs() -> None:
    batch, envelope = _execution()
    candidate = EvidenceCandidateV2.from_execution(
        batch=batch,
        envelope=envelope,
        observation_id="obs-total",
        query_spec=_query_spec(),
        requirement_id="sales-total-required",
        candidate_id="candidate-sales-total",
    )

    assert candidate.content.observation == envelope.payload.observations[0]
    assert candidate.content.source_query_refs == envelope.payload.source_query_refs
    assert candidate.batch_ref.artifact_hash == batch.batch_hash
    assert candidate.envelope_hash == envelope.envelope_hash
    assert candidate.runtime_lineage_ref == envelope.runtime_lineage_ref
    assert candidate.candidate_hash
    serialized = candidate.model_dump_json()
    assert "CalculationLineage" not in serialized
    assert '"claim"' not in serialized.lower()


def test_normalization_rejects_dangling_observation_or_requirement_refs() -> None:
    batch, envelope = _execution()
    with pytest.raises(ValueError, match="observation ref"):
        EvidenceCandidateV2.from_execution(
            batch=batch,
            envelope=envelope,
            observation_id="missing",
            query_spec=_query_spec(),
            requirement_id="sales-total-required",
            candidate_id="candidate-missing-observation",
        )
    with pytest.raises(ValueError, match="requirement ref"):
        EvidenceCandidateV2.from_execution(
            batch=batch,
            envelope=envelope,
            observation_id="obs-total",
            query_spec=_query_spec(),
            requirement_id="missing",
            candidate_id="candidate-missing-requirement",
        )


def test_bundle_closes_execution_scope_runtime_semantics_and_hashes() -> None:
    bundle = _bundle()
    restored = GovernedEvidenceBundleV2.model_validate(bundle.model_dump(mode="json"))

    assert restored == bundle
    assert restored.bundle_hash == bundle.bundle_hash
    assert restored.to_ref().artifact_hash == bundle.bundle_hash
    assert restored.requirements_hash == bundle.requirements_hash


def test_bundle_rejects_unresolved_envelope_item_or_semantic_refs() -> None:
    bundle = _bundle()
    with pytest.raises(ValidationError, match="embedded batch"):
        GovernedEvidenceBundleV2.model_validate(
            {**bundle.model_dump(), "execution_envelope_hashes": ("0" * 64,)}
        )

    dangling = _coverage(
        matching_item_ids=("missing-evidence",),
        limited_item_ids=("missing-evidence",),
    )
    with pytest.raises(ValidationError, match="unresolved item ref"):
        _bundle(coverage=dangling)

    wrong_metric = _coverage(metric_id="another_metric")
    with pytest.raises(ValidationError, match="exceeds QuerySpec"):
        _bundle(coverage=wrong_metric)


def test_bundle_rejects_resealed_observation_not_in_execution_payload() -> None:
    bundle = _bundle()
    candidate_values = bundle.items[0].candidate.model_dump()
    original = bundle.items[0].candidate
    observation = original.content.observation.model_copy(update={"value_decimal": Decimal("999")})
    content = original.content.model_copy(update={"observation": observation})
    candidate_values["content"] = content
    candidate_values["observation_member_hash"] = canonical_sha256(observation)
    candidate_values["canonical_identity"] = canonical_sha256(
        {
            "batch_hash": candidate_values["batch_ref"]["artifact_hash"],
            "envelope_ref": original.envelope_ref.model_dump(mode="json", round_trip=True),
            "payload_content_hash": candidate_values["payload_content_hash"],
            "observation_member_hash": candidate_values["observation_member_hash"],
            "requirement_id": candidate_values["requirement_id"],
            "content_hash": canonical_sha256(content),
        }
    )
    resealed = EvidenceCandidateV2.model_validate(candidate_values)
    item = bundle.items[0].model_copy(update={"candidate": resealed})
    with pytest.raises(ValidationError, match="exact batch payload member"):
        GovernedEvidenceBundleV2.model_validate({**bundle.model_dump(), "items": (item,)})


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        (
            {
                "required_dimension_refs": (
                    DimensionRefV2(dimension_id="sales_customer", definition_version="v2"),
                )
            },
            "dimensions must derive",
        ),
        (
            {
                "required_time_role_ref": TimeRoleRefV2(
                    time_role_id="sales_order_period", definition_version="v2"
                )
            },
            "time role must derive",
        ),
        (
            {
                "required_filter_policy_refs": (
                    FilterPolicyRefV2(
                        filter_policy_id="sales_order_metric_validity",
                        definition_version="v2",
                    ),
                )
            },
            "status policies must derive",
        ),
        ({"required_fact_grain": "sales_order_item"}, "grain must derive"),
        (
            {"required_dedupe_key_refs": (_field("sales_customer"),)},
            "dedupe keys must derive",
        ),
    ],
)
def test_requirement_coverage_is_derived_from_query_spec_not_freely_declared(
    updates: dict[str, object],
    message: str,
) -> None:
    with pytest.raises(ValidationError, match=message):
        _bundle(coverage=_coverage(**updates))


def test_requirement_coverage_status_policy_must_match_resolved_metric_definition() -> None:
    definition = _metric_definition().model_copy(
        update={
            "status_policy_refs": (
                FilterPolicyRefV2(
                    filter_policy_id="another_authorized_policy",
                    definition_version="v1",
                ),
            )
        }
    )

    with pytest.raises(ValueError, match="match metric definition"):
        _require_coverage_query_spec_closure(_coverage(), _query_spec(), definition)


def test_bundle_rejects_duplicate_canonical_candidate_identity() -> None:
    bundle = _bundle()
    first = bundle.items[0]
    duplicate_candidate = first.candidate.model_copy(update={"candidate_id": "candidate-duplicate"})
    duplicate = first.model_copy(
        update={
            "evidence_id": "evidence-duplicate",
            "candidate": duplicate_candidate,
        }
    )
    values = bundle.model_dump()
    values["items"] = (first, duplicate)

    with pytest.raises(ValidationError, match="canonical identities"):
        GovernedEvidenceBundleV2.model_validate(values)


def test_sufficiency_decision_reuses_v1_outcome_and_next_action_semantics() -> None:
    bundle = _bundle()
    decision = EvidenceSufficiencyDecisionV2.from_bundle(
        decision_id="decision-limited",
        bundle=bundle,
        outcome="stop_with_limitations",
        unresolved_requirement_ids=("sales-total-required",),
        reason_codes=("PARTIAL_EVIDENCE",),
        next_action=NextAction(
            action="continue_to_analysis_limited",
            reason_code="PARTIAL_EVIDENCE",
            target_ref=bundle.bundle_id,
        ),
        assessed_at=NOW,
    )

    assert decision.bundle_ref == bundle.to_ref()
    assert decision.requirements_hash == bundle.requirements_hash
    assert decision.next_action.action == "continue_to_analysis_limited"
    assert decision.decision_hash


def test_delta_is_bounded_and_cannot_change_scope_or_requirements() -> None:
    bundle = _bundle()
    delta = BoundedEvidenceDeltaV2(
        request_ref=bundle.request_ref,
        plan_ref=bundle.plan_ref,
        scope_grant_ref=bundle.scope_grant_ref,
        runtime_lineage_ref=bundle.runtime_lineage_ref,
        directive_ref=bundle.directive_ref,
        unresolved_requirement_ids=("sales-total-required",),
        max_calls=1,
        max_elapsed_ms=500,
    )
    decision = EvidenceSufficiencyDecisionV2.from_bundle(
        decision_id="decision-delta",
        bundle=bundle,
        outcome="delta_required",
        unresolved_requirement_ids=("sales-total-required",),
        reason_codes=("BOUNDED_DELTA_REQUIRED",),
        next_action=NextAction(
            action="request_bounded_delta",
            reason_code="BOUNDED_DELTA_REQUIRED",
            target_ref=bundle.bundle_id,
        ),
        assessed_at=NOW,
        bounded_delta=delta,
    )
    assert decision.bounded_delta.max_calls == 1

    other_scope = delta.model_copy(
        update={
            "scope_grant_ref": delta.scope_grant_ref.model_copy(
                update={"grant_id": "broader-grant"}
            )
        }
    )
    with pytest.raises(ValidationError, match="cannot broaden"):
        EvidenceSufficiencyDecisionV2.from_bundle(
            decision_id="decision-broader-delta",
            bundle=bundle,
            outcome="delta_required",
            unresolved_requirement_ids=("sales-total-required",),
            reason_codes=("BOUNDED_DELTA_REQUIRED",),
            next_action=NextAction(
                action="request_bounded_delta",
                reason_code="BOUNDED_DELTA_REQUIRED",
            ),
            assessed_at=NOW,
            bounded_delta=other_scope,
        )


def test_sufficient_outcome_requires_covered_semantic_closure() -> None:
    observation = _raw_observation(
        limitation_codes=(),
    )
    payload = AnalyticsDataViewPayloadV1.create(
        resolved_query_specs=(_query_spec(),),
        semantic_closures=(_semantic_closure(),),
        data_view_id="sales-count-view",
        observations=(observation,),
        row_count=2,
    )
    envelope = _result(
        payload,
        requirement_bindings=(
            RequirementBinding(
                requirement_id="sales-total-required",
                evidence_kind="analytics_observation",
                subject_refs=("sales-order",),
            ),
        ),
    )
    batch = _batch(envelope)
    candidate = EvidenceCandidateV2.from_execution(
        batch=batch,
        envelope=envelope,
        observation_id="obs-total",
        query_spec=_query_spec(),
        requirement_id="sales-total-required",
        candidate_id="candidate-sales-count",
    )
    qualified_item = _item(candidate).model_copy(update={"admission_limitation_codes": ()})
    coverage = _coverage(
        status="covered",
        qualified_item_ids=("evidence-sales-total",),
        limited_item_ids=(),
        reason_codes=("EVIDENCE_COVERED",),
    )
    bundle = GovernedEvidenceBundleV2(
        bundle_id="bundle-sales-count",
        execution_batch=batch,
        execution_batch_ref=candidate.batch_ref,
        execution_envelope_hashes=(envelope.envelope_hash,),
        request_ref=batch.request_ref,
        plan_ref=batch.plan_ref,
        scope_grant_ref=batch.scope_grant_ref,
        runtime_lineage_ref=batch.runtime_lineage_ref,
        directive_ref=_directive_ref(),
        query_specs=(_query_spec(),),
        items=(qualified_item,),
        requirement_coverage=(coverage,),
        built_at=NOW,
    )
    decision = EvidenceSufficiencyDecisionV2.from_bundle(
        decision_id="decision-sufficient",
        bundle=bundle,
        outcome="sufficient",
        unresolved_requirement_ids=(),
        reason_codes=("EVIDENCE_SUFFICIENT",),
        next_action=NextAction(
            action="continue_to_analysis",
            reason_code="EVIDENCE_SUFFICIENT",
        ),
        assessed_at=NOW,
    )

    assert decision.outcome == "sufficient"


def test_envelope_governance_codes_do_not_limit_a_clean_observation() -> None:
    observation = _raw_observation(limitation_codes=())
    payload = AnalyticsDataViewPayloadV1.create(
        resolved_query_specs=(_query_spec(),),
        semantic_closures=(_semantic_closure(),),
        data_view_id="sales-count-view-with-envelope-governance-codes",
        observations=(observation,),
        row_count=2,
    )
    envelope = _result(
        payload,
        requirement_bindings=(
            RequirementBinding(
                requirement_id="sales-total-required",
                evidence_kind="analytics_observation",
                subject_refs=("sales-order",),
            ),
        ),
        warning_codes=("POLICY_AUDIT_WARNING",),
        limitation_codes=("ENVELOPE_GOVERNANCE_LIMITATION",),
    )
    batch = _batch(envelope)
    candidate = EvidenceCandidateV2.from_execution(
        batch=batch,
        envelope=envelope,
        observation_id="obs-total",
        query_spec=_query_spec(),
        requirement_id="sales-total-required",
        candidate_id="candidate-clean-observation",
    )
    qualified_item = _item(candidate).model_copy(update={"admission_limitation_codes": ()})
    coverage = _coverage(
        status="covered",
        qualified_item_ids=("evidence-sales-total",),
        limited_item_ids=(),
        reason_codes=("EVIDENCE_COVERED",),
    )

    bundle = GovernedEvidenceBundleV2(
        bundle_id="bundle-clean-observation",
        execution_batch=batch,
        execution_batch_ref=candidate.batch_ref,
        execution_envelope_hashes=(envelope.envelope_hash,),
        request_ref=batch.request_ref,
        plan_ref=batch.plan_ref,
        scope_grant_ref=batch.scope_grant_ref,
        runtime_lineage_ref=batch.runtime_lineage_ref,
        directive_ref=_directive_ref(),
        query_specs=(_query_spec(),),
        items=(qualified_item,),
        requirement_coverage=(coverage,),
        built_at=NOW,
    )

    assert candidate.warning_codes == envelope.warning_codes
    assert candidate.limitation_codes == envelope.limitation_codes
    assert bundle.requirement_coverage[0].status == "covered"


def _citation_catalog() -> EvidenceCitationCatalogV2:
    bundle = _bundle()
    return EvidenceCitationCatalogV2.create(
        catalog_id="citation-catalog-sales",
        bundle_ref=bundle.to_ref(),
        bundle=bundle,
        citations=(
            EvidenceSafeCitationV2(
                citation_id="citation-sales-total",
                evidence_id="evidence-sales-total",
                source_label_key="sales_order_analytics",
            ),
        ),
    )


def test_evidence_citation_catalog_is_bijective_bundle_bound_and_self_verifying() -> None:
    catalog = _citation_catalog()
    restored = EvidenceCitationCatalogV2.model_validate(catalog.model_dump(mode="json"))

    assert restored == catalog
    assert restored.bundle_ref == restored.bundle.to_ref()
    assert restored.to_ref().artifact_hash == restored.content_hash
    assert restored.citations[0].citation_hash
    assert "preview_text" not in EvidenceSafeCitationV2.model_fields
    assert "source_span" not in EvidenceSafeCitationV2.model_fields


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("preview_text", "客户联系电话 13800000000"),
        ("file_name", "客户清单.xlsx"),
        ("source_span", "OR_ORDER:ROWID=secret"),
        ("db_row", {"BUYCOMPANYNAME": "某公司"}),
        ("physical_field", "TOTALAMOUNT"),
        ("phone", "13800000000"),
        ("address", "某市某区完整地址"),
        ("source_label", "自由显示文本"),
    ],
)
def test_safe_citation_rejects_pii_and_free_form_locators(
    field: str,
    value: object,
) -> None:
    values: dict[str, object] = {
        "citation_id": "citation-sales-total",
        "evidence_id": "evidence-sales-total",
        "source_label_key": "sales_order_analytics",
        field: value,
    }
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        EvidenceSafeCitationV2.model_validate(values)


def test_citation_catalog_rejects_dangling_duplicate_or_wrong_semantic_identity() -> None:
    bundle = _bundle()
    dangling = EvidenceSafeCitationV2(
        citation_id="citation-missing",
        evidence_id="missing-evidence",
        source_label_key="sales_order_analytics",
    )
    with pytest.raises(ValidationError, match="every Bundle Evidence ID exactly once"):
        EvidenceCitationCatalogV2.create(
            catalog_id="catalog-dangling",
            bundle_ref=bundle.to_ref(),
            bundle=bundle,
            citations=(dangling,),
        )

    citation = EvidenceSafeCitationV2(
        citation_id="citation-sales-total",
        evidence_id="evidence-sales-total",
        source_label_key="sales_order_analytics",
    )
    with pytest.raises(ValidationError, match="citation ids must be unique"):
        EvidenceCitationCatalogV2.create(
            catalog_id="catalog-duplicate",
            bundle_ref=bundle.to_ref(),
            bundle=bundle,
            citations=(citation, citation),
        )

    wrong_label = citation.model_copy(update={"source_label_key": "logistics_shipment_analytics"})
    with pytest.raises(ValidationError, match="semantic label"):
        EvidenceCitationCatalogV2.create(
            catalog_id="catalog-wrong-label",
            bundle_ref=bundle.to_ref(),
            bundle=bundle,
            citations=(wrong_label,),
        )


def test_citation_catalog_rejects_bundle_ref_and_hash_tampering() -> None:
    catalog = _citation_catalog()
    wrong_bundle_ref = catalog.bundle_ref.model_copy(update={"artifact_hash": "0" * 64})
    with pytest.raises(ValidationError, match="Bundle ref"):
        EvidenceCitationCatalogV2.create(
            catalog_id="catalog-wrong-bundle",
            bundle_ref=wrong_bundle_ref,
            bundle=catalog.bundle,
            citations=catalog.citations,
        )

    payload = catalog.model_dump(mode="json")
    payload["content_hash"] = "0" * 64
    with pytest.raises(ValidationError, match="content hash mismatch"):
        EvidenceCitationCatalogV2.model_validate(payload)
