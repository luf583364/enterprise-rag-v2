import json

import pytest
from pydantic import ValidationError

from app.domain.agent_run.delta_replanner import (
    CallAttemptRef,
    DeltaBudget,
    DeltaRequirement,
    EvidenceRequirementDelta,
)
from app.domain.agent_run.execution_result import ArtifactRef, TemporalScope
from app.tests._evidence_ingress_fixtures import NOW, refs


def _delta(**updates) -> EvidenceRequirementDelta:
    request, plan, grant, runtime = refs()
    attempt = CallAttemptRef(
        node_id="lookup-orders",
        call_fingerprint="e" * 64,
        status="empty",
        result_hash="f" * 64,
    )
    values = {
        "delta_id": "delta-1",
        "request_ref": request,
        "parent_plan_ref": plan,
        "parent_bundle_ref": ArtifactRef(
            artifact_id="bundle-1", revision=1, artifact_hash="1" * 64
        ),
        "scope_grant_ref": grant,
        "runtime_ref": runtime,
        "unresolved_requirements": (
            DeltaRequirement(
                requirement_id="orders-required",
                evidence_kind="business_record",
                allowed_evidence_kinds=("business_record",),
                subject_refs=("company-1",),
                temporal_scope=TemporalScope(),
                required_freshness="policy_defined",
                missing_dimensions=("evidence", "time"),
            ),
        ),
        "previous_attempts": (attempt,),
        "forbidden_call_fingerprints": (attempt.call_fingerprint,),
        "remaining_budget": DeltaBudget(
            remaining_calls=1, remaining_elapsed_ms=500
        ),
        "generated_at": NOW,
        "expires_at": grant.expires_at,
    }
    values.update(updates)
    return EvidenceRequirementDelta(**values)


def test_delta_contract_contains_evidence_needs_not_execution_instructions() -> None:
    payload = json.dumps(_delta().model_dump(mode="json"), ensure_ascii=False).lower()

    for forbidden in ("tool_name", "capability_id", "sql", "provider", "physical_source"):
        assert forbidden not in payload
    assert "orders-required" in payload
    assert "remaining_budget" in payload


def test_delta_contract_forbids_provider_specific_extra_fields() -> None:
    payload = _delta().model_dump()
    payload["sql"] = "select * from orders"

    with pytest.raises(ValidationError):
        EvidenceRequirementDelta.model_validate(payload)


def test_delta_is_bound_to_one_attempt_and_cannot_outlive_scope_grant() -> None:
    with pytest.raises(ValidationError):
        EvidenceRequirementDelta.model_validate(
            {**_delta().model_dump(), "attempt_number": 2}
        )
    with pytest.raises(ValidationError):
        EvidenceRequirementDelta.model_validate(
            {
                **_delta().model_dump(),
                "expires_at": _delta().scope_grant_ref.expires_at.replace(year=2027),
            }
        )


def test_terminal_attempt_fingerprint_must_reference_a_known_attempt() -> None:
    with pytest.raises(ValidationError):
        EvidenceRequirementDelta.model_validate(
            {
                **_delta().model_dump(),
                "forbidden_call_fingerprints": ("9" * 64,),
            }
        )
