"""Application boundary for context-quality rollout decisions."""

from __future__ import annotations

from dataclasses import dataclass

from app.core.config import Settings
from app.domain.context.quality import (
    ContextRolloutDecisionV1,
    decide_context_rollout,
)


@dataclass(frozen=True, slots=True)
class ContextQualityCutover:
    """Resolve one request without depending on storage or framework state."""

    settings: Settings

    def decide(self, *, subject_id: str) -> ContextRolloutDecisionV1:
        flags = self.settings.flags
        gate_id = self.settings.context_quality_gate_id.strip() or None
        return decide_context_rollout(
            enabled=flags.context_quality_cutover,
            mode=self.settings.context_budget_rollout_mode,
            subject_id=subject_id,
            canary_basis_points=self.settings.context_budget_canary_basis_points,
            gate_id=gate_id,
            gate_passed=(
                self.settings.context_quality_gate_passed
                and self.settings.context_quality_gate_owner_approved
                and gate_id is not None
            ),
            primary_approved=self.settings.context_budget_primary_approved,
            prerequisites_ready=(flags.context_budget_compiler and flags.context_budget_assembly),
        )
