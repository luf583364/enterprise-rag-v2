"""Authenticated model access administration; all inputs and outputs are bounded."""

from __future__ import annotations

import hashlib
import io
import re
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute
from pydantic import SecretStr
from sqlalchemy.exc import SQLAlchemyError

from app.api.auth import (
    get_authorization_context,
    get_identity_service,
    require_authenticated,
    require_session_capability,
)
from app.application.bootstrap.container import Container, get_container
from app.application.access.network_policy_service import NetworkPolicyError
from app.application.model_access.model_purpose_requirements import (
    required_model_publication_purposes,
)
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.model_access.model_access_service import (
    ModelAccessError,
    ModelAccessService,
    _public_snapshot,
)
from app.application.knowledge_base.knowledge_base_operations_service import (
    RegistryKnowledgeBaseOperationsAuthorizer,
)
from app.core.app_config import get_app_config
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.model_access.catalog import PROVIDERS
from app.infrastructure.llm.model_access_probe import ModelAccessProbe
from app.domain.model_access.contracts import (
    CatalogRefreshRequestV1,
    CatalogSnapshotV1,
    ConnectionStateRequestV1,
    ConnectionTestRequestV1,
    ConnectionTestResultV1,
    DestinationSummaryV1,
    EnvironmentModelConfigurationV1,
    DraftValidationRequestV1,
    DraftValidationResultV1,
    EmbeddingSnapshotActivationRequestV1,
    EmbeddingSnapshotFreezeRequestV1,
    FrozenEmbeddingSnapshotV1,
    ModelAccessDraftV1,
    ModelAccessDraftWriteV1,
    ModelAccessReleaseV1,
    ModelAccessStateV1,
    ProviderDescriptorV1,
    ReleaseActivationResultV1,
    ReleasePageV1,
    ReleaseRequestV1,
    RollbackRequestV1,
)
from app.domain.network_policy.targets import DestinationDenied
from app.domain.network_policy.contracts import NetworkAvailabilityV1
from app.domain.identity.models import IdentityPrincipal
from app.infrastructure.model_access_secrets import ModelAccessCipher, ModelAccessSecretUnavailable
from app.infrastructure.llm.factory import environment_model_configuration
from app.infrastructure.persistence.db import make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_model_access_store import (
    ModelAccessScope,
    ModelAccessStoreError,
    SQLiteModelAccessStore,
)


class ModelAccessRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def safe_handler(request: Request):
            request.state.model_access_request_id = uuid4().hex
            outcome = "MODEL_OPERATION_FAILED"
            try:
                # FastAPI's default 422 can echo credential values under input.
                # Bound bytes before JSON/form parsing and return a safe error.
                if request.method in {"POST", "PUT", "PATCH"}:
                    body = bytearray()
                    async for chunk in request.stream():
                        body.extend(chunk)
                        if len(body) > 2_097_152:
                            raise ModelAccessError("MODEL_REQUEST_TOO_LARGE", 413)
                    request._body = bytes(body)
                response = await handler(request)
                outcome = "completed"
                return response
            except (RequestValidationError, ValueError) as exc:
                code = (
                    "egress_destination_denied"
                    if isinstance(exc, DestinationDenied)
                    else "MODEL_CONFIG_INVALID"
                )
                outcome = code
                raise _error(
                    request, code, 403 if isinstance(exc, DestinationDenied) else 422
                ) from None
            except ModelAccessError as exc:
                outcome = exc.code
                raise _error(request, exc.code, exc.status) from None
            except NetworkPolicyError as exc:
                outcome = exc.code
                raise _error(request, exc.code, exc.status) from None
            except ModelAccessSecretUnavailable:
                outcome = "MODEL_SECRET_UNAVAILABLE"
                raise _error(request, "MODEL_SECRET_UNAVAILABLE", 503) from None
            except ModelAccessStoreError as exc:
                outcome = exc.code
                status = (
                    409
                    if "CONFLICT" in exc.code
                    else 404
                    if exc.code == "MODEL_ACCESS_NOT_FOUND"
                    else 503
                )
                raise _error(request, exc.code, status) from None
            except SQLAlchemyError:
                outcome = "MODEL_STORAGE_UNAVAILABLE"
                raise _error(request, "MODEL_STORAGE_UNAVAILABLE", 503) from None
            except HTTPException as exc:
                outcome = f"HTTP_{exc.status_code}"
                raise
            finally:
                service = getattr(request.state, "model_access_service", None)
                actor = getattr(request.state, "authorization_context", None)
                if service is not None and actor is not None:
                    try:
                        service.store.record_operation(
                            service.scope,
                            self.name,
                            "request",
                            outcome,
                            **service._audit_args(actor, request.state.model_access_request_id),
                        )
                    except (SQLAlchemyError, ModelAccessStoreError):
                        raise _error(request, "required_audit_unavailable", 503) from None

        return safe_handler


def _error(request: Request, code: str, status: int) -> HTTPException:
    messages = {
        "MODEL_CONFIG_INVALID": "配置格式不正确，请检查输入。",
        "MODEL_REASONING_UNSUPPORTED": "当前供应商或型号不支持所选推理等级，请重新选择。",
        "MODEL_SECRET_UNAVAILABLE": "服务端密钥配置不可用，请联系部署管理员。",
        "MODEL_TEST_REQUIRED": "配置尚未通过完整验证，请先测试对应型号和用途。",
        "MODEL_DRAFT_CONFLICT": "配置已被更新，请刷新后重试。",
        "MODEL_RELEASE_CONFLICT": "启用版本已变化，请刷新后重试。",
        "MODEL_STORAGE_UNAVAILABLE": "配置存储不可用，请检查数据库迁移。",
        "egress_destination_denied": "模型服务地址或网络解析未通过安全检查，请检查部署授权与网络配置。",
        "network_permission_denied": "当前账号没有此操作权限，或权限已变化。",
    }
    return HTTPException(
        status_code=status,
        detail={
            "code": code,
            "message": messages.get(code, "操作未完成，请检查配置或权限后重试。"),
            "request_id": request.state.model_access_request_id,
        },
    )


router = APIRouter(
    prefix="/api/model-access/v1",
    tags=["model-access"],
    route_class=ModelAccessRoute,
    dependencies=[Depends(require_flag("model_access_v1"))],
)
read_access = require_session_capability("model_access.read")
manage_access = require_session_capability("model_access.manage")
publish_access = require_session_capability("model_access.publish")


@lru_cache(maxsize=4)
def _store(database_url: str, key: SecretStr, key_id: str) -> SQLiteModelAccessStore:
    return SQLiteModelAccessStore(
        make_session_factory(make_engine(database_url)),
        ModelAccessCipher(key.get_secret_value(), key_id),
    )


def get_model_access_service(
    request: Request,
    settings: Settings = Depends(get_settings),
    container: Container = Depends(get_container),
) -> ModelAccessService:
    if settings.persistence_backend != "sqlite":
        raise ModelAccessError("MODEL_STORAGE_UNAVAILABLE", 503)
    identity = get_identity_service(settings)
    app_config = get_app_config()
    profile_id = str(app_config.analytics.get("source_profile") or "smoke")
    token = request.cookies.get(settings.auth_cookie_name)

    def current_actor(actor_id: str) -> AuthorizationContext:
        principal = identity.authenticate(token)
        if principal is None or principal.user_id != actor_id:
            raise ModelAccessError("network_permission_denied", 403)
        return identity.authorization.resolve(principal)

    kb_registry = getattr(container, "kb_registry", None)
    service = ModelAccessService(
        _store(
            settings.database_url,
            settings.model_access_encryption_key,
            settings.model_access_encryption_key_id,
        ),
        ModelAccessScope(settings.canonical_organization_id, profile_id),
        settings.model_access_destinations,
        signature_key=settings.model_access_encryption_key.get_secret_value(),
        current_actor=current_actor,
        probe=ModelAccessProbe(cloud_catalog_metadata=settings.flags.cloud_catalog_metadata_v1),
        environment_configuration=lambda: environment_model_configuration(settings, app_config),
        required_purposes=required_model_publication_purposes(settings, app_config),
        embedding_snapshot_readiness=getattr(container, "embedding_snapshot_readiness", None),
        embedding_target_authorizer=(
            RegistryKnowledgeBaseOperationsAuthorizer(kb_registry)
            if kb_registry is not None
            else None
        ),
    )
    request.state.model_access_service = service
    return service


@router.get("/providers", response_model=tuple[ProviderDescriptorV1, ...])
def providers(
    actor: AuthorizationContext = Depends(read_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    return PROVIDERS


@router.get("/availability", response_model=NetworkAvailabilityV1)
def availability(
    request: Request,
    session_id: str | None = Query(default=None, min_length=1, max_length=256),
    principal: IdentityPrincipal = Depends(require_authenticated),
    actor: AuthorizationContext = Depends(get_authorization_context),
    settings: Settings = Depends(get_settings),
    container: Container = Depends(get_container),
):
    from app.api.network_policy import network_control_service, network_runtime

    runtime = network_runtime(container, principal, actor)
    service = network_control_service(request, settings, container)
    return service.availability(actor, principal.session_id, runtime, session_id)


@router.get("/destinations", response_model=tuple[DestinationSummaryV1, ...])
def destinations(
    actor: AuthorizationContext = Depends(read_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    return tuple(
        DestinationSummaryV1.model_validate(item.model_dump(exclude={"allowed_ip_ranges"}))
        for item in service.destinations.values()
    )


@router.get("/environment", response_model=EnvironmentModelConfigurationV1)
def environment_configuration(
    actor: AuthorizationContext = Depends(read_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    return service.environment(actor)


@router.get("/draft", response_model=ModelAccessDraftV1)
def get_draft(
    actor: AuthorizationContext = Depends(read_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    return service.draft(actor)


@router.put("/draft", response_model=ModelAccessDraftV1)
def save_draft(
    payload: ModelAccessDraftWriteV1,
    request: Request,
    actor: AuthorizationContext = Depends(manage_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    return service.save(payload, actor, request.state.model_access_request_id)


@router.post("/connection-tests", response_model=ConnectionTestResultV1)
def test_connection(
    payload: ConnectionTestRequestV1,
    request: Request,
    actor: AuthorizationContext = Depends(manage_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    return service.test(payload, actor, request.state.model_access_request_id)


@router.get("/catalog", response_model=CatalogSnapshotV1)
def catalog(
    provider_key: str = Query(min_length=1, max_length=128),
    connection_id: str | None = Query(default=None, max_length=256),
    actor: AuthorizationContext = Depends(read_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    return service.catalog(provider_key, connection_id, actor)


@router.post("/catalog/refresh", response_model=CatalogSnapshotV1)
def refresh_catalog(
    payload: CatalogRefreshRequestV1,
    request: Request,
    actor: AuthorizationContext = Depends(manage_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    return service.refresh(payload, actor, request.state.model_access_request_id)


@router.post("/draft/validate", response_model=DraftValidationResultV1)
def validate_draft(
    payload: DraftValidationRequestV1,
    actor: AuthorizationContext = Depends(manage_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    return service.validate(payload.expected_revision, actor)


@router.post("/releases", response_model=ReleaseActivationResultV1)
def publish(
    payload: ReleaseRequestV1,
    request: Request,
    actor: AuthorizationContext = Depends(publish_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    return service.activate(payload, actor, request.state.model_access_request_id)


@router.post("/embedding-snapshots/freeze", response_model=FrozenEmbeddingSnapshotV1)
def freeze_embedding_snapshot(
    payload: EmbeddingSnapshotFreezeRequestV1,
    request: Request,
    actor: AuthorizationContext = Depends(publish_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    result = service.freeze_embedding_snapshot(
        expected_draft_revision=payload.expected_draft_revision,
        network_mode=payload.network_mode,
        change_reason=payload.change_reason,
        actor=actor,
        request_id=request.state.model_access_request_id,
    )
    return {"release": result.release, "binding": result.binding}


@router.post("/embedding-snapshots/activate", response_model=ReleaseActivationResultV1)
def activate_embedding_snapshot(
    payload: EmbeddingSnapshotActivationRequestV1,
    request: Request,
    actor: AuthorizationContext = Depends(publish_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    return service.activate_frozen_embedding_snapshot(
        snapshot_id=payload.snapshot_id,
        network_mode=payload.network_mode,
        targets=payload.targets,
        expected_activation_revision=payload.expected_activation_revision,
        change_reason=payload.change_reason,
        actor=actor,
        request_id=request.state.model_access_request_id,
    )


@router.post("/rollback", response_model=ReleaseActivationResultV1)
def rollback(
    payload: RollbackRequestV1,
    request: Request,
    actor: AuthorizationContext = Depends(publish_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    return service.activate(payload, actor, request.state.model_access_request_id, rollback=True)


@router.get("/state", response_model=ModelAccessStateV1)
def state(
    actor: AuthorizationContext = Depends(read_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    return service.store.get_state(service.scope)


@router.get("/releases", response_model=ReleasePageV1)
def releases(
    limit: int = Query(default=50, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=256),
    actor: AuthorizationContext = Depends(read_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    page = service.store.list_releases(service.scope, limit, cursor)
    return {**page, "items": [_public_snapshot(item, release=True) for item in page["items"]]}


@router.get("/releases/{release_id}", response_model=ModelAccessReleaseV1)
def release(
    release_id: str,
    actor: AuthorizationContext = Depends(read_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    result = service.store.get_release(service.scope, release_id)
    if result is None:
        raise ModelAccessError("MODEL_ACCESS_NOT_FOUND", 404)
    return _public_snapshot(result, release=True)


@router.post("/connections/{connection_id}/{operation}", response_model=ModelAccessStateV1)
def connection_state(
    connection_id: str,
    operation: str,
    payload: ConnectionStateRequestV1,
    request: Request,
    actor: AuthorizationContext = Depends(publish_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    return service.connection_state(
        connection_id,
        operation,
        payload,
        actor,
        request.state.model_access_request_id,
    )


def _logo_directory(service: ModelAccessService) -> Path:
    scope_id = hashlib.sha256(
        f"{service.scope.workspace_id}\0{service.scope.data_profile_id}".encode()
    ).hexdigest()
    return Path(__file__).resolve().parents[4] / "data" / "model-access-logos" / scope_id


@router.post("/logo-assets")
async def upload_logo(
    file: UploadFile,
    request: Request,
    actor: AuthorizationContext = Depends(manage_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    from PIL import Image, UnidentifiedImageError

    raw = await file.read(262145)
    if len(raw) > 262144:
        raise ModelAccessError("MODEL_REQUEST_TOO_LARGE", 413)
    try:
        with Image.open(io.BytesIO(raw)) as source:
            if source.format not in {"PNG", "JPEG", "WEBP"} or max(source.size) > 1024:
                raise ValueError()
            clean = Image.new("RGBA", source.size)
            clean.paste(source.convert("RGBA"))
            output = io.BytesIO()
            clean.save(output, format="PNG")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise ModelAccessError("MODEL_CONFIG_INVALID") from None
    directory = _logo_directory(service)
    identifier = uuid4().hex
    service.store.record_operation(
        service.scope,
        "logo_upload",
        identifier,
        "accepted",
        **service._audit_args(actor, request.state.model_access_request_id),
    )
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{identifier}.png").write_bytes(output.getvalue())
    return {"logo_asset_id": identifier}


@router.get("/logo-assets/{asset_id}")
def logo(
    asset_id: str,
    actor: AuthorizationContext = Depends(read_access),
    service: ModelAccessService = Depends(get_model_access_service),
):
    return _logo_response(service, asset_id)


@router.get("/chat-logo-assets/{asset_id}")
def chat_logo(
    asset_id: str,
    request: Request,
    principal: IdentityPrincipal = Depends(require_authenticated),
    actor: AuthorizationContext = Depends(get_authorization_context),
    settings: Settings = Depends(get_settings),
    container: Container = Depends(get_container),
):
    from app.api.network_policy import network_control_service, network_runtime

    runtime = network_runtime(container, principal, actor)
    service = network_control_service(request, settings, container)
    available = service.availability(actor, principal.session_id, runtime)
    if not any(
        option.logo_asset_id == asset_id
        for method in available.methods
        if method.available
        for option in method.answer_model_options
    ):
        raise ModelAccessError("MODEL_ACCESS_NOT_FOUND", 404)
    return _logo_response(request.state.model_access_service, asset_id)


def _logo_response(service: ModelAccessService, asset_id: str):
    if not re.fullmatch(r"[a-f0-9]{32}", asset_id):
        raise ModelAccessError("MODEL_ACCESS_NOT_FOUND", 404)
    path = _logo_directory(service) / f"{asset_id}.png"
    if not path.is_file():
        raise ModelAccessError("MODEL_ACCESS_NOT_FOUND", 404)
    return FileResponse(
        path,
        media_type="image/png",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
    )
