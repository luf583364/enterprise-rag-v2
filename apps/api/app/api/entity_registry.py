"""Administrator-only Entity Registry v1 HTTP boundary."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Annotated, Iterator

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.api.auth import enforce_capability, require_admin, require_session_capability
from app.application.bootstrap.container import Container, get_container
from app.application.data_services.entity_registry_service import (
    EntityDraftChange,
    EntityRegistryConflict,
    EntityRegistryNotFound,
    EntityRegistryPublicationPreview,
    EntityRegistryPublishBlocked,
    EntityRegistryService,
)
from app.core.flags import require_flag
from app.domain.entity_registry.models import EntityDraft, EntityRegistrySnapshot
from app.domain.entity_registry.associations import AssociationDraft
from app.domain.identity.models import IdentityPrincipal
from app.infrastructure.persistence.sqlite_entity_registry_store import (
    StoredEntityRegistryRelease,
    StoredEntityRegistryRuntimePointer,
)
from app.schemas.entity_registry import (
    ActivateEntityRegistryReleaseRequest,
    CreateEntityRequest,
    EntityDraftResponse,
    EntityRegistryBindingOptionResponse,
    EntityRegistryBindingSourceResponse,
    EntityRegistryOverviewResponse,
    EntityRegistryPublicationPreviewResponse,
    EntityRegistryReleaseResponse,
    EntityRegistryRuntimeStateResponse,
    EntityRegistryValidationResponse,
    PublishEntityRegistryRequest,
    PublishEntityRegistryResponse,
    UpdateEntityRequest,
    SaveAssociationRequest,
)
from app.domain.entity_registry.associations import AssociationDefinition
from app.schemas.associations import (
    AssociationCatalogResponse,
    AssociationValidationResponse,
    DocumentAssociationRequest,
)
from app.application.data_services.document_associations import AssociationDocumentPreview
from app.application.access.effective_capability_service import AuthorizationContext
from app.api.knowledge_base_releases import _invoke as invoke_knowledge_operation

router = APIRouter(
    prefix="/api/admin/entity-registry",
    tags=["entity-registry-admin"],
    dependencies=[
        Depends(require_flag("entity_registry_v1")),
        Depends(require_admin),
    ],
)
association_actor = require_session_capability("system.platform.manage")
document_actor = require_session_capability("knowledge.kb.manage")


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


@router.get(
    "/associations",
    response_model=list[AssociationDraft],
    dependencies=[Depends(require_flag("entity_associations_v1"))],
)
def list_associations(service: EntityRegistryService = Depends(_service)):
    with _translate_registry_errors():
        return service.list_associations()


def _associations(container: Container = Depends(get_container)):
    runtime = getattr(container, "association_runtime", None)
    if runtime is None:
        raise HTTPException(503, "ASSOCIATION_RUNTIME_UNAVAILABLE")
    return runtime


def _documents(container: Container = Depends(get_container)):
    service = getattr(container, "document_association_service", None)
    if service is None:
        raise HTTPException(503, "ASSOCIATION_DOCUMENT_SERVICE_UNAVAILABLE")
    return service


@router.get(
    "/association-documents/{kb_id}/{document_id}",
    response_model=AssociationDocumentPreview,
    dependencies=[Depends(require_flag("entity_associations_v1")), Depends(association_actor)],
)
def preview_association_document(
    kb_id: str,
    document_id: str,
    actor: AuthorizationContext = Depends(document_actor),
    documents=Depends(_documents),
):
    with _translate_registry_errors():
        return invoke_knowledge_operation(
            lambda: documents.preview(kb_id, document_id, actor=actor)
        )


@router.post(
    "/association-documents",
    response_model=AssociationDefinition,
    dependencies=[Depends(require_flag("entity_associations_v1")), Depends(association_actor)],
)
def prepare_document_association(
    request: DocumentAssociationRequest,
    actor: AuthorizationContext = Depends(document_actor),
    documents=Depends(_documents),
):
    with _translate_registry_errors():
        scope = request.scope
        invoke_knowledge_operation(
            lambda: documents.preview(scope.kb_id, scope.document_id, actor=actor)
        )
        definition = documents.draft(scope, basis=request.basis)
        errors = documents.validate(definition)
        if errors:
            raise HTTPException(422, {"code": "ASSOCIATION_DOCUMENT_INVALID", "reasons": errors})
        return definition


@router.get(
    "/association-catalog",
    response_model=AssociationCatalogResponse,
    dependencies=[Depends(require_flag("entity_associations_v1")), Depends(association_actor)],
)
def association_catalog(runtime=Depends(_associations)):
    with _translate_registry_errors():
        return runtime.catalog()


@router.post(
    "/associations/discover",
    response_model=tuple[AssociationDefinition, ...],
    dependencies=[Depends(require_flag("entity_associations_v1")), Depends(association_actor)],
)
def discover_associations(runtime=Depends(_associations)):
    with _translate_registry_errors():
        return runtime.discover()


@router.post(
    "/associations/validate",
    response_model=AssociationValidationResponse,
    dependencies=[Depends(require_flag("entity_associations_v1")), Depends(association_actor)],
)
def validate_association(
    request: AssociationDefinition,
    runtime=Depends(_associations),
    actor: AuthorizationContext = Depends(association_actor),
    container: Container = Depends(get_container),
):
    with _translate_registry_errors():
        _authorize_document_scopes((request,), actor, container)
        errors = runtime.validate(request)
        return AssociationValidationResponse(valid=not errors, reason_codes=errors)


@router.put(
    "/associations/{association_id}",
    response_model=AssociationDraft,
    dependencies=[Depends(require_flag("entity_associations_v1"))],
)
def save_association(
    association_id: Annotated[str, Path(min_length=1, max_length=80)],
    request: SaveAssociationRequest,
    principal: IdentityPrincipal = Depends(require_admin),
    service: EntityRegistryService = Depends(_service),
    actor: AuthorizationContext = Depends(association_actor),
    container: Container = Depends(get_container),
):
    if association_id != request.definition.association_id:
        raise HTTPException(422, "ASSOCIATION_ID_MISMATCH")
    with _translate_registry_errors():
        scope = request.definition.document_scope
        if scope is not None:
            _authorize_document_scopes((request.definition,), actor, container)
        return service.save_association(
            request.definition,
            expected_revision=request.expected_revision,
            actor_id=principal.user_id,
        )


@router.get("/binding-options", response_model=list[EntityRegistryBindingOptionResponse])
def list_binding_options(
    service: EntityRegistryService = Depends(_service),
) -> list[EntityRegistryBindingOptionResponse]:
    """Return only owner-approved logical source/field choices.

    This is a selection aid, not schema discovery: it never reads a business
    database and never returns physical table, column, SQL, or credential data.
    """

    with _translate_registry_errors():
        return [
            EntityRegistryBindingOptionResponse(
                source_id=item.source_id,
                logical_field_ref=item.logical_field_ref,
                display_name=item.display_name,
            )
            for item in service.approved_binding_fields()
        ]


@router.get("/binding-sources", response_model=list[EntityRegistryBindingSourceResponse])
def list_binding_sources(
    service: EntityRegistryService = Depends(_service),
) -> list[EntityRegistryBindingSourceResponse]:
    """Return the current enabled source catalogue for entity administration.

    An entry can be visible but non-bindable: knowledge sources participate in
    retrieval, whereas structured entity bindings require an independently
    reviewed logical field.  No source may be selected merely because it is
    displayed here.
    """

    with _translate_registry_errors():
        return [
            EntityRegistryBindingSourceResponse(
                source_id=item.source_id,
                display_name=item.display_name,
                source_type=item.source_type,
                binding_enabled=item.binding_enabled,
            )
            for item in service.binding_sources()
        ]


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
    http_request: Request,
    principal: IdentityPrincipal = Depends(require_admin),
    service: EntityRegistryService = Depends(_service),
    container: Container = Depends(get_container),
) -> PublishEntityRegistryResponse:
    with _translate_registry_errors():
        _authorize_association_publication(
            tuple(item.definition for item in service.list_associations()), http_request, container
        )
        result = service.publish(
            expected_draft_revisions=request.expected_draft_revisions,
            expected_association_revisions=request.expected_association_revisions,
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
    http_request: Request,
    principal: IdentityPrincipal = Depends(require_admin),
    service: EntityRegistryService = Depends(_service),
    container: Container = Depends(get_container),
) -> EntityRegistryRuntimeStateResponse:
    with _translate_registry_errors():
        release = service.get_release(release_id)
        if release is None:
            raise EntityRegistryNotFound("entity registry release does not exist")
        snapshot = EntityRegistrySnapshot.model_validate(release.snapshot_json)
        _authorize_association_publication(
            tuple(item.definition for item in snapshot.associations), http_request, container
        )
        pointer = service.activate_release(
            release_id=release_id,
            expected_active_release_id=request.expected_active_release_id,
            actor_id=principal.user_id,
            reason=request.reason,
        )
        return _required_runtime_state(pointer)


def _authorize_document_scopes(definitions, actor, container):
    kb_ids = {
        item.document_scope.kb_id
        for item in definitions
        if item.document_scope is not None and item.state != "disabled"
    }
    if kb_ids:
        enforce_capability(actor, "knowledge.kb.manage")
        documents = _documents(container)
        for kb_id in sorted(kb_ids):
            invoke_knowledge_operation(
                lambda: documents.operations.get_document_catalog(
                    kb_id, actor_id=actor.actor_id, role=actor
                )
            )


def _authorize_association_publication(definitions, request, container):
    if not definitions:
        return
    # require_admin populated this from server identity; deployment keys cannot publish associations.
    actor = getattr(request.state, "authorization_context", None)
    if not isinstance(actor, AuthorizationContext) or actor.credential_kind != "auth_session":
        raise HTTPException(403, "ASSOCIATION_SESSION_REQUIRED")
    enforce_capability(actor, "system.platform.manage")
    _authorize_document_scopes(definitions, actor, container)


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
            "changed_association_ids": value.changed_association_ids,
            "association_revisions": value.association_revisions,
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
        associations=snapshot.associations,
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
