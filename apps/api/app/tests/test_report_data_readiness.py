from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.application.reporting.report_data_readiness import (
    ReportDataBindingV1,
    ReportDataReadinessDecisionV1,
    ReportDataReadinessRequestV1,
    validate_readiness_decision,
)
from app.domain.agent_run.versioned_refs import (
    RuntimeLineageRefV1,
    SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION,
    VersionedArtifactRefV1,
)
from app.domain.analytics.source_binding import SOURCE_BINDING_V2_SCHEMA_VERSION
from app.domain.reporting.request_plan_v1 import ReportingPeriodRequestV1

NOW = datetime(2026, 9, 8, 2, 0, tzinfo=UTC)


def _binding(**updates: object) -> ReportDataBindingV1:
    profile_ref = _ref("profile-1", SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION)
    source_binding_ref = _ref("binding-1", SOURCE_BINDING_V2_SCHEMA_VERSION)
    values: dict[str, object] = {
        "organization_id": "org-1",
        "department_ids": ("department-1",),
        "source_id": "oracle-sales",
        "source_binding_version": "binding-v3",
        "data_profile_version": "profile-v5",
        "release_id": "release-v7",
        "authorization_revision": 11,
        "data_profile_ref": profile_ref,
        "source_binding_ref": source_binding_ref,
        "release_ref": RuntimeLineageRefV1.build(
            release_id="release-v7",
            runtime_data_profile_refs=(profile_ref,),
            capability_registry_version="capabilities-v1",
            source_binding_versions=("binding-v3",),
            policy_snapshot_version="policies-v1",
        ),
    }
    values.update(updates)
    return ReportDataBindingV1(**values)


def _request() -> ReportDataReadinessRequestV1:
    return ReportDataReadinessRequestV1(
        run_id="run-1",
        binding=_binding(),
        nominal_period=ReportingPeriodRequestV1(
            period_type="day",
            period_start=date(2026, 9, 7),
            period_end=date(2026, 9, 7),
        ),
        timezone="Asia/Shanghai",
        deadline_at=NOW + timedelta(hours=2),
        checked_at=NOW,
        attempt=1,
    )


def test_ready_decision_is_bound_to_exact_governed_source_versions() -> None:
    request = _request()
    decision = ReportDataReadinessDecisionV1(
        status="ready",
        binding=request.binding,
        checked_at=NOW,
        data_as_of=NOW - timedelta(minutes=1),
    )

    assert validate_readiness_decision(request, decision) == decision

    broadened = decision.model_copy(
        update={"binding": _binding(department_ids=("department-1", "department-2"))}
    )
    with pytest.raises(ValueError, match="changed the governed data binding"):
        validate_readiness_decision(request, broadened)


def test_ready_decision_requires_data_through_nominal_period_end() -> None:
    request = _request()
    stale = ReportDataReadinessDecisionV1(
        status="ready",
        binding=request.binding,
        checked_at=NOW,
        data_as_of=datetime(2026, 9, 7, 15, 59, tzinfo=UTC),
    )

    with pytest.raises(ValueError, match="does not cover"):
        validate_readiness_decision(request, stale)


def test_not_ready_and_failed_decisions_are_typed_without_data_as_of() -> None:
    request = _request()
    not_ready = ReportDataReadinessDecisionV1(
        status="not_ready",
        binding=request.binding,
        checked_at=NOW,
        reason_code="SOURCE_NOT_READY",
    )
    assert validate_readiness_decision(request, not_ready).reason_code == "SOURCE_NOT_READY"

    with pytest.raises(ValidationError, match="unready decision"):
        ReportDataReadinessDecisionV1(
            status="failed",
            binding=request.binding,
            checked_at=NOW,
            data_as_of=NOW,
        )


def test_readiness_contract_rejects_unsorted_scope_and_naive_time() -> None:
    with pytest.raises(ValidationError, match="sorted and unique"):
        _binding(department_ids=("department-2", "department-1"))
    with pytest.raises(ValidationError, match="timezone-aware"):
        ReportDataReadinessRequestV1.model_validate(
            {
                **_request().model_dump(mode="python"),
                "deadline_at": datetime(2026, 9, 8, 4, 0),
            }
        )


def _ref(artifact_id: str, schema: str) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema,
        revision=1,
        artifact_hash="a" * 64,
    )
