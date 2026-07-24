"""Replaceable ports owned by the Analysis boundary."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.domain.agent_run.analysis_handoff import (
    AnalysisHandoffRequestV1,
    AnalysisHandoffResultV1,
)


@runtime_checkable
class AnalysisHandoffPort(Protocol):
    """Pure boundary port reusable from services or a future graph node."""

    def prepare(self, request: AnalysisHandoffRequestV1) -> AnalysisHandoffResultV1: ...
