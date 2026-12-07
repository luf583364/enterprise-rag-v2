"""Planning source admission uses real synthetic results and exact request-local permits."""

import json
from datetime import timedelta
from hashlib import sha256
from types import SimpleNamespace

import pytest

from app.application.execution.execution_planning_model_sources import (
    ExecutionPlanningModelScope,
    current_execution_planning_scope,
)
from app.application.access.network_policy_service import NetworkPolicyError
from app.domain.network_policy.contracts import (
    EgressCallV1,
    PurposeDestinationBindingV1,
    ResolvedNetworkContextV1,
    SyntheticPlanningPermitV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.tests.test_synthetic_planning_producer import _execute, _harness, _request


def _context(h):
    grant = h.root_input.scope_grant
    return ResolvedNetworkContextV1(
        schema_version="resolved-network-context.v1",
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        actor_id=grant.actor_id,
        auth_session_id="auth:synthetic",
        workspace_id="workspace:synthetic",
        conversation_session_id="chat:synthetic",
        network_binding_revision=1,
        answer_method="cloud",
        recipient_set_hash="a" * 64,
        release_id=h.root_input.runtime_lineage.release_id,
        data_profile_version=grant.data_profile_version,
        source_binding_version=grant.source_binding_version,
        model_access_release_id="models:synthetic",
        authorization_revision=grant.authorization_revision,
        network_policy_revision=1,
    )


def _scope(h, **updates):
    return ExecutionPlanningModelScope(
        **(
            dict(
                producer=h.producer,
                root_input=h.root_input,
                context=_context(h),
                max_call_seconds=5,
                now=h.clock,
            )
            | updates
        )
    )


def _observed_request(h):
    result = _execute(h)
    observation = h.producer.observe(result.to_ref(), step_index=1)
    return _request(h, observations=(observation,))


def _call(scope, prompt):
    sources = scope.for_model("analysis_planning")
    binding = PurposeDestinationBindingV1(
        model_access_release_id=scope.context.model_access_release_id,
        purpose="analysis_planning",
        network_mode="connected",
        connection_id="connection",
        connection_revision=1,
        model_entry_id="planning-model",
        model_revision=1,
        destination_id="destination",
        destination_revision=1,
    )
    return EgressCallV1(
        call_id="call:synthetic",
        context=scope.context,
        binding=binding,
        input_sources=sources.input_sources,
        input_text=prompt,
        input_tokens=1,
        max_input_tokens=10000,
        max_input_bytes=500000,
        deadline=scope.now() + timedelta(seconds=scope.max_call_seconds),
        synthetic_planning=SyntheticPlanningPermitV1(
            input=sources.synthetic_planning_inputs[0],
            context=scope.context,
            binding=binding,
        ),
    )


@pytest.mark.parametrize("observed", [False, True])
def test_initial_and_actual_observed_prompts_use_only_safe_typed_projection(monkeypatch, observed):
    h = _harness(monkeypatch)
    request = _observed_request(h) if observed else _request(h)
    scope = _scope(h)
    prompt = scope.build_prompt(request)
    body = json.loads(prompt.split("\n", 1)[1])["input"]
    assert body["input_status"] == "synthetic_unverified_not_evidence"
    assert body["metric_ref"] == h.root_input.query_spec.metric_refs[0].model_dump(mode="json")
    assert body["dimension_ref"]["dimension_id"] == "sales_month"
    assert body["root_period"] == {
        "period_start": "2025-01-01",
        "period_end_exclusive": "2026-01-01",
    }
    assert body["step_index"] == request.step_index
    assert h.root_input.analysis_directive.resolved_query not in prompt
    assert h.root_input.query_spec.source_id not in prompt
    assert h.root_input.scope_grant.grant_id not in prompt
    assert "scope_grant_ref" not in prompt and "source_provenance" not in prompt
    with scope.model_sources(request, prompt):
        assert current_execution_planning_scope() is scope
        sources = scope.for_model("analysis_planning")
        value = sources.synthetic_planning_inputs[0]
        assert sources.input_sources == (value.source,)
        assert sources.conversation_sources == sources.analytics_summaries == ()
        assert sources.synthetic_sources[0].source == value.source
        assert sources.synthetic_sources[0].parents == ()
        assert value.producer_ref_hash == canonical_sha256(h.producer.producer_ref)
        assert value.scenario_ref_hash == canonical_sha256(h.producer.scenario_ref)
        assert value.request_ref_hash == canonical_sha256(h.anchor.request_ref)
        assert value.scope_grant_hash == canonical_sha256(h.anchor.scope_grant_ref)
        assert value.runtime_lineage_hash == canonical_sha256(h.anchor.runtime_lineage_ref)
        assert value.planner_request_hash == canonical_sha256(request)
        assert value.prompt_hash == sha256(prompt.encode()).hexdigest()
        assert value.result_ref_hashes == tuple(
            canonical_sha256(o.result_ref) for o in request.observations
        )
        assert value.observation_ref_hashes == tuple(
            canonical_sha256(o.to_ref()) for o in request.observations
        )
        if observed:
            assert body["observations"][0]["points"] == [
                p.model_dump(mode="json") for p in request.observations[0].points
            ]
    assert current_execution_planning_scope() is None


def test_per_call_deadline_stays_fixed_and_fresh_checks_do_not_extend_permission(monkeypatch):
    h = _harness(monkeypatch)
    scope, request = _scope(h), _request(h)
    prompt = scope.build_prompt(request)
    with scope.model_sources(request, prompt):
        first = scope.for_model("analysis_planning")
        assert first.synthetic_planning_inputs[0].authorized_until == h.clock() + timedelta(
            seconds=5
        )
        h.clock.value += timedelta(seconds=2)
        assert scope.for_model("analysis_planning") == first
        h.clock.value += timedelta(seconds=4)
        with pytest.raises(NetworkPolicyError, match="egress_budget_exceeded"):
            scope.for_model("analysis_planning")


def test_grant_revalidation_and_anchor_deadlines_are_both_preserved(monkeypatch):
    h = _harness(monkeypatch, revalidate_after=timedelta(seconds=4))
    scope, request = _scope(h, max_call_seconds=60), _request(h)
    with scope.model_sources(request, scope.build_prompt(request)):
        assert (
            scope.for_model("analysis_planning").synthetic_planning_inputs[0].authorized_until
            == h.root_input.scope_grant.authorization_revalidate_at
        )
    h = _harness(monkeypatch)
    scope, request = _scope(h, max_call_seconds=60), _request(h)
    with scope.model_sources(request, scope.build_prompt(request)):
        assert (
            scope.for_model("analysis_planning").synthetic_planning_inputs[0].authorized_until
            == h.anchor.deadline_at
        )


@pytest.mark.parametrize(
    "field",
    [
        "request_id",
        "trace_id",
        "actor_id",
        "release_id",
        "data_profile_version",
        "source_binding_version",
        "authorization_revision",
    ],
)
def test_network_context_cannot_be_rebound_to_another_authority(monkeypatch, field):
    h = _harness(monkeypatch)
    value = 999 if field == "authorization_revision" else "different"
    with pytest.raises(NetworkPolicyError, match="network_context_changed"):
        _scope(h, context=_context(h).model_copy(update={field: value}))


@pytest.mark.parametrize("field", ["anchor_ref", "directive_ref", "catalog_entry_refs"])
def test_complete_authorized_refs_are_required_before_building_the_prompt(monkeypatch, field):
    h = _harness(monkeypatch)
    request = _request(h)
    original = (
        request.catalog_entry_refs[0] if field == "catalog_entry_refs" else getattr(request, field)
    )
    changed = original.model_copy(update={"artifact_hash": "f" * 64})
    update = (changed,) if field == "catalog_entry_refs" else changed
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        _scope(h).build_prompt(request.model_copy(update={field: update}))


def test_a_synthetic_label_or_foreign_result_does_not_replace_actual_issuance(monkeypatch):
    h, other = _harness(monkeypatch), _harness(monkeypatch)
    request = _observed_request(other)
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        _scope(h).build_prompt(request)
    own = _observed_request(h)
    claimed_business = own.observations[0].model_copy(
        update={"data_origin": "governed_business", "points": ()}
    )
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        _scope(h).build_prompt(own.model_copy(update={"observations": (claimed_business,)}))


def test_only_the_concrete_builtin_producer_can_establish_trust(monkeypatch):
    h = _harness(monkeypatch)
    fake = SimpleNamespace(**h.producer.__dict__)
    fake.require_request = lambda *_: None
    fake.require_observation = lambda *_: None
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        _scope(h, producer=fake)


@pytest.mark.parametrize(
    "purpose", ["answer", "query_understanding", "attachment_analysis", "embedding"]
)
def test_planning_sources_cannot_be_used_by_other_purposes(monkeypatch, purpose):
    h = _harness(monkeypatch)
    scope, request = _scope(h), _request(h)
    with scope.model_sources(request, scope.build_prompt(request)):
        with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
            scope.for_model(purpose)


def test_rewritten_prompt_and_evidence_cannot_expand_the_synthetic_input(monkeypatch):
    h = _harness(monkeypatch)
    scope, request = _scope(h), _request(h)
    prompt = scope.build_prompt(request)
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        with scope.model_sources(request, prompt + "\nprivate database metadata"):
            pytest.fail("modified prompt must not enter the model scope")
    with scope.model_sources(request, prompt):
        with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
            scope.for_model("analysis_planning", object())


def test_scope_is_restored_on_nested_calls_and_failure_without_leaking_sources(monkeypatch):
    h = _harness(monkeypatch)
    first, second, request = _scope(h), _scope(h), _request(h)
    prompt = first.build_prompt(request)
    with first.model_sources(request, prompt):
        with pytest.raises(RuntimeError, match="synthetic failure"):
            with second.model_sources(request, prompt):
                assert current_execution_planning_scope() is second
                with pytest.raises(NetworkPolicyError):
                    first.for_model("analysis_planning")
                raise RuntimeError("synthetic failure")
        assert current_execution_planning_scope() is first
        first.for_model("analysis_planning")
    assert current_execution_planning_scope() is None
    with pytest.raises(NetworkPolicyError):
        first.for_model("analysis_planning")


@pytest.mark.parametrize(
    "change", ["prompt", "context", "source", "input", "binding", "deadline", "missing_permit"]
)
def test_actual_call_must_match_the_fixed_current_permit(monkeypatch, change):
    h = _harness(monkeypatch)
    scope, request = _scope(h), _request(h)
    prompt = scope.build_prompt(request)
    with scope.model_sources(request, prompt):
        call = _call(scope, prompt)
        source = call.input_sources[0]
        assert scope.require_call(call, source)
        if change == "prompt":
            call = call.model_copy(update={"input_text": type(call.input_text)(prompt + "extra")})
        elif change == "context":
            call = call.model_copy(
                update={"context": call.context.model_copy(update={"workspace_id": "other"})}
            )
        elif change == "source":
            source = source.model_copy(update={"content_hash": "f" * 64})
        elif change == "input":
            call = call.model_copy(
                update={
                    "synthetic_planning": call.synthetic_planning.model_copy(
                        update={
                            "input": call.synthetic_planning.input.model_copy(
                                update={"producer_ref_hash": "f" * 64}
                            )
                        }
                    )
                }
            )
        elif change == "binding":
            call = call.model_copy(
                update={"binding": call.binding.model_copy(update={"destination_revision": 2})}
            )
        elif change == "deadline":
            call = call.model_copy(update={"deadline": h.clock() + timedelta(seconds=1)})
        else:
            call = call.model_copy(update={"synthetic_planning": None})
        with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
            scope.require_call(call, source)


def test_withdrawn_issued_result_is_rechecked_inside_the_active_scope(monkeypatch):
    h = _harness(monkeypatch)
    request = _observed_request(h)
    scope = _scope(h)
    with scope.model_sources(request, scope.build_prompt(request)):
        scope.for_model("analysis_planning")
        h.producer._issued.clear()
        with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
            scope.for_model("analysis_planning")


@pytest.mark.parametrize("seconds", [True, 0, 601])
def test_a_published_bounded_timeout_is_mandatory(monkeypatch, seconds):
    with pytest.raises(ValueError, match="published binding timeout"):
        _scope(_harness(monkeypatch), max_call_seconds=seconds)
