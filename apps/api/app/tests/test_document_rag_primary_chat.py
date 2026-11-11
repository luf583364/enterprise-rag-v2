from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.orchestration.analysis_passive_shadow import AnalysisPassiveShadow
from app.application.analysis.analysis_shadow_runner import AnalysisShadowRunner
from app.application.orchestration.answer_service import AnswerStream
from app.application.conversation.chat_service import (
    RETRIEVAL_PROGRESS_TEXT,
    _run_doc_answer,
    run_chat_stream,
)
from app.application.delivery.delivery_shadow_v1 import DeliveryShadowV1
from app.application.orchestration.document_rag_primary_runtime import (
    DocumentRagPrimaryError,
    DocumentRagPrimaryRuntime,
)
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.orchestration.execution_evidence_shadow import (
    ExecutionEvidenceShadow,
    capture_capability_result,
)
from app.application.access.knowledge_base_access_guard import KnowledgeBaseSourceBinding
from app.application.conversation.legacy_execution_intent_adapter import (
    LegacyExecutionIntentAdapter,
)
from app.domain.context.resolver import resolve_context
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.knowledge_base.errors import KnowledgeBaseRealtimeAccessDenied
from app.domain.observability.sink import NullSink
from app.domain.query.classifier import classify_query
from app.domain.retrieval.evidence import (
    EvidenceItem,
    EvidencePack,
    KnowledgeBaseEvidenceLineageV1,
)
from app.schemas.chat import ChatRequest
from app.schemas.events import (
    AnswerDeltaEvent,
    CitationItem,
    CitationsEvent,
    ErrorEvent,
    RetrievalEvent,
)
from app.tests.test_route_plan_cutover import _planned_proceed
from app.tests.test_route_plan_fixtures import NOW, _env, _packet, _validator


class _CountingAnswerService:
    def __init__(self) -> None:
        self.calls = 0
        self.legacy_chunks_iterated = 0

    def stream_answer(self, query: str, kb_id: str, **_kwargs) -> AnswerStream:
        self.calls += 1
        evidence = EvidencePack(
            query=query,
            index_version="kb-1-v2",
            items=[
                EvidenceItem(
                    text="受治理证据",
                    score=0.9,
                    source_type="chunk",
                    kb_id=kb_id,
                    file_id="file-1",
                    index_version="kb-1-v2",
                )
            ],
            searched_resource_ids=[kb_id],
            hit_resource_ids=[kb_id],
        )

        def legacy_chunks():
            self.legacy_chunks_iterated += 1
            raise AssertionError("Primary must not start the Legacy answer generator")
            yield "旧链自由文本不得成为 Primary 答案"

        return AnswerStream(
            evidence=evidence,
            chunks=legacy_chunks(),
        )

    def answer(self, query: str, kb_id: str, **_kwargs):
        raise AssertionError("Primary must use the retrieval-first streaming seam")


def test_document_primary_reuses_one_retrieval_and_skips_legacy_generation() -> None:
    service = _CountingAnswerService()
    primary_calls: list[EvidencePack] = []
    primary_citation = CitationItem(
        citation_id="citation-primary",
        source_type="chunk",
        file_id="file-1",
        preview_text="受治理证据",
    )

    def consume_primary(pack: EvidencePack, _duration_ms: int):
        primary_calls.append(pack)
        return SimpleNamespace(
            compatibility_text="五层主链答案",
            citations=(primary_citation,),
        )

    async def collect():
        return [
            event
            async for event in _run_doc_answer(
                resolve_context("介绍采购制度", []),
                ChatRequest(message="介绍采购制度", kb_id="kb-1"),
                answer_service=service,
                query_class=classify_query("介绍采购制度"),
                document_primary_consumer=consume_primary,
            )
        ]

    events = asyncio.run(collect())
    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
    citations = next(event for event in events if isinstance(event, CitationsEvent))

    assert service.calls == 1
    assert service.legacy_chunks_iterated == 0
    assert len(primary_calls) == 1
    assert primary_calls[0].items[0].text == "受治理证据"
    assert answer == "五层主链答案"
    assert "旧链自由文本" not in answer
    assert citations.items == [primary_citation]


def test_document_route_publishes_one_primary_view_and_compatibility_projection(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "app.application.conversation.chat_service._shared_context_tool_enabled",
        lambda: True,
    )
    monkeypatch.setattr(
        "app.application.conversation.chat_service._conversation_memory_actions_enabled",
        lambda: True,
    )
    service = _CountingAnswerService()
    views: list[object] = []
    primary_calls: list[object] = []
    view = SimpleNamespace(status="ready")
    citation = CitationItem(
        citation_id="citation-primary",
        source_type="chunk",
        file_id="file-1",
        preview_text="受治理证据",
    )

    class _Primary:
        def run(self, observation, **kwargs):
            primary_calls.append((observation, kwargs))
            return SimpleNamespace(
                view_model=view,
                compatibility_text="由 Answer View 确定的兼容文本",
                citations=(citation,),
            )

    async def collect():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="介绍采购制度", kb_id="kb-1"),
                answer_service=service,
                query_envelope=_env("request-1"),
                route_plan_service=SimpleNamespace(plan=lambda **_kwargs: _planned_proceed()),
                legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
                    _validator(),
                    clock=lambda: NOW,
                ),
                emit_retrieval_progress=False,
                document_rag_primary_runtime=_Primary(),
                delivery_view_consumer=views.append,
            )
        ]

    events = asyncio.run(collect())
    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
    citations = next(event for event in events if isinstance(event, CitationsEvent))

    assert service.calls == 1
    assert service.legacy_chunks_iterated == 0
    assert len(primary_calls) == 1
    assert primary_calls[0][0].result.items[0].text == "受治理证据"
    assert views == [view]
    assert answer == "由 Answer View 确定的兼容文本"
    assert "旧链自由文本" not in answer
    assert citations.items == [citation]


def test_document_primary_succeeds_without_delivery_view_sse_consumer(
    monkeypatch,
) -> None:
    """The optional structured-view publisher must not gate compatible delivery."""

    monkeypatch.setattr(
        "app.application.conversation.chat_service._shared_context_tool_enabled",
        lambda: True,
    )
    monkeypatch.setattr(
        "app.application.conversation.chat_service._conversation_memory_actions_enabled",
        lambda: True,
    )
    service = _CountingAnswerService()
    primary_calls: list[object] = []
    citation = CitationItem(
        citation_id="citation-primary",
        source_type="chunk",
        file_id="file-1",
        preview_text="governed evidence",
    )

    class _Primary:
        def run(self, observation, **kwargs):
            primary_calls.append((observation, kwargs))
            return SimpleNamespace(
                view_model=SimpleNamespace(status="ready"),
                compatibility_text="governed compatible answer",
                citations=(citation,),
            )

    async def collect():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="浠嬬粛閲囪喘鍒跺害", kb_id="kb-1"),
                answer_service=service,
                query_envelope=_env("request-1"),
                route_plan_service=SimpleNamespace(plan=lambda **_kwargs: _planned_proceed()),
                legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
                    _validator(),
                    clock=lambda: NOW,
                ),
                emit_retrieval_progress=False,
                document_rag_primary_runtime=_Primary(),
                delivery_view_consumer=None,
            )
        ]

    events = asyncio.run(collect())
    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
    citation_events = [event for event in events if isinstance(event, CitationsEvent)]

    assert service.calls == 1
    assert service.legacy_chunks_iterated == 0
    assert len(primary_calls) == 1
    assert answer == "governed compatible answer"
    assert len(citation_events) == 1
    assert citation_events[0].items == [citation]
    assert not any(isinstance(event, ErrorEvent) for event in events)


def test_document_route_fails_closed_before_legacy_answer_when_primary_rejects(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "app.application.conversation.chat_service._shared_context_tool_enabled",
        lambda: True,
    )
    monkeypatch.setattr(
        "app.application.conversation.chat_service._conversation_memory_actions_enabled",
        lambda: True,
    )
    service = _CountingAnswerService()

    class _RejectedPrimary:
        def run(self, *_args, **_kwargs):
            raise DocumentRagPrimaryError(
                "DOCUMENT_RAG_PRIMARY_NOT_DELIVERABLE",
                reason_codes=("EVIDENCE_INSUFFICIENT",),
            )

    async def collect():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="介绍采购制度", kb_id="kb-1"),
                answer_service=service,
                query_envelope=_env("request-1"),
                route_plan_service=SimpleNamespace(plan=lambda **_kwargs: _planned_proceed()),
                legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
                    _validator(),
                    clock=lambda: NOW,
                ),
                emit_retrieval_progress=False,
                document_rag_primary_runtime=_RejectedPrimary(),
                delivery_view_consumer=lambda _view: None,
            )
        ]

    events = asyncio.run(collect())
    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
    failure = next(event for event in events if isinstance(event, ErrorEvent))

    assert service.calls == 1
    assert service.legacy_chunks_iterated == 0
    assert "旧链自由文本" not in answer
    assert failure.code == "document_rag_primary_not_deliverable"


def test_document_route_fails_closed_when_primary_runtime_is_missing(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.application.conversation.chat_service._shared_context_tool_enabled",
        lambda: True,
    )
    monkeypatch.setattr(
        "app.application.conversation.chat_service._conversation_memory_actions_enabled",
        lambda: True,
    )
    service = _CountingAnswerService()

    async def collect():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="governed document question", kb_id="kb-1"),
                answer_service=service,
                query_envelope=_env("request-1"),
                route_plan_service=SimpleNamespace(plan=lambda **_kwargs: _planned_proceed()),
                legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
                    _validator(),
                    clock=lambda: NOW,
                ),
                emit_retrieval_progress=False,
                document_rag_primary_runtime=None,
            )
        ]

    events = asyncio.run(collect())
    failure = next(event for event in events if isinstance(event, ErrorEvent))

    assert service.calls == 1
    assert service.legacy_chunks_iterated == 0
    assert failure.code == "document_rag_primary_runtime_missing"


def test_guard3_store_and_chat_first_delta_have_one_strict_success_order() -> None:
    events: list[str] = []
    guard = _DeliveryClosureGuard(events)
    store = _PrivateCatalogStore(events)
    runtime, plan, grant, directive = _governed_primary_runtime(
        events=events,
        guard=guard,
        store=store,
    )
    service = _GovernedAnswerService(_multi_kb_pack(), events)

    def consume_primary(evidence: EvidencePack, duration_ms: int):
        events.append("primary:start")
        result = runtime.run(
            capture_capability_result(
                "knowledge_search",
                evidence,
                duration_ms=duration_ms,
                completed_at=datetime.now(UTC),
            ),
            envelope=_env("request-1"),
            route_plan=plan,
            grant=grant,
            context_packet=_packet("governed query", "request-1"),
            analysis_directive=directive.directive,
            analysis_directive_decision=directive.decision,
            knowledge_base_source_bindings=_source_bindings(),
            auth_session_id="session-1",
            identity_version="identity.v1",
        )
        events.append("primary:return")
        return result

    emitted = asyncio.run(
        _collect_doc_events(
            service=service,
            primary_consumer=consume_primary,
            events=events,
        )
    )

    assert len(store.persisted) == 1
    assert {entry.knowledge_base_lineage.kb_id for entry in store.persisted[0].entries} == {
        "kb-a",
        "kb-b",
    }
    assert {target.kb_id for target in guard.delivery_targets} == {"kb-a", "kb-b"}
    assert [type(event) for event in emitted] == [RetrievalEvent, AnswerDeltaEvent, CitationsEvent]
    assert events.index("guard:delivery") < events.index("catalog:put")
    assert events.index("catalog:put") < events.index("primary:return")
    assert events.index("primary:return") < events.index("sse:retrieval")
    assert events.index("sse:retrieval") < events.index("sse:answer_delta")
    assert events.index("sse:answer_delta") < events.index("sse:citations")


@pytest.mark.parametrize("failure", ["revoked", "store"])
def test_guard3_or_private_store_failure_emits_no_answer_or_citations(failure: str) -> None:
    events: list[str] = []
    guard = _DeliveryClosureGuard(
        events,
        revoked_kb_id=("kb-b" if failure == "revoked" else None),
    )
    store = _PrivateCatalogStore(events, fail=(failure == "store"))
    runtime, plan, grant, directive = _governed_primary_runtime(
        events=events,
        guard=guard,
        store=store,
    )
    service = _GovernedAnswerService(_multi_kb_pack(), events)

    def consume_primary(evidence: EvidencePack, duration_ms: int):
        return runtime.run(
            capture_capability_result(
                "knowledge_search",
                evidence,
                duration_ms=duration_ms,
                completed_at=datetime.now(UTC),
            ),
            envelope=_env("request-1"),
            route_plan=plan,
            grant=grant,
            context_packet=_packet("governed query", "request-1"),
            analysis_directive=directive.directive,
            analysis_directive_decision=directive.decision,
            knowledge_base_source_bindings=_source_bindings(),
            auth_session_id="session-1",
            identity_version="identity.v1",
        )

    with pytest.raises(DocumentRagPrimaryError):
        asyncio.run(
            _collect_doc_events(
                service=service,
                primary_consumer=consume_primary,
                events=events,
            )
        )

    assert not any(item.startswith("sse:") for item in events)
    assert store.persisted == []
    if failure == "revoked":
        assert store.attempted == []
    else:
        assert len(store.attempted) == 1


@pytest.mark.parametrize("route", ["doc", "hybrid"])
def test_pinned_chat_never_exposes_progress_or_hybrid_bypass(monkeypatch, route: str) -> None:
    monkeypatch.setattr(
        "app.application.conversation.chat_service._shared_context_tool_enabled",
        lambda: True,
    )
    monkeypatch.setattr(
        "app.application.conversation.chat_service._conversation_memory_actions_enabled",
        lambda: True,
    )
    service = _CountingAnswerService()
    primary_calls: list[object] = []
    citation = CitationItem(
        citation_id="citation-primary",
        source_type="chunk",
        file_id="file-1",
        preview_text="governed evidence",
    )

    class _Primary:
        def run(self, observation, **_kwargs):
            primary_calls.append(observation)
            return SimpleNamespace(
                view_model=SimpleNamespace(status="ready"),
                compatibility_text="governed pinned answer",
                citations=(citation,),
            )

    async def collect():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="governed query", kb_id="kb-a"),
                answer_service=service,
                query_envelope=_env("request-1"),
                route_plan_service=SimpleNamespace(plan=lambda **_kwargs: _planned_proceed()),
                legacy_execution_intent_adapter=_FixedRouteIntentAdapter(route),
                authorized_resource_routing_service=_PinnedResourceRouting(),
                document_rag_primary_runtime=_Primary(),
                emit_retrieval_progress=True,
            )
        ]

    emitted = asyncio.run(collect())
    deltas = [event.content for event in emitted if isinstance(event, AnswerDeltaEvent)]

    assert RETRIEVAL_PROGRESS_TEXT not in deltas
    if route == "doc":
        assert deltas == ["governed pinned answer"]
        assert len(primary_calls) == 1
        assert service.calls == 1
    else:
        assert deltas == []
        assert primary_calls == []
        assert service.calls == 0
        assert any(isinstance(event, ErrorEvent) for event in emitted)


async def _collect_doc_events(
    *,
    service: object,
    primary_consumer,
    events: list[str],
):
    emitted = []
    async for event in _run_doc_answer(
        resolve_context("governed query", []),
        ChatRequest(message="governed query", kb_id="kb-a"),
        answer_service=service,
        query_class=classify_query("governed query"),
        document_primary_consumer=primary_consumer,
    ):
        emitted.append(event)
        if isinstance(event, RetrievalEvent):
            events.append("sse:retrieval")
        elif isinstance(event, AnswerDeltaEvent):
            events.append("sse:answer_delta")
        elif isinstance(event, CitationsEvent):
            events.append("sse:citations")
    return emitted


def _governed_primary_runtime(*, events, guard, store):
    now = datetime.now(UTC)
    planned = _planned_proceed()
    grant = planned.grant.model_copy(
        update={
            "knowledge_base_ids": ("kb-a", "kb-b"),
            "document_ids": ("doc-a", "doc-b"),
            "issued_at": now - timedelta(seconds=1),
            "expires_at": now + timedelta(minutes=5),
        }
    )
    plan = planned.plan.model_copy(
        update={
            "scope": planned.plan.scope.model_copy(
                update={"authorized_scope_grant_ref": grant.to_ref()}
            )
        }
    )
    directive = AnalysisDirectiveService().build(plan)
    execution = ExecutionEvidenceShadow(
        evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        allowed_capability_ids=("knowledge_search",),
        source_ids_by_capability={"knowledge_search": "kb_default"},
        runtime_data_profile_id="validation_snapshot",
        observability_sink=NullSink(),
        knowledge_base_access_guard=guard,
        require_knowledge_base_access_guard=True,
        knowledge_base_evidence_membership_verifier=_DeliveryMembershipVerifier(events),
        require_knowledge_base_evidence_membership=True,
    )
    analysis = AnalysisPassiveShadow(
        execution_evidence_shadow=execution,
        runner=AnalysisShadowRunner(
            delivery_shadow=DeliveryShadowV1(
                observability_sink=NullSink(),
                require_knowledge_base_lineage=True,
            )
        ),
        knowledge_base_access_guard=guard,
        require_knowledge_base_access_guard=True,
        server_citation_catalog_store=store,
    )
    return DocumentRagPrimaryRuntime(analysis), plan, grant, directive


def _multi_kb_pack() -> EvidencePack:
    items = []
    for suffix, content_hash in (("a", "a" * 64), ("b", "b" * 64)):
        kb_id = f"kb-{suffix}"
        document_id = f"doc-{suffix}"
        index_id = f"document-index-{suffix}"
        items.append(
            EvidenceItem(
                text=f"governed evidence {suffix}",
                score=0.9,
                source_type="chunk",
                kb_id=kb_id,
                file_id=document_id,
                index_version=index_id,
                knowledge_base_lineage=KnowledgeBaseEvidenceLineageV1(
                    source_kind="chunk",
                    kb_id=kb_id,
                    kb_release_id=f"release-{suffix}",
                    content_version_id=f"content-{suffix}",
                    document_index_version_id=index_id,
                    document_id=document_id,
                    document_revision_id=f"revision-{suffix}",
                    chunk_id=f"chunk-{suffix}",
                    content_hash=content_hash,
                ),
            )
        )
    return EvidencePack(
        query="governed query",
        index_version=None,
        items=items,
        vector_hits=2,
        searched_resource_ids=["kb-a", "kb-b"],
        hit_resource_ids=["kb-a", "kb-b"],
    )


def _source_bindings() -> tuple[KnowledgeBaseSourceBinding, ...]:
    return (
        KnowledgeBaseSourceBinding(source_id="kb_default", kb_id="kb-a"),
        KnowledgeBaseSourceBinding(source_id="kb_default", kb_id="kb-b"),
    )


class _GovernedAnswerService:
    def __init__(self, pack: EvidencePack, events: list[str]) -> None:
        self._pack = pack
        self._events = events

    def stream_answer(self, *_args, **_kwargs) -> AnswerStream:
        self._events.append("answer:retrieve")
        return AnswerStream(evidence=self._pack, chunks=iter(()))


class _DeliveryMembershipVerifier:
    def __init__(self, events: list[str]) -> None:
        self._events = events

    def require_membership(self, _lineages) -> None:
        self._events.append("membership:verify")


class _DeliveryClosureGuard:
    def __init__(self, events: list[str], *, revoked_kb_id: str | None = None) -> None:
        self._events = events
        self._revoked_kb_id = revoked_kb_id
        self.delivery_targets = ()

    def require_access(self, **kwargs):
        stage = kwargs["stage"]
        self._events.append(f"guard:{stage}")
        if stage == "delivery":
            self.delivery_targets = kwargs["targets"]
            if any(target.kb_id == self._revoked_kb_id for target in self.delivery_targets):
                raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_ACCESS_REVOKED")
        return object()


class _PrivateCatalogStore:
    def __init__(self, events: list[str], *, fail: bool = False) -> None:
        self._events = events
        self._fail = fail
        self.attempted = []
        self.persisted = []

    def put(self, catalog) -> None:
        self._events.append("catalog:put")
        self.attempted.append(catalog)
        if self._fail:
            raise OSError("C:/private/default.db")
        self.persisted.append(catalog)


class _FixedRouteIntentAdapter:
    def __init__(self, route: str) -> None:
        self._route = route

    def adapt(self, **_kwargs):
        return SimpleNamespace(
            route=self._route,
            reason_codes=("TEST_FIXED_ROUTE",),
            role="analyst",
            period_start=None,
            period_end=None,
        )


class _PinnedResourceRouting:
    def select(self, **_kwargs):
        return SimpleNamespace(
            plan=SimpleNamespace(selected_resource_ids=("kb-a",)),
            selected_source_bindings=(
                KnowledgeBaseSourceBinding(source_id="kb_default", kb_id="kb-a"),
            ),
            knowledge_base_snapshot_ref=object(),
            knowledge_base_snapshot=None,
            scope_grant=None,
            auth_session_id="session-1",
            identity_version="identity.v1",
            duration_ms=0,
        )

    def bind_answer_service(self, service, _decision):
        return service
