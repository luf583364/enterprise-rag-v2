"""Revalidate existing identity and attachment ownership before publishing a result."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime

from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolver,
    TemporaryAttachmentScopeResolutionError,
)
from app.domain.identity.models import UserStatus
from app.domain.observability.models import AuditRecord
from app.domain.observability.sink import require_audit_sink
from app.schemas.events import DoneEvent, ErrorEvent, VerifiedSectionEvent


class AttachmentDeliveryAccessDenied(PermissionError):
    def __init__(self, code="ATTACHMENT_DELIVERY_ACCESS_CHANGED"):
        self.code = code
        super().__init__(code)


class AttachmentDeliveryAccess:
    """No grants are created here; all current facts come from existing readers."""

    def __init__(self, *, envelope, principal, identity, sessions, attachments, sink, clock=None):
        self._envelope = envelope
        self._principal = principal
        self._identity = identity
        self._sessions = sessions
        self._resolver = TemporaryAttachmentScopeResolver(attachments)
        self._sink = sink
        self._clock = clock or (lambda: datetime.now(UTC))
        self._scope = None
        self.require_current()

    def require_current(self, view=None):
        try:
            actor = self._envelope.actor_context
            principal = self._principal
            if (
                principal is None
                or principal.credential_kind != "auth_session"
                or actor.identity_version != "identity.v1"
                or principal.user_id != actor.actor_id
                or principal.session_id != actor.auth_session_id
                or principal.role.value != actor.role
            ):
                raise AttachmentDeliveryAccessDenied()
            current = self._identity.authorization.resolve(principal)
            live_sessions = self._identity.list_own_sessions(actor=principal, now=self._clock())
            if (
                current.actor_id != actor.actor_id
                or current.user_status is not UserStatus.ACTIVE
                or current.authorization_revision != actor.authorization_revision
                or not any(
                    session.session_id == actor.auth_session_id
                    and session.user_id == actor.actor_id
                    for session in live_sessions
                )
            ):
                raise AttachmentDeliveryAccessDenied()
            session_id = self._envelope.conversation_context.conversation_session_id
            self._sessions.current_revision(session_id)
            refs = self._envelope.requested_resources.attachment_refs
            scope = self._resolver.resolve(
                actor_id=actor.actor_id, session_id=session_id, attachment_refs=refs
            )
            if self._scope is not None and scope != self._scope:
                raise AttachmentDeliveryAccessDenied("ATTACHMENT_DELIVERY_SOURCE_CHANGED")
            if view is not None and any(
                citation.source_type != "temporary_attachment" or citation.file_id not in refs
                for citation in view.citations
            ):
                raise AttachmentDeliveryAccessDenied("ATTACHMENT_DELIVERY_CITATION_SCOPE_INVALID")
            self._scope = scope
        except Exception as exc:
            failure = (
                exc
                if isinstance(exc, AttachmentDeliveryAccessDenied)
                else (
                    AttachmentDeliveryAccessDenied("ATTACHMENT_DELIVERY_SOURCE_UNAVAILABLE")
                    if isinstance(exc, TemporaryAttachmentScopeResolutionError)
                    else AttachmentDeliveryAccessDenied()
                )
            )
            self._record_denial(failure.code)
            if failure is exc:
                raise
            raise failure from exc

    def _record_denial(self, code):
        try:
            require_audit_sink(self._sink)
            self._sink.record_audit(
                AuditRecord(
                    request_id=self._envelope.request_context.request_id,
                    db_slot="attachment_delivery_access",
                    query_id="attachment_delivery_access.v1",
                    query_type="attachment_delivery_revalidation",
                    source_version=self._scope.manifest_set_hash if self._scope else "unavailable",
                    release_id=self._envelope.runtime_snapshot.release_id,
                    outcome="denied",
                    reason=code,
                    latency_ms=0,
                )
            )
        except Exception as exc:
            raise AttachmentDeliveryAccessDenied("AUDIT_PERSISTENCE_UNAVAILABLE") from exc


async def revalidate_attachment_replay(events, *, access, view, request_id) -> AsyncIterator:
    """Streaming responses may start later than the cache lookup; check at first output."""
    try:
        access.require_current(view)
    except AttachmentDeliveryAccessDenied as exc:
        yield ErrorEvent(
            code=exc.code.lower(), message="账号、会话或附件状态已变化，请重新发起分析。"
        )
        yield DoneEvent(request_id=request_id, latency_ms=0)
        return
    async for event in events:
        yield event


async def revalidate_verified_sections(events, *, access, request_id) -> AsyncIterator:
    """Revalidate immediately before a partial result crosses the API boundary."""
    from contextlib import aclosing

    try:
        async with aclosing(events):
            async for event in events:
                if isinstance(event, VerifiedSectionEvent):
                    if event.request_id != request_id:
                        raise AttachmentDeliveryAccessDenied("VERIFIED_SECTION_REQUEST_MISMATCH")
                    if any(
                        item.source_type == "temporary_attachment"
                        for item in event.section.citations
                    ):
                        if access is None:
                            raise AttachmentDeliveryAccessDenied()
                        access.require_current(event.section)
                yield event
    except PermissionError:
        yield ErrorEvent(
            code="verified_section_access_changed",
            message="访问权限或来源状态已变化，已停止交付。请重新发起请求。",
        )
        yield DoneEvent(request_id=request_id, latency_ms=0)
