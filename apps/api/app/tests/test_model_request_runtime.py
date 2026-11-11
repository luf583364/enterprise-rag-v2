"""Request-local source closures over real publication, policy and audit stores."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import pytest
from sqlalchemy import select

from app.application.model_access.model_request_runtime import ModelCallSources, ModelRequestRuntime
from app.application.access.network_policy_service import NetworkPolicyError
from app.application.access.network_source_service import NetworkSourceService
from app.domain.retrieval.evidence import EvidencePack
from app.domain.network_policy.contracts import (
    NetworkPreferenceV1,
    AnalyticsSummaryInputV1,
    SourceAuthorizationV1,
    SourceVersionRefV1,
)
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


def _summary_runtime(h, *, client=None):
    call_runtime = runtime(h, client=client)
    prompt = "Instructions\nVerified monthly projection"
    summary = AnalyticsSummaryInputV1(
        source=SourceVersionRefV1(
            kind="analytics_summary", source_id="summary", version="a" * 64, content_hash="b" * 64
        ),
        snapshot_hash="a" * 64,
        scope_grant_hash="c" * 64,
        runtime_lineage_hash="d" * 64,
        query_envelope_hash="e" * 64,
        prompt_hash=sha256(prompt.encode()).hexdigest(),
        metric_ids=("sales_amount_total",),
        source_ids=("sales_lf_2024_2025",),
        authorized_until=datetime.now(UTC) + timedelta(minutes=1),
    )
    h.accepted = ModelCallSources(
        input_sources=(*h.accepted.input_sources, summary.source),
        conversation_sources=(
            *h.accepted.conversation_sources,
            SourceAuthorizationV1(
                source=summary.source,
                in_request_scope=True,
                currently_readable=True,
                lineage_resolved=True,
            ),
        ),
        analytics_summaries=(summary,),
    )
    call_runtime.sources.original_scope_contains = lambda _call, ref, _kb: (
        ref in h.accepted.input_sources
    )
    return call_runtime, prompt


def test_summary_actual_transport_and_mandatory_hash_audit(configured):
    h = configured
    call_runtime, prompt = _summary_runtime(h)
    assert (
        call_runtime.resolve("answer", None).generate(prompt, EvidencePack(query="q"))
        == "Synthetic answer"
    )
    assert len(call_runtime.client.calls) == 1
    with h.sessions() as session:
        records = session.scalars(
            select(NetworkPolicyAuditRow).where(
                NetworkPolicyAuditRow.request_id == call_runtime.context.request_id,
                NetworkPolicyAuditRow.operation.like("analytics_summary_%"),
            )
        ).all()
        assert len(records) == 6
        assert {row.operation for row in records} == {
            "analytics_summary_scope",
            "analytics_summary_content",
            "analytics_summary_destination",
        }
        assert all(prompt not in str(row.__dict__) for row in records)


def test_summary_audit_failure_prevents_provider_io_and_rolls_back_decision(
    configured, monkeypatch
):
    from sqlalchemy.exc import OperationalError

    h = configured
    call_runtime, prompt = _summary_runtime(h)
    original = h.network_store._audit

    def failing(*args, **kwargs):
        if args[5] == "analytics_summary_content":
            raise OperationalError("synthetic audit failure", None, None)
        return original(*args, **kwargs)

    monkeypatch.setattr(h.network_store, "_audit", failing)
    with pytest.raises(NetworkPolicyError, match="required_audit_unavailable"):
        call_runtime.resolve("answer", None).generate(prompt, EvidencePack(query="q"))
    assert call_runtime.client.calls == []
    with h.sessions() as session:
        assert not session.scalars(
            select(NetworkPolicyAuditRow).where(
                NetworkPolicyAuditRow.operation == "egress_decision",
                NetworkPolicyAuditRow.request_id == call_runtime.context.request_id,
            )
        ).all()


@pytest.mark.parametrize("change_at", ["prepare", "transport", "source_read"])
def test_binding_change_blocks_old_admission_with_context_reason_and_no_provider_io(
    configured, monkeypatch, change_at
):
    h = configured
    call_runtime = runtime(h)

    def change_binding():
        availability = h.network.availability(h.actor, h.auth.session_id, h.runtime)
        h.network.update_session_binding(
            NetworkPreferenceV1(
                contract_version="network-policy.v1",
                answer_method="cloud",
                expected_availability_revision=availability.availability_revision,
            ),
            h.actor,
            h.auth.session_id,
            h.runtime,
            session_id=call_runtime.context.conversation_session_id,
            expected_binding_revision=call_runtime.context.network_binding_revision,
            request_id="switch-context",
            trace_id="switch-context",
        )

    if change_at == "prepare":
        change_binding()
    elif change_at == "transport":

        class ChangingClient(FakeClient):
            def request_json(self, *args, **kwargs):
                change_binding()
                return super().request_json(*args, **kwargs)

        object.__setattr__(call_runtime, "client", ChangingClient(full_reply()))
    else:
        original = call_runtime.sources.source_authorizations

        def source_authorizations(call, **kwargs):
            # Exercise the race after the application's binding read and
            # before the store validates this turn's original admission.
            change_binding()
            return original(call, **kwargs)

        monkeypatch.setattr(call_runtime.sources, "source_authorizations", source_authorizations)
    with pytest.raises(NetworkPolicyError, match="network_context_changed"):
        call_runtime.resolve("answer", None).generate("Synthetic input", EvidencePack(query="q"))
    assert call_runtime.client.calls == []
    with h.sessions() as session:
        denied = session.scalars(
            select(NetworkPolicyAuditRow).where(
                NetworkPolicyAuditRow.operation == "egress_decision",
                NetworkPolicyAuditRow.outcome == "network_context_changed",
            )
        ).all()
        assert len(denied) == 1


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
