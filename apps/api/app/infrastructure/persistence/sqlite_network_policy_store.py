"""Durable network control facts; conversation content stays in the existing store."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import uuid4
from hashlib import sha256

from sqlalchemy import select, tuple_
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain.context.session_store import (
    SessionIdUnavailable,
    SessionType,
    StoredConversationSession,
)
from app.domain.network_policy.contracts import (
    AnswerMethod,
    EgressDecisionV1,
    EgressCallV1,
    EgressGrantCreateV1,
    ScopedEgressGrantV1,
    SessionNetworkBindingV1,
    SourceVersionRefV1,
    TurnAdmissionV1,
    AnalyticsSummaryPermitV1,
    SyntheticPlanningPermitV1,
    AttachmentModelPreauthorizationRuleV1,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.sqlite_session_message_store import _session_record
from app.infrastructure.persistence.tables import (
    EgressGrantRow,
    ModelAccessWorkspaceRow,
    NetworkPolicyAuditRow,
    NetworkPolicyStateRow,
    NetworkTurnAdmissionRow,
    SessionNetworkBindingRevisionRow,
    SessionNetworkBindingRow,
    SessionRow,
)


@dataclass(frozen=True)
class NetworkPolicyScope:
    workspace_id: str
    data_profile_version: str

    def __post_init__(self):
        if not self.workspace_id.strip() or not self.data_profile_version.strip():
            raise ValueError("network policy requires an explicit scope")


class NetworkPolicyStoreError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _scope(row, scope: NetworkPolicyScope):
    return (
        row.workspace_id == scope.workspace_id,
        row.data_profile_version == scope.data_profile_version,
    )


def _state(row: NetworkPolicyStateRow | None) -> dict:
    return {
        "revision": row.revision if row else 1,
        "network_cutover_at": row.network_cutover_at if row else None,
    }


class SQLiteNetworkPolicyStore:
    def get_owned_bindings(
        self, workspace_id: str, *, actor_id: str
    ) -> dict[str, SessionNetworkBindingV1]:
        """History display retains its binding even after profile/flag rollback."""
        with self._sessions() as session:
            rows = session.scalars(
                select(SessionNetworkBindingRow)
                .join(SessionRow, SessionRow.session_id == SessionNetworkBindingRow.session_id)
                .where(
                    SessionNetworkBindingRow.workspace_id == workspace_id,
                    SessionNetworkBindingRow.actor_id == actor_id,
                    SessionRow.owner_actor_id == actor_id,
                )
            ).all()
            bindings = {
                row.session_id: SessionNetworkBindingV1.model_validate(row.payload) for row in rows
            }
            revisions = session.scalars(
                select(SessionNetworkBindingRevisionRow)
                .join(
                    SessionRow, SessionRow.session_id == SessionNetworkBindingRevisionRow.session_id
                )
                .where(
                    SessionNetworkBindingRevisionRow.workspace_id == workspace_id,
                    SessionNetworkBindingRevisionRow.actor_id == actor_id,
                    SessionRow.owner_actor_id == actor_id,
                )
                .order_by(SessionNetworkBindingRevisionRow.revision)
            ).all()
            for row in revisions:
                bindings[row.session_id] = SessionNetworkBindingV1.model_validate(row.payload)
            return bindings

    def __init__(self, sessions: SessionFactory):
        self._sessions = sessions

    @staticmethod
    def _ensure_state(session: Session, scope: NetworkPolicyScope) -> NetworkPolicyStateRow:
        # SQLite acquires the write lock before dependent reads. No process-local
        # cache or flag can reset the authoritative revision/cutover marker.
        session.execute(
            insert(NetworkPolicyStateRow)
            .values(
                workspace_id=scope.workspace_id,
                data_profile_version=scope.data_profile_version,
                revision=1,
                network_cutover_at=None,
            )
            .on_conflict_do_nothing()
        )
        return session.get(NetworkPolicyStateRow, (scope.workspace_id, scope.data_profile_version))

    def get_state(self, scope: NetworkPolicyScope) -> dict:
        with self._sessions() as session:
            return _state(
                session.get(NetworkPolicyStateRow, (scope.workspace_id, scope.data_profile_version))
            )

    def has_cutover(self, workspace_id: str) -> bool:
        with self._sessions() as session:
            return (
                session.scalar(
                    select(NetworkPolicyStateRow.workspace_id)
                    .where(
                        NetworkPolicyStateRow.workspace_id == workspace_id,
                        NetworkPolicyStateRow.network_cutover_at.is_not(None),
                    )
                    .limit(1)
                )
                is not None
            )

    def has_binding(self, session_id: str, *, actor_id: str) -> bool:
        with self._sessions() as session:
            return (
                session.scalar(
                    select(SessionNetworkBindingRow.session_id)
                    .join(
                        SessionRow,
                        SessionRow.session_id == SessionNetworkBindingRow.session_id,
                    )
                    .where(
                        SessionNetworkBindingRow.session_id == session_id,
                        SessionNetworkBindingRow.actor_id == actor_id,
                        SessionRow.owner_actor_id == actor_id,
                    )
                )
                is not None
            )

    def mark_cutover(
        self,
        scope: NetworkPolicyScope,
        expected_revision: int,
        *,
        actor_id: str,
        request_id: str,
        trace_id: str,
    ) -> dict:
        with self._sessions.begin() as session:
            row = self._ensure_state(session, scope)
            if row.revision != expected_revision:
                raise NetworkPolicyStoreError("revision_conflict")
            if row.network_cutover_at is None:
                row.network_cutover_at = _now()
                row.revision += 1
            self._audit(
                session,
                scope,
                actor_id,
                request_id,
                trace_id,
                "network_cutover",
                "deployment",
                row.revision,
            )
            return _state(row)

    def create_bound_session(
        self,
        scope: NetworkPolicyScope,
        *,
        actor_id: str,
        session_type: SessionType,
        title: str,
        answer_method: AnswerMethod,
        answer_model_entry_id: str | None,
        recipient_set_hash: str,
        request_id: str,
        trace_id: str,
        session_id: str | None = None,
        expected_policy_revision: int | None = None,
        expected_model_activation_revision: int | None = None,
        model_data_profile_id: str | None = None,
    ) -> tuple[StoredConversationSession, SessionNetworkBindingV1]:
        if not actor_id.strip() or session_type not in {"dialogue", "qa"}:
            raise NetworkPolicyStoreError("network_request_invalid")
        now = _now()
        binding = SessionNetworkBindingV1(
            session_id=session_id or uuid4().hex,
            actor_id=actor_id,
            workspace_id=scope.workspace_id,
            data_profile_version=scope.data_profile_version,
            answer_method=answer_method,
            answer_model_entry_id=answer_model_entry_id,
            recipient_set_hash=recipient_set_hash,
            revision=1,
            created_at=now,
        )
        try:
            with self._sessions.begin() as session:
                state = self._ensure_state(session, scope)
                if any(
                    value is not None
                    for value in (
                        expected_policy_revision,
                        expected_model_activation_revision,
                        model_data_profile_id,
                    )
                ):
                    model_state = (
                        session.get(
                            ModelAccessWorkspaceRow, (scope.workspace_id, model_data_profile_id)
                        )
                        if model_data_profile_id is not None
                        else None
                    )
                    if (
                        state.revision != expected_policy_revision
                        or model_state is None
                        or model_state.activation_revision != expected_model_activation_revision
                    ):
                        raise NetworkPolicyStoreError("network_availability_changed")
                conversation = SessionRow(
                    session_id=binding.session_id,
                    session_type=session_type,
                    title=title,
                    owner_actor_id=actor_id,
                    message_revision=0,
                    created_at=now,
                    updated_at=now,
                )
                session.add(conversation)
                session.add(
                    SessionNetworkBindingRow(
                        session_id=binding.session_id,
                        workspace_id=scope.workspace_id,
                        data_profile_version=scope.data_profile_version,
                        actor_id=actor_id,
                        payload=binding.model_dump(mode="json"),
                    )
                )
                self._audit(
                    session,
                    scope,
                    actor_id,
                    request_id,
                    trace_id,
                    "create_bound_session",
                    binding.session_id,
                    state.revision,
                )
                session.flush()
                result = _session_record(conversation)
            return result, binding
        except IntegrityError as exc:
            if exc.statement and exc.statement.startswith(
                ("INSERT INTO chat_sessions ", "INSERT INTO session_network_bindings ")
            ):
                raise SessionIdUnavailable("session id unavailable") from None
            raise

    @staticmethod
    def _binding(
        session: Session,
        scope: NetworkPolicyScope,
        session_id: str,
        actor_id: str,
    ) -> SessionNetworkBindingV1 | None:
        row = session.scalar(
            select(SessionNetworkBindingRow)
            .join(
                SessionRow,
                SessionRow.session_id == SessionNetworkBindingRow.session_id,
            )
            .where(
                *_scope(SessionNetworkBindingRow, scope),
                SessionNetworkBindingRow.session_id == session_id,
                SessionNetworkBindingRow.actor_id == actor_id,
                SessionRow.owner_actor_id == actor_id,
            )
        )
        if row is None:
            return None
        revision = session.scalar(
            select(SessionNetworkBindingRevisionRow)
            .where(
                *_scope(SessionNetworkBindingRevisionRow, scope),
                SessionNetworkBindingRevisionRow.session_id == session_id,
                SessionNetworkBindingRevisionRow.actor_id == actor_id,
            )
            .order_by(SessionNetworkBindingRevisionRow.revision.desc())
            .limit(1)
        )
        return SessionNetworkBindingV1.model_validate(revision.payload if revision else row.payload)

    def get_binding(
        self,
        scope: NetworkPolicyScope,
        session_id: str,
        *,
        actor_id: str,
    ) -> SessionNetworkBindingV1 | None:
        with self._sessions() as session:
            return self._binding(session, scope, session_id, actor_id)

    def update_session_binding(
        self,
        scope: NetworkPolicyScope,
        session_id: str,
        *,
        actor_id: str,
        answer_method: AnswerMethod,
        answer_model_entry_id: str | None,
        recipient_set_hash: str,
        expected_binding_revision: int,
        expected_policy_revision: int,
        expected_model_activation_revision: int,
        model_data_profile_id: str,
        request_id: str,
        trace_id: str,
    ) -> tuple[StoredConversationSession, SessionNetworkBindingV1]:
        try:
            with self._sessions.begin() as session:
                state = self._ensure_state(session, scope)
                conversation = session.get(SessionRow, session_id)
                row = session.get(SessionNetworkBindingRow, session_id)
                model_state = session.get(
                    ModelAccessWorkspaceRow, (scope.workspace_id, model_data_profile_id)
                )
                if (
                    conversation is None
                    or conversation.owner_actor_id != actor_id
                    or state.revision != expected_policy_revision
                    or model_state is None
                    or model_state.activation_revision != expected_model_activation_revision
                ):
                    raise NetworkPolicyStoreError("network_context_changed")
                if row is None:
                    if expected_binding_revision != 0:
                        raise NetworkPolicyStoreError("network_context_changed")
                    binding = SessionNetworkBindingV1(
                        session_id=session_id,
                        actor_id=actor_id,
                        workspace_id=scope.workspace_id,
                        data_profile_version=scope.data_profile_version,
                        answer_method=answer_method,
                        answer_model_entry_id=answer_model_entry_id,
                        recipient_set_hash=recipient_set_hash,
                        revision=1,
                        created_at=_now(),
                    )
                    session.add(
                        SessionNetworkBindingRow(
                            session_id=session_id,
                            workspace_id=scope.workspace_id,
                            data_profile_version=scope.data_profile_version,
                            actor_id=actor_id,
                            payload=binding.model_dump(mode="json"),
                        )
                    )
                    operation = "bind_existing_session"
                else:
                    if (
                        row.actor_id != actor_id
                        or row.workspace_id != scope.workspace_id
                        or row.data_profile_version != scope.data_profile_version
                    ):
                        raise NetworkPolicyStoreError("network_context_changed")
                    current = self._binding(session, scope, session_id, actor_id)
                    if current is None or current.revision != expected_binding_revision:
                        raise NetworkPolicyStoreError("network_context_changed")
                    binding = current.model_copy(
                        update={
                            "answer_method": answer_method,
                            "answer_model_entry_id": answer_model_entry_id,
                            "recipient_set_hash": recipient_set_hash,
                            "revision": current.revision + 1,
                        }
                    )
                    session.add(
                        SessionNetworkBindingRevisionRow(
                            session_id=session_id,
                            revision=binding.revision,
                            workspace_id=scope.workspace_id,
                            data_profile_version=scope.data_profile_version,
                            actor_id=actor_id,
                            payload=binding.model_dump(mode="json"),
                        )
                    )
                    operation = "update_session_binding"
                self._audit(
                    session,
                    scope,
                    actor_id,
                    request_id,
                    trace_id,
                    operation,
                    session_id,
                    state.revision,
                )
                session.flush()
                return _session_record(conversation), binding
        except IntegrityError:
            raise NetworkPolicyStoreError("network_context_changed") from None

    @staticmethod
    def _grant(row: EgressGrantRow) -> ScopedEgressGrantV1:
        return ScopedEgressGrantV1.model_validate(
            {
                **row.payload,
                "grant_id": row.grant_id,
                "workspace_id": row.workspace_id,
                "data_profile_version": row.data_profile_version,
                "status": row.status,
                "revision": row.revision,
                "revoked_by": row.revoked_by,
                "revoked_at": row.revoked_at,
            }
        )

    def create_grant(
        self,
        scope: NetworkPolicyScope,
        payload: EgressGrantCreateV1,
        *,
        actor_id: str,
        request_id: str,
        trace_id: str,
    ) -> ScopedEgressGrantV1:
        payload = EgressGrantCreateV1.model_validate(payload)
        with self._sessions.begin() as session:
            state = self._ensure_state(session, scope)
            state.revision += 1
            row = EgressGrantRow(
                grant_id=uuid4().hex,
                workspace_id=scope.workspace_id,
                data_profile_version=scope.data_profile_version,
                source_kind=payload.source_kind,
                source_id=payload.source_id,
                payload={
                    **payload.model_dump(mode="json"),
                    "approved_by": actor_id,
                    "approved_at": _now(),
                },
                status="ACTIVE",
                revision=1,
                revoked_by=None,
                revoked_at=None,
            )
            session.add(row)
            self._audit(
                session,
                scope,
                actor_id,
                request_id,
                trace_id,
                "create_egress_grant",
                row.grant_id,
                state.revision,
            )
            return self._grant(row)

    def get_grant(self, scope: NetworkPolicyScope, grant_id: str) -> ScopedEgressGrantV1 | None:
        with self._sessions() as session:
            row = session.scalar(
                select(EgressGrantRow).where(
                    *_scope(EgressGrantRow, scope),
                    EgressGrantRow.grant_id == grant_id,
                )
            )
            return self._grant(row) if row else None

    def list_grants(
        self,
        scope: NetworkPolicyScope,
        *,
        source_kind: str | None = None,
        source_id: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> dict:
        limit = max(1, min(100, limit))
        with self._sessions() as session:
            query = select(EgressGrantRow).where(*_scope(EgressGrantRow, scope))
            if source_kind is not None:
                query = query.where(EgressGrantRow.source_kind == source_kind)
            if source_id is not None:
                query = query.where(EgressGrantRow.source_id == source_id)
            if cursor is not None:
                query = query.where(EgressGrantRow.grant_id > cursor)
            rows = list(session.scalars(query.order_by(EgressGrantRow.grant_id).limit(limit + 1)))
            return {
                "items": tuple(self._grant(row) for row in rows[:limit]),
                "next_cursor": rows[limit - 1].grant_id if len(rows) > limit else None,
            }

    def set_grant_status(
        self,
        scope: NetworkPolicyScope,
        grant_id: str,
        expected_revision: int,
        status: Literal["ACTIVE", "REVOKED"],
        *,
        actor_id: str,
        request_id: str,
        trace_id: str,
    ) -> ScopedEgressGrantV1:
        if status not in {"ACTIVE", "REVOKED"}:
            raise NetworkPolicyStoreError("network_request_invalid")
        with self._sessions.begin() as session:
            state = self._ensure_state(session, scope)
            row = session.scalar(
                select(EgressGrantRow).where(
                    *_scope(EgressGrantRow, scope),
                    EgressGrantRow.grant_id == grant_id,
                )
            )
            if row is None:
                raise NetworkPolicyStoreError("egress_grant_not_found")
            if row.revision != expected_revision:
                raise NetworkPolicyStoreError("revision_conflict")
            state.revision += 1
            row.status, row.revision = status, row.revision + 1
            row.revoked_by = actor_id if status == "REVOKED" else None
            row.revoked_at = _now() if status == "REVOKED" else None
            self._audit(
                session,
                scope,
                actor_id,
                request_id,
                trace_id,
                "set_egress_grant_status",
                grant_id,
                state.revision,
                status,
            )
            return self._grant(row)

    def record_turn_admission(
        self,
        scope: NetworkPolicyScope,
        admission: TurnAdmissionV1,
        *,
        actor_id: str,
        request_id: str,
        trace_id: str,
    ) -> TurnAdmissionV1:
        admission = TurnAdmissionV1.model_validate(admission)
        if admission.request_id != request_id:
            raise NetworkPolicyStoreError("network_context_changed")
        with self._sessions.begin() as session:
            state = self._ensure_state(session, scope)
            binding = self._binding(session, scope, admission.session_id, actor_id)
            if (
                binding is None
                or binding.revision != admission.network_binding_revision
                or binding.recipient_set_hash != admission.recipient_set_hash
            ):
                raise NetworkPolicyStoreError("network_context_changed")
            key = (
                scope.workspace_id,
                scope.data_profile_version,
                admission.request_id,
                admission.source.source_id,
                admission.source.version,
            )
            old = session.get(NetworkTurnAdmissionRow, key)
            if old:
                if TurnAdmissionV1.model_validate(old.payload) != admission:
                    raise NetworkPolicyStoreError("network_context_changed")
                return admission
            session.add(
                NetworkTurnAdmissionRow(
                    workspace_id=scope.workspace_id,
                    data_profile_version=scope.data_profile_version,
                    request_id=admission.request_id,
                    source_id=admission.source.source_id,
                    source_version=admission.source.version,
                    session_id=admission.session_id,
                    actor_id=actor_id,
                    payload=admission.model_dump(mode="json"),
                )
            )
            self._audit(
                session,
                scope,
                actor_id,
                request_id,
                trace_id,
                "admit_conversation_turn",
                admission.source.source_id,
                state.revision,
            )
            return admission

    def get_turn_admissions(
        self,
        scope: NetworkPolicyScope,
        session_id: str,
        request_id: str,
        *,
        actor_id: str,
    ) -> tuple[TurnAdmissionV1, ...]:
        with self._sessions() as session:
            if self._binding(session, scope, session_id, actor_id) is None:
                return ()
            rows = session.scalars(
                select(NetworkTurnAdmissionRow).where(
                    *_scope(NetworkTurnAdmissionRow, scope),
                    NetworkTurnAdmissionRow.session_id == session_id,
                    NetworkTurnAdmissionRow.request_id == request_id,
                    NetworkTurnAdmissionRow.actor_id == actor_id,
                )
            )
            return tuple(TurnAdmissionV1.model_validate(row.payload) for row in rows)

    def get_source_turn_admissions(
        self,
        scope: NetworkPolicyScope,
        session_id: str,
        sources: tuple[SourceVersionRefV1, ...],
        *,
        actor_id: str,
    ) -> tuple[TurnAdmissionV1, ...]:
        """Read original admission proofs for exact sources in this owned context.

        Request IDs remain the original provenance; later turns do not create
        new admissions merely because old messages are visible in the session.
        """
        if len(sources) > 1000:
            raise NetworkPolicyStoreError("egress_source_denied")
        keys = sorted(
            {
                (source.source_id, source.version, source.content_hash)
                for source in sources
                if source.kind == "conversation_turn"
            }
        )
        if not keys:
            return ()
        result = []
        with self._sessions() as session:
            binding = self._binding(session, scope, session_id, actor_id)
            if binding is None:
                return ()
            # Bound SQL parameters and returned rows even for a large source
            # closure. Hash matching happens in SQL, not after reading history.
            for offset in range(0, len(keys), 100):
                rows = session.scalars(
                    select(NetworkTurnAdmissionRow)
                    .where(
                        *_scope(NetworkTurnAdmissionRow, scope),
                        NetworkTurnAdmissionRow.session_id == session_id,
                        NetworkTurnAdmissionRow.actor_id == actor_id,
                        tuple_(
                            NetworkTurnAdmissionRow.source_id,
                            NetworkTurnAdmissionRow.source_version,
                            NetworkTurnAdmissionRow.payload["source"]["content_hash"].as_string(),
                        ).in_(keys[offset : offset + 100]),
                    )
                    .order_by(NetworkTurnAdmissionRow.request_id, NetworkTurnAdmissionRow.source_id)
                    .limit(1001 - len(result))
                )
                for row in rows:
                    admission = TurnAdmissionV1.model_validate(row.payload)
                    if (
                        admission.source.kind != "conversation_turn"
                        or admission.source.source_id != row.source_id
                        or admission.source.version != row.source_version
                        or admission.session_id != session_id
                        or admission.request_id != row.request_id
                    ):
                        raise NetworkPolicyStoreError("egress_source_denied")
                    if (
                        admission.network_binding_revision != binding.revision
                        or admission.recipient_set_hash != binding.recipient_set_hash
                    ):
                        raise NetworkPolicyStoreError("network_context_changed")
                    result.append(admission)
                    if len(result) > 1000:
                        raise NetworkPolicyStoreError("egress_source_denied")
        return tuple(result)

    def topic_confirmation(
        self,
        scope: NetworkPolicyScope,
        *,
        actor_id: str,
        proof: str,
        document_id: str,
        destination_id: str,
        confirmation_id: str | None,
    ) -> str:
        """Persist the disclosure and atomically consume it once, including across workers."""
        now = datetime.now(UTC)
        with self._sessions.begin() as session:
            revision = self._ensure_state(session, scope).revision
            if confirmation_id is None:
                event_id = uuid4().hex
                operation = "kb_topic_disclosure"
            else:
                preview = session.get(NetworkPolicyAuditRow, confirmation_id)
                if (
                    preview is None
                    or preview.operation != "kb_topic_disclosure"
                    or preview.workspace_id != scope.workspace_id
                    or preview.data_profile_version != scope.data_profile_version
                    or preview.actor_id != actor_id
                    or preview.object_id != proof
                    or preview.policy_revision != revision
                    or not now - timedelta(minutes=5)
                    <= datetime.fromisoformat(preview.created_at)
                    <= now
                ):
                    raise NetworkPolicyStoreError("topic_confirmation_stale")
                event_id = sha256(("kb-topic-confirm:" + confirmation_id).encode()).hexdigest()[:32]
                operation = "kb_topic_confirmed"
            result = session.execute(
                insert(NetworkPolicyAuditRow)
                .values(
                    event_id=event_id,
                    workspace_id=scope.workspace_id,
                    data_profile_version=scope.data_profile_version,
                    actor_id=actor_id,
                    request_id=confirmation_id or event_id,
                    trace_id=document_id,
                    operation=operation,
                    object_id=proof,
                    policy_revision=revision,
                    outcome="completed",
                    created_at=now.isoformat(),
                )
                .on_conflict_do_nothing(index_elements=["event_id"])
            )
            if result.rowcount != 1:
                raise NetworkPolicyStoreError("topic_confirmation_stale")
            self._audit(
                session,
                scope,
                actor_id,
                confirmation_id or event_id,
                document_id,
                "kb_topic_recipient",
                destination_id,
                revision,
            )
            return event_id

    def record_decision(
        self,
        scope: NetworkPolicyScope,
        decision: EgressDecisionV1,
        *,
        actor_id: str,
        request_id: str,
        trace_id: str,
        analytics_summary: AnalyticsSummaryPermitV1 | None = None,
        synthetic_planning: SyntheticPlanningPermitV1 | None = None,
        synthetic_planning_call: EgressCallV1 | None = None,
        business_planning_call: EgressCallV1 | None = None,
        attachment_approvals: tuple[
            tuple[SourceVersionRefV1, AttachmentModelPreauthorizationRuleV1], ...
        ] = (),
        attachment_call: EgressCallV1 | None = None,
    ) -> EgressDecisionV1:
        if synthetic_planning is not None:
            try:
                synthetic_planning = SyntheticPlanningPermitV1.model_validate(
                    synthetic_planning.model_dump()
                )
            except ValueError:
                raise NetworkPolicyStoreError("network_request_invalid") from None
        if synthetic_planning is not None and (
            synthetic_planning_call is None
            or synthetic_planning_call.synthetic_planning != synthetic_planning
            or synthetic_planning_call.call_id != decision.call_id
            or synthetic_planning_call.context.actor_id != actor_id
            or synthetic_planning_call.context.request_id != request_id
            or synthetic_planning_call.context.trace_id != trace_id
        ):
            raise NetworkPolicyStoreError("network_request_invalid")
        with self._sessions.begin() as session:
            state = self._ensure_state(session, scope)
            if state.revision != decision.policy_revision:
                decision = decision.model_copy(
                    update={
                        "outcome": "deny",
                        "reason_code": "revision_conflict",
                        "policy_revision": state.revision,
                        "checked_at": datetime.now(UTC),
                    }
                )
            self._audit(
                session,
                scope,
                actor_id,
                request_id,
                trace_id,
                "egress_decision",
                decision.call_id,
                decision.policy_revision,
                decision.reason_code,
            )
            if attachment_approvals:
                from app.domain.query_routing.hashing import canonical_sha256

                call = attachment_call
                if (
                    call is None
                    or call.call_id != decision.call_id
                    or call.context.actor_id != actor_id
                    or call.context.request_id != request_id
                    or call.context.trace_id != trace_id
                    or call.context.workspace_id != scope.workspace_id
                    or call.context.data_profile_version != scope.data_profile_version
                ):
                    raise NetworkPolicyStoreError("network_request_invalid")
                call_hash = sha256(call.call_id.encode()).hexdigest()
                rules = {rule.model_dump_json(): rule for _, rule in attachment_approvals}
                for _, rule in sorted(rules.items()):
                    self._audit(
                        session,
                        scope,
                        actor_id,
                        request_id,
                        trace_id,
                        "attachment_policy",
                        call_hash
                        + ":"
                        + sha256(rule.policy_id.encode()).hexdigest()
                        + ":"
                        + str(rule.revision)
                        + ":"
                        + canonical_sha256(rule),
                        decision.policy_revision,
                        decision.reason_code,
                    )
                for operation, value in (
                    (
                        "attachment_policy_sources",
                        canonical_sha256(
                            [
                                {
                                    "source": source.model_dump(mode="json"),
                                    "policy": canonical_sha256(rule),
                                }
                                for source, rule in attachment_approvals
                            ]
                        ),
                    ),
                    ("attachment_policy_destination", canonical_sha256(call.binding)),
                ):
                    self._audit(
                        session,
                        scope,
                        actor_id,
                        request_id,
                        trace_id,
                        operation,
                        call_hash + ":" + value,
                        decision.policy_revision,
                        decision.reason_code,
                    )
            if analytics_summary is not None:
                from app.domain.query_routing.hashing import canonical_sha256

                summary = analytics_summary.summary
                call_hash = sha256(decision.call_id.encode()).hexdigest()
                for operation, value in (
                    (
                        "analytics_summary_scope",
                        summary.snapshot_hash + ":" + summary.scope_grant_hash,
                    ),
                    (
                        "analytics_summary_content",
                        summary.source.content_hash + ":" + summary.prompt_hash,
                    ),
                    ("analytics_summary_destination", canonical_sha256(analytics_summary.binding)),
                ):
                    self._audit(
                        session,
                        scope,
                        actor_id,
                        request_id,
                        trace_id,
                        operation,
                        call_hash + ":" + value,
                        decision.policy_revision,
                        decision.reason_code,
                    )
            if synthetic_planning is not None:
                from app.domain.query_routing.hashing import canonical_sha256

                projection = synthetic_planning.input
                call = synthetic_planning_call
                call_hash = sha256(decision.call_id.encode()).hexdigest()
                proofs = (
                    ("origin", projection.producer_ref_hash + ":" + projection.scenario_ref_hash),
                    ("scope", projection.scope_grant_hash + ":" + projection.runtime_lineage_hash),
                    (
                        "request",
                        projection.request_ref_hash + ":" + projection.planner_request_hash,
                    ),
                    ("content", projection.source.content_hash + ":" + projection.prompt_hash),
                    (
                        "actual_prompt",
                        sha256(call.input_text.get_secret_value().encode()).hexdigest(),
                    ),
                    (
                        "input_sources",
                        canonical_sha256(
                            [
                                source.model_dump(mode="json", round_trip=True)
                                for source in call.input_sources
                            ]
                        ),
                    ),
                    ("source", canonical_sha256(projection.source)),
                    ("context", canonical_sha256(call.context)),
                    ("destination", canonical_sha256(call.binding)),
                    ("permit", canonical_sha256(synthetic_planning)),
                    (
                        "step",
                        f"{projection.step_index}:{len(projection.result_ref_hashes)}:{decision.outcome}",
                    ),
                    *(
                        (
                            "result",
                            f"{projection.step_index}:{index}:{result_hash}:{observation_hash}",
                        )
                        for index, (result_hash, observation_hash) in enumerate(
                            zip(
                                projection.result_ref_hashes,
                                projection.observation_ref_hashes,
                                strict=True,
                            )
                        )
                    ),
                )
                for proof_kind, value in proofs:
                    self._audit(
                        session,
                        scope,
                        actor_id,
                        request_id,
                        trace_id,
                        "synthetic_planning_" + proof_kind,
                        call_hash + ":" + value,
                        decision.policy_revision,
                        decision.reason_code,
                    )
            if business_planning_call is not None:
                from app.domain.query_routing.hashing import canonical_sha256

                call = business_planning_call
                if (
                    call.call_id != decision.call_id
                    or call.context.actor_id != actor_id
                    or call.context.request_id != request_id
                    or call.context.trace_id != trace_id
                    or call.business_planning is None
                ):
                    raise NetworkPolicyStoreError("network_request_invalid")
                # Only complete-identity hashes enter the existing audit transaction.
                # No prompt/value/SQL/approval text or additional persistence system.
                for kind, value in (
                    ("input", canonical_sha256(call.business_planning.input)),
                    ("approval", canonical_sha256(call.business_planning.approval)),
                    ("destination", canonical_sha256(call.binding)),
                    ("prompt", sha256(call.input_text.get_secret_value().encode()).hexdigest()),
                ):
                    self._audit(
                        session,
                        scope,
                        actor_id,
                        request_id,
                        trace_id,
                        "business_planning_" + kind,
                        sha256(call.call_id.encode()).hexdigest() + ":" + value,
                        decision.policy_revision,
                        decision.reason_code,
                    )
            return decision

    def record_operation(
        self,
        scope: NetworkPolicyScope,
        operation: str,
        object_id: str,
        outcome: str,
        *,
        actor_id: str,
        request_id: str,
        trace_id: str,
    ) -> None:
        with self._sessions.begin() as session:
            state = self._ensure_state(session, scope)
            self._audit(
                session,
                scope,
                actor_id,
                request_id,
                trace_id,
                operation,
                object_id,
                state.revision,
                outcome,
            )

    @staticmethod
    def _audit(
        session: Session,
        scope: NetworkPolicyScope,
        actor_id: str,
        request_id: str,
        trace_id: str,
        operation: str,
        object_id: str,
        revision: int,
        outcome: str = "completed",
    ) -> None:
        session.add(
            NetworkPolicyAuditRow(
                event_id=uuid4().hex,
                workspace_id=scope.workspace_id,
                data_profile_version=scope.data_profile_version,
                actor_id=actor_id,
                request_id=request_id,
                trace_id=trace_id,
                operation=operation,
                object_id=object_id,
                policy_revision=revision,
                outcome=outcome,
                created_at=_now(),
            )
        )
