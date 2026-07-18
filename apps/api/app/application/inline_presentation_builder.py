"""Build an inline projection from a VAS without re-reading evidence or memory."""

from __future__ import annotations

from app.domain.agent_run.delivery import InlinePresentation
from app.domain.agent_run.snapshot import VerifiedAnalysisSnapshot


class InlinePresentationBuilder:
    def build(self, snapshot: VerifiedAnalysisSnapshot) -> InlinePresentation:
        return InlinePresentation(
            summary="\n".join(claim.text for claim in snapshot.verified_claims),
            claim_texts=[claim.text for claim in snapshot.verified_claims],
            kpis=snapshot.kpis,
            charts=snapshot.chart_specs,
            table_previews=snapshot.table_previews,
            limitations=snapshot.limitations,
        )
