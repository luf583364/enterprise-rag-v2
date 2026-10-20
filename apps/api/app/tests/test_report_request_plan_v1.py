from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.request_plan_v1 import (
    REPORT_REQUEST_PLAN_V1_SCHEMA_VERSION,
    AdHocReportRequestV1,
    ReportRequestPlanV1,
    ReportingPeriodRequestV1,
    StandardReportRequestV1,
)


_HASH_A = "a" * 64
_HASH_B = "b" * 64
_HASH_C = "c" * 64


def _ref(
    artifact_id: str,
    artifact_schema_version: str,
    artifact_hash: str,
    *,
    revision: int = 1,
) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=artifact_schema_version,
        revision=revision,
        artifact_hash=artifact_hash,
    )


def _standard_request(**updates: object) -> StandardReportRequestV1:
    payload: dict[str, object] = {
        "kind": "standard",
        "report_family_id": "sales_standard_v1",
        "main_period": ReportingPeriodRequestV1(
            period_type="month",
            period_start=date(2026, 8, 1),
            period_end=date(2026, 8, 31),
        ),
        "period_mode": "completed",
        "timezone": "Asia/Shanghai",
        "locale": "zh-CN",
        "report_profile_ref": _ref(
            "report-profile:sales-standard-v1",
            "report-profile.v1",
            _HASH_C,
        ),
    }
    payload.update(updates)
    return StandardReportRequestV1.model_validate(payload)


def _plan(*, request: object | None = None, **updates: object) -> ReportRequestPlanV1:
    payload: dict[str, object] = {
        "report_request_plan_id": "report-request-plan:req-1",
        "request_id": "req-1",
        "trace_id": "req-1",
        "query_envelope_ref": _ref("req-1", "query-envelope.v1", _HASH_A),
        "route_plan_ref": _ref("route-plan-1", "route-plan.v1", _HASH_B, revision=2),
        "report_goal_id": "goal-report-1",
        "request": request or _standard_request(),
    }
    payload.update(updates)
    return ReportRequestPlanV1.model_validate(payload)


def test_standard_sidecar_binds_exact_request_route_goal_and_profile() -> None:
    plan = _plan()

    assert plan.schema_version == REPORT_REQUEST_PLAN_V1_SCHEMA_VERSION
    assert plan.revision == 1
    assert plan.query_envelope_ref.artifact_id == plan.request_id
    assert plan.query_envelope_ref.artifact_hash == _HASH_A
    assert plan.route_plan_ref.artifact_id == "route-plan-1"
    assert plan.route_plan_ref.revision == 2
    assert plan.route_plan_ref.artifact_hash == _HASH_B
    assert plan.report_goal_id == "goal-report-1"
    assert isinstance(plan.request, StandardReportRequestV1)
    assert plan.request.report_profile_ref.artifact_hash == _HASH_C
    assert plan.plan_hash == canonical_sha256(plan)
    assert plan.to_ref().artifact_hash == plan.plan_hash


@pytest.mark.parametrize("schema", ("query-envelope.v1", "query-envelope.v2", "query-envelope.v3"))
def test_standard_sidecar_preserves_supported_envelope_reference(schema: str) -> None:
    ref = _ref("req-1", schema, _HASH_A)
    plan = _plan(query_envelope_ref=ref)
    assert ReportRequestPlanV1.model_validate_json(plan.model_dump_json()).query_envelope_ref == ref


@pytest.mark.parametrize(
    ("ref", "message"),
    (
        (_ref("other", "query-envelope.v3", _HASH_A), "artifact id"),
        (_ref("req-1", "query-envelope.v3", _HASH_A, revision=2), "revision 1"),
        (_ref("req-1", "query-envelope.v99", _HASH_A), "QueryEnvelope schema"),
    ),
)
def test_network_sidecar_keeps_identity_and_version_guards(ref, message) -> None:
    with pytest.raises(ValidationError, match=message):
        _plan(query_envelope_ref=ref)


def test_network_v3_does_not_extend_ad_hoc_authorization() -> None:
    request = AdHocReportRequestV1(
        authorized_analysis_output_ref=_ref(
            "analysis-output-1", "analysis-output-envelope.v2", _HASH_C
        )
    )
    with pytest.raises(ValidationError, match="V2 authorization chain"):
        _plan(
            request=request,
            query_envelope_ref=_ref("req-1", "query-envelope.v3", _HASH_A),
            route_plan_ref=_ref("route-plan-1", "route-plan.v2", _HASH_B),
        )


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        (
            "query_envelope_ref",
            _ref("different-request", "query-envelope.v1", _HASH_A),
            "QueryEnvelope artifact id",
        ),
        (
            "query_envelope_ref",
            _ref("req-1", "document.v1", _HASH_A),
            "QueryEnvelope schema",
        ),
        (
            "route_plan_ref",
            _ref("route-plan-1", "execution-plan.v2", _HASH_B),
            "RoutePlan schema",
        ),
    ],
)
def test_sidecar_rejects_mismatched_or_wrongly_typed_authority_refs(
    field: str,
    value: object,
    message: str,
) -> None:
    with pytest.raises(ValidationError, match=message):
        _plan(**{field: value})


def test_ad_hoc_sidecar_accepts_only_an_authorized_analysis_output_ref() -> None:
    request = AdHocReportRequestV1(
        authorized_analysis_output_ref=_ref(
            "analysis-output-1",
            "analysis-output-envelope.v2",
            _HASH_C,
            revision=3,
        )
    )

    plan = _plan(
        request=request,
        query_envelope_ref=_ref("req-1", "query-envelope.v2", _HASH_A),
        route_plan_ref=_ref("route-plan-1", "route-plan.v2", _HASH_B, revision=2),
    )

    assert isinstance(plan.request, AdHocReportRequestV1)
    assert plan.request.kind == "ad_hoc"
    assert plan.request.authorized_analysis_output_ref.revision == 3

    with pytest.raises(ValidationError, match="AnalysisOutput schema"):
        AdHocReportRequestV1(
            authorized_analysis_output_ref=_ref(
                "evidence-1",
                "governed-evidence-bundle.v2",
                _HASH_C,
            )
        )


def test_request_union_is_discriminated_and_each_branch_is_complete() -> None:
    ad_hoc = _plan(
        request={
            "kind": "ad_hoc",
            "authorized_analysis_output_ref": _ref(
                "analysis-output-1",
                "analysis-output-envelope.v2",
                _HASH_C,
            ).model_dump(mode="json"),
        },
        query_envelope_ref=_ref("req-1", "query-envelope.v2", _HASH_A),
        route_plan_ref=_ref("route-plan-1", "route-plan.v2", _HASH_B, revision=2),
    )
    assert isinstance(ad_hoc.request, AdHocReportRequestV1)

    with pytest.raises(ValidationError):
        _plan(request={"kind": "standard"})
    with pytest.raises(ValidationError):
        _plan(request={"kind": "ad_hoc"})
    with pytest.raises(ValidationError):
        _plan(request={"kind": "unknown"})


def test_ad_hoc_sidecar_requires_the_v2_authorization_chain() -> None:
    request = AdHocReportRequestV1(
        authorized_analysis_output_ref=_ref(
            "analysis-output-1",
            "analysis-output-envelope.v2",
            _HASH_C,
        )
    )

    with pytest.raises(ValidationError, match="V2 authorization chain"):
        _plan(request=request)


def test_sidecar_preserves_current_request_trace_identity_rule() -> None:
    with pytest.raises(ValidationError, match="request_id must equal trace_id"):
        _plan(trace_id="trace-2")


@pytest.mark.parametrize(
    "forbidden_field",
    [
        "disposition",
        "goals",
        "scope_grant",
        "capabilities",
        "tools",
        "metric_ids",
        "sql",
        "template_id",
        "comparison_dag",
        "execution_nodes",
    ],
)
def test_sidecar_forbids_cross_layer_fields(forbidden_field: str) -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        _plan(**{forbidden_field: "forbidden"})


@pytest.mark.parametrize(
    "forbidden_field",
    [
        "metric_ids",
        "sql",
        "template_id",
        "comparison_windows",
        "tool_name",
    ],
)
def test_standard_request_forbids_execution_and_delivery_fields(forbidden_field: str) -> None:
    payload = _standard_request().model_dump(mode="python", round_trip=True)
    payload[forbidden_field] = "forbidden"
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        StandardReportRequestV1.model_validate(payload)


def test_standard_request_rejects_non_profile_ref_and_invalid_period_or_timezone() -> None:
    with pytest.raises(ValidationError, match="report profile schema"):
        _standard_request(report_profile_ref=_ref("template-1", "report-template.v1", _HASH_C))
    with pytest.raises(ValidationError, match="complete calendar month"):
        _standard_request(
            main_period=ReportingPeriodRequestV1(
                period_type="month",
                period_start=date(2026, 8, 1),
                period_end=date(2026, 8, 15),
            )
        )
    with pytest.raises(ValidationError, match="timezone"):
        _standard_request(timezone="not/a-timezone")


def test_current_to_date_allows_a_partial_natural_period() -> None:
    request = _standard_request(
        main_period=ReportingPeriodRequestV1(
            period_type="month",
            period_start=date(2026, 9, 1),
            period_end=date(2026, 9, 8),
        ),
        period_mode="current_to_date",
    )
    assert request.main_period.period_end == date(2026, 9, 8)


def test_nested_contracts_also_forbid_unknown_fields() -> None:
    request_payload = _standard_request().model_dump(mode="python", round_trip=True)
    request_payload["scope_grant_ref"] = _ref("grant-1", "authorized-scope-grant.v2", _HASH_B)
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        _plan(request=request_payload)
