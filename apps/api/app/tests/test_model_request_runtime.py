"""Request-local source closures over real publication, policy and audit stores."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.application.model_request_runtime import ModelCallSources, ModelRequestRuntime
from app.application.network_policy_service import NetworkPolicyError
from app.application.network_source_service import NetworkSourceService
from app.domain.retrieval.evidence import EvidencePack
from app.infrastructure.llm.model_runtime_scope import PurposeModelProxy, published_model_scope
from app.infrastructure.persistence.tables import NetworkPolicyAuditRow
from app.tests.test_model_access_generator import FakeClient, full_reply
from app.tests.test_network_mode_context import (
    _admit,
    _create,
    _source,
    configured as shared_configured,
    harness as shared_harness,
)

configured = shared_configured
harness = shared_harness


def runtime(h, *, source_kind="conversation_turn", client=None, resolver=None):
    context = _create(h)
    source = _admit(h, context)
    if source_kind != "conversation_turn":
        source = source.model_copy(update={"kind": source_kind})
        h.source_facts = (h.source_facts[0].model_copy(update={"source": source}),)
    accepted = ModelCallSources(input_sources=(source,), conversation_sources=h.source_facts)
    h.accepted = accepted
    source_service = NetworkSourceService(
        h.network_store,
        None,
        None,
        current_actor=lambda _: h.current,
        readable_kb_ids=lambda _: (),
        document_readable=lambda *_: False,
        original_scope_contains=lambda _call, ref, _kb: ref in accepted.input_sources,
        current_destination_bindings=lambda: h.models.load(
            context.model_access_release_id
        ).policy_bindings("cloud"),
    )
    return ModelRequestRuntime(
        context,
        h.models,
        h.network,
        source_service,
        resolver or (lambda _purpose, _evidence: h.accepted),
        client or FakeClient(full_reply()),
    )


def test_exact_prompt_and_source_roots_are_separate_and_audited_each_time(configured):
    h = configured
    seen = []

    def trusted(purpose, evidence):
        seen.append((purpose, evidence))
        return h.accepted

    call_runtime = runtime(h, resolver=trusted)
    pack = EvidencePack(query="original query")
    prompt = "Server-owned instructions\nSynthetic input\nOutput instructions"
    shared_policy_callback = h.network.source_authorizations
    with published_model_scope(call_runtime.resolve):
        assert PurposeModelProxy("answer").generate(prompt, pack) == "Synthetic answer"
    assert all(item == ("answer", pack) for item in seen)
    assert len(seen) == 3  # capture, pre-secret, transport authorization
    assert h.network.source_authorizations is shared_policy_callback
    assert h.source_reads == 0  # no mutation or accidental use of shared fallback callback
    _, kwargs = call_runtime.client.calls[0]
    assert kwargs["payload"]["messages"][0]["content"] == prompt
    with h.sessions() as session:
        rows = session.scalars(
            select(NetworkPolicyAuditRow).where(
                NetworkPolicyAuditRow.operation == "egress_decision"
            )
        ).all()
        assert len(rows) == 2
        assert all(row.request_id == call_runtime.context.request_id for row in rows)
        assert all(prompt not in str(row.__dict__) for row in rows)


@pytest.mark.parametrize(
    "change", ["auth_revoked", "source_unreadable", "source_version", "destination"]
)
def test_authority_changes_between_prepare_and_send_block_all_provider_io(configured, change):
    h = configured

    class ChangingClient(FakeClient):
        def request_json(self, *args, **kwargs):
            if change == "auth_revoked":
                h.auth = replace(h.auth, revoked_at=datetime.now(UTC))
            elif change == "source_unreadable":
                h.accepted = h.accepted.model_copy(
                    update={
                        "conversation_sources": (
                            h.accepted.conversation_sources[0].model_copy(
                                update={"currently_readable": False}
                            ),
                        )
                    }
                )
            elif change == "source_version":
                h.accepted = h.accepted.model_copy(
                    update={"input_sources": (_source(version="changed"),)}
                )
            else:
                h.models.destinations = tuple(
                    item.model_copy(update={"destination_revision": item.destination_revision + 1})
                    for item in h.models.destinations
                )
            return super().request_json(*args, **kwargs)

    client = ChangingClient(full_reply())
    call_runtime = runtime(h, client=client)
    with pytest.raises(NetworkPolicyError):
        call_runtime.resolve("answer", EvidencePack(query="q")).generate(
            "Synthetic input", EvidencePack(query="q")
        )
    assert client.calls == []
    with h.sessions() as session:
        rows = session.scalars(
            select(NetworkPolicyAuditRow).where(
                NetworkPolicyAuditRow.operation == "egress_decision"
            )
        ).all()
        assert len(rows) == 2


def test_database_content_cannot_be_reclassified_as_the_current_user_query(configured):
    call_runtime = runtime(configured, source_kind="database_record")
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        call_runtime.resolve("answer", None).generate(
            "Synthetic input", EvidencePack(query="Synthetic input")
        )
    assert call_runtime.client.calls == []


def test_unknown_source_facts_are_not_promoted_to_current_query_authority(configured):
    h = configured
    call_runtime = runtime(h)
    h.accepted = h.accepted.model_copy(update={"conversation_sources": ()})
    with pytest.raises(NetworkPolicyError):
        call_runtime.resolve("answer", None).generate(
            "Synthetic input", EvidencePack(query="Synthetic input")
        )
    assert call_runtime.client.calls == []


def test_missing_purpose_is_policy_denial_and_never_uses_legacy(configured):
    call_runtime = runtime(configured)
    with pytest.raises(NetworkPolicyError, match="purpose_model_unavailable"):
        call_runtime.resolve("query_rewrite", None)
    assert call_runtime.client.calls == []


def test_request_release_stays_pinned_when_active_publication_changes(configured, monkeypatch):
    h = configured
    call_runtime = runtime(h)
    retained = call_runtime.snapshot.release.release_id
    original_state = h.store.get_state

    def state(scope):
        return original_state(scope) | {"active_release_id": "a-new-active-release"}

    monkeypatch.setattr(h.store, "get_state", state)
    assert (
        call_runtime.resolve("answer", None).generate("Synthetic input", EvidencePack(query="q"))
        == "Synthetic answer"
    )
    assert call_runtime.snapshot.release.release_id == retained
