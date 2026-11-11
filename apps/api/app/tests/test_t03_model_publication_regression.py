"""Model publication must not interrupt structured-file identifier queries."""

from types import SimpleNamespace

from app.application.model_access.model_access_runtime import ModelAccessRuntime
from app.domain.retrieval.planner import RetrievalPlanner
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.infrastructure.embedding.model_access_provider import PublishedEmbeddingProvider
from app.infrastructure.llm.model_runtime_scope import PurposeEmbeddingProxy, published_model_scope
from app.infrastructure.vector.base import VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore
from app.tests.test_model_access_api import (
    PREFIX,
    SCHEMA,
    _input,
    _new_draft,
    _ok,
    _publish,
    harness as shared_harness,
)


harness = shared_harness
QUERY = (
    "\u67e5\u8be2\u724c\u53f7 T03 \u7684\u8ba2\u5355/\u9500\u552e\u8bb0\u5f55\uff0c\u8f93\u51fa\u6210\u4ea4\u65b9\u5f0f\u3001\u6570\u91cf\u3001"
    "\u9500\u552e\u5355\u4ef7\u3001\u9500\u552e\u603b\u989d\u3001\u91c7\u8d2d\u5355\u4ef7\u3001\u91c7\u8d2d\u603b\u989d\u3001\u4ea4\u671f\u3002"
)


class _EmbeddingClient:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def request_json(self, _policy, _url, **kwargs):
        kwargs["authorize"]()
        texts = kwargs["payload"]["input"]
        self.calls.append(texts)
        return {
            "data": [
                {"index": index, "embedding": [1.0, 0.0, 0.0]} for index, _text in enumerate(texts)
            ]
        }


def _model_write(model: dict) -> dict:
    return {
        key: model[key]
        for key in (
            "model_entry_id",
            "model_id",
            "display_name",
            "model_kind",
            "capabilities",
        )
    } | {"metadata_provenance": {"source": "admin_confirmed"}}


def _save_bound_models(harness) -> dict:
    payload = _new_draft()
    payload["connections"][0]["models"].append(
        {
            "model_id": "synthetic-answer-backup",
            "display_name": "Synthetic answer backup",
            "model_kind": "chat",
            "capabilities": {
                "context_tokens": 8192,
                "max_output_tokens": 1024,
                "streaming": True,
            },
            "metadata_provenance": {"source": "admin_confirmed"},
        }
    )
    payload["connections"][0]["models"].append(
        {
            "model_id": "synthetic-embedding",
            "display_name": "Synthetic embedding",
            "model_kind": "embedding",
            "capabilities": {
                "context_tokens": 8192,
                "embedding_dimensions": 3,
                "embedding_space_id": "t03-structured-file-v1",
            },
            "metadata_provenance": {"source": "admin_confirmed"},
        }
    )
    saved = _ok(harness.client.put(PREFIX + "/draft", json=payload))

    connection = saved["connections"][0]
    models = [_model_write(model) for model in saved["models"]]
    bindings = [
        {
            "purpose_id": "answer",
            "network_mode": "connected",
            "model_entry_id": next(
                model["model_entry_id"]
                for model in saved["models"]
                if model["model_kind"] == "chat"
            ),
            "timeout_seconds": 30,
            "max_output_tokens": 512,
        },
        {
            "purpose_id": "embedding",
            "network_mode": "connected",
            "model_entry_id": next(
                model["model_entry_id"]
                for model in saved["models"]
                if model["model_kind"] == "embedding"
            ),
            "timeout_seconds": 30,
        },
    ]
    return _ok(
        harness.client.put(
            PREFIX + "/draft",
            json={
                **SCHEMA,
                "expected_revision": saved["revision"],
                "connections": [
                    {
                        "connection_id": connection["connection_id"],
                        "input": _input(),
                        "credential": {"action": "retain"},
                        "models": models,
                    }
                ],
                "purpose_bindings": bindings,
            },
        )
    )


def _test_model(
    harness, draft: dict, *, model_kind: str, purpose_id: str, model_id: str | None = None
) -> None:
    model = next(
        model
        for model in draft["models"]
        if model["model_kind"] == model_kind and (model_id is None or model["model_id"] == model_id)
    )
    connection = draft["connections"][0]
    result = _ok(
        harness.client.post(
            PREFIX + "/connection-tests",
            json={
                **SCHEMA,
                "connection_id": connection["connection_id"],
                "connection_revision": connection["revision"],
                "model_id": model["model_id"],
                "purpose_id": purpose_id,
            },
        )
    )
    assert result["status"] == "passed"


def _embedding_provider(runtime, snapshot, client):
    connection, model, binding = snapshot.model_binding("embedding", "cloud")
    return PublishedEmbeddingProvider(
        connection,
        model,
        binding,
        runtime.destination(connection),
        secret=lambda: runtime.secret(snapshot, connection),
        authorize=lambda _prompt: None,
        client=client,
    )


def test_answer_model_publication_keeps_embedding_space_and_t03_rows_available(harness):
    h = harness
    h.service.required_purposes = ("answer", "embedding")
    initial = _save_bound_models(h)
    _test_model(h, initial, model_kind="chat", purpose_id="answer")
    _test_model(
        h,
        initial,
        model_kind="chat",
        purpose_id="answer",
        model_id="synthetic-answer-backup",
    )
    _test_model(h, initial, model_kind="embedding", purpose_id="embedding")
    frozen = _ok(
        h.client.post(
            PREFIX + "/embedding-snapshots/freeze",
            json={
                **SCHEMA,
                "expected_draft_revision": initial["revision"],
                "network_mode": "connected",
                "change_reason": "build T03 structured-file index",
            },
        )
    )

    runtime = ModelAccessRuntime(h.store, h.scope, tuple(h.service.destinations.values()))
    client = _EmbeddingClient()
    first_snapshot = runtime.load(frozen["release"]["release_id"])
    first_provider = _embedding_provider(runtime, first_snapshot, client)
    proxy = PurposeEmbeddingProxy()
    vectors = InMemoryVectorStore(proxy)
    records = [
        VectorRecord(
            id=f"t03-row-{row}",
            text=(
                "headers: \u724c\u53f7 / \u6210\u4ea4\u65b9\u5f0f / \u6570\u91cf / \u9500\u552e\u5355\u4ef7 / "
                "\u9500\u552e\u603b\u989d / \u91c7\u8d2d\u5355\u4ef7 / "
                f"\u91c7\u8d2d\u603b\u989d / \u4ea4\u671f\nrow: \u724c\u53f7=T03; \u6570\u91cf={row}; \u4ea4\u671f=46173"
            ),
            metadata={
                "kb_id": "xlsx",
                "file_id": "purchase",
                "table_id": "purchase:Sheet1",
                "row_id": f"r{row}",
                "enabled": True,
            },
        )
        for row in range(1, 20)
    ]
    with published_model_scope(lambda purpose, _evidence: first_provider):
        vectors.upsert("kb_default", records)
    first_fingerprint = first_provider.fingerprint
    readiness_calls = []
    h.service.embedding_target_authorizer = SimpleNamespace(
        assert_can_operate=lambda **_kwargs: None
    )
    h.service.embedding_snapshot_readiness = SimpleNamespace(
        require_ready=lambda binding, targets: readiness_calls.append((binding, targets))
    )
    activated = _ok(
        h.client.post(
            PREFIX + "/embedding-snapshots/activate",
            json={
                **SCHEMA,
                "snapshot_id": frozen["release"]["release_id"],
                "network_mode": "connected",
                "targets": [
                    {
                        "kb_id": "xlsx",
                        "document_index_version_id": "t03-index-v1",
                    }
                ],
                "expected_activation_revision": 0,
                "change_reason": "T03 index uses the frozen embedding space",
            },
        )
    )
    assert activated["state"]["active_release_id"] == first_snapshot.release.release_id
    assert readiness_calls[0][0].embedding_fingerprint == first_fingerprint

    changed = initial
    answer = next(model for model in changed["models"] if model["model_kind"] == "chat")
    payload = {
        **SCHEMA,
        "expected_revision": changed["revision"],
        "connections": [
            {
                "connection_id": changed["connections"][0]["connection_id"],
                "input": _input(),
                "credential": {"action": "retain"},
                "models": [
                    _model_write(model)
                    | (
                        {"model_id": "synthetic-answer-v2"}
                        if model["model_entry_id"] == answer["model_entry_id"]
                        else {}
                    )
                    for model in changed["models"]
                ],
            }
        ],
        "purpose_bindings": [
            {
                key: binding[key]
                for key in (
                    "purpose_id",
                    "network_mode",
                    "model_entry_id",
                    "timeout_seconds",
                    "max_output_tokens",
                )
                if binding.get(key) is not None
            }
            for binding in changed["purpose_bindings"]
        ],
    }
    changed = _ok(h.client.put(PREFIX + "/draft", json=payload))
    _test_model(h, changed, model_kind="chat", purpose_id="answer")
    _ok(_publish(h, changed, activation=1))

    fresh_snapshot = runtime.freeze()
    fresh_provider = _embedding_provider(runtime, fresh_snapshot, client)
    assert fresh_snapshot.release.release_id != first_snapshot.release.release_id
    assert fresh_provider.fingerprint == first_fingerprint
    backup = next(
        model
        for model in fresh_snapshot.release.models
        if model.model_id == "synthetic-answer-backup"
    )
    _, selected_answer, _ = fresh_snapshot.model_binding("answer", "cloud", backup.model_entry_id)
    assert selected_answer.model_id == "synthetic-answer-backup"
    assert (
        runtime.recipients(fresh_snapshot, "cloud", backup.model_entry_id)[1]
        == runtime.recipients(fresh_snapshot, "cloud")[1]
    )
    assert _embedding_provider(runtime, fresh_snapshot, client).fingerprint == first_fingerprint
    assert len(readiness_calls) == 1

    planner = RetrievalPlanner(
        InMemoryTableFactRepository(),
        vectors,
        collection="kb_default",
        identifier_hybrid_enabled=True,
    )
    with published_model_scope(lambda purpose, _evidence: fresh_provider):
        assert vectors.query("kb_default", "semantic health probe", top_k=1)
        calls_before_t03 = len(client.calls)
        result = planner.plan(QUERY, "xlsx", top_k=15)

    assert len(result.items) == 19
    assert [item.row_id for item in result.items] == [f"r{row}" for row in range(1, 20)]
    assert all("\u724c\u53f7=T03" in item.text for item in result.items)
    assert len(client.calls) == calls_before_t03
    assert len(readiness_calls) == 1
