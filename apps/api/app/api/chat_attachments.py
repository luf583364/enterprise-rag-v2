"""Authenticated upload boundary for temporary chat attachments."""

from __future__ import annotations

import anyio
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status

from app.api.auth import require_authenticated_or_api_key
from app.application.chat_attachment_service import (
    MAX_CHAT_ATTACHMENT_BYTES,
    ChatAttachmentService,
)
from app.application.container import Container, get_container
from app.application.session_message_service import SessionMessageService
from app.core.flags import require_flag
from app.domain.context.chat_attachment import (
    ChatAttachmentNotFound,
    ChatAttachmentRecord,
    ChatAttachmentRejected,
)
from app.domain.context.session_store import SessionNotFound
from app.domain.identity.models import IdentityPrincipal
from app.schemas.chat_attachments import (
    ChatAttachmentItemResponse,
    ChatAttachmentUploadResponse,
)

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


@router.get("", response_model=list[ChatAttachmentItemResponse])
async def list_chat_attachments(
    session_id: str = Query(..., min_length=1, max_length=256),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> list[ChatAttachmentItemResponse]:
    _require_owned_session(container, actor_id=principal.user_id, session_id=session_id)
    records = await anyio.to_thread.run_sync(
        lambda: _attachment_service(container).list_attachments(
            actor_id=principal.user_id,
            session_id=session_id,
        )
    )
    return [_to_item_response(record) for record in records]


@router.get("/{attachment_ref}/content")
async def download_chat_attachment(
    attachment_ref: str,
    session_id: str = Query(..., min_length=1, max_length=256),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> Response:
    _require_owned_session(container, actor_id=principal.user_id, session_id=session_id)
    try:
        record, original = await anyio.to_thread.run_sync(
            lambda: _attachment_service(container).download(
                attachment_ref,
                actor_id=principal.user_id,
                session_id=session_id,
            )
        )
    except ChatAttachmentNotFound as exc:
        raise HTTPException(status_code=404, detail="attachment not found") from exc
    encoded_name = quote(record.file_name, safe="")
    return Response(
        content=original,
        media_type=record.content_type,
        headers={
            "Content-Disposition": (
                f'inline; filename="attachment"; filename*=UTF-8\'\'{encoded_name}'
            )
        },
    )


@router.delete("/{attachment_ref}", status_code=204)
async def delete_chat_attachment(
    attachment_ref: str,
    session_id: str = Query(..., min_length=1, max_length=256),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> Response:
    _require_owned_session(container, actor_id=principal.user_id, session_id=session_id)
    try:
        await anyio.to_thread.run_sync(
            lambda: _attachment_service(container).delete(
                attachment_ref,
                actor_id=principal.user_id,
                session_id=session_id,
            )
        )
    except ChatAttachmentNotFound as exc:
        raise HTTPException(status_code=404, detail="attachment not found") from exc
    return Response(status_code=204)


def _to_item_response(record: ChatAttachmentRecord) -> ChatAttachmentItemResponse:
    return ChatAttachmentItemResponse(
        attachment_ref=record.attachment_ref,
        file_name=record.file_name,
        content_type=record.content_type,
        size_bytes=record.size_bytes,
        source_type=record.source_type,
        content_truncated=record.content_truncated,
        created_at=record.created_at,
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
