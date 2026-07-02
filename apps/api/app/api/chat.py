"""POST /api/chat — single contract for streaming and non-streaming chat
(fix package 六). `request.stream` picks the transport; both branches run the
same orchestration in app.application.chat_service, so there is no second
hand-rolled non-stream path to drift out of sync (risk F5)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.auth import resolve_role
from app.application.chat_service import run_chat, run_chat_stream
from app.application.container import Container, get_container
from app.application.sse import chat_event_stream
from app.core.flags import require_flag
from app.schemas.chat import ChatRequest, ChatResponse

router = APIRouter(tags=["chat"], dependencies=[Depends(require_flag("chat_api"))])


@router.post("/api/chat", response_model=None)
async def chat(
    request: ChatRequest,
    container: Container = Depends(get_container),
    role: str = Depends(resolve_role),
) -> ChatResponse:
    # P0-2 (plan doc): pass generator=container.generator once
    # chat_service._generate_reply's generator branch is implemented — that
    # single wiring change lights up the /dialogue plain-LLM route. Wiring it
    # before the implementation would 500 the chat-fallback route, so the
    # placeholder stays until the P0 gate flips.
    if request.stream:
        return chat_event_stream(
            run_chat_stream(
                request,
                answer_service=container.answer_service,
                db_service=container.db_service,
                observability_sink=container.observability_sink,
                role=role,
            )
        )
    return await run_chat(
        request,
        answer_service=container.answer_service,
        db_service=container.db_service,
        observability_sink=container.observability_sink,
        role=role,
    )
