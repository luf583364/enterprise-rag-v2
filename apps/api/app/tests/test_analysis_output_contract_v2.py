from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.domain.agent_run.analysis_output import (
    AnalysisLimitationV1,
    AnalysisOutputEnvelopeV1,
    VerifiedDataColumnV1,
)
from app.domain.agent_run.analysis_output_v2 import (
    ANALYSIS_OUTPUT_ENVELOPE_V2,
    AnalysisOutputEnvelopeV2,
    AnalysisOutputProjectionV2,
    AnalysisOutputRefV2,
    VerifiedDataCellV2,
    VerifiedDataRowV2,
    VerifiedDataViewV2,
)
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.agent_run.claims_v3 import VerifiedAnalysisSnapshotV3
from app.domain.agent_run.versioned_refs import (
    SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION,
    RuntimeLineageRefV1,
    VersionedArtifactRefV1,
)
from app.tests._delivery_contract_fixtures import (
    analysis_output,
    scope_ref,
)
from app.tests.test_verified_analysis_snapshot_v3 import _snapshot_values


def _runtime_lineage() -> RuntimeLineageRefV1:
    return RuntimeLineageRefV1.build(
        release_id="release-sales-analytics",
        runtime_data_profile_refs=(
            VersionedArtifactRefV1(
                artifact_id="data-profile-sales-oracle",
                artifact_schema_version=SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION,
                revision=2,
                artifact_hash="b" * 64,
            ),
        ),
        capability_registry_version="capability-registry.17",
        source_binding_versions=("source-binding.sales.4",),
        policy_snapshot_version="policy-snapshot.9",
    )


def _snapshot_ref(
    schema_version: str = "verified-analysis-snapshot.v3",
) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id="verified-analysis-sales-v3",
        artifact_schema_version=schema_version,
        revision=4,
        artifact_hash="a" * 64,
    )


def _v2_data_view(
    snapshot: VerifiedAnalysisSnapshotV3 | None = None,
) -> VerifiedDataViewV2:
    snapshot = snapshot or VerifiedAnalysisSnapshotV3.create(**_snapshot_values())
    evidence = snapshot.analysis_input.evidence.items[0]
    observation = evidence.candidate.content.observation
    return VerifiedDataViewV2.create(
        data_view_id="data-view-1",
        kind="record_set",
        title_key="delivery.order_details",
        subject_refs=(),
        columns=(
            VerifiedDataColumnV1(
                column_id="amount",
                semantic_field_id=observation.metric_id,
                label_key=f"metric.{observation.metric_id}",
                value_type="decimal",
                unit=observation.unit_code,
                sensitivity="internal",
            ),
        ),
        rows=(
            VerifiedDataRowV2(
                row_id="row-1",
                subject_ref=None,
                cells=(
                    VerifiedDataCellV2(
                        column_id="amount",
                        value_type="decimal",
                        value=observation.value_decimal,
                        status="supported",
                        evidence_ids=(evidence.evidence_id,),
                        metric_id=observation.metric_id,
                        metric_definition_version=observation.metric_definition_version,
                        period_start=observation.period_start,
                        period_end=observation.period_end,
                    ),
                ),
            ),
        ),
    )


def _output(**updates: object) -> AnalysisOutputEnvelopeV2:
    marker = object()
    supplied_snapshot = updates.pop("verified_snapshot", marker)
    if supplied_snapshot is marker or supplied_snapshot is None:
        snapshot = VerifiedAnalysisSnapshotV3.create(**_snapshot_values())
    else:
        snapshot = supplied_snapshot
    snapshot_ref = snapshot.to_ref()
    limitations = tuple(
        AnalysisLimitationV1(
            limitation_id=f"limitation-{index}",
            code=code,
            message=code,
            severity="warning",
        )
        for index, code in enumerate(snapshot.limitations)
    )
    values: dict[str, object] = {
        "analysis_output_id": "analysis-output-sales-v2",
        "revision": 3,
        "request_ref": snapshot.request_ref,
        "plan_ref": snapshot.plan_ref,
        "scope_grant_ref": snapshot.scope_grant_ref,
        "runtime_ref": snapshot.runtime_lineage_ref,
        "analysis_input_ref": snapshot.analysis_input_ref,
        "verified_snapshot_ref": snapshot_ref,
        "verified_snapshot_hash": snapshot_ref.artifact_hash,
        "verified_snapshot": snapshot if supplied_snapshot is not None else None,
        "outcome": "deliverable_with_limitations" if limitations else "deliverable",
        "verified_data_views": (_v2_data_view(snapshot),),
        "limitations": limitations,
        "reason_codes": (
            "ANALYSIS_VERIFIED_WITH_LIMITATIONS" if limitations else "ANALYSIS_VERIFIED",
        ),
        "data_as_of": snapshot.data_as_of,
        "produced_at": snapshot.analysis_input.handoff_at,
    }
    values.update(updates)
    return AnalysisOutputEnvelopeV2.create(**values)


def test_v2_round_trips_and_self_verifies_typed_hash_and_revision() -> None:
    output = _output()
    restored = AnalysisOutputEnvelopeV2.model_validate(output.model_dump(mode="json"))

    assert restored == output
    assert restored.schema_version == ANALYSIS_OUTPUT_ENVELOPE_V2
    assert restored.revision == 3
    assert restored.verified_snapshot is not None
    assert restored.runtime_ref == restored.verified_snapshot.runtime_lineage_ref
    assert restored.to_ref() == AnalysisOutputRefV2(
        artifact_id=restored.analysis_output_id,
        artifact_schema_version=ANALYSIS_OUTPUT_ENVELOPE_V2,
        revision=restored.revision,
        artifact_hash=restored.content_hash,
    )

    tampered = output.model_dump(mode="json")
    tampered["content_hash"] = "0" * 64
    with pytest.raises(ValidationError, match="v2 content hash mismatch"):
        AnalysisOutputEnvelopeV2.model_validate(tampered)


def test_v2_requires_verified_analysis_snapshot_v3_ref_schema() -> None:
    wrong_ref = _snapshot_ref("verified-analysis-snapshot.v2")

    with pytest.raises(ValidationError, match="snapshot ref schema version"):
        _output(
            verified_snapshot_ref=wrong_ref,
            verified_snapshot_hash=wrong_ref.artifact_hash,
        )


def test_v2_preserves_v1_outcome_data_view_and_limitation_closure() -> None:
    limitation = AnalysisLimitationV1(
        limitation_id="limitation-currency",
        code="ANALYSIS_CURRENCY_UNCONFIRMED",
        message="销售金额币种尚未确认。",
        severity="warning",
    )
    with pytest.raises(ValidationError, match="limitation codes must exactly equal"):
        _output(
            outcome="deliverable_with_limitations",
            limitations=(limitation,),
        )
    limited = _output()
    assert limited.verified_data_views == (_v2_data_view(),)
    assert {item.code for item in limited.limitations} == set(limited.verified_snapshot.limitations)

    with pytest.raises(ValidationError, match="limitation codes must exactly equal"):
        _output(outcome="deliverable_with_limitations", limitations=())
    with pytest.raises(ValidationError, match="limitation codes must exactly equal"):
        _output(outcome="deliverable", limitations=(limitation,))
    with pytest.raises(ValidationError, match="cannot carry data views"):
        _output(
            outcome="not_ready",
            analysis_input_ref=None,
            verified_snapshot_ref=None,
            verified_snapshot_hash=None,
            verified_snapshot=None,
        )


def test_v2_rejects_fact_injection_through_limitation_message() -> None:
    output = _output()
    snapshot = output.verified_snapshot
    assert snapshot is not None
    forged = output.limitations[0].model_copy(
        update={"message": "Sales revenue increased by 99 percent."}
    )

    with pytest.raises(ValidationError, match="messages must equal their codes"):
        _output(
            verified_snapshot=snapshot,
            limitations=(forged, *output.limitations[1:]),
        )


def test_v2_rejects_snapshot_hash_mismatch_and_expired_scope() -> None:
    with pytest.raises(ValidationError, match="snapshot ref/hash mismatch"):
        _output(verified_snapshot_hash="f" * 64)
    with pytest.raises(ValidationError, match="active ScopeGrant"):
        _output(produced_at=scope_ref().expires_at + timedelta(seconds=1))


def test_v2_data_view_preserves_decimal_and_rejects_float_or_type_tamper() -> None:
    output = _output()
    restored = AnalysisOutputEnvelopeV2.model_validate(output.model_dump(mode="json"))
    value = restored.verified_data_views[0].rows[0].cells[0].value
    snapshot = restored.verified_snapshot
    assert snapshot is not None
    expected = snapshot.analysis_input.evidence.items[0].candidate.content.observation.value_decimal

    assert value == expected
    assert isinstance(value, Decimal)

    with pytest.raises(ValidationError, match="must not use float"):
        VerifiedDataCellV2(
            column_id="amount",
            value_type="currency",
            value=100.1,
            status="supported",
            evidence_ids=("evidence-2",),
        )
    with pytest.raises(ValidationError, match="value_type must match"):
        view = _v2_data_view()
        VerifiedDataViewV2.create(
            **{
                **view.model_dump(exclude={"schema_version", "content_hash"}),
                "rows": (
                    VerifiedDataRowV2(
                        row_id="row-1",
                        subject_ref=None,
                        cells=(
                            VerifiedDataCellV2(
                                column_id="amount",
                                value_type="string",
                                value="100.00",
                                status="supported",
                                evidence_ids=view.rows[0].cells[0].evidence_ids,
                            ),
                        ),
                    ),
                ),
            }
        )


def test_v2_rejects_fake_values_evidence_and_physical_or_pii_columns() -> None:
    snapshot = VerifiedAnalysisSnapshotV3.create(**_snapshot_values())
    valid = _v2_data_view(snapshot)
    cell = valid.rows[0].cells[0]

    def changed_view(
        *, semantic_field_id: str, value: Decimal, evidence_id: str
    ) -> VerifiedDataViewV2:
        return VerifiedDataViewV2.create(
            **{
                **valid.model_dump(exclude={"schema_version", "content_hash", "columns", "rows"}),
                "columns": (
                    valid.columns[0].model_copy(update={"semantic_field_id": semantic_field_id}),
                ),
                "rows": (
                    VerifiedDataRowV2(
                        row_id="row-1",
                        subject_ref=None,
                        cells=(
                            cell.model_copy(
                                update={"value": value, "evidence_ids": (evidence_id,)}
                            ),
                        ),
                    ),
                ),
            }
        )

    with pytest.raises(ValidationError, match="canonical semantic key"):
        VerifiedDataViewV2.create(
            **{
                **valid.model_dump(exclude={"schema_version", "content_hash", "columns"}),
                "columns": (
                    valid.columns[0].model_copy(
                        update={
                            "semantic_field_id": "source_order_id",
                            "label_key": "field.amount",
                        }
                    ),
                ),
            }
        )

    for field, value in (
        ("metric_id", "sales_amount_total"),
        ("metric_definition_version", "v999"),
        ("period_start", cell.period_start.replace(year=2021)),
        ("period_end", cell.period_end.replace(year=2021)),
    ):
        with pytest.raises(
            ValidationError,
            match="canonical semantic key|must equal Evidence or Analysis result",
        ):
            tampered_view = VerifiedDataViewV2.create(
                **{
                    **valid.model_dump(exclude={"schema_version", "content_hash", "rows"}),
                    "rows": (
                        valid.rows[0].model_copy(
                            update={"cells": (cell.model_copy(update={field: value}),)}
                        ),
                    ),
                }
            )
            _output(
                verified_snapshot=snapshot,
                verified_data_views=(tampered_view,),
            )

    with pytest.raises(ValidationError, match="must equal Evidence or Analysis result"):
        _output(
            verified_snapshot=snapshot,
            verified_data_views=(
                changed_view(
                    semantic_field_id=valid.columns[0].semantic_field_id,
                    value=Decimal(str(cell.value)) + Decimal("1"),
                    evidence_id=cell.evidence_ids[0],
                ),
            ),
        )
    with pytest.raises(ValidationError, match="fake Evidence"):
        _output(
            verified_snapshot=snapshot,
            verified_data_views=(
                changed_view(
                    semantic_field_id=valid.columns[0].semantic_field_id,
                    value=Decimal(str(cell.value)),
                    evidence_id="evidence-forged",
                ),
            ),
        )
    for forbidden_field in ("OR_ORDER.RECEIVER_PHONE", "receiver_phone"):
        with pytest.raises(
            ValidationError,
            match="canonical semantic key|field-policy logical projection",
        ):
            _output(
                verified_snapshot=snapshot,
                verified_data_views=(
                    changed_view(
                        semantic_field_id=forbidden_field,
                        value=Decimal(str(cell.value)),
                        evidence_id=cell.evidence_ids[0],
                    ),
                ),
            )


def test_v2_projection_ref_is_schema_explicit_and_rejects_v1_ref() -> None:
    output = _output()
    projection = AnalysisOutputProjectionV2(
        idempotency_key="analysis-output-v2-key",
        analysis_output_ref=output.to_ref(),
        outcome="deliverable",
        verified_claim_count=1,
        data_view_count=1,
        limitation_count=0,
        next_action="continue_to_delivery",
        reason_codes=("ANALYSIS_VERIFIED",),
    )

    assert projection.analysis_output_ref is not None
    assert projection.analysis_output_ref.artifact_schema_version == ANALYSIS_OUTPUT_ENVELOPE_V2
    assert projection.projection_hash == projection.projection_hash

    v1_ref = ArtifactRef(
        artifact_id=output.analysis_output_id,
        revision=output.revision,
        artifact_hash=output.content_hash,
    )
    with pytest.raises(ValidationError):
        AnalysisOutputProjectionV2.model_validate(
            {
                **projection.model_dump(mode="json"),
                "analysis_output_ref": v1_ref.model_dump(mode="json"),
            }
        )


def test_v1_parser_rejects_v2_and_v1_remains_compatible_without_inferred_upgrade() -> None:
    v2 = _output()
    with pytest.raises(ValidationError):
        AnalysisOutputEnvelopeV1.model_validate(v2.model_dump(mode="json"))

    v1 = analysis_output()
    assert AnalysisOutputEnvelopeV1.model_validate(v1.model_dump(mode="json")) == v1
    with pytest.raises(ValidationError):
        AnalysisOutputEnvelopeV2.create(**v1.model_dump(exclude={"schema_version", "content_hash"}))
