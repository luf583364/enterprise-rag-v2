"""Atomic immutable versions, publication CAS and task transitions."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError

from app.domain.skill_runtime.ingress import InspectedSkillPackage
from app.domain.skill_runtime.managed import (
    SKILL_RUN_TRANSITIONS,
    ManagedSkillArtifactV1,
    ManagedSkillError,
    ManagedSkillGrantV1,
    ManagedSkillRunEventV1,
    ManagedSkillRunV1,
    ManagedSkillV1,
    ManagedSkillVersionStateV1,
    ManagedSkillVersionV1,
    SkillRunStatus,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.managed_skill_tables import (
    ManagedSkillGrantRow,
    ManagedSkillPackageFileRow,
    ManagedSkillRow,
    ManagedSkillRunRow,
    ManagedSkillVersionRow,
)
from app.infrastructure.persistence.tables import UserActivityRow


class SqliteManagedSkillStore:
    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions

    def list_skills(self) -> tuple[ManagedSkillV1, ...]:
        with self._sessions() as session:
            return tuple(
                ManagedSkillV1.model_validate(row.payload)
                for row in session.scalars(
                    select(ManagedSkillRow).order_by(ManagedSkillRow.skill_id)
                )
            )

    def get_skill(self, skill_id: str) -> ManagedSkillV1:
        with self._sessions() as session:
            row = session.get(ManagedSkillRow, skill_id)
            if row is None:
                raise ManagedSkillError("skill_not_found", status_code=404)
            return ManagedSkillV1.model_validate(row.payload)

    def get_version(
        self, skill_id: str, revision: int
    ) -> tuple[ManagedSkillVersionV1, ManagedSkillVersionStateV1]:
        with self._sessions() as session:
            row = _version(session, skill_id, revision)
            return _version_values(row)

    def list_versions(
        self, skill_id: str
    ) -> tuple[tuple[ManagedSkillVersionV1, ManagedSkillVersionStateV1], ...]:
        with self._sessions() as session:
            return tuple(
                _version_values(row)
                for row in session.scalars(
                    select(ManagedSkillVersionRow)
                    .where(ManagedSkillVersionRow.skill_id == skill_id)
                    .order_by(ManagedSkillVersionRow.version_revision.desc())
                )
            )

    def create_version(
        self, version: ManagedSkillVersionV1, package: InspectedSkillPackage
    ) -> ManagedSkillVersionStateV1:
        version = ManagedSkillVersionV1.model_validate(version.model_dump())
        if version.inspection != package.inspection:
            raise ManagedSkillError("skill_package_binding_mismatch")
        pin = version.skill_pin
        state = ManagedSkillVersionStateV1(
            skill_id=pin.skill_id, version_revision=pin.revision, updated_at=version.created_at
        )
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            skill_row = session.get(ManagedSkillRow, pin.skill_id)
            if skill_row is None:
                if pin.revision != 1:
                    raise ManagedSkillError("skill_revision_conflict", status_code=409)
                skill = ManagedSkillV1(skill_id=pin.skill_id, updated_at=version.created_at)
                session.add(
                    ManagedSkillRow(skill_id=pin.skill_id, revision=1, payload=_json(skill))
                )
                session.flush()
            else:
                latest = session.scalar(
                    select(ManagedSkillVersionRow.version_revision)
                    .where(ManagedSkillVersionRow.skill_id == pin.skill_id)
                    .order_by(ManagedSkillVersionRow.version_revision.desc())
                    .limit(1)
                )
                if pin.revision != (latest or 0) + 1:
                    raise ManagedSkillError("skill_revision_conflict", status_code=409)
            session.add(
                ManagedSkillVersionRow(
                    skill_id=pin.skill_id,
                    version_revision=pin.revision,
                    content_hash=pin.content_hash,
                    state_revision=state.revision,
                    payload=_json(version),
                    state_payload=_json(state),
                )
            )
            session.flush()
            for path, content in package.files:
                session.add(
                    ManagedSkillPackageFileRow(
                        skill_id=pin.skill_id,
                        version_revision=pin.revision,
                        path=path,
                        content=content,
                    )
                )
            _audit(
                session,
                version.created_by,
                "version.create",
                pin.skill_id,
                version.created_at,
                {"pin": pin.model_dump()},
            )
            session.commit()
        return state

    def read_package(self, skill_id: str, revision: int) -> InspectedSkillPackage:
        version, _ = self.get_version(skill_id, revision)
        with self._sessions() as session:
            files = tuple(
                (row.path, row.content)
                for row in session.scalars(
                    select(ManagedSkillPackageFileRow)
                    .where(
                        ManagedSkillPackageFileRow.skill_id == skill_id,
                        ManagedSkillPackageFileRow.version_revision == revision,
                    )
                    .order_by(ManagedSkillPackageFileRow.path)
                )
            )
        return InspectedSkillPackage(version.inspection, files)

    def update_version_state(
        self, state: ManagedSkillVersionStateV1, *, expected_revision: int, actor_id: str
    ) -> ManagedSkillVersionStateV1:
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = _version(session, state.skill_id, state.version_revision)
            if row.state_revision != expected_revision or state.revision != expected_revision + 1:
                raise ManagedSkillError("skill_revision_conflict", status_code=409)
            row.state_revision, row.state_payload = state.revision, _json(state)
            _audit(
                session,
                actor_id,
                "version.check",
                state.skill_id,
                state.updated_at,
                {
                    "version_revision": state.version_revision,
                    "compatibility": state.compatibility,
                    "trial_run_id": state.trial_run_id,
                    "revision": state.revision,
                },
            )
            session.commit()
        return state

    def activate_version(
        self,
        skill_id: str,
        version_revision: int,
        *,
        expected_revision: int,
        expected_state_revision: int,
        now: datetime,
        actor_id: str,
    ) -> ManagedSkillV1:
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(ManagedSkillRow, skill_id)
            version_row = _version(session, skill_id, version_revision)
            version, state = _version_values(version_row)
            if (
                row is None
                or row.revision != expected_revision
                or state.revision != expected_state_revision
            ):
                raise ManagedSkillError("skill_revision_conflict", status_code=409)
            trial_row = (
                session.get(ManagedSkillRunRow, state.trial_run_id) if state.trial_run_id else None
            )
            trial = ManagedSkillRunV1.model_validate(trial_row.payload) if trial_row else None
            if (
                state.compatibility != "ready"
                or trial is None
                or trial.mode != "trial"
                or trial.status != "succeeded"
                or trial.skill_pin != version.skill_pin
            ):
                raise ManagedSkillError("skill_publication_gate_failed", status_code=409)
            skill = ManagedSkillV1(
                skill_id=skill_id,
                active_revision=version_revision,
                enabled=True,
                revision=expected_revision + 1,
                updated_at=now,
            )
            state = state.model_copy(
                update={"status": "published", "revision": state.revision + 1, "updated_at": now}
            )
            row.revision, row.payload = skill.revision, _json(skill)
            version_row.state_revision, version_row.state_payload = state.revision, _json(state)
            _audit(
                session,
                actor_id,
                "publish",
                skill_id,
                now,
                {
                    "pin": version.skill_pin.model_dump(),
                    "revision": skill.revision,
                    "trial_run_id": state.trial_run_id,
                },
            )
            session.commit()
        return skill

    def disable(
        self, skill_id: str, *, expected_revision: int, now: datetime, actor_id: str
    ) -> ManagedSkillV1:
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(ManagedSkillRow, skill_id)
            if row is None:
                raise ManagedSkillError("skill_not_found", status_code=404)
            current = ManagedSkillV1.model_validate(row.payload)
            if current.revision != expected_revision:
                raise ManagedSkillError("skill_revision_conflict", status_code=409)
            skill = current.model_copy(
                update={"enabled": False, "revision": current.revision + 1, "updated_at": now}
            )
            row.revision, row.payload = skill.revision, _json(skill)
            _audit(session, actor_id, "disable", skill_id, now, {"revision": skill.revision})
            session.commit()
        return skill

    def list_grants(self, skill_id: str) -> tuple[ManagedSkillGrantV1, ...]:
        with self._sessions() as session:
            return tuple(
                ManagedSkillGrantV1.model_validate(row.payload)
                for row in session.scalars(
                    select(ManagedSkillGrantRow)
                    .where(ManagedSkillGrantRow.skill_id == skill_id)
                    .order_by(ManagedSkillGrantRow.grant_id)
                )
            )

    def replace_grants(
        self,
        skill_id: str,
        grants: tuple[ManagedSkillGrantV1, ...],
        *,
        expected_revision: int,
        now: datetime,
        actor_id: str,
    ) -> ManagedSkillV1:
        if (
            len(grants) > 256
            or len({g.grant_id for g in grants}) != len(grants)
            or len({(g.subject_type, g.subject_id) for g in grants}) != len(grants)
        ):
            raise ManagedSkillError("skill_grants_invalid")
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(ManagedSkillRow, skill_id)
            if row is None:
                raise ManagedSkillError("skill_not_found", status_code=404)
            if row.revision != expected_revision:
                raise ManagedSkillError("skill_revision_conflict", status_code=409)
            current = ManagedSkillV1.model_validate(row.payload)
            skill = current.model_copy(update={"revision": current.revision + 1, "updated_at": now})
            previous = [
                value.payload
                for value in session.scalars(
                    select(ManagedSkillGrantRow).where(ManagedSkillGrantRow.skill_id == skill_id)
                )
            ]
            session.execute(
                delete(ManagedSkillGrantRow).where(ManagedSkillGrantRow.skill_id == skill_id)
            )
            for grant in grants:
                session.add(
                    ManagedSkillGrantRow(
                        skill_id=skill_id, grant_id=grant.grant_id, payload=_json(grant)
                    )
                )
            row.revision, row.payload = skill.revision, _json(skill)
            _audit(
                session,
                actor_id,
                "grants.replace",
                skill_id,
                now,
                {
                    "revision": skill.revision,
                    "previous": previous,
                    "current": [_json(grant) for grant in grants],
                },
            )
            session.commit()
        return skill

    def create_run(self, record: ManagedSkillRunV1) -> tuple[ManagedSkillRunV1, bool]:
        record = ManagedSkillRunV1.model_validate(record.model_dump())
        if record.status != "queued" or record.revision != 1:
            raise ManagedSkillError("skill_run_initial_state_invalid")
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            existing = session.scalar(
                select(ManagedSkillRunRow).where(
                    ManagedSkillRunRow.actor_id == record.actor_id,
                    ManagedSkillRunRow.workspace_id == record.workspace_id,
                    ManagedSkillRunRow.session_id == record.session_id,
                    ManagedSkillRunRow.idempotency_key == record.idempotency_key,
                )
            )
            if existing is not None:
                previous = ManagedSkillRunV1.model_validate(existing.payload)
                if (previous.payload_hash, previous.skill_pin, previous.mode) != (
                    record.payload_hash,
                    record.skill_pin,
                    record.mode,
                ):
                    raise ManagedSkillError("skill_run_idempotency_conflict", status_code=409)
                return previous, False
            version, _ = _version_values(
                _version(session, record.skill_pin.skill_id, record.skill_pin.revision)
            )
            if version.skill_pin != record.skill_pin:
                raise ManagedSkillError("skill_pin_mismatch", status_code=409)
            record = record.model_copy(
                update={
                    "events": (
                        ManagedSkillRunEventV1(status="queued", occurred_at=record.created_at),
                    )
                }
            )
            session.add(
                ManagedSkillRunRow(
                    run_id=record.run_id,
                    skill_id=record.skill_pin.skill_id,
                    version_revision=record.skill_pin.revision,
                    actor_id=record.actor_id,
                    workspace_id=record.workspace_id,
                    session_id=record.session_id,
                    idempotency_key=record.idempotency_key,
                    revision=record.revision,
                    updated_at=record.updated_at.isoformat(),
                    payload=_json(record),
                )
            )
            _audit(
                session,
                record.actor_id,
                "run.queued",
                record.skill_pin.skill_id,
                record.created_at,
                {
                    "run_id": record.run_id,
                    "pin": record.skill_pin.model_dump(),
                    "trace_id": record.trace_id,
                },
            )
            try:
                session.commit()
            except IntegrityError as exc:
                raise ManagedSkillError("skill_run_conflict", status_code=409) from exc
        return record, True

    def get_run(self, run_id: str) -> ManagedSkillRunV1:
        with self._sessions() as session:
            row = session.get(ManagedSkillRunRow, run_id)
            if row is None:
                raise ManagedSkillError("skill_run_not_found", status_code=404)
            return ManagedSkillRunV1.model_validate(row.payload)

    def list_runs(
        self, *, skill_id: str | None = None, actor_id: str | None = None, limit: int = 100
    ) -> tuple[ManagedSkillRunV1, ...]:
        query = select(ManagedSkillRunRow)
        if skill_id is not None:
            query = query.where(ManagedSkillRunRow.skill_id == skill_id)
        if actor_id is not None:
            query = query.where(ManagedSkillRunRow.actor_id == actor_id)
        with self._sessions() as session:
            return tuple(
                ManagedSkillRunV1.model_validate(row.payload)
                for row in session.scalars(
                    query.order_by(
                        ManagedSkillRunRow.updated_at.desc(), ManagedSkillRunRow.run_id
                    ).limit(min(max(limit, 1), 200))
                )
            )

    def transition_run(
        self,
        run_id: str,
        *,
        expected_revision: int,
        status: SkillRunStatus,
        now: datetime,
        artifacts: tuple[ManagedSkillArtifactV1, ...] = (),
        error_code: str | None = None,
    ) -> ManagedSkillRunV1:
        with self._sessions() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            row = session.get(ManagedSkillRunRow, run_id)
            if row is None:
                raise ManagedSkillError("skill_run_not_found", status_code=404)
            old = ManagedSkillRunV1.model_validate(row.payload)
            if old.revision != expected_revision:
                raise ManagedSkillError("skill_run_revision_conflict", status_code=409)
            if status not in SKILL_RUN_TRANSITIONS.get(old.status, frozenset()):
                raise ManagedSkillError("skill_run_transition_invalid", status_code=409)
            record = ManagedSkillRunV1.model_validate(
                {
                    **old.model_dump(),
                    "status": status,
                    "revision": old.revision + 1,
                    "updated_at": now,
                    "error_code": error_code,
                    "artifacts": artifacts,
                    "events": (
                        *old.events,
                        ManagedSkillRunEventV1(
                            status=status, occurred_at=now, error_code=error_code
                        ),
                    ),
                }
            )
            row.revision, row.updated_at, row.payload = (
                record.revision,
                now.isoformat(),
                _json(record),
            )
            _audit(
                session,
                record.actor_id,
                f"run.{status}",
                record.skill_pin.skill_id,
                now,
                {
                    "run_id": record.run_id,
                    "trace_id": record.trace_id,
                    "error_code": error_code,
                    "revision": record.revision,
                },
            )
            session.commit()
        return record

    def list_interrupted_runs(self) -> tuple[ManagedSkillRunV1, ...]:
        """Startup-only scan; do not hide old unfinished work behind history limits."""
        with self._sessions() as session:
            return tuple(
                ManagedSkillRunV1.model_validate(row.payload)
                for row in session.scalars(
                    select(ManagedSkillRunRow)
                    .where(
                        ManagedSkillRunRow.payload["status"]
                        .as_string()
                        .in_(("queued", "running", "verifying", "cancelling"))
                    )
                    .order_by(ManagedSkillRunRow.run_id)
                )
            )


def _json(value):
    return value.model_dump(mode="json")


def _audit(
    session, actor_id: str, action: str, skill_id: str, now: datetime, metadata: dict
) -> None:
    session.add(
        UserActivityRow(
            user_id=actor_id,
            actor_user_id=actor_id,
            username="",
            action=f"managed_skill.{action}",
            module="managed_skills",
            outcome="success",
            detail=skill_id,
            metadata_json=metadata,
            created_at=now,
        )
    )


def _version(session, skill_id: str, revision: int) -> ManagedSkillVersionRow:
    row = session.get(ManagedSkillVersionRow, (skill_id, revision))
    if row is None:
        raise ManagedSkillError("skill_version_not_found", status_code=404)
    return row


def _version_values(row: ManagedSkillVersionRow):
    return (
        ManagedSkillVersionV1.model_validate(row.payload),
        ManagedSkillVersionStateV1.model_validate(row.state_payload),
    )
