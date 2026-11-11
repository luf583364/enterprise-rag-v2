"""Persist originals without parsing, then start an owned, context-bound job."""

from hashlib import sha256

import anyio
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
)
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from sqlalchemy.exc import SQLAlchemyError

from app.api.attachment_model_runtime import attachment_model_scope, resolve_attachment_context
from app.api.auth import require_authenticated
from app.api.chat_attachments import (
    _attachment_job_service,
    _attachment_service,
    _require_owned_session,
    _to_item_response,
    _to_job_response,
)
from app.application.conversation.chat_attachment_service import MAX_CHAT_ATTACHMENT_BYTES
from app.application.bootstrap.container import Container, get_container
from app.application.model_access.model_access_runtime import PurposeModelUnavailable
from app.application.model_access.model_access_service import ModelAccessError
from app.application.access.network_policy_service import NetworkPolicyError
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.context.chat_attachment import ChatAttachmentNotFound, ChatAttachmentRejected
from app.domain.context.chat_attachment_job import (
    ChatAttachmentJobConflict,
    ChatAttachmentJobNotFound,
    ChatAttachmentJobTransitionConflict,
)
from app.domain.identity.models import IdentityPrincipal
from app.domain.model_access.contracts import ObjectId
from app.domain.network_policy.contracts import SourceVersionRefV1, original_attachment_source_id
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.network_policy.targets import DestinationDenied
from app.infrastructure.persistence.sqlite_model_access_store import ModelAccessStoreError
from app.infrastructure.persistence.sqlite_network_policy_store import NetworkPolicyStoreError
from app.schemas.chat_attachment_jobs import ChatAttachmentJobResponse
from app.schemas.chat_attachment_originals import (
    ORIGINAL_FILE_NAME_MAX_LENGTH,
    ChatAttachmentOriginalV1,
    ChatAttachmentProcessV1,
)


class OriginalAttachmentRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def safe_handler(request: Request):
            try:
                return await handler(request)
            except (NetworkPolicyError, ModelAccessError) as exc:
                code, status = exc.code, exc.status
            except EgressPolicyDenied:
                code, status = "network_permission_denied", 403
            except ChatAttachmentRejected as exc:
                code, status = exc.code, exc.status_code
            except (ChatAttachmentNotFound, ChatAttachmentJobNotFound):
                code, status = "ATTACHMENT_NOT_FOUND", 404
            except (ChatAttachmentJobConflict, ChatAttachmentJobTransitionConflict):
                code, status = "ATTACHMENT_JOB_CONFLICT", 409
            except (NetworkPolicyStoreError, DestinationDenied):
                code, status = "network_context_changed", 409
            except (PurposeModelUnavailable, ModelAccessStoreError, SQLAlchemyError, OSError):
                code, status = "ATTACHMENT_SERVICE_UNAVAILABLE", 503
            except (RequestValidationError, ValueError):
                code, status = "ATTACHMENT_REQUEST_INVALID", 422
            raise HTTPException(status, detail={"code": code}) from None

        return safe_handler


router = APIRouter(
    prefix="/api/chat/attachments/originals",
    tags=["chat-attachments"],
    route_class=OriginalAttachmentRoute,
    dependencies=[
        Depends(require_flag(flag))
        for flag in (
            "chat_api",
            "chat_attachments_v1",
            "chat_attachment_catalog",
            "network_modes_v1",
            "model_access_v1",
        )
    ],
)


@router.post("", response_model=ChatAttachmentOriginalV1, status_code=201)
async def upload_original(
    request: Request,
    session_id: str = Form(..., min_length=1, max_length=256),
    file: UploadFile = File(...),
    container: Container = Depends(get_container),
    settings: Settings = Depends(get_settings),
    principal: IdentityPrincipal = Depends(require_authenticated),
) -> ChatAttachmentOriginalV1:
    _require_owned_session(container, actor_id=principal.user_id, session_id=session_id)
    resolve_attachment_context(request, settings, container, principal, session_id, None)
    if len(file.filename or "") > ORIGINAL_FILE_NAME_MAX_LENGTH:
        raise ChatAttachmentRejected(
            "ATTACHMENT_FILENAME_INVALID", "attachment file name is invalid", status_code=400
        )
    service = _attachment_service(container)
    data = await file.read(MAX_CHAT_ATTACHMENT_BYTES + 1)
    record = await anyio.to_thread.run_sync(
        lambda: service.save_original(
            actor_id=principal.user_id,
            session_id=session_id,
            file_name=file.filename,
            content_type=file.content_type,
            data=data,
        )
    )
    digest = sha256(data).hexdigest()
    return ChatAttachmentOriginalV1(
        **{**_to_item_response(record).model_dump(), "status": "uploaded"},
        session_id=session_id,
        source_version=SourceVersionRefV1(
            kind="attachment",
            source_id=original_attachment_source_id(record.attachment_ref),
            version=f"sha256:{digest}",
            content_hash=digest,
        ),
    )


@router.post(
    "/{attachment_ref}/jobs",
    response_model=ChatAttachmentJobResponse,
    status_code=202,
    dependencies=[Depends(require_flag("chat_attachment_async_jobs"))],
)
async def process_original(
    request: Request,
    attachment_ref: ObjectId,
    payload: ChatAttachmentProcessV1,
    background_tasks: BackgroundTasks,
    container: Container = Depends(get_container),
    settings: Settings = Depends(get_settings),
    principal: IdentityPrincipal = Depends(require_authenticated),
) -> ChatAttachmentJobResponse:
    _require_owned_session(container, actor_id=principal.user_id, session_id=payload.session_id)
    context = resolve_attachment_context(
        request,
        settings,
        container,
        principal,
        payload.session_id,
        payload.expected_network_binding_revision,
    )
    service = _attachment_job_service(container)
    record, created = await anyio.to_thread.run_sync(
        lambda: service.create_original_job(
            attachment_ref,
            actor_id=principal.user_id,
            session_id=payload.session_id,
            client_correlation_id=payload.client_correlation_id,
            network_context=context,
        )
    )
    if created:
        background_tasks.add_task(
            service.process_job,
            record.job_id,
            actor_id=principal.user_id,
            session_id=payload.session_id,
            model_scope=lambda job: attachment_model_scope(
                job,
                request=request,
                settings=settings,
                container=container,
                principal=principal,
            ),
        )
    return _to_job_response(record)
