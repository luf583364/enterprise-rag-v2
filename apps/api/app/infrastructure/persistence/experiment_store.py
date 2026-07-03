"""P3-1: experiment-run storage. `ExperimentRun` (schemas/console.py) is stored
verbatim as JSON — this table is a durability layer for the offline experiment
runner's own output, never written to or read from the live chat path (iron
law #5). In-memory and sqlite versions share the same three-method surface
(`add`/`list`/`get`) so `application/experiment_service.py` never branches on
persistence backend, matching the pattern established in P0-1/P1-1."""

from __future__ import annotations

from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import ExperimentRunRow
from app.schemas.console import ExperimentRun
from sqlalchemy import select


class InMemoryExperimentStore:
    def __init__(self) -> None:
        self._runs: list[ExperimentRun] = []

    def add(self, run: ExperimentRun) -> None:
        self._runs.insert(0, run)

    def list(self) -> list[ExperimentRun]:
        return list(self._runs)

    def get(self, run_id: str) -> ExperimentRun | None:
        return next((run for run in self._runs if run.id == run_id), None)


class SqliteExperimentStore:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def add(self, run: ExperimentRun) -> None:
        with self._sessions() as session:
            session.add(
                ExperimentRunRow(
                    run_id=run.id,
                    created_at=run.created_at,
                    payload_json=run.model_dump(mode="json", by_alias=True),
                )
            )
            session.commit()

    def list(self) -> list[ExperimentRun]:
        with self._sessions() as session:
            rows = session.scalars(
                select(ExperimentRunRow).order_by(ExperimentRunRow.created_at.desc())
            ).all()
            return [ExperimentRun.model_validate(row.payload_json) for row in rows]

    def get(self, run_id: str) -> ExperimentRun | None:
        with self._sessions() as session:
            row = session.get(ExperimentRunRow, run_id)
            return ExperimentRun.model_validate(row.payload_json) if row is not None else None
