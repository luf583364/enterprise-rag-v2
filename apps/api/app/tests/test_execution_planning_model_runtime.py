"""Real planning admission and transport composition, with a fake provider and temporary state."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from app.application.execution.execution_planning_model_sources import (
    ExecutionPlanningModelScope,
    current_execution_planning_scope,
)
from app.application.model_access.model_request_runtime import ModelRequestRuntime
from app.application.access.network_policy_service import NetworkPolicyError
from app.application.access.network_source_service import NetworkSourceService
from app.domain.agent_run.execution_loop import ExecutionStepProposalV1
from app.domain.model_access.contracts import ModelAccessReleaseV1
from app.domain.network_policy.contracts import NetworkPreferenceV1, SourceVersionRefV1
from app.domain.query_routing.query_envelope import RuntimeSnapshot
from app.infrastructure.persistence.tables import NetworkPolicyAuditRow
from app.tests import test_lf_acceptance_query_catalog as catalog_fixture
from app.tests.test_model_access_generator import FakeClient, full_reply
from app.tests.test_network_mode_context import configured as shared_configured
from app.tests.test_network_mode_context import harness as shared_harness
from app.tests.test_synthetic_planning_producer import _execute, _harness, _request

configured = shared_configured
harness = shared_harness


def _runtime(h, monkeypatch, *, observed=True, planning=True, client=None, method="cloud"):
    # Only move the existing synthetic fixture's dates; business rules and frozen cases stay intact.
    monkeypatch.setattr(catalog_fixture, "NOW", datetime.now(UTC) - timedelta(seconds=1))
    synthetic = _harness(monkeypatch)
    grant = synthetic.root_input.scope_grant
    h.current = h.actor = replace(
        h.actor, actor_id=grant.actor_id, authorization_revision=grant.authorization_revision
    )
    h.auth = replace(h.auth, user_id=grant.actor_id)
    h.runtime = RuntimeSnapshot(
        release_id=synthetic.anchor.runtime_lineage_ref.release_id,
        configuration_version="synthetic-config",
        capability_registry_version=grant.capability_registry_version,
        standard_business_model_version="synthetic-business",
        data_profile_version=grant.data_profile_version,
        source_binding_version=grant.source_binding_version,
    )
    snapshot = h.models.freeze()
    models = tuple(
        model.model_copy(
            update={
                "capabilities": model.capabilities.model_copy(
                    update={
                        "context_tokens": 32768,
                        "max_output_tokens": 1024,
                        "structured_output": True,
                    }
                )
            }
        )
        for model in snapshot.release.models
    )
    bindings = snapshot.release.purpose_bindings
    if planning:
        bindings += (
            bindings[0].model_copy(
                update={
                    "purpose_id": "analysis_planning",
                    "required_capabilities": ("structured_output",),
                }
            ),
        )
    snapshot = replace(
        snapshot,
        release=ModelAccessReleaseV1.model_validate(
            snapshot.release.model_copy(
                update={"models": models, "purpose_bindings": bindings}
            ).model_dump(),
        ),
    )
    if method == "intranet":
        # Test-only retained release and destination; FakeClient performs no I/O.
        url = "http://127.0.0.1:12345/v1"
        snapshot = replace(
            snapshot,
            release=ModelAccessReleaseV1.model_validate(
                snapshot.release.model_dump()
                | {
                    "connections": tuple(
                        c.model_copy(update={"base_url": url}) for c in snapshot.release.connections
                    ),
                    "purpose_bindings": tuple(
                        b.model_copy(update={"network_mode": "intranet"})
                        for b in snapshot.release.purpose_bindings
                    ),
                },
            ),
        )
        monkeypatch.setattr(
            h.models,
            "destinations",
            tuple(
                d.model_copy(
                    update={
                        "base_url": url,
                        "network_mode": "intranet",
                        "allowed_ip_ranges": ("127.0.0.1/32",),
                    }
                )
                for d in h.models.destinations
            ),
        )
    monkeypatch.setattr(h.models, "load", lambda release_id, **_revisions: snapshot)
    availability = h.network.availability(h.actor, h.auth.session_id, h.runtime)
    session, binding = h.network.create_session(
        NetworkPreferenceV1(
            contract_version="network-policy.v1",
            answer_method=method,
            expected_availability_revision=availability.availability_revision,
        ),
        h.actor,
        h.auth.session_id,
        h.runtime,
        session_type="qa",
        title="Synthetic planning",
        request_id="synthetic-create",
        trace_id="synthetic-create",
    )
    context = h.network.resolve_context(
        h.actor,
        h.auth.session_id,
        h.runtime,
        session_id=session.session_id,
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        contract_version="network-policy.v1",
        answer_method=method,
        expected_binding_revision=binding.revision,
    )
    scope = ExecutionPlanningModelScope(
        producer=synthetic.producer,
        root_input=synthetic.root_input,
        context=context,
        max_call_seconds=30,
        now=synthetic.clock,
    )
    request = _request(synthetic)
    if observed:
        result = _execute(synthetic)
        observation = synthetic.producer.observe(result.to_ref(), step_index=1)
        request = _request(synthetic, observations=(observation,))
    prompt = scope.build_prompt(request)
    proposal = ExecutionStepProposalV1(
        artifact_id="proposal:synthetic",
        step_index=request.step_index,
        action="finish",
        observation_refs=tuple(o.to_ref() for o in request.observations),
    )
    fake = client or FakeClient(full_reply(text=proposal.model_dump_json()))

    def original_scope(call, source, _kb):
        current = current_execution_planning_scope()
        return current is not None and current.require_call(call, source)

    sources = NetworkSourceService(
        h.network_store,
        None,
        None,
        current_actor=lambda _: h.current,
        readable_kb_ids=lambda _: (),
        document_readable=lambda *_: False,
        original_scope_contains=original_scope,
        current_destination_bindings=lambda: snapshot.policy_bindings(method),
    )
    override = SimpleNamespace(value=None)

    def trusted(purpose, evidence):
        current = current_execution_planning_scope()
        if current is None:
            raise NetworkPolicyError("egress_source_denied")
        value = current.for_model(purpose, evidence)
        return override.value(value) if override.value else value

    runtime = ModelRequestRuntime(
        context,
        h.models,
        h.network,
        sources,
        trusted,
        fake,
        task_deadline=synthetic.anchor.deadline_at,
    )
    timeline = []
    original_authorize, original_secret = h.network.authorize_call, h.models.secret

    def authorize(*args, **kwargs):
        result = original_authorize(*args, **kwargs)
        timeline.append("policy_allowed")
        return result

    def secret(*args, **kwargs):
        timeline.append("secret")
        return original_secret(*args, **kwargs)

    monkeypatch.setattr(h.network, "authorize_call", authorize)
    monkeypatch.setattr(h.models, "secret", secret)
    return SimpleNamespace(
        h=h,
        synthetic=synthetic,
        scope=scope,
        request=request,
        prompt=prompt,
        proposal=proposal,
        runtime=runtime,
        client=fake,
        timeline=timeline,
        override=override,
    )


def _completion(prompt):
    return SimpleNamespace(
        operation="dynamic_analysis_step_propose",
        prompt=prompt,
        max_output_tokens=512,
        timeout_ms=5000,
    )


def test_actual_synthetic_result_reaches_the_existing_governed_completion(configured, monkeypatch):
    run = _runtime(configured, monkeypatch)
    shared_callback = configured.network.source_authorizations
    with run.scope.model_sources(run.request, run.prompt):
        result = run.runtime.resolve("analysis_planning", None).complete(_completion(run.prompt))
    assert result == run.proposal.model_dump_json()
    assert run.timeline == ["policy_allowed", "secret", "policy_allowed"]
    assert len(run.client.calls) == 1
    assert run.client.calls[0][1]["payload"]["messages"][0]["content"] == run.prompt
    assert configured.network.source_authorizations is shared_callback
    assert configured.source_reads == 0
    with configured.sessions() as session:
        rows = session.scalars(
            select(NetworkPolicyAuditRow).where(
                NetworkPolicyAuditRow.operation.like("synthetic_planning_%"),
            )
        ).all()
        decisions = session.scalars(
            select(NetworkPolicyAuditRow).where(
                NetworkPolicyAuditRow.operation == "egress_decision",
                NetworkPolicyAuditRow.request_id == run.runtime.context.request_id,
            )
        ).all()
        assert len(decisions) == 2
        required = {
            "synthetic_planning_origin",
            "synthetic_planning_scope",
            "synthetic_planning_request",
            "synthetic_planning_content",
            "synthetic_planning_actual_prompt",
            "synthetic_planning_input_sources",
            "synthetic_planning_source",
            "synthetic_planning_context",
            "synthetic_planning_destination",
            "synthetic_planning_permit",
            "synthetic_planning_step",
            "synthetic_planning_result",
        }
        call_hashes = {sha256(row.object_id.encode()).hexdigest() for row in decisions}
        assert all(row.object_id.partition(":")[0] in call_hashes for row in rows)
        for call_hash in call_hashes:
            related = [row for row in rows if row.object_id.startswith(call_hash + ":")]
            assert required <= {row.operation for row in related}
            assert sum(row.operation == "synthetic_planning_result" for row in related) == len(
                run.request.observations
            )
            assert any(
                row.operation == "synthetic_planning_actual_prompt"
                and row.object_id.endswith(sha256(run.prompt.encode()).hexdigest())
                for row in related
            )
        assert all(run.prompt not in str(row.__dict__) for row in rows)


@pytest.mark.parametrize(
    "change",
    ["prompt", "source_version", "business_root", "auth_revoked", "issued_result_withdrawn"],
)
def test_denied_planning_input_never_reads_a_secret_or_calls_provider(
    configured, monkeypatch, change
):
    run = _runtime(configured, monkeypatch)
    with run.scope.model_sources(run.request, run.prompt):
        generator = run.runtime.resolve("analysis_planning", None)
        prompt = run.prompt
        if change == "prompt":
            prompt += "\nUnapproved extra input"
        elif change == "source_version":
            run.override.value = lambda value: value.model_copy(
                update={
                    "synthetic_sources": (
                        value.synthetic_sources[0].model_copy(update={"currently_readable": False}),
                    ),
                }
            )
        elif change == "business_root":
            run.override.value = lambda value: value.model_copy(
                update={
                    "input_sources": (
                        *value.input_sources,
                        SourceVersionRefV1(
                            kind="database_record",
                            source_id="business-root",
                            version="v1",
                            content_hash="f" * 64,
                        ),
                    )
                }
            )
        elif change == "auth_revoked":
            configured.auth = replace(configured.auth, revoked_at=datetime.now(UTC))
        else:
            run.synthetic.producer._issued.clear()
        with pytest.raises(NetworkPolicyError):
            generator.complete(_completion(prompt))
    assert run.client.calls == [] and "secret" not in run.timeline


def test_missing_scope_and_missing_planning_binding_do_not_fallback(configured, monkeypatch):
    run = _runtime(configured, monkeypatch, planning=False, observed=False)
    with pytest.raises(NetworkPolicyError, match="purpose_model_unavailable"):
        run.runtime.resolve("analysis_planning", None)
    assert run.client.calls == [] and run.timeline == []
    run = _runtime(configured, monkeypatch, observed=False)
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        run.runtime.resolve("analysis_planning", None)
    with run.scope.model_sources(run.request, run.prompt):
        generator = run.runtime.resolve("analysis_planning", None)
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        generator.complete(_completion(run.prompt))
    assert run.client.calls == [] and run.timeline == []


def test_authority_is_checked_again_at_the_actual_provider_boundary(configured, monkeypatch):
    class RevokingClient(FakeClient):
        def request_json(self, *args, **kwargs):
            configured.auth = replace(configured.auth, revoked_at=datetime.now(UTC))
            return super().request_json(*args, **kwargs)

    fake = RevokingClient(full_reply(text="{}"))
    run = _runtime(configured, monkeypatch, client=fake)
    with run.scope.model_sources(run.request, run.prompt):
        with pytest.raises(NetworkPolicyError, match="network_permission_denied"):
            run.runtime.resolve("analysis_planning", None).complete(_completion(run.prompt))
    assert fake.calls == []
    assert run.timeline == ["policy_allowed", "secret"]


def test_required_audit_failure_blocks_secret_and_provider(configured, monkeypatch):
    run = _runtime(configured, monkeypatch)

    def failed_audit(*args, **kwargs):
        raise OperationalError("synthetic audit failure", None, None)

    monkeypatch.setattr(configured.network_store, "_audit", failed_audit)
    with run.scope.model_sources(run.request, run.prompt):
        with pytest.raises(NetworkPolicyError, match="required_audit_unavailable"):
            run.runtime.resolve("analysis_planning", None).complete(_completion(run.prompt))
    assert run.client.calls == [] and run.timeline == []
