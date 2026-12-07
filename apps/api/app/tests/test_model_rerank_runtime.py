"""Published reranking rechecks every candidate against real persisted policy."""

import hashlib
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.application.model_access.model_request_runtime import ModelCallSources, ModelRequestRuntime
from app.application.access.network_policy_service import NetworkPolicyError
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.network_policy.contracts import (
    EgressGrantCreateV1,
    SourceVersionRefV1,
    TurnAdmissionV1,
)
from app.domain.retrieval.evidence import EvidenceItem
from app.infrastructure.llm.model_runtime_scope import PurposeRerankProxy, published_model_scope
from app.infrastructure.persistence.tables import NetworkPolicyAuditRow
from app.tests.test_model_access_api import (
    PREFIX,
    SCHEMA,
    SECRET,
    _input,
    _ok,
    _publish,
    _saved_test,
    _write_back,
)
from app.tests.test_model_access_generator import FakeClient
from app.tests.test_network_mode_context import (
    _create,
    configured as shared_configured,
    harness as shared_harness,
)
from app.tests.test_network_policy import authorized_source

harness = shared_harness
configured = shared_configured


@pytest.fixture
def rerank_runtime(configured, monkeypatch):
    h = configured
    # Publish through the real administration gate; do not inject a fabricated
    # snapshot or patch validation merely to make this purpose resolvable.
    body = _write_back(h.draft)
    rerank_input = _input() | {"provider_key": "custom", "adapter_id": "jina_rerank"}
    body["connections"].append(
        {
            "input": rerank_input,
            "credential": {"action": "replace", "value": SECRET},
            "models": [
                {
                    "model_id": "synthetic-reranker",
                    "display_name": "Synthetic reranker",
                    "model_kind": "rerank",
                    "capabilities": {"context_tokens": 8192},
                    "metadata_provenance": {"source": "admin_confirmed"},
                }
            ],
        }
    )
    draft = _ok(h.client.put(PREFIX + "/draft", json=body))
    connection = next(c for c in draft["connections"] if c["adapter_id"] == "jina_rerank")
    model = next(m for m in draft["models"] if m["connection_id"] == connection["connection_id"])
    body["expected_revision"] = draft["revision"]
    body["connections"][1]["connection_id"] = connection["connection_id"]
    body["connections"][1]["credential"] = {"action": "retain"}
    body["connections"][1]["models"][0]["model_entry_id"] = model["model_entry_id"]
    body["purpose_bindings"].append(
        {
            "purpose_id": "document_rerank",
            "network_mode": "connected",
            "model_entry_id": model["model_entry_id"],
            "timeout_seconds": 30,
        }
    )
    draft = _ok(h.client.put(PREFIX + "/draft", json=body))
    _ok(h.client.post(PREFIX + "/connection-tests", json=_saved_test(draft)))
    connection = next(c for c in draft["connections"] if c["adapter_id"] == "jina_rerank")
    _ok(
        h.client.post(
            PREFIX + "/connection-tests",
            json=SCHEMA
            | {
                "connection_id": connection["connection_id"],
                "connection_revision": connection["revision"],
                "model_id": "synthetic-reranker",
                "purpose_id": "document_rerank",
            },
        )
    )
    _ok(_publish(h, draft, activation=1))
    context = _create(h)
    h.query = "Compare the two synthetic sources"
    query_source = SourceVersionRefV1(
        kind="conversation_turn",
        source_id="rerank-query",
        version="v1",
        content_hash=hashlib.sha256(h.query.encode()).hexdigest(),
    )
    h.network_store.record_turn_admission(
        h.network_scope,
        TurnAdmissionV1(
            source=query_source,
            request_id=context.request_id,
            session_id=context.conversation_session_id,
            network_binding_revision=context.network_binding_revision,
            recipient_set_hash=context.recipient_set_hash,
            purposes=("document_rerank",),
        ),
        actor_id=h.actor.actor_id,
        request_id=context.request_id,
        trace_id=context.trace_id,
    )
    h.evidence, documents = [], []
    for i in range(2):
        text = f"Synthetic document {i} contains exact candidate text."
        lineage = KnowledgeBaseEvidenceLineageV1(
            source_kind="chunk",
            kb_id="kb",
            kb_release_id="kb-release",
            content_version_id="content-v1",
            document_index_version_id="index-v1",
            document_id=f"doc-{i}",
            document_revision_id=f"revision-{i}",
            chunk_id=f"chunk-{i}",
            content_hash=hashlib.sha256(text.encode()).hexdigest(),
        )
        documents.append(
            SourceVersionRefV1(
                kind="document",
                source_id=lineage.document_id,
                version=lineage.document_revision_id,
                content_hash=lineage.content_hash,
            )
        )
        h.evidence.append(
            EvidenceItem(
                text=text,
                source_type="chunk",
                kb_id="kb",
                file_id=lineage.document_id,
                file_name=f"source-{i}.pdf",
                page=i + 1,
                source_span=f"page-{i + 1}-paragraph-2",
                index_version="index-v1",
                retrieval_score=0.85,
                knowledge_base_lineage=lineage,
            )
        )
    h.accepted = ModelCallSources(
        input_sources=(query_source, *documents),
        document_lineages=tuple(item.knowledge_base_lineage for item in h.evidence),
        conversation_sources=(authorized_source(query_source),),
    )
    h.facts = tuple(authorized_source(ref) for ref in h.accepted.input_sources)
    h.grants = [
        h.network_store.create_grant(
            h.network_scope,
            EgressGrantCreateV1(
                source_kind=ref.kind,
                source_id=ref.source_id,
                source_version=ref.version,
                content_hash=ref.content_hash,
                destination_id=connection["destination_id"],
                destination_revision=connection["destination_revision"],
                purpose="document_rerank",
                reason="Synthetic candidate permission",
            ),
            actor_id=h.actor.actor_id,
            request_id="grant",
            trace_id="grant",
        )
        for ref in documents
    ]
    h.observed, h.authorizations, h.secrets = [], [], []
    h.before_send = lambda: None

    class Client(FakeClient):
        def request_json(self, *args, **kwargs):
            h.before_send()
            return super().request_json(*args, **kwargs)

    h.transport = Client(
        {"results": [{"index": 1, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.2}]}
    )

    def trusted(purpose, pack):
        h.observed.append((purpose, pack))
        assert purpose == "document_rerank" and pack.query == h.query
        assert all(
            actual is expected for actual, expected in zip(pack.items, h.evidence, strict=True)
        )
        return h.accepted

    def sources(call, **kwargs):
        h.authorizations.append(call)
        assert kwargs["document_lineages"] == h.accepted.document_lineages
        return h.facts

    original_secret = h.models.secret

    def secret(*args):
        h.secrets.append(1)
        return original_secret(*args)

    monkeypatch.setattr(h.models, "secret", secret)
    h.call_runtime = ModelRequestRuntime(
        context,
        h.models,
        h.network,
        SimpleNamespace(source_authorizations=sources),
        trusted,
        h.transport,
    )
    return h


def revoke(h, index):
    grant = h.grants[index]
    h.network_store.set_grant_status(
        h.network_scope,
        grant.grant_id,
        grant.revision,
        "REVOKED",
        actor_id=h.actor.actor_id,
        request_id="revoke",
        trace_id="revoke",
    )


def decisions(h):
    with h.sessions() as session:
        return session.scalars(
            select(NetworkPolicyAuditRow).where(
                NetworkPolicyAuditRow.operation == "egress_decision"
            )
        ).all()


def test_real_policy_receives_exact_candidates_twice_and_preserves_citations(rerank_runtime):
    h = rerank_runtime
    before = [item.model_dump() for item in h.evidence]
    with published_model_scope(h.call_runtime.resolve):
        result = PurposeRerankProxy().rerank_candidates(h.query, h.evidence)
    assert len(h.observed) == 3
    assert all(pack is h.observed[0][1] for _, pack in h.observed)
    assert len(h.authorizations) == len(decisions(h)) == 2
    assert len(h.transport.calls) == len(h.secrets) == 1
    payload = h.transport.calls[0][1]["payload"]
    assert payload["query"] == h.query
    assert payload["documents"] == [item.text for item in h.evidence]
    assert all(
        json.loads(call.input_text.get_secret_value()) == payload for call in h.authorizations
    )
    assert all(call.input_sources == h.accepted.input_sources for call in h.authorizations)
    assert [item.model_dump() for item in h.evidence] == before
    assert [item.file_id for item in result] == ["doc-1", "doc-0"]
    for ranked, original in zip(result, reversed(h.evidence), strict=True):
        assert ranked.model_dump(exclude={"score"}) == original.model_dump(exclude={"score"})
    assert all(h.query not in str(row.__dict__) for row in decisions(h))


@pytest.mark.parametrize("candidate", [0, 1])
def test_each_candidate_requires_permission_before_secret_read(rerank_runtime, candidate):
    h = rerank_runtime
    revoke(h, candidate)
    with published_model_scope(h.call_runtime.resolve), pytest.raises(NetworkPolicyError):
        PurposeRerankProxy().rerank(h.query, h.evidence)
    assert not h.secrets and not h.transport.calls
    assert len(decisions(h)) == 1


@pytest.mark.parametrize(
    "change", ["revoke_first", "revoke_second", "unreadable", "version", "roots"]
)
def test_candidate_authority_changes_between_prepare_and_send_block_io(rerank_runtime, change):
    h = rerank_runtime

    def change_authority():
        if change.startswith("revoke"):
            revoke(h, 0 if change == "revoke_first" else 1)
        elif change == "roots":
            changed = h.accepted.input_sources[-1].model_copy(update={"version": "revision-new"})
            h.accepted = h.accepted.model_copy(
                update={"input_sources": (*h.accepted.input_sources[:-1], changed)}
            )
        else:
            source = h.facts[-1]
            update = (
                {"currently_readable": False}
                if change == "unreadable"
                else {"source": source.source.model_copy(update={"version": "revision-new"})}
            )
            h.facts = (*h.facts[:-1], source.model_copy(update=update))

    h.before_send = change_authority
    before = [item.model_dump() for item in h.evidence]
    with published_model_scope(h.call_runtime.resolve), pytest.raises(NetworkPolicyError):
        PurposeRerankProxy().rerank(h.query, h.evidence)
    assert h.secrets == [1] and not h.transport.calls
    assert len(decisions(h)) == 2
    assert [item.model_dump() for item in h.evidence] == before
