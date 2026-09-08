"""Pure adapter from sealed Analysis artifacts to AnalysisOutputEnvelopeV1."""

from __future__ import annotations

from datetime import datetime

from app.domain.agent_run.analysis_handoff import AnalysisHandoffResultV2
from app.domain.agent_run.analysis_output import (
    AnalysisLimitationV1,
    AnalysisOutputEnvelopeV1,
    VerifiedDataViewV1,
)
from app.domain.agent_run.analysis_verification import AnalysisSnapshotBuildResultV2
from app.domain.agent_run.claims import VerifiedAnalysisSnapshotV2
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.query_routing.hashing import canonical_sha256

_LIMITATION_MESSAGES = {
    "KNOWLEDGE_SOURCE_UNAVAILABLE": "知识源暂时不可用，暂时无法生成可靠回答。",
    "KNOWLEDGE_SOURCES_PARTIALLY_UNAVAILABLE": "部分知识源暂时不可用，回答基于当前可用资料。",
    "ANALYSIS_SEMANTIC_VERIFICATION_INCOMPLETE": (
        "部分内容未能在本次服务或预算范围内完成核验，当前仅交付已核验的内容。"
    ),
    "ANALYSIS_CANDIDATE_CLAIMS_REJECTED": "已移除缺少证据支持或不满足证据约束的候选内容。",
}


class AnalysisOutputAdapterV1:
    """Close Analysis output without querying Evidence, tools, or persistence."""

    def adapt(
        self,
        handoff: AnalysisHandoffResultV2,
        snapshot_result: AnalysisSnapshotBuildResultV2,
        *,
        verified_data_views: tuple[VerifiedDataViewV1, ...] = (),
        produced_at: datetime,
    ) -> AnalysisOutputEnvelopeV1:
        if produced_at.tzinfo is None or produced_at.utcoffset() is None:
            raise ValueError("Analysis output produced_at must be timezone-aware")
        if produced_at < handoff.decision.decided_at:
            raise ValueError("Analysis output cannot predate the Analysis handoff")

        decision = handoff.decision
        accepted = decision.outcome in {"accepted", "accepted_with_limitations"}
        if not accepted:
            if verified_data_views:
                raise ValueError("terminal Analysis handoff cannot carry verified data views")
            return self._terminal_output(
                handoff,
                outcome="refused",
                reason_codes=(
                    "ANALYSIS_OUTPUT_HANDOFF_NOT_ACCEPTED",
                    *decision.reason_codes,
                ),
                produced_at=produced_at,
            )
        if handoff.analysis_input is None:
            raise ValueError("accepted Analysis handoff requires Analysis input")

        if snapshot_result.outcome == "not_ready":
            if verified_data_views:
                raise ValueError("not-ready Analysis output cannot carry verified data views")
            return self._terminal_output(
                handoff,
                outcome="not_ready",
                reason_codes=snapshot_result.reason_codes,
                produced_at=produced_at,
            )
        if snapshot_result.outcome == "refused":
            if verified_data_views:
                raise ValueError("refused Analysis output cannot carry verified data views")
            return self._terminal_output(
                handoff,
                outcome="refused",
                reason_codes=snapshot_result.reason_codes,
                produced_at=produced_at,
            )

        snapshot = snapshot_result.snapshot
        if snapshot is None:
            raise ValueError("built Analysis Snapshot result requires a Snapshot")
        _validate_snapshot_authority(handoff, snapshot)
        _validate_data_view_closure(snapshot, verified_data_views)

        limitations = tuple(
            AnalysisLimitationV1(
                limitation_id=_stable_id(
                    "analysis-limitation",
                    {
                        "snapshot_id": snapshot.verified_snapshot_id,
                        "text": text,
                    },
                ),
                code=(text if text in _LIMITATION_MESSAGES else "ANALYSIS_LIMITATION_LEGACY_TEXT"),
                message=_LIMITATION_MESSAGES.get(text, text),
                severity="warning",
            )
            for text in snapshot.limitations
        )
        outcome = "deliverable_with_limitations" if limitations else "deliverable"
        snapshot_ref = ArtifactRef(
            artifact_id=snapshot.verified_snapshot_id,
            revision=1,
            artifact_hash=snapshot.snapshot_hash,
        )
        values = {
            "handoff_result_ref": handoff.to_ref().model_dump(mode="json"),
            "snapshot_ref": snapshot_ref.model_dump(mode="json"),
            "data_view_hashes": tuple(
                item.content_hash
                for item in sorted(verified_data_views, key=lambda item: item.data_view_id)
            ),
            "produced_at": produced_at.isoformat(),
        }
        return AnalysisOutputEnvelopeV1.create(
            analysis_output_id=_stable_id("analysis-output", values),
            request_ref=decision.request_ref,
            plan_ref=decision.plan_ref,
            scope_grant_ref=decision.scope_grant_ref,
            runtime_ref=decision.runtime_ref,
            verified_snapshot_ref=snapshot_ref,
            verified_snapshot_hash=snapshot.snapshot_hash,
            outcome=outcome,
            verified_data_views=tuple(
                sorted(verified_data_views, key=lambda item: item.data_view_id)
            ),
            limitations=limitations,
            reason_codes=(
                "ANALYSIS_OUTPUT_VERIFIED_LIMITED" if limitations else "ANALYSIS_OUTPUT_VERIFIED",
            ),
            data_as_of=snapshot.data_as_of,
            produced_at=produced_at,
        )

    @staticmethod
    def _terminal_output(
        handoff: AnalysisHandoffResultV2,
        *,
        outcome: str,
        reason_codes: tuple[str, ...],
        produced_at: datetime,
    ) -> AnalysisOutputEnvelopeV1:
        decision = handoff.decision
        unique_reasons = tuple(dict.fromkeys(reason_codes))
        values = {
            "handoff_result_ref": handoff.to_ref().model_dump(mode="json"),
            "outcome": outcome,
            "reason_codes": unique_reasons,
            "produced_at": produced_at.isoformat(),
        }
        return AnalysisOutputEnvelopeV1.create(
            analysis_output_id=_stable_id("analysis-output", values),
            request_ref=decision.request_ref,
            plan_ref=decision.plan_ref,
            scope_grant_ref=decision.scope_grant_ref,
            runtime_ref=decision.runtime_ref,
            outcome=outcome,
            reason_codes=unique_reasons,
            produced_at=produced_at,
        )


def _validate_snapshot_authority(
    handoff: AnalysisHandoffResultV2,
    snapshot: VerifiedAnalysisSnapshotV2,
) -> None:
    decision = handoff.decision
    analysis_input = handoff.analysis_input
    if analysis_input is None:
        raise ValueError("Analysis Snapshot authority requires Analysis input")
    comparisons = (
        (snapshot.request_ref, decision.request_ref, "request ref"),
        (snapshot.plan_ref, decision.plan_ref, "plan ref"),
        (snapshot.evidence_bundle_ref, decision.evidence_bundle_ref, "Evidence Bundle ref"),
        (
            snapshot.sufficiency_decision_ref,
            decision.sufficiency_decision_ref,
            "Sufficiency Decision ref",
        ),
    )
    for actual, expected, label in comparisons:
        if actual != expected:
            raise ValueError(f"Analysis Snapshot {label} mismatch")
    if snapshot.directive_id != decision.directive_ref.directive_id:
        raise ValueError("Analysis Snapshot Directive mismatch")
    if snapshot.directive_id != analysis_input.directive.directive_id:
        raise ValueError("Analysis Snapshot input Directive mismatch")


def _validate_data_view_closure(
    snapshot: VerifiedAnalysisSnapshotV2,
    views: tuple[VerifiedDataViewV1, ...],
) -> None:
    evidence_ids = {item.evidence_id for item in snapshot.evidence_refs}
    calculation_ids = {item.calculation_id for item in snapshot.calculations}
    matrix_ids = {item.matrix_id for item in snapshot.comparison_matrices}
    if len({item.data_view_id for item in views}) != len(views):
        raise ValueError("Analysis Data View IDs must be unique")
    for view in views:
        if not set(view.source_calculation_ids) <= calculation_ids:
            raise ValueError("Analysis Data View references undeclared calculation")
        if view.source_matrix_ref is not None and view.source_matrix_ref not in matrix_ids:
            raise ValueError("Analysis Data View references undeclared comparison matrix")
        for row in view.rows:
            for cell in row.cells:
                if not set(cell.evidence_ids) <= evidence_ids:
                    raise ValueError("Analysis Data View references undeclared Evidence")
                if cell.calculation_id is not None and cell.calculation_id not in calculation_ids:
                    raise ValueError("Analysis Data View cell references undeclared calculation")


def _stable_id(prefix: str, value: object) -> str:
    return f"{prefix}-{canonical_sha256(value)[:24]}"
