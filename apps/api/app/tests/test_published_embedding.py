"""Published vector calls and retained indexes cannot cross embedding spaces."""

import json
from datetime import UTC, datetime

import pytest
from alembic import command
from sqlalchemy import text

from app.domain.model_access.contracts import ConnectionDraftV1, ModelEntryV1, PurposeBindingV1
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.network_policy.targets import DestinationPolicy
from app.domain.retrieval.errors import RetrievalOperationalError
from app.infrastructure.embedding.base import EmbeddingError
from app.infrastructure.embedding.model_access_provider import PublishedEmbeddingProvider
from app.infrastructure.llm.model_runtime_scope import PurposeEmbeddingProxy, published_model_scope
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore
from app.infrastructure.vector.sqlite_store import SqliteVectorStore
from app.tests.test_model_access_generator import FakeClient
from app.tests.test_model_access_store import _alembic_config


def provider(
    *,
    adapter="glm",
    space="space-1",
    client=None,
    authorize=lambda _: None,
    secret=lambda: "synthetic-secret",
    context=1000,
):
    now = datetime.now(UTC)
    destination = DestinationPolicy(
        destination_id="recipient",
        destination_revision=1,
        display_name="Synthetic",
        network_mode="connected",
        base_url="https://model.example.test/v1",
    )
    connection = ConnectionDraftV1(
        connection_id="connection",
        revision=1,
        display_name="Synthetic",
        provider_key="openai" if adapter == "openai_compatible" else adapter,
        adapter_id=adapter,
        service_kind="model",
        base_url=destination.base_url,
        destination_id="recipient",
        destination_revision=1,
        credential_configured=True,
        credential_source="encrypted",
        state="ready",
        updated_at=now,
    )
    model = ModelEntryV1(
        model_entry_id="embedding-model",
        revision=1,
        connection_id="connection",
        model_id="configured-embedding",
        display_name="Embedding",
        model_kind="embedding",
        capabilities={
            "context_tokens": context,
            "embedding_dimensions": 2,
            "embedding_space_id": space,
        },
        metadata_provenance={"source": "admin_confirmed", "confirmed_at": now},
        catalog_presence="manual",
        validation_state="ready",
    )
    binding = PurposeBindingV1(
        purpose_id="embedding",
        network_mode="connected",
        model_entry_id="embedding-model",
        model_revision=1,
        timeout_seconds=10,
    )
    return PublishedEmbeddingProvider(
        connection, model, binding, destination, secret=secret, authorize=authorize, client=client
    )


def response(vectors):
    return {
        "data": [
            {"index": index, "embedding": vector}
            for index, vector in reversed(list(enumerate(vectors)))
        ]
    }


@pytest.mark.parametrize("adapter", ["glm", "ollama", "openai_compatible"])
def test_exact_inputs_order_dimensions_and_no_truncation(adapter):
    vectors = [[0.3, 0.7], [0.8, 0.2]]
    client = FakeClient({"embeddings": vectors} if adapter == "ollama" else response(vectors))
    seen = []
    model = provider(adapter=adapter, client=client, authorize=seen.append)
    assert model.embed_documents(["公开文本一", "公开文本二"]) == vectors
    assert [json.loads(prompt) for prompt in seen] == [["公开文本一", "公开文本二"]] * 2
    url, call = client.calls[0]
    assert call["payload"]["model"] == "configured-embedding"
    assert call["payload"]["input"] == ["公开文本一", "公开文本二"]
    assert 0 < call["timeout"] <= 10
    if adapter == "ollama":
        assert url.endswith("/api/embed") and call["payload"]["truncate"] is False
    else:
        assert url.endswith("/embeddings") and call["payload"]["encoding_format"] == "float"


@pytest.mark.parametrize("deny_at", [1, 2])
def test_permission_denial_before_secret_or_send_is_preserved(deny_at):
    seen, secrets = [], []
    denied = EgressPolicyDenied("source_revoked")

    def authorize(prompt):
        seen.append(prompt)
        if len(seen) == deny_at:
            raise denied

    client = FakeClient(response([[1, 0]]))
    model = provider(client=client, authorize=authorize, secret=lambda: secrets.append(1) or "key")
    with pytest.raises(EgressPolicyDenied) as caught:
        model.embed_query("public text")
    assert caught.value is denied and client.calls == []
    assert len(secrets) == deny_at - 1


@pytest.mark.parametrize(
    "payload",
    [
        response([[1]]),
        response([[True, 0]]),
        response([[float("nan"), 1]]),
        response([[0, 0]]),
        response([]),
        {"data": [{"index": 1, "embedding": [1, 0]}]},
        {"data": [{"index": False, "embedding": [1, 0]}]},
    ],
)
def test_malformed_vectors_cannot_be_indexed(payload):
    with pytest.raises(EmbeddingError, match="MODEL_PROVIDER_REJECTED"):
        provider(client=FakeClient(payload)).embed_query("public text")


def test_overlong_later_input_refuses_whole_operation_before_any_io():
    client = FakeClient(response([[1, 0]]))
    with pytest.raises(EmbeddingError, match="MODEL_INPUT_TOO_LARGE"):
        provider(context=32, client=client).embed_documents(["ok", "文" * 1000])
    assert client.calls == []


@pytest.fixture(params=["memory", "sqlite"])
def vectors(request, tmp_path):
    proxy = PurposeEmbeddingProxy()
    if request.param == "memory":
        yield InMemoryVectorStore(proxy)
        return
    engine = make_engine(f"sqlite:///{(tmp_path / 'vectors.db').as_posix()}")
    init_db(engine)
    yield SqliteVectorStore(make_session_factory(engine), proxy)
    engine.dispose()


def test_cached_store_uses_pinned_space_and_refuses_new_space_before_query_send(vectors):
    client = FakeClient(response([[1, 0]]))
    first, second = provider(client=client), provider(space="space-2", client=client)
    row = VectorRecord(id="row", text="Public source", metadata={"kb_id": "kb", "file_id": "file"})
    with published_model_scope(lambda *_: first):
        vectors.upsert("collection", [row])
        original_inspection = vectors.inspect_collection("collection")
        assert vectors.query("collection", "Public source")[0].record == row
    with published_model_scope(lambda *_: second):
        with pytest.raises((EmbeddingError, RetrievalOperationalError)):
            vectors.query("collection", "Public source")
    assert len(client.calls) == 2
    assert vectors.inspect_collection("collection") == original_inspection
    # Feature rollback removes the published resolver, but never the retained
    # vector provenance. The old model must not receive even the query.
    with pytest.raises((EmbeddingError, RetrievalOperationalError)):
        vectors.query("collection", "Public source")
    assert len(client.calls) == 2
    with published_model_scope(lambda *_: second):
        assert vectors.replace_by_file("collection", "file", [row], kb_id="kb") == 1
        assert vectors.query("collection", "Public source")[0].record == row
    assert len(client.calls) == 4


def test_source_scope_filter_runs_before_space_check_and_embedding(vectors):
    client = FakeClient(response([[1, 0]]))
    with published_model_scope(lambda *_: provider(client=client)):
        vectors.upsert(
            "collection", [VectorRecord(id="a", text="allowed", metadata={"kb_id": "a"})]
        )
    with published_model_scope(lambda *_: provider(space="space-2", client=client)):
        assert vectors.query("collection", "query", where={"kb_id": "b"}) == []
    assert len(client.calls) == 1


def test_migration_keeps_old_vectors_unknown_and_refuses_provenance_loss(tmp_path):
    path = tmp_path / "migrate.db"
    config = _alembic_config(path)
    command.upgrade(config, "20260914_0045")
    engine = make_engine(f"sqlite:///{path.as_posix()}")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO vector_records "
                "(collection,kb_id,record_id,text,metadata_json,embedding_json) "
                "VALUES ('test','kb','row','public','{}','[1,0]')"
            )
        )
    command.upgrade(config, "20260914_0046")
    with engine.begin() as conn:
        assert conn.execute(
            text("SELECT embedding_json,embedding_fingerprint FROM vector_records")
        ).one() == ("[1,0]", None)
        conn.execute(
            text("UPDATE vector_records SET embedding_fingerprint=:value"),
            {"value": provider().fingerprint},
        )
    with pytest.raises(RuntimeError, match="provenance prevents"):
        command.downgrade(config, "20260914_0045")
    engine.dispose()
