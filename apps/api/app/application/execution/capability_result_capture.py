"""Request-local capture of one already-authorized capability result."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from app.application.conversation.legacy_capability_projector import (
    CapabilityId,
    LegacyCapabilityResult,
)


@dataclass(frozen=True)
class CapturedCapabilityResult:
    """Request-local value; never persisted or written to ordinary logs."""

    capability_id: CapabilityId
    result: LegacyCapabilityResult
    duration_ms: int
    completed_at: datetime


def capture_capability_result(
    capability_id: CapabilityId,
    result: LegacyCapabilityResult,
    *,
    duration_ms: int,
    completed_at: datetime | None = None,
) -> CapturedCapabilityResult:
    return CapturedCapabilityResult(
        capability_id=capability_id,
        result=result,
        duration_ms=max(0, int(duration_ms)),
        completed_at=completed_at or datetime.now(UTC),
    )
