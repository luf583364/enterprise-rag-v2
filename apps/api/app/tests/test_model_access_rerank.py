"""Remote ranking cannot replace citations, omit candidates or evade revocation."""

import json
import sys
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.retrieval.evidence import EvidenceItem
from app.infrastructure.governed_http import GovernedHttpClient, ProviderRequestFailed
from app.infrastructure.llm.model_access_probe import ModelAccessProbe
from app.infrastructure.llm.model_runtime_scope import PurposeRerankProxy, published_model_scope
from app.infrastructure.rerank.cross_encoder import CrossEncoderConfig, CrossEncoderReranker
from app.infrastructure.rerank.factory import build_reranker
from app.infrastructure.rerank.model_access_provider import PublishedReranker
from app.tests.test_model_access_generator import FakeClient, adapter
from app.tests.test_governed_http import synthetic_server


def items():
    return [
        EvidenceItem(
            text=text,
            source_type="chunk",
            kb_id="kb",
            file_id=f"doc-{i}",
            page=i + 1,
            source_span=f"span-{i}",
            retrieval_score=0.8,
        )
        for i, text in enumerate(["Public first document", "Second public document"])
    ]


def setup(**changes):
    base = adapter()
    kwargs = {
        "connection": base._connection.model_copy(
            update={"provider_key": "custom", "adapter_id": "jina_rerank"}
        ),
        "model": base._model.model_copy(update={"model_kind": "rerank"}),
        "binding": base._binding.model_copy(update={"purpose_id": "document_rerank"}),
        "destination": base._destination,
        "secret": lambda: "synthetic",
        "authorize": lambda _: None,
        "client": FakeClient(
            {
                "results": [
                    {"index": 1, "relevance_score": 0.9},
                    {"index": 0, "relevance_score": 0.3},
                ]
            }
        ),
    }
    kwargs.update(changes)
    return SimpleNamespace(
        kwargs=kwargs, model=PublishedReranker(**kwargs), client=kwargs["client"]
    )


def test_exact_wire_input_and_stable_evidence_identity():
    seen = []
    h = setup(authorize=seen.append)
    evidence = items()
    result = h.model.rerank("Public question", evidence)
    assert [row.file_id for row in result] == ["doc-1", "doc-0"]
    assert result[0].model_dump(exclude={"score"}) == evidence[1].model_dump(exclude={"score"})
    assert evidence[1].score == 0
    url, request = h.client.calls[0]
    assert url.endswith("/rerank")
    assert request["payload"] == json.loads(seen[0]) == json.loads(seen[1])
    assert request["payload"]["documents"] == [i.text for i in evidence]
    assert request["payload"]["return_documents"] is False
    assert request["payload"]["top_n"] == len(evidence)


@pytest.mark.parametrize("deny_at", [1, 2])
def test_denial_before_secret_or_transport_is_preserved(deny_at):
    checks, secrets = [], []
    denied = EgressPolicyDenied("source_revoked")

    def authorize(_):
        checks.append(1)
        if len(checks) == deny_at:
            raise denied

    h = setup(authorize=authorize, secret=lambda: secrets.append(1) or "synthetic")
    with pytest.raises(EgressPolicyDenied) as error:
        h.model.rerank("query", items())
    assert error.value is denied
    assert len(secrets) == deny_at - 1 and not h.client.calls


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [{"index": 0, "relevance_score": 0.5}],
        [{"index": 0, "relevance_score": 0.5}, {"index": 0, "relevance_score": 0.6}],
        [{"index": True, "relevance_score": 0.5}, {"index": 0, "relevance_score": 0.6}],
        [{"index": 2, "relevance_score": 0.5}, {"index": 0, "relevance_score": 0.6}],
        [{"index": 1, "relevance_score": float("nan")}, {"index": 0, "relevance_score": 0.6}],
        [{"index": 1, "relevance_score": True}, {"index": 0, "relevance_score": 0.6}],
        [{"index": 1, "relevance_score": "0.6"}, {"index": 0, "relevance_score": 0.6}],
        [{"index": 1, "relevance_score": 1.1}, {"index": 0, "relevance_score": 0.6}],
        ["bad", "rows"],
    ],
)
def test_malformed_scores_or_missing_candidates_never_enter_evidence(rows):
    h = setup(client=FakeClient({"results": rows}))
    with pytest.raises(ProviderRequestFailed):
        h.model.rerank("query", items())
    assert len(h.client.calls) == 1


def test_provider_documents_are_ignored_and_ties_keep_input_order():
    h = setup(
        client=FakeClient(
            {
                "results": [
                    {"index": 1, "relevance_score": 0.5, "document": {"text": "injected"}},
                    {"index": 0, "relevance_score": 0.5, "document": {"text": "injected"}},
                ]
            }
        )
    )
    assert [row.text for row in h.model.rerank("query", items())] == [row.text for row in items()]


@pytest.mark.parametrize("failure", ["budget", "expired", "blank", "wrong_adapter"])
def test_invalid_input_or_configuration_sends_nothing(failure):
    h = setup()
    secrets = []
    h.kwargs["secret"] = lambda: secrets.append(1) or "synthetic"
    if failure == "budget":
        h.kwargs["model"] = h.kwargs["model"].model_copy(
            update={
                "capabilities": h.kwargs["model"].capabilities.model_copy(
                    update={"context_tokens": 1}
                )
            }
        )
    if failure == "expired":
        h.kwargs["deadline"] = datetime.now(UTC) - timedelta(seconds=1)
    if failure == "wrong_adapter":
        h.kwargs["connection"] = h.kwargs["connection"].model_copy(
            update={"adapter_id": "openai_compatible"}
        )
    with pytest.raises(ProviderRequestFailed):
        PublishedReranker(**h.kwargs).rerank(" " if failure == "blank" else "query", items())
    assert not h.client.calls and not secrets


def test_factory_scope_carries_exact_candidates_and_never_loads_local_model(monkeypatch):
    monkeypatch.setenv("FF_V2_NETWORK_MODES_V1", "true")
    cfg = SimpleNamespace(retrieval={"reranker": {"enabled": True, "model_path": "missing"}})
    proxy = build_reranker(Settings(_env_file=None, app_env="test"), cfg)
    assert isinstance(proxy, PurposeRerankProxy)
    h = setup()
    observed = []

    def resolve(purpose, pack):
        observed.append((purpose, pack))
        return h.model

    with pytest.raises(EgressPolicyDenied):
        proxy.rerank("query", items())
    with published_model_scope(resolve):
        result = proxy.rerank_candidates("query", items())
    assert [row.file_id for row in result] == ["doc-1", "doc-0"]
    assert observed[0][0] == "document_rerank"
    assert observed[0][1].items == items()
    cfg.retrieval["reranker"]["enabled"] = False
    assert build_reranker(Settings(_env_file=None), cfg) is None


def test_probe_uses_same_protocol_and_rejects_incomplete_reply():
    h = setup()
    probe = ModelAccessProbe(h.client)
    args = (
        h.kwargs["connection"].model_dump(),
        h.kwargs["destination"],
        "synthetic",
        h.kwargs["model"].model_id,
        "document_rerank",
        lambda: None,
    )
    probe.test(*args)
    assert h.client.calls[0][1]["payload"]["top_n"] == 2
    h.client.responses = {"results": []}
    with pytest.raises(ProviderRequestFailed):
        probe.test(*args)


def test_local_cross_encoder_is_strictly_offline(monkeypatch):
    captured = []

    def construct(path, **kwargs):
        captured.append((path, kwargs))
        return SimpleNamespace(predict=lambda pairs, **_: [0.5] * len(pairs))

    monkeypatch.setitem(
        sys.modules, "sentence_transformers", SimpleNamespace(CrossEncoder=construct)
    )
    reranker = CrossEncoderReranker(CrossEncoderConfig(model_path="local-model"))
    reranker.warmup()
    assert reranker.rerank("query", items())
    assert captured[0][1]["local_files_only"] is True
    assert captured[0][1]["trust_remote_code"] is False


def test_actual_transport_sends_complete_authorized_wire_input():
    observed, received = [], []
    response = json.dumps(
        {
            "results": [
                {"index": 0, "relevance_score": 0.1},
                {"index": 1, "relevance_score": 0.9},
            ]
        }
    ).encode()

    def reply(socket, _):
        request = requests[-1]
        while b"\r\n\r\n" not in request:
            request += socket.recv(4096)
        headers, _, body = request.partition(b"\r\n\r\n")
        size = next(
            int(line.split(b":", 1)[1])
            for line in headers.split(b"\r\n")
            if line.lower().startswith(b"content-length:")
        )
        while len(body) < size:
            body += socket.recv(size - len(body))
        received.append(body.decode())
        socket.sendall(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            b"Connection: close\r\n\r\n" + response
        )

    with synthetic_server(reply) as (destination, requests):
        base = setup()
        connection = base.kwargs["connection"].model_copy(
            update={
                "base_url": destination.base_url,
                "destination_id": destination.destination_id,
                "destination_revision": destination.destination_revision,
            }
        )
        h = setup(
            connection=connection,
            destination=destination,
            client=GovernedHttpClient(),
            authorize=observed.append,
        )
        result = h.model.rerank("Public question", items())
        assert [row.file_id for row in result] == ["doc-1", "doc-0"]
        assert len(requests) == 1 and len(observed) >= 3
        assert all(prompt == received[0] for prompt in observed)
