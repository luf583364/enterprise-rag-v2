"""Interactive administration of explicit, versioned source egress grants."""

from dataclasses import dataclass
from collections.abc import Callable
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import Field
from sqlalchemy.exc import SQLAlchemyError

from app.api.auth import require_authenticated, require_session_capability
from app.api.knowledge_bases import get_readable_knowledge_base_service
from app.api.model_access import get_model_access_service
from app.api.network_policy import network_runtime
from app.application.bootstrap.container import Container, get_container
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.model_access.model_access_runtime import (
    ModelAccessRuntime,
    PublishedModelSnapshot,
    PurposeModelUnavailable,
)
from app.application.model_access.model_access_service import ModelAccessError
from app.application.access.network_policy_service import NetworkPolicyError
from app.application.access.network_source_service import NetworkSourceService
from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolutionError,
)
from app.application.knowledge_base.readable_knowledge_base_service import (
    ReadableKnowledgeBaseForbidden,
    ReadableKnowledgeBaseService,
    ReadableKnowledgeBaseUnavailable,
)
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.context.chat_attachment import ChatAttachmentNotFound
from app.domain.context.session_store import SessionNotFound
from app.domain.identity.models import IdentityPrincipal
from app.domain.model_access.contracts import ModelAccessDTO, ObjectId
from app.domain.network_policy.contracts import (
    ORIGINAL_ATTACHMENT_SOURCE_PREFIX,
    EgressGrantCreateV1,
    EgressCallV1,
    EgressGrantStatusWriteV1,
    EgressGrantV1,
    ScopedEgressGrantV1,
    SourceVersionRefV1,
)
from app.domain.network_policy.targets import DestinationDenied
from app.domain.network_policy.grant_selection import (
    EgressRecipientChoicesV1,
    EgressSourceChoicePageV1,
    EgressSourceVersionV1,
)
from app.infrastructure.persistence.sqlite_network_policy_store import (
    NetworkPolicyScope,
    NetworkPolicyStoreError,
    SQLiteNetworkPolicyStore,
)


class EgressGrantPageV1(ModelAccessDTO):
    items: tuple[EgressGrantV1, ...] = Field(max_length=100)
    next_cursor: ObjectId | None = None


@dataclass(frozen=True)
class NetworkGrantAdministration:
    service: NetworkSourceService
    scope: NetworkPolicyScope
    actor_id: str


def _error(request: Request, code: str, status: int) -> HTTPException:
    return HTTPException(
        status,
        detail={
            "code": code,
            "request_id": request.state.network_grant_request_id,
        },
    )


class NetworkGrantRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def safe_handler(request: Request):
            request.state.network_grant_request_id = uuid4().hex
            outcome = "failed"
            try:
                if request.method in {"POST", "PATCH"}:
                    body = bytearray()
                    async for chunk in request.stream():
                        body.extend(chunk)
                        if len(body) > 16384:
                            raise NetworkPolicyError("network_request_invalid", 413)
                    request._body = bytes(body)
                response = await handler(request)
                outcome = "completed"
                return response
            except NetworkPolicyError as exc:
                outcome = exc.code
                raise _error(request, exc.code, exc.status) from None
            except ModelAccessError as exc:
                raise _error(request, exc.code, exc.status) from None
            except NetworkPolicyStoreError as exc:
                outcome = exc.code
                status = 404 if exc.code == "egress_grant_not_found" else 409
                raise _error(request, exc.code, status) from None
            except (
                ReadableKnowledgeBaseForbidden,
                ChatAttachmentNotFound,
                SessionNotFound,
                TemporaryAttachmentScopeResolutionError,
            ):
                raise _error(request, "source_not_readable", 403) from None
            except (ReadableKnowledgeBaseUnavailable, PurposeModelUnavailable):
                raise _error(request, "network_policy_unavailable", 503) from None
            except DestinationDenied:
                raise _error(request, "destination_revision_changed", 409) from None
            except (RequestValidationError, ValueError):
                raise _error(request, "network_request_invalid", 422) from None
            except SQLAlchemyError:
                raise _error(request, "network_policy_unavailable", 503) from None
            finally:
                context = getattr(request.state, "network_grant_administration", None)
                if context is not None and (request.method == "GET" or outcome != "completed"):
                    try:
                        context.service.store.record_operation(
                            context.scope,
                            self.name,
                            "request",
                            outcome,
                            actor_id=context.actor_id,
                            request_id=request.state.network_grant_request_id,
                            trace_id=request.state.network_grant_request_id,
                        )
                    except (SQLAlchemyError, NetworkPolicyStoreError):
                        raise _error(request, "required_audit_unavailable", 503) from None

        return safe_handler


router = APIRouter(
    prefix="/api/admin/network-policy/egress-grants",
    tags=["network-policy"],
    route_class=NetworkGrantRoute,
    dependencies=[Depends(require_flag("network_modes_v1"))],
)
manage_grants = require_session_capability("network.egress_grant.manage")


def get_network_grant_administration(
    request: Request,
    actor: AuthorizationContext = Depends(manage_grants),
    principal: IdentityPrincipal = Depends(require_authenticated),
    settings: Settings = Depends(get_settings),
    container: Container = Depends(get_container),
    readable: ReadableKnowledgeBaseService = Depends(get_readable_knowledge_base_service),
) -> NetworkGrantAdministration:
    if container.state_sessions is None or container.knowledge_base_version_store is None:
        raise NetworkPolicyError("network_policy_unavailable", 503)
    runtime = network_runtime(container, principal, actor)
    model_admin = get_model_access_service(request, settings, container)
    models = ModelAccessRuntime(
        model_admin.store, model_admin.scope, tuple(model_admin.destinations.values())
    )
    service = build_network_source_service(
        container,
        settings,
        models,
        model_admin.current_actor,
        # An administration request has no execution ScopeGrant or model-input authority.
        original_scope_contains=lambda *_: False,
        readable=readable,
    )
    context = NetworkGrantAdministration(
        service,
        NetworkPolicyScope(settings.canonical_organization_id, runtime.data_profile_version),
        actor.actor_id,
    )
    request.state.network_grant_administration = context
    return context


def build_network_source_service(
    container: Container,
    settings: Settings,
    models: ModelAccessRuntime,
    current_actor: Callable[[str], AuthorizationContext],
    *,
    original_scope_contains: Callable[[EgressCallV1, SourceVersionRefV1, str | None], bool],
    snapshot: PublishedModelSnapshot | None = None,
    readable: ReadableKnowledgeBaseService | None = None,
) -> NetworkSourceService:
    """Share existing resource guards between administration and request composition."""
    if container.state_sessions is None or container.knowledge_base_version_store is None:
        raise NetworkPolicyError("network_policy_unavailable", 503)
    if readable is None:
        readable = get_readable_knowledge_base_service(settings)

    def readable_ids(current):
        return tuple(item.kb_id for item in readable.list_accessible(actor=current).knowledge_bases)

    def document_readable(current, kb_id, document_id):
        return kb_id in readable_ids(current) and container.document_available(kb_id, document_id)

    def kb_display_name(current, kb_id):
        return next(
            (
                item.name
                for item in readable.list_accessible(actor=current).knowledge_bases
                if item.kb_id == kb_id
            ),
            kb_id,
        )

    def attachment_session_id(actor_id, source_id):
        original = source_id.startswith(ORIGINAL_ATTACHMENT_SOURCE_PREFIX)
        attachment_ref = source_id.removeprefix(ORIGINAL_ATTACHMENT_SOURCE_PREFIX)
        store = container.chat_attachment_store
        catalog = getattr(store, "catalog", None)
        if catalog is None:
            raise NetworkPolicyError("source_not_readable")
        try:
            entry = catalog.get(attachment_ref, actor_id)
        except ChatAttachmentNotFound:
            raise NetworkPolicyError("source_not_readable") from None
        if (
            entry is None
            or entry.state not in (("uploaded", "ready") if original else ("ready",))
            or entry.record.actor_id != actor_id
            or entry.record.attachment_ref != attachment_ref
        ):
            raise NetworkPolicyError("source_not_readable")
        catalog.require_session(actor_id, entry.record.session_id)
        return entry.record.session_id

    def read_attachment_original(attachment_ref, actor_id, session_id):
        reader = getattr(container.chat_attachment_store, "read_owned_uploaded_original", None)
        if not callable(reader):
            raise NetworkPolicyError("source_not_readable")
        return reader(attachment_ref, actor_id=actor_id, session_id=session_id)

    def destinations():
        if not settings.flags.model_access_v1:
            raise NetworkPolicyError("network_policy_unavailable", 503)
        publication = snapshot or models.freeze()
        method = "web_search" if publication.release.search_service else "cloud"
        bindings = publication.policy_bindings(method, include_document_topics=True)
        connections = {item.connection_id: item for item in publication.release.connections}
        for binding in bindings:
            models.destination(connections[binding.connection_id])
        return bindings

    def recipients():
        if not settings.flags.model_access_v1:
            raise NetworkPolicyError("network_policy_unavailable", 503)
        publication = snapshot or models.freeze()
        items = ()
        if publication.release.search_service or any(
            item.network_mode == "connected" for item in publication.release.purpose_bindings
        ):
            method = "web_search" if publication.release.search_service else "cloud"
            items, _ = models.recipients(publication, method)
        return EgressRecipientChoicesV1(
            model_access_release_id=publication.release.release_id,
            items=items,
        )

    return NetworkSourceService(
        SQLiteNetworkPolicyStore(container.state_sessions),
        container.knowledge_base_version_store,
        container.temporary_attachment_scope_resolver,
        current_actor=current_actor,
        readable_kb_ids=readable_ids,
        document_readable=document_readable,
        original_scope_contains=original_scope_contains,
        current_destination_bindings=destinations,
        attachment_session_id=attachment_session_id,
        read_attachment_original=read_attachment_original,
        attachment_catalog=getattr(container.chat_attachment_store, "catalog", None),
        kb_display_name=kb_display_name,
        current_recipients=recipients,
    )


def _public(grant: ScopedEgressGrantV1) -> EgressGrantV1:
    return EgressGrantV1.model_validate(
        {key: getattr(grant, key) for key in EgressGrantV1.model_fields}
    )


def _meta(request: Request, context: NetworkGrantAdministration) -> dict:
    return {
        "actor_id": context.actor_id,
        "request_id": request.state.network_grant_request_id,
        "trace_id": request.state.network_grant_request_id,
    }


@router.get("/sources", response_model=EgressSourceChoicePageV1)
def source_choices(
    source_kind: Literal["document", "attachment"],
    kb_id: ObjectId | None = None,
    status: Literal["uploaded", "ready"] | None = None,
    session_id: ObjectId | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    cursor: ObjectId | None = None,
    context: NetworkGrantAdministration = Depends(get_network_grant_administration),
):
    return context.service.source_choices(
        actor_id=context.actor_id,
        source_kind=source_kind,
        kb_id=kb_id,
        status=status,
        session_id=session_id,
        limit=limit,
        cursor=cursor,
    )


@router.get("/source", response_model=EgressSourceVersionV1)
def resolve_source(
    source_kind: Literal["document", "attachment"],
    source_id: ObjectId,
    context: NetworkGrantAdministration = Depends(get_network_grant_administration),
):
    return EgressSourceVersionV1(
        source=context.service.resolve_grant_source(
            actor_id=context.actor_id,
            source_kind=source_kind,
            source_id=source_id,
        )
    )


@router.get("/recipients", response_model=EgressRecipientChoicesV1)
def recipient_choices(
    context: NetworkGrantAdministration = Depends(get_network_grant_administration),
):
    return context.service.recipient_choices(actor_id=context.actor_id)


@router.get("", response_model=EgressGrantPageV1)
def list_grants(
    context: NetworkGrantAdministration = Depends(get_network_grant_administration),
    source_kind: Literal["document", "attachment"] | None = None,
    source_id: ObjectId | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    cursor: ObjectId | None = None,
):
    page = context.service.list_grants(
        context.scope,
        actor_id=context.actor_id,
        source_kind=source_kind,
        source_id=source_id,
        limit=limit,
        cursor=cursor,
    )
    return EgressGrantPageV1(
        items=tuple(_public(item) for item in page["items"]), next_cursor=page["next_cursor"]
    )


@router.post("", response_model=EgressGrantV1, status_code=201)
def create_grant(
    request: Request,
    payload: EgressGrantCreateV1,
    context: NetworkGrantAdministration = Depends(get_network_grant_administration),
):
    return _public(context.service.create_grant(context.scope, payload, **_meta(request, context)))


@router.patch("/{grant_id}", response_model=EgressGrantV1)
def set_grant_status(
    request: Request,
    grant_id: ObjectId,
    payload: EgressGrantStatusWriteV1,
    context: NetworkGrantAdministration = Depends(get_network_grant_administration),
):
    return _public(
        context.service.set_grant_status(
            context.scope, grant_id, payload, **_meta(request, context)
        )
    )
