"""Synthetic planning audit uses the existing SQLite transaction and never stores input."""

from hashlib import sha256

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.application.access.network_policy_service import NetworkPolicyError
from app.domain.query_routing.hashing import canonical_sha256
from app.infrastructure.persistence.tables import NetworkPolicyAuditRow
from app.tests import test_model_request_runtime as legacy_summary
from app.tests.test_execution_planning_model_runtime import _completion, _runtime
from app.tests.test_model_access_api import SECRET
from app.tests.test_network_mode_context import configured as shared_configured
from app.tests.test_network_mode_context import harness as shared_harness

configured = shared_configured
harness = shared_harness


def _records(h, request_id):
    with h.sessions() as session:
        return session.scalars(
            select(NetworkPolicyAuditRow).where(
                NetworkPolicyAuditRow.request_id == request_id,
                NetworkPolicyAuditRow.operation.in_({"egress_decision"})
                | NetworkPolicyAuditRow.operation.like("synthetic_planning_%"),
            )
        ).all()


def _expected(call, decision):
    permit = call.synthetic_planning
    value = permit.input
    call_hash = sha256(call.call_id.encode()).hexdigest()
    values = {
        "origin": value.producer_ref_hash + ":" + value.scenario_ref_hash,
        "scope": value.scope_grant_hash + ":" + value.runtime_lineage_hash,
        "request": value.request_ref_hash + ":" + value.planner_request_hash,
        "content": value.source.content_hash + ":" + value.prompt_hash,
        "actual_prompt": sha256(call.input_text.get_secret_value().encode()).hexdigest(),
        "input_sources": canonical_sha256(
            [source.model_dump(mode="json", round_trip=True) for source in call.input_sources]
        ),
        "source": canonical_sha256(value.source),
        "context": canonical_sha256(call.context),
        "destination": canonical_sha256(call.binding),
        "permit": canonical_sha256(permit),
        "step": f"{value.step_index}:{len(value.result_ref_hashes)}:{decision.outcome}",
    }
    expected = {
        ("synthetic_planning_" + operation, call_hash + ":" + proof)
        for operation, proof in values.items()
    }
    expected.update(
        (
            "synthetic_planning_result",
            f"{call_hash}:{value.step_index}:{index}:{result_hash}:{observation_hash}",
        )
        for index, (result_hash, observation_hash) in enumerate(
            zip(
                value.result_ref_hashes,
                value.observation_ref_hashes,
                strict=True,
            )
        )
    )
    return expected


def _capture(h, monkeypatch):
    seen = []
    original = h.network_store.record_decision

    def record(*args, **kwargs):
        decision = original(*args, **kwargs)
        seen.append((kwargs["synthetic_planning_call"], decision))
        return decision

    monkeypatch.setattr(h.network_store, "record_decision", record)
    return seen


@pytest.mark.parametrize("observed", [False, True])
def test_exact_permit_and_actual_call_hashes_are_audited_before_secret_and_send(
    configured,
    monkeypatch,
    observed,
):
    run = _runtime(configured, monkeypatch, observed=observed)
    captured = _capture(configured, monkeypatch)
    with run.scope.model_sources(run.request, run.prompt):
        assert (
            run.runtime.resolve("analysis_planning", None).complete(_completion(run.prompt))
            == run.proposal.model_dump_json()
        )
    assert run.timeline == ["policy_allowed", "secret", "policy_allowed"]
    assert len(run.client.calls) == 1 and len(captured) == 2
    rows = _records(configured, run.runtime.context.request_id)
    proofs = {(row.operation, row.object_id) for row in rows if row.operation != "egress_decision"}
    assert proofs == set().union(*(_expected(call, decision) for call, decision in captured))
    assert {row.object_id for row in rows if row.operation == "egress_decision"} == {
        call.call_id for call, _ in captured
    }
    assert all(row.outcome == "egress_allowed" and len(row.object_id) <= 256 for row in rows)
    raw = str([row.__dict__ for row in rows])
    for forbidden in (
        run.prompt,
        run.synthetic.root_input.analysis_directive.resolved_query,
        SECRET,
        run.synthetic.producer.producer_ref.artifact_id,
        run.synthetic.producer.scenario_ref.artifact_id,
        run.synthetic.root_input.scope_grant.grant_id,
    ):
        assert forbidden not in raw
    for observation in run.request.observations:
        assert observation.model_dump_json() not in raw


def test_denied_actual_prompt_is_distinguishable_from_the_approved_prompt(configured, monkeypatch):
    run = _runtime(configured, monkeypatch)
    captured = _capture(configured, monkeypatch)
    rejected = run.prompt + "\nUnapproved extra instructions"
    with run.scope.model_sources(run.request, run.prompt):
        with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
            run.runtime.resolve("analysis_planning", None).complete(_completion(rejected))
    assert not run.client.calls and "secret" not in run.timeline
    assert len(captured) == 1 and captured[0][1].outcome == "deny"
    call, decision = captured[0]
    rows = _records(configured, run.runtime.context.request_id)
    assert {
        (row.operation, row.object_id) for row in rows if row.operation != "egress_decision"
    } == _expected(call, decision)
    expected_hash = call.synthetic_planning.input.prompt_hash
    actual_hash = sha256(rejected.encode()).hexdigest()
    assert expected_hash != actual_hash
    assert any(
        row.operation == "synthetic_planning_actual_prompt" and row.object_id.endswith(actual_hash)
        for row in rows
    )
    assert any(
        row.operation == "synthetic_planning_content" and row.object_id.endswith(expected_hash)
        for row in rows
    )
    assert all(row.outcome == "egress_source_denied" for row in rows)
    assert rejected not in str([row.__dict__ for row in rows])


@pytest.mark.parametrize("fail_at", ["secret", "transport"])
def test_partial_synthetic_audit_failure_rolls_back_the_entire_call_and_blocks_io(
    configured,
    monkeypatch,
    fail_at,
):
    run = _runtime(configured, monkeypatch)
    original = configured.network_store._audit
    records = 0

    def fail_in_transaction(*args, **kwargs):
        nonlocal records
        if args[5] == "synthetic_planning_content":
            records += 1
            if records == (1 if fail_at == "secret" else 2):
                raise OperationalError("synthetic audit unavailable", None, None)
        return original(*args, **kwargs)

    monkeypatch.setattr(configured.network_store, "_audit", fail_in_transaction)
    with run.scope.model_sources(run.request, run.prompt):
        with pytest.raises(NetworkPolicyError, match="required_audit_unavailable"):
            run.runtime.resolve("analysis_planning", None).complete(_completion(run.prompt))
    assert run.client.calls == []
    rows = _records(configured, run.runtime.context.request_id)
    if fail_at == "secret":
        assert rows == [] and run.timeline == []
    else:
        assert run.timeline == ["policy_allowed", "secret"]
        decisions = [row for row in rows if row.operation == "egress_decision"]
        assert len(decisions) == 1
        call_hash = sha256(decisions[0].object_id.encode()).hexdigest()
        assert all(
            row.object_id.startswith(call_hash + ":")
            for row in rows
            if row.operation != "egress_decision"
        )
        assert any(row.operation == "synthetic_planning_step" for row in rows)
        assert any(row.operation == "synthetic_planning_permit" for row in rows)


def test_existing_summary_transport_hash_audit_is_unchanged(configured):
    legacy_summary.test_summary_actual_transport_and_mandatory_hash_audit(configured)


def test_unvalidated_hash_fields_can_never_be_written_as_raw_audit_content(configured, monkeypatch):
    run = _runtime(configured, monkeypatch)
    original = configured.network_store.record_decision
    attempted = "Bearer synthetic-sensitive-audit-marker"

    def tamper_before_record(*args, **kwargs):
        permit = kwargs["synthetic_planning"]
        forged = permit.model_copy(
            update={
                "input": permit.input.model_copy(update={"producer_ref_hash": attempted}),
            }
        )
        kwargs["synthetic_planning"] = forged
        kwargs["synthetic_planning_call"] = kwargs["synthetic_planning_call"].model_copy(
            update={"synthetic_planning": forged},
        )
        return original(*args, **kwargs)

    monkeypatch.setattr(configured.network_store, "record_decision", tamper_before_record)
    with run.scope.model_sources(run.request, run.prompt):
        with pytest.raises(NetworkPolicyError, match="required_audit_unavailable"):
            run.runtime.resolve("analysis_planning", None).complete(_completion(run.prompt))
    assert run.client.calls == [] and "secret" not in run.timeline
    assert _records(configured, run.runtime.context.request_id) == []


def test_existing_summary_audit_failure_remains_fail_closed(configured, monkeypatch):
    legacy_summary.test_summary_audit_failure_prevents_provider_io_and_rolls_back_decision(
        configured, monkeypatch
    )
