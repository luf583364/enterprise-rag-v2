import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from threading import Barrier
import time
from types import SimpleNamespace

import pytest

from app.core.config import FeatureFlags, Settings
from app.application.model_access.model_runtime_stream import model_runtime_stream
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.retrieval.evidence import EvidencePack
from app.infrastructure.llm import factory, model_runtime_scope as scopes
from app.infrastructure.llm.generator import (
    FallbackGenerator,
    GLMConfig,
    GLMGenerator,
    OllamaConfig,
    OllamaGenerator,
)
from app.infrastructure.embedding.providers import (
    FallbackEmbeddingProvider,
    ZhipuEmbeddingConfig,
    ZhipuEmbeddingProvider,
)
from app.infrastructure.ocr.glm_ocr_engine import _post_json
from app.schemas.events import StartEvent


class FakeModel:
    def __init__(self, value):
        self.value = value

    def generate(self, prompt, evidence, **kwargs):
        return self.value

    def stream_generate(self, prompt, evidence, **kwargs):
        yield self.value

    def complete(self, request):
        return self.value


def test_shared_proxy_resolves_each_call_and_keeps_concurrent_requests_separate():
    proxy = scopes.PurposeModelProxy("answer", FakeModel("legacy"))
    barrier = Barrier(2)

    def run(value):
        seen = []
        pack = EvidencePack(query=value)

        def resolve(purpose, evidence):
            seen.append((purpose, evidence))
            return FakeModel(value)

        with scopes.published_model_scope(resolve):
            barrier.wait(timeout=5)
            assert proxy.generate(value, pack) == value
            assert list(proxy.stream_generate(value, pack)) == [value]
        assert seen == [("answer", pack), ("answer", pack)]

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(run, ["first", "second"]))


def test_query_embedding_is_single_flight_inside_one_published_request_scope():
    class Embedding:
        fingerprint = "test-space"

        def __init__(self):
            self.calls = 0
            self.revalidations = 0

        def embed_query(self, text):
            self.calls += 1
            time.sleep(0.02)
            return [1.0, 2.0]

        def authorize_cached_query(self, text):
            assert text == "same query"
            self.revalidations += 1

    provider = Embedding()
    proxy = scopes.PurposeEmbeddingProxy()
    with scopes.published_model_scope(lambda purpose, _evidence: provider):
        contexts = [copy_context(), copy_context()]
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [
                pool.submit(context.run, proxy.embed_query, "same query") for context in contexts
            ]
            assert [future.result() for future in futures] == [[1.0, 2.0], [1.0, 2.0]]

    assert provider.calls == 1
    assert provider.revalidations == 1


def test_query_embedding_cache_is_not_shared_between_request_scopes():
    class Embedding:
        fingerprint = "test-space"

        def __init__(self):
            self.calls = 0

        def embed_query(self, _text):
            self.calls += 1
            return [float(self.calls)]

    provider = Embedding()
    proxy = scopes.PurposeEmbeddingProxy()
    with scopes.published_model_scope(lambda *_: provider):
        assert proxy.embed_query("same query") == [1.0]
    with scopes.published_model_scope(lambda *_: provider):
        assert proxy.embed_query("same query") == [2.0]


def test_explicit_request_cache_survives_reentered_stream_scopes():
    class Embedding:
        fingerprint = "test-space"

        def __init__(self):
            self.calls = 0
            self.revalidations = 0

        def embed_query(self, _text):
            self.calls += 1
            return [1.0]

        def authorize_cached_query(self, _text):
            self.revalidations += 1

    provider = Embedding()
    proxy = scopes.PurposeEmbeddingProxy()
    cache = scopes.RequestEmbeddingCache()
    for _ in range(2):
        with scopes.published_model_scope(lambda *_: provider, embedding_cache=cache):
            assert proxy.embed_query("same query") == [1.0]

    assert provider.calls == 1
    assert provider.revalidations == 1
    assert cache.stats() == (1, 1, 1)
    telemetry = cache.telemetry()
    assert telemetry.provider_calls == 1
    assert telemetry.cache_hits == 1
    assert telemetry.failed_calls == 0
    assert telemetry.first_call_started_at is not None
    assert telemetry.last_call_completed_at is not None


def test_published_embedding_span_counts_provider_calls_not_cache_hits():
    class Embedding:
        fingerprint = "test-space"

        def __init__(self):
            self.calls = 0

        def embed_query(self, _text):
            self.calls += 1
            return [1.0]

    class Sink:
        def __init__(self):
            self.spans = []

        def record_span(self, span):
            self.spans.append(span)

    provider, sink, cache = Embedding(), Sink(), scopes.RequestEmbeddingCache()
    runtime = SimpleNamespace(resolve=lambda *_: provider, embedding_cache=cache)

    async def events():
        proxy = scopes.PurposeEmbeddingProxy()
        assert proxy.embed_query("same query") == [1.0]
        assert proxy.embed_query("same query") == [1.0]
        yield StartEvent(
            request_id="scope-test", session_id="session-1", timestamp="2026-09-23T00:00:00Z"
        )

    async def run():
        return [
            event
            async for event in model_runtime_stream(
                events(),
                runtime=runtime,
                request_id="scope-test",
                observability_sink=sink,
                release_id="release-1",
            )
        ]

    assert len(asyncio.run(run())) == 1
    assert provider.calls == 1
    assert len(sink.spans) == 1
    span = sink.spans[0]
    assert span.name == "model.embedding"
    assert span.trace_id == "scope-test"
    assert span.release_id == "release-1"
    assert span.attributes["provider_calls"] == 1
    assert span.attributes["cache_hits"] == 1
    assert span.attributes["unique_keys"] == 1
    assert span.attributes["provider_latency_ms"] >= 0
    assert "same query" not in str(span.model_dump(mode="json"))


def test_request_embedding_cache_stats_do_not_expose_query_values():
    cache = scopes.RequestEmbeddingCache()
    first, owner = cache.claim(("space-a", "sensitive query"))
    assert owner is True
    first.set_result((1.0,))
    reused, owner = cache.claim(("space-a", "sensitive query"))

    assert owner is False
    assert reused.result() == (1.0,)
    assert cache.stats() == (1, 1, 1)


def test_scope_copies_explicitly_to_pool_and_resets_after_error(monkeypatch):
    monkeypatch.setenv("FF_V2_NETWORK_MODES_V1", "true")
    monkeypatch.setattr(scopes, "get_settings", lambda: Settings(_env_file=None))
    proxy = scopes.PurposeModelProxy("answer")
    with pytest.raises(RuntimeError):
        with scopes.published_model_scope(lambda *_: FakeModel("bound")):
            with ThreadPoolExecutor(max_workers=1) as pool:
                assert (
                    pool.submit(
                        copy_context().run, proxy.generate, "x", EvidencePack(query="x")
                    ).result()
                    == "bound"
                )
                with pytest.raises(EgressPolicyDenied):
                    pool.submit(proxy.generate, "x", EvidencePack(query="x")).result()
            raise RuntimeError()
    with pytest.raises(EgressPolicyDenied):
        proxy.generate("x", EvidencePack(query="x"))


@pytest.mark.parametrize(
    "provider", ["glm", "glm_stream", "ollama", "ollama_stream", "embedding", "ocr"]
)
def test_published_scope_blocks_all_direct_old_transport_before_io(monkeypatch, provider):
    def io(*args, **kwargs):
        pytest.fail("legacy network I/O reached")

    monkeypatch.setattr("urllib.request.urlopen", io)
    monkeypatch.setattr("app.infrastructure.ocr.glm_ocr_engine.urlopen", io)
    glm = GLMGenerator(GLMConfig(api_key="test", retry_times=3))
    ollama = OllamaGenerator(OllamaConfig(retry_times=3))
    embedding = ZhipuEmbeddingProvider(ZhipuEmbeddingConfig(api_key="test"))
    pack = EvidencePack(query="q")
    with scopes.published_model_scope(lambda *_: FakeModel("bound")):
        with pytest.raises(EgressPolicyDenied):
            if provider == "ocr":
                _post_json("https://example.com", {}, {}, 1)
            elif provider == "embedding":
                embedding.embed_query("q")
            else:
                model = glm if provider.startswith("glm") else ollama
                if provider.endswith("stream"):
                    list(model.stream_generate("q", pack))
                else:
                    model.generate("q", pack)


def test_legacy_scope_rechecks_on_every_send_and_cannot_override_published():
    calls = []

    def authorize():
        calls.append(1)
        if len(calls) == 2:
            raise EgressPolicyDenied("revoked")

    with scopes.legacy_model_scope(authorize):
        scopes.require_legacy_model_access()
        with pytest.raises(EgressPolicyDenied, match="revoked"):
            scopes.require_legacy_model_access()
    with scopes.published_model_scope(lambda *_: FakeModel("bound")):
        with pytest.raises(EgressPolicyDenied):
            with scopes.legacy_model_scope(lambda: None):
                pass


def test_policy_denial_never_invokes_provider_fallback():
    class Denied(FakeModel):
        def generate(self, *args, **kwargs):
            raise EgressPolicyDenied("revoked")

        def embed_query(self, text):
            raise EgressPolicyDenied("revoked")

    with pytest.raises(EgressPolicyDenied):
        FallbackGenerator(Denied(""), FakeModel("must not succeed")).generate(
            "q", EvidencePack(query="q")
        )
    with pytest.raises(EgressPolicyDenied):
        FallbackEmbeddingProvider(Denied(""), object()).embed_query("q")


def test_auxiliary_title_rewrite_and_decompose_preserve_policy_denial():
    from app.application.conversation.conversation_title_service import ConversationTitleService
    from app.domain.context.decomposer import LlmQuestionDecomposer
    from app.domain.context.rewriter import LlmQueryRewriter
    from app.schemas.chat import ChatTurn

    class Denied(FakeModel):
        def generate(self, *args, **kwargs):
            raise EgressPolicyDenied("source_revoked")

    model = Denied("")
    history = [ChatTurn(role="user", content="Previous question")]
    calls = [
        lambda: ConversationTitleService(model).suggest("Title me"),
        lambda: LlmQuestionDecomposer(model).decompose("First? Second?"),
        lambda: LlmQueryRewriter(model).rewrite("and this?", history),
        lambda: LlmQueryRewriter(model).plan("and this?", history),
    ]
    for call in calls:
        with pytest.raises(EgressPolicyDenied, match="source_revoked"):
            call()


def test_real_answer_retrieval_pool_preserves_published_scope():
    from app.application.orchestration.answer_service import AnswerService
    from app.tests.test_multi_kb_parallel_retrieval import _ConcurrentPinnedRetrieval, _snapshot

    proxy = scopes.PurposeModelProxy("answer")

    class Retrieval(_ConcurrentPinnedRetrieval):
        def retrieve(self, query, kb_id, **kwargs):
            assert proxy.generate(query, EvidencePack(query=query)) == "request-bound"
            return super().retrieve(query, kb_id, **kwargs)

    with scopes.published_model_scope(lambda *_: FakeModel("request-bound")):
        result = AnswerService(Retrieval(("kb-a", "kb-b"))).answer(
            "policy",
            "unused",
            resource_ids=("kb-a", "kb-b"),
            knowledge_base_snapshot=_snapshot(("kb-a", "kb-b")),
        )
    assert len(result.evidence.items) == 2


def test_real_claim_verifier_pool_preserves_scope_and_denials():
    from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
    from app.tests.test_claim_verifier_v2 import _candidate_set, _semantic_claim
    from app.tests._analysis_v2_fixtures import attachment_input

    analysis_input = attachment_input()
    claims = tuple(
        _semantic_claim(analysis_input.evidence.items[0], claim_id=f"fact-{n}") for n in range(2)
    )
    proxy = scopes.PurposeModelProxy("attachment_analysis")
    barrier = Barrier(2)

    class Verifier:
        def verify(self, claim, evidence, *, timeout_ms=None):
            assert proxy.generate("q", EvidencePack(query="q")) == "request-bound"
            barrier.wait(timeout=5)
            raise EgressPolicyDenied("source_revoked")

    with scopes.published_model_scope(lambda *_: FakeModel("request-bound")):
        with pytest.raises(EgressPolicyDenied, match="source_revoked"):
            ClaimVerifierV2(semantic_verifier=Verifier(), max_semantic_concurrency=2).verify(
                analysis_input,
                _candidate_set(analysis_input, claims),
            )


@pytest.mark.parametrize("management_enabled", [False, True])
def test_unscoped_guard_checks_persistent_bindings_even_after_flags_off(
    tmp_path, monkeypatch, management_enabled
):
    from app.infrastructure.persistence.db import make_engine, make_session_factory
    from app.infrastructure.persistence.tables import (
        NetworkPolicyStateRow,
        SessionNetworkBindingRow,
    )

    monkeypatch.setenv("FF_V2_MODEL_ACCESS_V1", str(management_enabled).lower())
    monkeypatch.setenv("FF_V2_NETWORK_MODES_V1", "false")
    path = tmp_path / "control.db"
    settings = Settings(
        _env_file=None,
        persistence_backend="sqlite",
        database_url=f"sqlite:///{path.as_posix()}",
    )
    monkeypatch.setattr(scopes, "get_settings", lambda: settings)
    with pytest.raises(EgressPolicyDenied):
        scopes.require_legacy_model_access()
    assert not path.exists()
    engine = make_engine(settings.database_url)
    NetworkPolicyStateRow.__table__.create(engine)
    SessionNetworkBindingRow.__table__.create(engine)
    scopes.require_legacy_model_access()
    with make_session_factory(engine).begin() as session:
        session.add(
            SessionNetworkBindingRow(
                session_id="deleted-owned-session",
                workspace_id=settings.canonical_organization_id,
                data_profile_version="v1",
                actor_id="actor",
                payload={},
            )
        )
    with pytest.raises(EgressPolicyDenied):
        scopes.require_legacy_model_access()
    settings = settings.model_copy(update={"canonical_organization_id": "cutover-workspace"})
    with make_session_factory(engine).begin() as session:
        session.add(
            NetworkPolicyStateRow(
                workspace_id=settings.canonical_organization_id,
                data_profile_version="v1",
                revision=2,
                network_cutover_at="2026-09-14T00:00:00+00:00",
            )
        )
    with pytest.raises(EgressPolicyDenied):
        scopes.require_legacy_model_access()
    engine.dispose()


@pytest.mark.parametrize(
    "name",
    [
        "build_llm_generator",
        "build_question_decomposer",
        "build_query_rewriter",
        "build_conversation_title_generator",
        "build_attachment_semantic_completion",
        "build_knowledge_semantic_completion",
        "build_semantic_understander",
        "build_knowledge_base_rerank_generator",
        "build_knowledge_base_profile_generator",
        "build_workspace_intent_fallback",
    ],
)
@pytest.mark.parametrize("runtime_enabled", [False, True])
def test_controlled_factories_work_without_legacy_configuration_in_test_mode(
    name, monkeypatch, runtime_enabled
):
    monkeypatch.setenv("FF_V2_MODEL_ACCESS_V1", "true")
    monkeypatch.setenv("FF_V2_NETWORK_MODES_V1", str(runtime_enabled).lower())
    result = getattr(factory, name)(
        Settings(_env_file=None, app_env="test", flags=FeatureFlags(model_access_v1=True))
    )
    if not runtime_enabled:
        assert result is None
        return
    assert isinstance(
        result if isinstance(result, scopes.PurposeModelProxy) else result._generator,
        scopes.PurposeModelProxy,
    )


def test_configuration_management_does_not_switch_existing_answer_transport(monkeypatch):
    import io
    import json
    from types import SimpleNamespace

    monkeypatch.setenv("FF_V2_MODEL_ACCESS_V1", "true")
    monkeypatch.setenv("FF_V2_NETWORK_MODES_V1", "false")
    settings = Settings(_env_file=None, app_env="dev", persistence_backend="memory")
    monkeypatch.setattr(scopes, "get_settings", lambda: settings)
    calls = []

    def request(req, **kwargs):
        calls.append(json.loads(req.data))
        return io.BytesIO(b'{"choices":[{"message":{"content":"existing answer"}}]}')

    monkeypatch.setattr("urllib.request.urlopen", request)
    model = factory.build_llm_generator(
        settings,
        SimpleNamespace(
            llm={
                "provider_order": ["glm"],
                "enable_fallback": False,
                "glm": {"api_key": "synthetic", "model": "existing-model", "retry_times": 0},
            }
        ),
    )
    assert model.generate("public synthetic question", EvidencePack(query="q")) == "existing answer"
    assert len(calls) == 1
    assert calls[0]["model"] == "existing-model"
