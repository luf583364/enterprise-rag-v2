from types import SimpleNamespace

import pytest

from app.application.access.network_policy_service import NetworkPolicyError
from app.application.analysis.web_search_answer_analysis import WebAnswerCompletionRequest
from app.domain.network_policy.contracts import PurposeDestinationBindingV1
from app.domain.network_policy.errors import EgressPolicyDenied
from app.infrastructure.web_search.answer_completion import PublishedWebAnswerCompletion
from app.tests.test_model_access_generator import adapter, FakeClient
from app.tests.test_public_web_analysis_delivery import _public_web_analysis_input
from app.tests.test_web_search_execution_tool import _network_context


def setup_completion(monkeypatch, *, deny_at=None):
    source = _public_web_analysis_input()
    context = _network_context().model_copy(
        update={
            "request_id": source.request_ref.request_id,
            "trace_id": source.request_ref.trace_id,
            "actor_id": source.request_ref.actor_id,
            "authorization_revision": source.scope_grant_ref.authorization_revision,
            "release_id": source.runtime_ref.release_id,
            "source_binding_version": source.runtime_ref.source_binding_version,
            "data_profile_version": source.runtime_ref.runtime_data_profile_version,
        }
    )
    model = adapter()
    policy_binding = PurposeDestinationBindingV1(
        model_access_release_id=context.model_access_release_id,
        purpose="answer",
        network_mode="connected",
        connection_id=model._connection.connection_id,
        connection_revision=model._connection.revision,
        model_entry_id=model._model.model_entry_id,
        model_revision=model._model.revision,
        destination_id=model._destination.destination_id,
        destination_revision=model._destination.destination_revision,
    )

    def model_binding(purpose, method, selected):
        assert (purpose, method, selected) == (
            "answer",
            "web_search",
            context.answer_model_entry_id,
        )
        return model._connection, model._model, model._binding

    snapshot = SimpleNamespace(
        model_binding=model_binding, policy_bindings=lambda *args: (policy_binding,)
    )
    calls = []

    def authorize(call, *, source_authorizations):
        calls.append(call)
        facts = source_authorizations(call)
        assert len(facts) == 1 and facts[0].source == call.input_sources[0]
        assert facts[0].in_request_scope and facts[0].lineage_resolved
        if len(calls) == deny_at:
            raise EgressPolicyDenied("source_revoked")

    network = SimpleNamespace(
        models=SimpleNamespace(
            load=lambda release: snapshot,
            destination=lambda connection: model._destination,
            secret=lambda snapshot, connection: "synthetic-secret",
        ),
        authorize_call=authorize,
    )
    client = FakeClient(
        {"choices": [{"message": {"content": '{"selections":[]}'}, "finish_reason": "stop"}]}
    )
    monkeypatch.setattr(
        "app.infrastructure.web_search.answer_completion.GovernedHttpClient",
        lambda **kwargs: client,
    )
    return (
        PublishedWebAnswerCompletion(network, context, source),
        calls,
        client,
        source,
        context,
        network,
    )


def test_published_answer_uses_exact_public_evidence_and_rechecks_at_transport(monkeypatch):
    completion, calls, client, source, context, _ = setup_completion(monkeypatch)
    completion.complete(WebAnswerCompletionRequest("Synthetic public prompt", 1000, 256))
    assert len(calls) == 2 and len(client.calls) == 1
    assert all(call.context == context and call.binding.purpose == "answer" for call in calls)
    assert all(call.input_text.get_secret_value() == "Synthetic public prompt" for call in calls)
    assert all(call.input_sources[0].kind == "public_web" for call in calls)
    assert calls[0].input_sources[0].source_id == source.evidence.bundle_id


@pytest.mark.parametrize("deny_at", [1, 2])
def test_revocation_stops_before_provider_request(monkeypatch, deny_at):
    completion, calls, client, *_ = setup_completion(monkeypatch, deny_at=deny_at)
    with pytest.raises(EgressPolicyDenied):
        completion.complete(WebAnswerCompletionRequest("Synthetic public prompt", 1000, 256))
    assert len(calls) == deny_at
    assert client.calls == []


def test_different_request_cannot_reuse_public_evidence(monkeypatch):
    _, _, _, source, context, network = setup_completion(monkeypatch)
    with pytest.raises(NetworkPolicyError):
        PublishedWebAnswerCompletion(
            network, context.model_copy(update={"request_id": "other-request"}), source
        )
