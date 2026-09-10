import ast
from datetime import timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.domain.agent_run.analysis_output import (
    AnalysisLimitationV1,
    AnalysisOutputEnvelopeV1,
    AnalysisOutputProjectionV1,
    VerifiedDataCellV1,
    VerifiedDataRowV1,
    VerifiedDataViewV1,
    merge_analysis_limitations,
)
from app.tests._delivery_contract_fixtures import (
    NOW,
    analysis_output,
    data_view,
    plan_ref,
    request_ref,
    runtime_ref,
    scope_ref,
)


def test_analysis_output_round_trips_and_self_verifies_hash() -> None:
    output = analysis_output()
    restored = AnalysisOutputEnvelopeV1.model_validate(output.model_dump(mode="json"))

    assert restored == output
    assert restored.to_ref().artifact_hash == restored.content_hash

    tampered = output.model_dump(mode="json")
    tampered["content_hash"] = "0" * 64
    with pytest.raises(ValidationError, match="content hash mismatch"):
        AnalysisOutputEnvelopeV1.model_validate(tampered)


def test_analysis_limitations_merge_to_one_stable_validated_contract() -> None:
    first = AnalysisLimitationV1(
        limitation_id="limitation:first",
        code="POLICY_FILTER_COUNTS_UNAVAILABLE",
        message="Filter counts are unavailable",
        severity="warning",
        evidence_ids=("evidence:first",),
    )
    second = first.model_copy(
        update={
            "limitation_id": "limitation:second",
            "evidence_ids": ("evidence:second",),
        }
    )

    merged = merge_analysis_limitations((first, second))

    assert merged == merge_analysis_limitations((second, first))
    assert merged[0].limitation_id.startswith("analysis-limitation-merged-")
    assert merged[0].evidence_ids == ("evidence:first", "evidence:second")
    assert AnalysisLimitationV1.model_validate(merged[0].model_dump()) == merged[0]


def test_analysis_limitation_merge_rejects_reference_union_over_contract_limit() -> None:
    first = AnalysisLimitationV1(
        limitation_id="limitation:first",
        code="POLICY_FILTER_COUNTS_UNAVAILABLE",
        message="Filter counts are unavailable",
        severity="warning",
        evidence_ids=tuple(f"evidence:first:{index}" for index in range(200)),
    )
    second = first.model_copy(
        update={
            "limitation_id": "limitation:second",
            "evidence_ids": tuple(f"evidence:second:{index}" for index in range(200)),
        }
    )

    with pytest.raises(ValidationError, match="at most 256 items"):
        merge_analysis_limitations((first, second))


def test_data_view_requires_complete_rectangular_rows_and_valid_cell_states() -> None:
    view = data_view()
    invalid_row = VerifiedDataRowV1(
        row_id="row-incomplete",
        cells=(
            VerifiedDataCellV1(
                column_id="order-id",
                value="RD1",
                status="supported",
                evidence_ids=("evidence-1",),
            ),
        ),
    )
    with pytest.raises(ValidationError, match="exactly one cell"):
        VerifiedDataViewV1.create(
            **{
                **view.model_dump(exclude={"schema_version", "content_hash", "rows"}),
                "rows": (invalid_row,),
            }
        )

    with pytest.raises(ValidationError, match="missing data cell requires"):
        VerifiedDataCellV1(column_id="amount", status="missing")


def test_analysis_output_outcome_closes_snapshot_data_and_limitations() -> None:
    base = analysis_output().model_dump(exclude={"schema_version", "content_hash"})
    with pytest.raises(ValidationError, match="cannot carry data views"):
        AnalysisOutputEnvelopeV1.create(
            **{
                **base,
                "outcome": "not_ready",
                "verified_snapshot_ref": None,
                "verified_snapshot_hash": None,
            }
        )

    limitation = AnalysisLimitationV1(
        limitation_id="limitation-1",
        code="ANALYSIS_DATA_AS_OF_UNKNOWN",
        message="证据没有提供明确的数据截止时间。",
        severity="warning",
    )
    limited = AnalysisOutputEnvelopeV1.create(
        **{
            **base,
            "outcome": "deliverable_with_limitations",
            "limitations": (limitation,),
        }
    )
    assert limited.outcome == "deliverable_with_limitations"

    with pytest.raises(ValidationError, match="snapshot ref/hash mismatch"):
        AnalysisOutputEnvelopeV1.create(
            **{
                **base,
                "verified_snapshot_hash": "f" * 64,
            }
        )


def test_non_deliverable_analysis_output_carries_no_partial_business_payload() -> None:
    refused = AnalysisOutputEnvelopeV1.create(
        analysis_output_id="analysis-output-refused",
        request_ref=request_ref(),
        plan_ref=plan_ref(),
        scope_grant_ref=scope_ref(),
        runtime_ref=runtime_ref(),
        outcome="refused",
        reason_codes=("ANALYSIS_REFUSED",),
        produced_at=NOW,
    )

    assert refused.verified_snapshot_ref is None
    assert refused.verified_data_views == ()


def test_analysis_output_requires_active_scope_grant() -> None:
    output = analysis_output()
    base = output.model_dump(exclude={"schema_version", "content_hash"})

    with pytest.raises(ValidationError, match="active ScopeGrant"):
        AnalysisOutputEnvelopeV1.create(
            **{
                **base,
                "produced_at": scope_ref().expires_at + timedelta(seconds=1),
            }
        )


def test_analysis_output_projection_is_checkpoint_safe_and_outcome_bound() -> None:
    output = analysis_output()
    projection = AnalysisOutputProjectionV1(
        idempotency_key="analysis-output-key-1",
        analysis_output_ref=output.to_ref(),
        outcome="deliverable",
        verified_claim_count=1,
        data_view_count=1,
        limitation_count=0,
        next_action="continue_to_delivery",
        reason_codes=("ANALYSIS_VERIFIED",),
    )

    assert projection.projection_hash == projection.projection_hash
    assert "verified_data_views" not in type(projection).model_fields
    assert "verified_snapshot" not in type(projection).model_fields

    with pytest.raises(ValidationError, match="next_action mismatch"):
        AnalysisOutputProjectionV1.model_validate(
            {
                **projection.model_dump(mode="json"),
                "next_action": "refuse",
            }
        )


def test_analysis_output_domain_has_no_framework_or_infrastructure_imports() -> None:
    path = Path(__file__).parents[1] / "domain" / "agent_run" / "analysis_output.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imports = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert not any(
        name.startswith(("fastapi", "sqlalchemy", "langgraph", "langchain", "app.infrastructure"))
        for name in imports
    )
