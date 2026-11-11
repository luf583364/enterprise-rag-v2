"""Durable rule switches; canonical resource grants remain the sole ACL authority."""

from datetime import UTC, datetime
import re
from uuid import uuid4

from app.domain.knowledge_base.access_grants import KnowledgeBaseGovernanceValidationError
from app.domain.observability.sink import AuditPersistenceError
from app.infrastructure.persistence.role_store import RoleStore
from app.infrastructure.persistence.tables import (
    DataQueryRuleStateRow,
    DataQueryRuleAuditRow,
    KnowledgeBaseAccessGrantRow,
)
from sqlalchemy import select


class SqliteDataQueryRuleStore:
    def __init__(self, sessions) -> None:
        self._sessions = sessions
        self._roles = RoleStore(sessions)

    def get_state(self, rule_id: str) -> dict | None:
        with self._sessions() as session:
            row = session.get(DataQueryRuleStateRow, rule_id)
            return self._value(row) if row else None

    def record_access(
        self,
        *,
        rule_id: str,
        actor_id: str,
        request_id: str,
        stage: str,
        outcome: str,
        authorization_revision: int,
        subject_ref: str | None = None,
    ) -> None:
        fields = ((rule_id, 128), (actor_id, 64), (request_id, 128), (stage, 64), (outcome, 64))
        if (
            any(
                not isinstance(value, str) or not value.strip() or len(value) > limit
                for value, limit in fields
            )
            or type(authorization_revision) is not int
            or authorization_revision < 0
            or (
                subject_ref is not None
                and (
                    not isinstance(subject_ref, str)
                    or not re.fullmatch(r"[0-9a-f]{64}", subject_ref)
                )
            )
        ):
            raise AuditPersistenceError()
        try:
            with self._sessions() as session:
                session.add(
                    DataQueryRuleAuditRow(
                        audit_id=f"rule-access-{uuid4()}",
                        rule_id=rule_id,
                        actor_id=actor_id,
                        reason="DATA_QUERY_ACCESS",
                        previous_value_json={},
                        new_value_json={
                            "request_id": request_id,
                            "stage": stage,
                            "outcome": outcome,
                            **({"subject_ref": subject_ref} if subject_ref is not None else {}),
                        },
                        authorization_revision=authorization_revision,
                        created_at=datetime.now(UTC),
                    )
                )
                session.commit()
        except Exception:
            raise AuditPersistenceError() from None

    def has_history(self, rule_ids: tuple[str, ...] | None = None) -> bool:
        states = select(DataQueryRuleStateRow.rule_id)
        audits = select(DataQueryRuleAuditRow.audit_id)
        grants = select(KnowledgeBaseAccessGrantRow.grant_id).where(
            KnowledgeBaseAccessGrantRow.resource_type == "DATA_QUERY_RULE"
        )
        if rule_ids is not None:
            states = states.where(DataQueryRuleStateRow.rule_id.in_(rule_ids))
            audits = audits.where(DataQueryRuleAuditRow.rule_id.in_(rule_ids))
            grants = grants.where(KnowledgeBaseAccessGrantRow.query_rule_id.in_(rule_ids))
        with self._sessions() as session:
            return any(
                (
                    session.scalar(states.limit(1)) is not None,
                    session.scalar(audits.limit(1)) is not None,
                    session.scalar(grants.limit(1)) is not None,
                )
            )

    def set_state(
        self,
        *,
        rule_id: str,
        enabled: bool,
        definition_hash: str,
        expected_revision: int,
        actor_id: str,
        reason: str,
    ) -> dict:
        reason = reason.strip()
        if not actor_id.strip() or not 3 <= len(reason) <= 256:
            raise KnowledgeBaseGovernanceValidationError("data_query_rule_reason_required")
        with self._sessions() as session:
            if session.get_bind().dialect.name == "sqlite":
                session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            else:
                session.connection(execution_options={"isolation_level": "SERIALIZABLE"})
            row = session.get(DataQueryRuleStateRow, rule_id)
            if expected_revision != (row.revision if row else 0):
                raise KnowledgeBaseGovernanceValidationError("data_query_rule_revision_conflict")
            previous = self._value(row) if row else {}
            now = datetime.now(UTC)
            if row is None:
                row = DataQueryRuleStateRow(rule_id=rule_id, revision=0)
                session.add(row)
            row.enabled = enabled
            row.definition_hash = definition_hash
            row.revision += 1
            row.updated_at = now
            row.updated_by = actor_id
            revision = self._roles.increment_revision_in_session(
                session, actor_user_id=actor_id, reason=reason, now=now
            )
            value = self._value(row)
            session.add(
                DataQueryRuleAuditRow(
                    audit_id=f"rule-audit-{uuid4()}",
                    rule_id=rule_id,
                    actor_id=actor_id,
                    reason=reason,
                    previous_value_json=previous,
                    new_value_json=value,
                    authorization_revision=revision,
                    created_at=now,
                )
            )
            session.commit()
            return value

    @staticmethod
    def _value(row) -> dict:
        return {
            "rule_id": row.rule_id,
            "enabled": row.enabled,
            "definition_hash": row.definition_hash,
            "revision": row.revision,
        }
