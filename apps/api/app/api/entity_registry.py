"""Administrator-only Entity Registry v1 HTTP boundary."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Annotated, Iterator

from fastapi import APIRouter, Depends, HTTPException, Path, status
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.api.auth import require_admin
from app.application.container import Container, get_container
from app.application.entity_registry_service import (
    EntityDraftChange,
    EntityRegistryConflict,
    EntityRegistryNotFound,
    EntityRegistryPublicationPreview,
    EntityRegistryPublishBlocked,
    EntityRegistryService,
)
from app.core.flags import require_flag
from app.domain.entity_registry.models import EntityDraft, EntityRegistrySnapshot
from app.domain.identity.models import IdentityPrincipal
from app.infrastructure.persistence.sqlite_entity_registry_store import (
    StoredEntityRegistryRelease,
    StoredEntityRegistryRuntimePointer,
)
from app.schemas.entity_registry import (
    ActivateEntityRegistryReleaseRequest,
    CreateEntityRequest,
    EntityDraftResponse,
    EntityRegistryOverviewResponse,
    EntityRegistryPublicationPreviewResponse,
    EntityRegistryReleaseResponse,
    EntityRegistryRuntimeStateResponse,
    EntityRegistryValidationResponse,
    PublishEntityRegistryRequest,
    PublishEntityRegistryResponse,
    UpdateEntityRequest,
)

router = APIRouter(
    prefix="/api/admin/entity-registry",
    tags=["entity-registry-admin"],
    dependencies=[
        Depends(require_flag("entity_registry_v1")),
        Depends(require_admin),
    ],
)


def _service(container: Container = Depends(get_container)) -> EntityRegistryService:
    service = getattr(container, "entity_registry_service", None)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "ENTITY_REGISTRY_UNAVAILABLE", "message": "实体字典服务不可用。"},
        )
    return service


@router.get("", response_model=EntityRegistryOverviewResponse)
def registry_overview(
    service: EntityRegistryService = Depends(_service),
) -> EntityRegistryOverviewResponse:
    with _translate_registry_errors():
        return EntityRegistryOverviewResponse(
            runtime_state=_runtime_state(service.runtime_state()),
            preview=_preview(service.preview_publication()),
        )


@router.get("/entities", response_model=list[EntityDraftResponse])
def list_entities(service: EntityRegistryService = Depends(_service)) -> list[EntityDraftResponse]:
    with _translate_registry_errors():
        return [_draft(item) for item in service.list_drafts()]


@router.post(
    "/entities",
    response_model=EntityDraftResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_entity(
    request: CreateEntityRequest,
    principal: IdentityPrincipal = Depends(require_admin),
    service: EntityRegistryService = Depends(_service),
) -> EntityDraftResponse:
    with _translate_registry_errors():
        created = service.create_draft(_create_change(request), actor_id=principal.user_id)
        return _draft(created)


@router.patch("/entities/{entity_id}", response_model=EntityDraftResponse)
def update_entity(
    entity_id: Annotated[str, Path(min_length=1, max_length=80)],
    request: UpdateEntityRequest,
    principal: IdentityPrincipal = Depends(require_admin),
    service: EntityRegistryService = Depends(_service),
) -> EntityDraftResponse:
    with _translate_registry_errors():
        updated = service.update_draft(
            _update_change(entity_id, request),
            expected_revision=request.revision,
            actor_id=principal.user_id,
        )
        return _draft(updated)


@router.post("/validate", response_model=EntityRegistryValidationResponse)
def validate_registry(
    service: EntityRegistryService = Depends(_service),
) -> EntityRegistryValidationResponse:
    with _translate_registry_errors():
        return EntityRegistryValidationResponse.model_validate(
            service.validate_current_drafts().model_dump(mode="json")
        )


@router.post(
    "/publish",
    response_model=PublishEntityRegistryResponse,
    status_code=status.HTTP_201_CREATED,
)
def publish_registry(
    request: PublishEntityRegistryRequest,
    principal: IdentityPrincipal = Depends(require_admin),
    service: EntityRegistryService = Depends(_service),
) -> PublishEntityRegistryResponse:
    with _translate_registry_errors():
        result = service.publish(
            expected_draft_revisions=request.expected_draft_revisions,
            expected_active_release_id=request.expected_active_release_id,
            idempotency_key=request.idempotency_key,
            actor_id=principal.user_id,
        )
        return PublishEntityRegistryResponse(
            release=_release(result.release),
            runtime_state=_required_runtime_state(result.runtime_pointer),
            idempotent_replay=result.idempotent_replay,
        )


@router.get("/releases", response_model=list[EntityRegistryReleaseResponse])
def list_releases(
    service: EntityRegistryService = Depends(_service),
) -> list[EntityRegistryReleaseResponse]:
    with _translate_registry_errors():
        return [_release(item) for item in service.list_releases()]


@router.post(
    "/releases/{release_id}/activate",
    response_model=EntityRegistryRuntimeStateResponse,
)
def activate_release(
    release_id: Annotated[str, Path(min_length=1, max_length=128)],
    request: ActivateEntityRegistryReleaseRequest,
    principal: IdentityPrincipal = Depends(require_admin),
    service: EntityRegistryService = Depends(_service),
) -> EntityRegistryRuntimeStateResponse:
    with _translate_registry_errors():
        pointer = service.activate_release(
            release_id=release_id,
            expected_active_release_id=request.expected_active_release_id,
            actor_id=principal.user_id,
            reason=request.reason,
        )
        return _required_runtime_state(pointer)


def _create_change(request: CreateEntityRequest) -> EntityDraftChange:
    return EntityDraftChange(
        entity_id=request.entity_id,
        canonical_name=request.canonical_name,
        entity_type=request.entity_type,
        aliases=request.aliases,
        source_bindings=request.source_bindings,
        enabled=request.enabled,
    )


def _update_change(entity_id: str, request: UpdateEntityRequest) -> EntityDraftChange:
    return EntityDraftChange(
        entity_id=entity_id,
        canonical_name=request.canonical_name,
        entity_type=request.entity_type,
        aliases=request.aliases,
        source_bindings=request.source_bindings,
        enabled=request.enabled,
    )


def _draft(value: EntityDraft) -> EntityDraftResponse:
    return EntityDraftResponse.model_validate(value.model_dump(mode="json"))


def _preview(value: EntityRegistryPublicationPreview) -> EntityRegistryPublicationPreviewResponse:
    return EntityRegistryPublicationPreviewResponse.model_validate(
        {
            "validation": value.validation.model_dump(mode="json"),
            "active_release_id": value.active_release_id,
            "active_release_version": value.active_release_version,
            "added_entity_ids": value.added_entity_ids,
            "changed_entity_ids": value.changed_entity_ids,
            "removed_entity_ids": value.removed_entity_ids,
        }
    )


def _release(value: StoredEntityRegistryRelease) -> EntityRegistryReleaseResponse:
    snapshot = EntityRegistrySnapshot.model_validate(value.snapshot_json)
    return EntityRegistryReleaseResponse(
        release_id=value.release_id,
        release_version=value.release_version,
        content_sha256=value.content_sha256,
        entity_content_version=value.entity_content_version,
        entities=tuple(_draft(item) for item in snapshot.entities),
        published_at=value.published_at,
        published_by=value.published_by,
        change_summary=value.change_summary,
    )


def _runtime_state(
    value: StoredEntityRegistryRuntimePointer | None,
) -> EntityRegistryRuntimeStateResponse | None:
    if value is None:
        return None
    return _required_runtime_state(value)


def _required_runtime_state(
    value: StoredEntityRegistryRuntimePointer,
) -> EntityRegistryRuntimeStateResponse:
    return EntityRegistryRuntimeStateResponse(
        active_release_id=value.active_release_id,
        active_release_version=value.active_release_version,
        entity_content_version=value.entity_content_version,
        updated_at=value.updated_at,
    )


@contextmanager
def _translate_registry_errors() -> Iterator[None]:
    try:
        yield
    except EntityRegistryPublishBlocked as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "ENTITY_REGISTRY_PUBLISH_BLOCKED",
                "message": "实体字典未通过确定性校验。",
                "validation": exc.validation.model_dump(mode="json"),
            },
        ) from None
    except EntityRegistryNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "ENTITY_REGISTRY_NOT_FOUND", "message": "实体或发布版本不存在。"},
        ) from None
    except EntityRegistryConflict:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ENTITY_REGISTRY_CONFLICT",
                "message": "实体字典状态已变化，请刷新后重试。",
            },
        ) from None
    except (ValidationError, ValueError):
        # At this point request DTOs have already been validated. Validation
        # errors therefore indicate corrupt persisted state, not client input.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "ENTITY_REGISTRY_UNAVAILABLE", "message": "实体字典状态不可用。"},
        ) from None
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "ENTITY_REGISTRY_UNAVAILABLE", "message": "实体字典持久化服务不可用。"},
        ) from None
