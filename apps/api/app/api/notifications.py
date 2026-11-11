"""Authenticated global notifications and administrator-published announcements."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.exc import SQLAlchemyError

from app.api.auth import (
    get_authorization_context,
    require_session_capability,
    require_trusted_origin,
)
from app.application.bootstrap.container import get_container
from app.application.observability.notification_center import NotificationCenter
from app.core.config import get_settings
from app.infrastructure.persistence.notification_store import NotificationStore
from app.schemas.notifications import (
    AnnouncementDetail,
    AnnouncementWrite,
    NotificationList,
    ReadNotifications,
)

router = APIRouter(prefix="/api/notifications", tags=["notifications"])
require_publisher = require_session_capability("system.platform.manage")


def center(container=Depends(get_container)) -> NotificationCenter:
    sessions = getattr(container, "state_sessions", None)
    if sessions is None:
        raise HTTPException(503, "notification_storage_unavailable")
    return NotificationCenter(
        NotificationStore(sessions),
        reports=getattr(container, "report_in_app_delivery_service", None),
        report_control=getattr(container, "report_schedule_store", None),
    )


def enabled(settings=Depends(get_settings)):
    if not settings.flags.notification_center_v1:
        raise HTTPException(404, "notification_center_disabled")


def private(response: Response):
    response.headers.update({"Cache-Control": "no-store", "Vary": "Cookie"})


@router.get("/capability")
def capability(
    response: Response, actor=Depends(get_authorization_context), settings=Depends(get_settings)
):
    private(response)
    return {"enabled": settings.flags.notification_center_v1}


@router.get("", response_model=NotificationList, dependencies=[Depends(enabled)])
def listing(response: Response, actor=Depends(get_authorization_context), service=Depends(center)):
    private(response)
    try:
        return service.list(actor)
    except (SQLAlchemyError, OSError):
        raise HTTPException(503, "notifications_unavailable") from None


@router.post("/read", status_code=204, dependencies=[Depends(enabled)])
def read(
    payload: ReadNotifications,
    request: Request,
    response: Response,
    actor=Depends(get_authorization_context),
    service=Depends(center),
    settings=Depends(get_settings),
):
    require_trusted_origin(request, settings)
    private(response)
    try:
        service.mark_read(actor, payload.ids)
    except KeyError:
        raise HTTPException(404, "notification_not_found") from None
    except (SQLAlchemyError, OSError):
        raise HTTPException(503, "notifications_unavailable") from None


@router.get(
    "/announcements/{identifier}",
    response_model=AnnouncementDetail,
    dependencies=[Depends(enabled)],
)
def announcement(
    identifier: str,
    response: Response,
    actor=Depends(get_authorization_context),
    service=Depends(center),
):
    private(response)
    try:
        return service.store.announcement(identifier)
    except KeyError:
        raise HTTPException(404, "announcement_not_found") from None


@router.post("/announcements", response_model=AnnouncementDetail, dependencies=[Depends(enabled)])
def publish(
    payload: AnnouncementWrite,
    request: Request,
    response: Response,
    actor=Depends(require_publisher),
    service=Depends(center),
    settings=Depends(get_settings),
):
    require_trusted_origin(request, settings)
    private(response)
    try:
        return service.store.publish(payload, actor)
    except ValueError:
        raise HTTPException(409, "announcement_submission_conflict") from None
    except (SQLAlchemyError, OSError):
        raise HTTPException(503, "announcement_publish_unavailable") from None


@router.post(
    "/announcements/{identifier}/withdraw", status_code=204, dependencies=[Depends(enabled)]
)
def withdraw(
    identifier: str,
    request: Request,
    response: Response,
    actor=Depends(require_publisher),
    service=Depends(center),
    settings=Depends(get_settings),
):
    require_trusted_origin(request, settings)
    private(response)
    try:
        service.store.withdraw(identifier, actor)
    except KeyError:
        raise HTTPException(404, "announcement_not_found") from None
    except (SQLAlchemyError, OSError):
        raise HTTPException(503, "announcement_withdraw_unavailable") from None
