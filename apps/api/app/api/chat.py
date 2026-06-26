"""POST /api/chat — single contract for streaming and non-streaming chat
(fix package 六). `request.stream` picks the transport; both branches run the
same orchestration in app.application.chat_service, so there is no second
hand-rolled non-stream path to drift out of sync (risk F5)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.application.chat_service import run_chat, run_chat_stream
from app.application.sse import chat_event_stream
from app.core.flags import require_flag
from app.schemas.chat import ChatRequest, ChatResponse

router = APIRouter(tags=["chat"], dependencies=[Depends(require_flag("chat_api"))])


@router.post("/api/chat", response_model=None)
async def chat(request: ChatRequest) -> ChatResponse:
    if request.stream:
        return chat_event_stream(run_chat_stream(request))
    return await run_chat(request)
