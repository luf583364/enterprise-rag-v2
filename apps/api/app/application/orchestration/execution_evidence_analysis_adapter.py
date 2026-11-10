"""Disposable adapter from the current Execution/Evidence result shape."""

from __future__ import annotations

from datetime import datetime

from app.application.orchestration.execution_evidence_orchestrator import (
    ExecutionEvidenceRunResult,
)
from app.domain.agent_run.analysis import AnalysisBudget, AnalysisDirective
from app.domain.agent_run.analysis_handoff import (
    AnalysisHandoffRequestV1,
    AnalysisHandoffRequestV2,
)
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.query_routing.analysis_directive import AnalysisDirectiveDecision


class ExecutionEvidenceAnalysisAdapter:
    """Translate current runtime output into the stable handoff contract."""

    @staticmethod
    def build_request(
        run_result: ExecutionEvidenceRunResult,
        *,
        directive: AnalysisDirective,
        budget: AnalysisBudget,
        idempotency_key: str,
        handoff_at: datetime,
        limitations: tuple[str, ...] = (),
    ) -> AnalysisHandoffRequestV1:
        bundle = _resolve_final_bundle(run_result)
        return AnalysisHandoffRequestV1(
            idempotency_key=idempotency_key,
            evidence=bundle,
            sufficiency_decision=run_result.final_decision,
            directive=directive,
            budget=budget,
            limitations=limitations,
            handoff_at=handoff_at,
        )


class ExecutionEvidenceAnalysisAdapterV2:
    """Translate current output without creating or rewriting Routing authority."""

    @staticmethod
    def build_request(
        run_result: ExecutionEvidenceRunResult,
        *,
        handoff_request_id: str,
        directive_decision: AnalysisDirectiveDecision,
        directive: AnalysisDirective,
        budget: AnalysisBudget,
        idempotency_key: str,
        handoff_at: datetime,
        limitations: tuple[str, ...] = (),
    ) -> AnalysisHandoffRequestV2:
        bundle = _resolve_final_bundle(run_result)
        return AnalysisHandoffRequestV2.create(
            handoff_request_id=handoff_request_id,
            idempotency_key=idempotency_key,
            evidence=bundle,
            sufficiency_decision=run_result.final_decision,
            directive_decision=directive_decision,
            directive=directive,
            budget=budget,
            limitations=limitations,
            handoff_at=handoff_at,
        )


def _resolve_final_bundle(run_result: ExecutionEvidenceRunResult):
    decision = run_result.final_decision
    matching = tuple(
        bundle
        for bundle in run_result.bundles
        if ArtifactRef(
            artifact_id=bundle.bundle_id,
            revision=bundle.revision,
            artifact_hash=bundle.bundle_hash,
        )
        == decision.bundle_ref
    )
    if len(matching) != 1:
        raise ValueError("final Sufficiency Decision must resolve to exactly one run Bundle")
    return matching[0]
