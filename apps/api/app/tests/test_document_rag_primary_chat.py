from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.application.answer_service import AnswerStream
from app.application.chat_service import _run_doc_answer, run_chat_stream
from app.application.document_rag_primary_runtime import DocumentRagPrimaryError
from app.application.legacy_execution_intent_adapter import LegacyExecutionIntentAdapter
from app.domain.context.resolver import resolve_context
from app.domain.query.classifier import classify_query
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.schemas.chat import ChatRequest
from app.schemas.events import (
    AnswerDeltaEvent,
    CitationItem,
    CitationsEvent,
    ErrorEvent,
)
from app.tests.test_route_plan_cutover import _planned_proceed
from app.tests.test_route_plan_fixtures import NOW, _env, _validator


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
    answer = "".join(
        event.content for event in events if isinstance(event, AnswerDeltaEvent)
    )
    citations = next(
        event for event in events if isinstance(event, CitationsEvent)
    )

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
        "app.application.chat_service._shared_context_tool_enabled",
        lambda: True,
    )
    monkeypatch.setattr(
        "app.application.chat_service._conversation_memory_actions_enabled",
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
                route_plan_service=SimpleNamespace(
                    plan=lambda **_kwargs: _planned_proceed()
                ),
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
    answer = "".join(
        event.content for event in events if isinstance(event, AnswerDeltaEvent)
    )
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
        "app.application.chat_service._shared_context_tool_enabled",
        lambda: True,
    )
    monkeypatch.setattr(
        "app.application.chat_service._conversation_memory_actions_enabled",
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
                route_plan_service=SimpleNamespace(
                    plan=lambda **_kwargs: _planned_proceed()
                ),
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
    answer = "".join(
        event.content for event in events if isinstance(event, AnswerDeltaEvent)
    )
    citation_events = [
        event for event in events if isinstance(event, CitationsEvent)
    ]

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
        "app.application.chat_service._shared_context_tool_enabled",
        lambda: True,
    )
    monkeypatch.setattr(
        "app.application.chat_service._conversation_memory_actions_enabled",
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
                route_plan_service=SimpleNamespace(
                    plan=lambda **_kwargs: _planned_proceed()
                ),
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
    answer = "".join(
        event.content for event in events if isinstance(event, AnswerDeltaEvent)
    )
    failure = next(event for event in events if isinstance(event, ErrorEvent))

    assert service.calls == 1
    assert service.legacy_chunks_iterated == 0
    assert "旧链自由文本" not in answer
    assert failure.code == "document_rag_primary_not_deliverable"
