"""Personal attachment HTTP surface; separate from upload/job routes."""

from contextlib import contextmanager
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.api.auth import require_authenticated_or_api_key
from app.application.conversation.chat_attachment_catalog_service import (
    ChatAttachmentCatalogService,
    item_dto,
)
from app.application.bootstrap.container import Container, get_container
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.context.chat_attachment import ChatAttachmentNotFound
from app.domain.identity.models import IdentityPrincipal
from app.schemas.chat_attachment_catalog import (
    CatalogCapability,
    CatalogDeletion,
    CatalogItem,
    CatalogPage,
    CatalogQuery,
)

router = APIRouter(prefix="/api/chat/attachment-assets", tags=["attachment-assets"])
_enabled = [Depends(require_flag("chat_attachment_catalog"))]


def service(container: Container = Depends(get_container)) -> ChatAttachmentCatalogService:
    if container.chat_attachment_catalog is None or container.chat_attachment_store is None:
        raise HTTPException(503, "attachment catalog unavailable")
    return ChatAttachmentCatalogService(
        container.chat_attachment_catalog, container.chat_attachment_store
    )


@contextmanager
def errors():
    try:
        yield
    except ChatAttachmentNotFound as exc:
        raise HTTPException(404, "attachment not found") from exc
    except (ValueError, ValidationError) as exc:
        raise HTTPException(422, "invalid attachment catalog query") from exc
    except (OSError, SQLAlchemyError) as exc:
        raise HTTPException(503, "attachment storage temporarily unavailable") from exc


@router.get("/capability", response_model=CatalogCapability)
def capability(
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
    settings: Settings = Depends(get_settings),
) -> CatalogCapability:
    return CatalogCapability(enabled=settings.flags.chat_attachment_catalog)


@router.get("", response_model=CatalogPage, dependencies=_enabled)
def listing(
    q: str = Query("", max_length=200),
    session_id: str | None = Query(None, max_length=64),
    created_from: str | None = Query(None, max_length=64),
    created_to: str | None = Query(None, max_length=64),
    status: str | None = Query(None),
    cursor: str | None = Query(None, max_length=1024),
    limit: int = Query(20, ge=1, le=100),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
    catalog: ChatAttachmentCatalogService = Depends(service),
) -> CatalogPage:
    with errors():
        return catalog.listing(
            principal.user_id,
            CatalogQuery(
                q=q,
                session_id=session_id,
                created_from=created_from,
                created_to=created_to,
                status=status,
                cursor=cursor,
                limit=limit,
            ),
        )


@router.get("/{ref}", response_model=CatalogItem, dependencies=_enabled)
def detail(
    ref: str,
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
    catalog: ChatAttachmentCatalogService = Depends(service),
) -> CatalogItem:
    with errors():
        return item_dto(catalog.get(ref, principal.user_id))


@router.get("/{ref}/content", dependencies=_enabled)
def content(
    ref: str,
    disposition: Literal["inline", "download"] = "download",
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
    catalog: ChatAttachmentCatalogService = Depends(service),
) -> Response:
    with errors():
        record, data = catalog.content(ref, principal.user_id, preview=disposition == "inline")
        mime = record.content_type
        if mime.startswith("text/"):
            mime = "text/plain"
        inline_safe = mime in {"image/png", "image/jpeg", "application/pdf", "text/plain"}
        mode = "inline" if disposition == "inline" and inline_safe else "attachment"
        return Response(
            data,
            media_type=mime,
            headers={
                "Content-Disposition": f"{mode}; filename*=UTF-8''{quote(record.file_name, safe='')}",
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "sandbox",
            },
        )


@router.delete("/{ref}", dependencies=_enabled, response_model=None)
def remove(
    ref: str,
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
    catalog: ChatAttachmentCatalogService = Depends(service),
) -> Response:
    with errors():
        if catalog.delete(ref, principal.user_id):
            return Response(status_code=204)
        return Response(
            CatalogDeletion().model_dump_json(), status_code=202, media_type="application/json"
        )
