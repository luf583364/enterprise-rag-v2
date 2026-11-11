"""Small periodic trigger for durable governed report schedules."""

from __future__ import annotations

import asyncio
import logging

from app.application.reporting.report_schedule_coordinator import ReportScheduleCoordinator

logger = logging.getLogger(__name__)


class ReportScheduleWorker:
    def __init__(
        self,
        *,
        coordinator: ReportScheduleCoordinator,
        organization_id: str,
        interval_seconds: float = 60.0,
    ) -> None:
        if interval_seconds <= 0 or interval_seconds > 3_600:
            raise ValueError("report schedule scan interval must be within one hour")
        self._coordinator = coordinator
        self._organization_id = organization_id
        self._interval_seconds = interval_seconds
        self._stop = asyncio.Event()

    async def run(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.to_thread(
                    self._coordinator.advance_due,
                    organization_id=self._organization_id,
                )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("governed report schedule scan failed")
            try:
                await asyncio.wait_for(
                    self._stop.wait(),
                    timeout=self._interval_seconds,
                )
            except TimeoutError:
                continue

    async def stop(self) -> None:
        self._stop.set()


__all__ = ["ReportScheduleWorker"]
