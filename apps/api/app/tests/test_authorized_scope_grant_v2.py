from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.domain.query_routing.query_envelope import AnalysisOutputArtifactRefV2
from app.domain.query_routing.scope_grant import (
    AuthorizedScopeGrant,
    AuthorizedScopeGrantV2,
    ScopeBroadeningError,
    assert_scope_not_broadened,
)

NOW = datetime(2026, 9, 8, 8, 0, tzinfo=UTC)


def _analysis_ref(
    *, revision: int = 3, artifact_hash: str = "a" * 64
) -> AnalysisOutputArtifactRefV2:
    return AnalysisOutputArtifactRefV2(
        artifact_id="analysis-output-42",
        artifact_schema_version="analysis-output-envelope.v2",
        revision=revision,
        artifact_hash=artifact_hash,
    )


def _grant(**overrides: object) -> AuthorizedScopeGrantV2:
    analysis_ref = _analysis_ref()
    payload: dict[str, object] = {
        "grant_id": "grant-42",
        "request_id": "req-42",
        "trace_id": "req-42",
        "actor_id": "user-42",
        "role": "analyst",
        "workspace": "business",
        "capability_registry_version": "capability-v1",
        "data_profile_version": "profile-v1",
        "source_binding_version": "binding-v1",
        "requested_goal_types": ("delivery.report_request",),
        "authorized_goal_types": ("delivery.report_request",),
        "authorized_capability_ids": ("report_generation",),
        "scope_outcome": "full",
        "issued_at": NOW,
        "expires_at": NOW + timedelta(minutes=5),
        "resolved_analysis_output_ref": analysis_ref,
        "authorized_analysis_output_ref": analysis_ref,
    }
    payload.update(overrides)
    return AuthorizedScopeGrantV2.model_validate(payload)


def test_scope_grant_v2_binds_one_exact_resolved_analysis_revision() -> None:
    grant = _grant()
    restored = AuthorizedScopeGrantV2.model_validate_json(grant.model_dump_json())

    assert restored == grant
    assert restored.schema_version == "authorized-scope-grant.v2"
    assert restored.authorized_analysis_output_ref == restored.resolved_analysis_output_ref
    assert restored.to_ref().grant_version == "authorized-scope-grant.v2"
    assert restored.to_ref().grant_hash == restored.grant_hash


@pytest.mark.parametrize(
    "authorized_ref",
    (
        _analysis_ref(revision=4),
        _analysis_ref(artifact_hash="d" * 64),
    ),
)
def test_scope_grant_v2_rejects_any_non_exact_authorized_ref(
    authorized_ref: AnalysisOutputArtifactRefV2,
) -> None:
    with pytest.raises(ValidationError, match="exactly match resolved ref"):
        _grant(authorized_analysis_output_ref=authorized_ref)


def test_scope_grant_v2_denial_never_carries_an_authorized_artifact() -> None:
    denied = _grant(
        authorized_goal_types=(),
        authorized_capability_ids=(),
        authorized_analysis_output_ref=None,
        scope_outcome="denied",
        denied_reason_codes=("ANALYSIS_OUTPUT_NOT_AUTHORIZED",),
    )
    assert denied.authorized_analysis_output_ref is None

    with pytest.raises(ValidationError):
        _grant(
            authorized_goal_types=(),
            authorized_capability_ids=(),
            scope_outcome="denied",
            denied_reason_codes=("ANALYSIS_OUTPUT_NOT_AUTHORIZED",),
        )


def test_scope_grant_v2_partial_scope_authorizes_ref_only_with_report_goal() -> None:
    partial = _grant(
        requested_goal_types=(
            "business.descriptive_analysis",
            "delivery.report_request",
        ),
        authorized_goal_types=("business.descriptive_analysis",),
        authorized_capability_ids=("descriptive_analytics",),
        authorized_analysis_output_ref=None,
        scope_outcome="partial",
        limitation_codes=("REPORT_NOT_AUTHORIZED",),
    )
    assert partial.authorized_analysis_output_ref is None

    with pytest.raises(ValidationError, match="unauthorized report goal"):
        _grant(
            requested_goal_types=(
                "business.descriptive_analysis",
                "delivery.report_request",
            ),
            authorized_goal_types=("business.descriptive_analysis",),
            authorized_capability_ids=("descriptive_analytics",),
            scope_outcome="partial",
            limitation_codes=("REPORT_NOT_AUTHORIZED",),
        )


def test_scope_grant_v2_retry_cannot_switch_the_resolved_artifact() -> None:
    previous = _grant()
    changed_ref = _analysis_ref(revision=4, artifact_hash="d" * 64)
    current = _grant(
        grant_id="grant-43",
        resolved_analysis_output_ref=changed_ref,
        authorized_analysis_output_ref=changed_ref,
        parent_grant_hash=previous.grant_hash,
    )

    with pytest.raises(ScopeBroadeningError, match="resolved_analysis_output_ref"):
        assert_scope_not_broadened(previous, current)


def test_v1_scope_grant_shape_remains_unchanged() -> None:
    assert "resolved_analysis_output_ref" not in AuthorizedScopeGrant.model_fields
    assert "authorized_analysis_output_ref" not in AuthorizedScopeGrant.model_fields
