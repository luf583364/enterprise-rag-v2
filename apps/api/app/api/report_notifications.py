"""Authenticated in-app report notification endpoints."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse

from app.api.auth import require_session_capability
from app.application.bootstrap.container import Container, get_container
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.report_access_policy import ReportAccessDenied
from app.application.access.report_artifact_scope_authorizer import ReportArtifactScopeDenied
from app.application.delivery.report_in_app_delivery import ReportInAppDeliveryService
from app.schemas.report_notifications import (
    ReportNotificationListV1,
    ReportNotificationOpenV1,
)

router = APIRouter(prefix="/api/report-notifications", tags=["report-notifications"])
require_report_notification_read = require_session_capability("report.read")
REPORT_NOTIFICATION_CSP = (
    "default-src 'none'; img-src data:; style-src 'unsafe-inline'; font-src 'none'; "
    "script-src 'none'; connect-src 'none'; frame-ancestors 'self'; base-uri 'none'; "
    "form-action 'none'"
)


def get_report_notification_service(
    container: Container = Depends(get_container),
) -> ReportInAppDeliveryService:
    service = getattr(container, "report_in_app_delivery_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="report notification service unavailable")
    return service


@router.get("", response_model=ReportNotificationListV1)
def list_report_notifications(
    actor: AuthorizationContext = Depends(require_report_notification_read),
    service: ReportInAppDeliveryService = Depends(get_report_notification_service),
) -> ReportNotificationListV1:
    return service.list_notifications(actor=actor)


@router.post("/{delivery_record_id}/open", response_model=ReportNotificationOpenV1)
def open_report_notification(
    delivery_record_id: str,
    actor: AuthorizationContext = Depends(require_report_notification_read),
    service: ReportInAppDeliveryService = Depends(get_report_notification_service),
) -> ReportNotificationOpenV1:
    try:
        return service.open_notification(
            delivery_record_id=delivery_record_id,
            actor=actor,
            opened_at=datetime.now(UTC),
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="report notification not found") from exc
    except (ReportAccessDenied, ReportArtifactScopeDenied) as exc:
        raise HTTPException(status_code=403, detail="report notification access denied") from exc


@router.get("/{delivery_record_id}/content", response_class=HTMLResponse)
def open_report_notification_content(
    delivery_record_id: str,
    actor: AuthorizationContext = Depends(require_report_notification_read),
    service: ReportInAppDeliveryService = Depends(get_report_notification_service),
) -> HTMLResponse:
    try:
        _opened, content = service.open_notification_content(
            delivery_record_id=delivery_record_id,
            actor=actor,
            opened_at=datetime.now(UTC),
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="report notification not found") from exc
    except (ReportAccessDenied, ReportArtifactScopeDenied) as exc:
        raise HTTPException(status_code=403, detail="report notification access denied") from exc
    return HTMLResponse(
        content=content,
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": REPORT_NOTIFICATION_CSP,
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        },
    )


__all__ = [
    "get_report_notification_service",
    "require_report_notification_read",
    "router",
]
