"""Authenticated upload boundary for temporary chat attachments."""

from __future__ import annotations

import anyio
from urllib.parse import quote

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)

from app.api.auth import require_authenticated_or_api_key
from app.application.conversation.chat_attachment_service import (
    MAX_CHAT_ATTACHMENT_BYTES,
    ChatAttachmentService,
)
from app.application.conversation.chat_attachment_job_service import ChatAttachmentJobService
from app.application.bootstrap.container import Container, get_container
from app.application.conversation.session_message_service import SessionMessageService
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.context.chat_attachment import (
    ChatAttachmentNotFound,
    ChatAttachmentRecord,
    ChatAttachmentRejected,
)
from app.domain.context.chat_attachment_job import (
    ChatAttachmentJobConflict,
    ChatAttachmentJobNotFound,
    ChatAttachmentJobRecord,
    ChatAttachmentJobTransitionConflict,
)
from app.domain.context.session_store import SessionNotFound
from app.domain.identity.models import IdentityPrincipal
from app.schemas.chat_attachments import (
    ChatAttachmentItemResponse,
    ChatAttachmentUploadResponse,
)
from app.schemas.chat_attachment_jobs import (
    ChatAttachmentCapabilityResponse,
    ChatAttachmentJobResponse,
)

router = APIRouter(
    prefix="/api/chat/attachments",
    tags=["chat-attachments"],
    dependencies=[Depends(require_flag("chat_api")), Depends(require_flag("chat_attachments_v1"))],
)


# 将 POST /api/chat/attachments 绑定到下面的函数；成功时按响应模型序列化，并返回 201（已创建）。
@router.post("", response_model=ChatAttachmentUploadResponse, status_code=201)
# async 表示函数内部可以在等待文件读取、线程任务完成时让出服务端处理权，不阻塞其他请求。
async def upload_chat_attachment(
    # 从 multipart/form-data 表单读取会话 ID；长度限制先在接口边界拦截异常输入。
    session_id: str = Form(..., min_length=1, max_length=256),
    # 从 multipart/form-data 表单读取上传文件；FastAPI 将它包装为可异步读取的 UploadFile。
    file: UploadFile = File(...),
    # 依赖注入应用容器，用于取得会话存储和附件服务等已配置组件。
    container: Container = Depends(get_container),
    # 依赖注入当前已认证主体；它可能来自登录态或 API Key，但都会归一为用户身份。
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> ChatAttachmentUploadResponse:
    # 先确认当前用户拥有该会话；未通过时立即拒绝，后续不会读取或保存文件。
    _require_owned_session(container, actor_id=principal.user_id, session_id=session_id)
    # 从容器取得附件应用服务；路由层只负责 HTTP 边界，不直接处理文件解析和落盘。
    service = _attachment_service(container)
    # 异步读取文件内容；额外读取 1 字节，让服务层能准确识别“超过最大大小”的文件。
    data = await file.read(MAX_CHAT_ATTACHMENT_BYTES + 1)
    try:
        # 文件解析和本地存储是同步操作，放到工作线程执行，避免阻塞 FastAPI 的异步事件循环。
        record = await anyio.to_thread.run_sync(
            # 将本次上传需要的已校验归属和文件信息交给应用服务处理。
            lambda: service.upload(
                # 原始用户 ID 会写入附件归属信息，供后续查询、下载和删除再次校验。
                actor_id=principal.user_id,
                # 原始会话 ID 将附件绑定到当前会话，防止跨会话引用。
                session_id=session_id,
                # 使用浏览器提交的文件名；服务层会继续执行安全校验与规范化。
                file_name=file.filename,
                # 使用浏览器提交的 MIME 类型；服务层会结合后缀和文件内容进行验证。
                content_type=file.content_type,
                # 传入刚读取的二进制内容，供校验、解析、生成清单和保存。
                data=data,
            )
        )
    # 服务层已将预期的格式、大小、解析等业务失败统一转换为 ChatAttachmentRejected。
    except ChatAttachmentRejected as exc:
        # 再转换为 HTTP 错误响应，保留安全错误码和可展示信息，不暴露内部异常栈。
        raise HTTPException(
            # 使用服务层规定的 HTTP 状态码，例如文件不合法时的 4xx 或解析服务不可用时的 5xx。
            status_code=exc.status_code,
            # 返回稳定 code 和说明文字，前端据此把草稿附件标记为失败。
            detail={"code": exc.code, "message": str(exc)},
            # 保留异常因果链，便于服务端日志与排障追踪。
        ) from exc
    # 只有服务层已经成功保存附件后，才构造并返回“附件可用”的响应。
    return ChatAttachmentUploadResponse(
        # 附件唯一引用；后续提问、列表、下载和删除都通过它定位附件。
        attachment_ref=record.attachment_ref,
        # 返回服务端规范化后的文件名，而不是盲目信任前端显示值。
        file_name=record.file_name,
        # 返回服务端确认后的内容类型，供前端决定图标或预览方式。
        content_type=record.content_type,
        # 返回服务端实际保存的字节数。
        size_bytes=record.size_bytes,
        # 区分图片和文档，供后续聊天处理选择合适能力。
        source_type=record.source_type,
        # 标记提取文本是否因上下文上限被截断，避免调用方误以为拿到了完整内容。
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


@router.get("/capability", response_model=ChatAttachmentCapabilityResponse)
async def get_chat_attachment_capability(
    session_id: str = Query(..., min_length=1, max_length=256),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
    settings: Settings = Depends(get_settings),
) -> ChatAttachmentCapabilityResponse:
    _require_owned_session(container, actor_id=principal.user_id, session_id=session_id)
    from sqlalchemy.exc import SQLAlchemyError
    from app.infrastructure.persistence.sqlite_network_policy_store import SQLiteNetworkPolicyStore

    retained = False
    if getattr(container, "state_sessions", None) is not None:
        try:
            network_store = SQLiteNetworkPolicyStore(container.state_sessions)
            retained = network_store.has_binding(session_id, actor_id=principal.user_id)
            controlled = retained or network_store.has_cutover(settings.canonical_organization_id)
        except SQLAlchemyError:
            raise HTTPException(503, detail={"code": "network_policy_unavailable"}) from None
    else:
        controlled = False
    flags = settings.flags
    if controlled or flags.network_modes_v1:
        if not retained:
            raise HTTPException(409, detail={"code": "network_context_required"})
        if principal.credential_kind != "auth_session":
            raise HTTPException(403, detail={"code": "network_permission_denied"})
        if not (
            flags.model_access_v1
            and flags.network_modes_v1
            and flags.chat_attachment_catalog
            and flags.chat_attachment_async_jobs
            and getattr(container, "chat_attachment_job_service", None) is not None
            and callable(
                getattr(getattr(container, "chat_attachment_store", None), "save_original", None)
            )
        ):
            raise HTTPException(503, detail={"code": "attachment_original_processing_unavailable"})
        return ChatAttachmentCapabilityResponse(
            mode="original_job_v1", allow_csv=flags.office_table_processing_v1
        )
    mode = (
        "async_job_v1"
        if getattr(container, "chat_attachment_job_service", None) is not None
        else "sync_v1"
    )
    return ChatAttachmentCapabilityResponse(mode=mode, allow_csv=flags.office_table_processing_v1)


@router.post(
    "/jobs",
    response_model=ChatAttachmentJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_flag("chat_attachment_async_jobs"))],
)
async def create_chat_attachment_job(
    background_tasks: BackgroundTasks,
    session_id: str = Form(..., min_length=1, max_length=256),
    client_correlation_id: str = Form(..., min_length=1, max_length=96),
    file: UploadFile = File(...),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> ChatAttachmentJobResponse:
    _require_owned_session(container, actor_id=principal.user_id, session_id=session_id)
    service = _attachment_job_service(container)
    data = await file.read(MAX_CHAT_ATTACHMENT_BYTES + 1)
    try:
        record, created = await anyio.to_thread.run_sync(
            lambda: service.create_job(
                actor_id=principal.user_id,
                session_id=session_id,
                client_correlation_id=client_correlation_id,
                file_name=file.filename,
                content_type=file.content_type,
                data=data,
            )
        )
    except ChatAttachmentJobConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "ATTACHMENT_JOB_CONFLICT", "message": str(exc)},
        ) from exc
    if created:
        background_tasks.add_task(
            service.process_job,
            record.job_id,
            actor_id=principal.user_id,
            session_id=session_id,
            data=data,
        )
    return _to_job_response(record)


@router.get(
    "/jobs/{job_id}",
    response_model=ChatAttachmentJobResponse,
    dependencies=[Depends(require_flag("chat_attachment_async_jobs"))],
)
async def get_chat_attachment_job(
    job_id: str,
    session_id: str = Query(..., min_length=1, max_length=256),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> ChatAttachmentJobResponse:
    _require_owned_session(container, actor_id=principal.user_id, session_id=session_id)
    try:
        record = await anyio.to_thread.run_sync(
            lambda: _attachment_job_service(container).get_job(
                job_id,
                actor_id=principal.user_id,
                session_id=session_id,
            )
        )
    except ChatAttachmentJobNotFound as exc:
        raise HTTPException(status_code=404, detail="attachment job not found") from exc
    return _to_job_response(record)


@router.delete(
    "/jobs/{job_id}",
    response_model=ChatAttachmentJobResponse,
    dependencies=[Depends(require_flag("chat_attachment_async_jobs"))],
)
async def cancel_chat_attachment_job(
    job_id: str,
    session_id: str = Query(..., min_length=1, max_length=256),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> ChatAttachmentJobResponse:
    _require_owned_session(container, actor_id=principal.user_id, session_id=session_id)
    try:
        record = await anyio.to_thread.run_sync(
            lambda: _attachment_job_service(container).cancel_job(
                job_id,
                actor_id=principal.user_id,
                session_id=session_id,
            )
        )
    except ChatAttachmentJobNotFound as exc:
        raise HTTPException(status_code=404, detail="attachment job not found") from exc
    except ChatAttachmentJobTransitionConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "ATTACHMENT_JOB_CONFLICT", "message": str(exc)},
        ) from exc
    return _to_job_response(record)


@router.get("/{attachment_ref}/preview", response_model=str)
async def preview_chat_attachment(
    attachment_ref: str,
    response: Response,
    session_id: str = Query(..., min_length=1, max_length=256),
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> str:
    _require_owned_session(container, actor_id=principal.user_id, session_id=session_id)
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return await anyio.to_thread.run_sync(
            lambda: _attachment_service(container).preview_text(
                attachment_ref,
                actor_id=principal.user_id,
                session_id=session_id,
            )
        )
    except ChatAttachmentNotFound as exc:
        raise HTTPException(status_code=404, detail="attachment not found") from exc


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
                f"inline; filename=\"attachment\"; filename*=UTF-8''{encoded_name}"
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


def _to_job_response(record: ChatAttachmentJobRecord) -> ChatAttachmentJobResponse:
    return ChatAttachmentJobResponse(
        job_id=record.job_id,
        session_id=record.session_id,
        status=record.status,
        stage=record.stage,
        progress=record.progress,
        attachment_ref=record.attachment_ref,
        error_code=record.error_code,
        created_at=record.created_at,
        updated_at=record.updated_at,
        expires_at=record.expires_at,
    )


def _attachment_service(container: Container) -> ChatAttachmentService:
    service = getattr(container, "chat_attachment_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="feature disabled: FF_V2_CHAT_ATTACHMENTS_V1",
        )
    return service


def _attachment_job_service(container: Container) -> ChatAttachmentJobService:
    service = getattr(container, "chat_attachment_job_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="feature disabled: FF_V2_CHAT_ATTACHMENT_ASYNC_JOBS",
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
