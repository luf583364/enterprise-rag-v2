"""Record HTTP authorization denials at the boundary that sees dependency failures."""

import logging
import time
from uuid import uuid4

import anyio
from fastapi import Request
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.application.observability.outbox_worker import drain
from app.domain.observability.models import AuditRecord
from app.domain.observability.sink import require_audit_sink

logger = logging.getLogger(__name__)


def mark_authorization_denied(request: Request, reason: str) -> None:
    request.state.authorization_denial_reason = reason


def _record_denial(record: AuditRecord, sink, outbox) -> None:
    if outbox is None:
        require_audit_sink(sink)
        sink.record_audit(record)
        return
    outbox.enqueue("audit", record.model_dump(mode="json"))
    try:
        drain(outbox, sink, batch=10)
    except Exception:
        logger.warning(
            "HTTP denial audit delivery deferred", extra={"request_id": record.request_id}
        )


def stream_authorization_audit(request: Request | None, container, actor_id: str | None):
    """Carry the HTTP observation ID past response headers so late denials can be audited."""
    request_id = getattr(getattr(request, "state", None), "authorization_audit_request_id", None)
    if request_id is None:
        return {}
    started = time.monotonic()
    route = getattr(request.scope.get("route"), "path", request.url.path)

    def record_denial():
        try:
            record = AuditRecord(
                request_id=request_id,
                actor_id=actor_id,
                release_id=container.release_id,
                db_slot="http_authorization",
                query_id=f"{request.method} {route}",
                query_type="http_authorization",
                outcome="denied",
                reason="agent_scope_changed",
                latency_ms=int((time.monotonic() - started) * 1000),
            )
            _record_denial(record, container.observability_sink, getattr(container, "outbox", None))
        except Exception:
            logger.error(
                "HTTP stream authorization audit unavailable", extra={"request_id": request_id}
            )

    return {"request_id": request_id, "record_denial": record_denial}


class AuthorizationAuditMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        state = scope.setdefault("state", {})
        state["authorization_audit_request_id"] = uuid4().hex
        started = time.monotonic()

        suppressed = False

        async def audit_response(message: Message) -> None:
            nonlocal suppressed
            if suppressed:
                return
            if message["type"] == "http.response.start":
                status = message["status"]
                route = state.get("authorization_audit_route") or getattr(
                    scope.get("route"), "path", ""
                )
                app_state = scope["app"].state
                sink = getattr(app_state, "authorization_audit_sink", None)
                reason = state.get("authorization_denial_reason")
                is_denial = reason or status in {401, 403} or (status == 404 and route)
                mcp_read = state.get("mcp_readonly_authenticated") and 200 <= status < 300
                if (
                    sink is not None
                    and scope["path"].startswith("/api/")
                    and (is_denial or mcp_read)
                ):
                    request_id = state["authorization_audit_request_id"]
                    audit = AuditRecord(
                        request_id=request_id,
                        actor_id=state.get("authorization_audit_actor_id"),
                        db_slot="http_authorization",
                        query_id=f"{scope['method']} {route or 'api'}",
                        query_type="http_authorization",
                        outcome="ok" if mcp_read else "denied",
                        reason=reason
                        or {
                            401: "authentication_required",
                            403: "forbidden",
                            404: "resource_not_found_or_denied",
                        }.get(status, "mcp_catalog_read"),
                        latency_ms=int((time.monotonic() - started) * 1000),
                    )
                    try:
                        if status >= 400:
                            outbox = getattr(app_state, "authorization_audit_outbox", None)
                            await anyio.to_thread.run_sync(_record_denial, audit, sink, outbox)
                        else:
                            await anyio.to_thread.run_sync(sink.record_audit, audit)
                    except Exception:
                        logger.error(
                            "HTTP authorization audit unavailable", extra={"request_id": request_id}
                        )
                        if status < 400:
                            suppressed = True
                            body = b'{"detail":"authorization audit unavailable"}'
                            headers = MutableHeaders(scope=message)
                            headers["X-Request-ID"] = request_id
                            headers["Content-Type"] = "application/json"
                            headers["Content-Length"] = str(len(body))
                            message["status"] = 503
                            await send(message)
                            await send({"type": "http.response.body", "body": body})
                            return
                    MutableHeaders(scope=message)["X-Request-ID"] = request_id
            return await send(message)

        return await self.app(scope, receive, audit_response)
