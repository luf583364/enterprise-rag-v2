"""Deterministic answer-only projection from verified claims."""

from __future__ import annotations

from app.domain.agent_run.snapshot import VerifiedAnalysisSnapshot


class AnswerComposer:
    def compose(self, snapshot: VerifiedAnalysisSnapshot) -> str:
        parts = [claim.text for claim in snapshot.verified_claims]
        if snapshot.limitations:
            parts.append("限制：" + "；".join(snapshot.limitations))
        return "\n".join(parts)
