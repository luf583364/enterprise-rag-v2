"""Read-only authorization-governance review contracts.

These objects describe control-plane observations.  They are deliberately not
authorization inputs and cannot be converted into a ScopeGrant.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class AccessReviewSeverity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    HIGH = "HIGH"
    BLOCKER = "BLOCKER"


class AccessReviewCategory(str, Enum):
    SECURITY = "SECURITY"
    DATA_GOVERNANCE = "DATA_GOVERNANCE"
    LEGACY_COMPATIBILITY = "LEGACY_COMPATIBILITY"
    EXPIRY = "EXPIRY"
    OPERATIONAL = "OPERATIONAL"


@dataclass(frozen=True, slots=True)
class AccessReviewFinding:
    code: str
    severity: AccessReviewSeverity
    category: AccessReviewCategory
    subject_id: str | None
    resource_id: str | None
    summary: str
    evidence: tuple[str, ...]
    recommended_action: str


@dataclass(frozen=True, slots=True)
class AccessReviewReport:
    evaluated_at: datetime
    evaluated_revision: int
    findings: tuple[AccessReviewFinding, ...]


@dataclass(frozen=True, slots=True)
class CutoverReadiness:
    status: str
    runtime_mode: str
    evaluated_at: datetime
    evaluated_revision: int
    blocker_codes: tuple[str, ...]
    high_impact_count: int
    unexpected_count: int
