"""Authenticated upload boundary for temporary chat attachments."""

from __future__ import annotations

import anyio
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status

from app.api.auth import require_authenticated_or_api_key
from app.application.chat_attachment_service import (
    MAX_CHAT_ATTACHMENT_BYTES,
    ChatAttachmentService,
)
from app.application.container import Container, get_container
from app.application.session_message_service import SessionMessageService
from app.core.flags import require_flag
from app.domain.context.chat_attachment import ChatAttachmentRejected
from app.domain.context.session_store import SessionNotFound
from app.domain.identity.models import IdentityPrincipal
from app.schemas.chat_attachments import ChatAttachmentUploadResponse

router = APIRouter(
    prefix="/api/chat/attachments",
    tags=["chat-attachments"],
    dependencies=[Depends(require_flag("chat_api")), Depends(require_flag("chat_attachments_v1"))],
)


@router.post("", response_model=ChatAttachmentUploadResponse, status_code=201)
async def upload_chat_attachment(
    session_id: str = Form(..., min_length=1, max_length=256),
    file: UploadFile = File(...),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> ChatAttachmentUploadResponse:
    _require_owned_session(container, actor_id=principal.user_id, session_id=session_id)
    service = _attachment_service(container)
    data = await file.read(MAX_CHAT_ATTACHMENT_BYTES + 1)
    try:
        record = await anyio.to_thread.run_sync(
            lambda: service.upload(
                actor_id=principal.user_id,
                session_id=session_id,
                file_name=file.filename,
                content_type=file.content_type,
                data=data,
            )
        )
    except ChatAttachmentRejected as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    return ChatAttachmentUploadResponse(
        attachment_ref=record.attachment_ref,
        file_name=record.file_name,
        content_type=record.content_type,
        size_bytes=record.size_bytes,
        source_type=record.source_type,
        content_truncated=record.content_truncated,
    )


def _attachment_service(container: Container) -> ChatAttachmentService:
    service = getattr(container, "chat_attachment_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="feature disabled: FF_V2_CHAT_ATTACHMENTS_V1",
        )
    return service


def _require_owned_session(container: Container, *, actor_id: str, session_id: str) -> None:
    store = getattr(container, "session_message_store", None)
    if store is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="chat attachments require SQLite-backed owned sessions",
        )
    try:
        SessionMessageService(store, owned_mode=True, actor_id=actor_id).current_revision(
            session_id
        )
    except SessionNotFound as exc:
        raise HTTPException(status_code=404, detail="session not found") from exc
