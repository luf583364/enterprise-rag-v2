"""POST /api/chat — single contract for streaming and non-streaming chat
(fix package 六). `request.stream` picks the transport; both branches run the
same orchestration in app.application.chat_service, so there is no second
hand-rolled non-stream path to drift out of sync (risk F5)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.auth import resolve_role
from app.application.business_service import (
    BusinessAnalyticsRequest,
    BusinessAnalyticsResponse,
    BusinessService,
)
from app.application.chat_service import run_chat, run_chat_stream
from app.application.container import Container, get_container
from app.application.sse import chat_event_stream
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.schemas.chat import ChatRequest, ChatResponse

router = APIRouter(tags=["chat"], dependencies=[Depends(require_flag("chat_api"))])


@router.post("/api/chat", response_model=None)
async def chat(
    request: ChatRequest,
    container: Container = Depends(get_container),
    role: str = Depends(resolve_role),
    settings: Settings = Depends(get_settings),
) -> ChatResponse:
    if request.workspace_mode == "business":
        service = _business_service(container)
        if _should_stream_response(request.stream, settings):
            return chat_event_stream(service.stream(request, role=role))
        return await service.chat_response(request, role=role)
    if _should_stream_response(request.stream, settings):
        return chat_event_stream(
            run_chat_stream(
                request,
                answer_service=container.answer_service,
                db_service=container.db_service,
                observability_sink=container.observability_sink,
                role=role,
                generator=container.generator,
                question_decomposer=getattr(container, "question_decomposer", None),
                query_rewriter=getattr(container, "query_rewriter", None),
                release_id=container.release_id,
                evidence_store=getattr(container, "evidence_store", None),
                emit_retrieval_progress=True,
            )
        )
    return await run_chat(
        request,
        answer_service=container.answer_service,
        db_service=container.db_service,
        observability_sink=container.observability_sink,
        role=role,
        generator=container.generator,
        question_decomposer=getattr(container, "question_decomposer", None),
        query_rewriter=getattr(container, "query_rewriter", None),
        release_id=container.release_id,
        evidence_store=getattr(container, "evidence_store", None),
    )


@router.post("/api/business/analytics", response_model=BusinessAnalyticsResponse)
async def business_analytics(
    request: BusinessAnalyticsRequest,
    container: Container = Depends(get_container),
    role: str = Depends(resolve_role),
) -> BusinessAnalyticsResponse:
    return await _business_service(container).analyze(request, role=role)


def _should_stream_response(requested_stream: bool, settings: Settings) -> bool:
    mode = settings.normalized_chat_response_mode
    if mode == "stream":
        return True
    if mode == "non_stream":
        return False
    return requested_stream


def _business_service(container: Container) -> BusinessService:
    return BusinessService(
        generator=container.generator,
        observability_sink=container.observability_sink,
        release_id=container.release_id,
    )
