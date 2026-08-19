"""Framework-neutral Evidence -> Analysis runner used by passive Shadow."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from time import perf_counter_ns

from app.application.analysis_handoff_service import (
    AnalysisHandoffService,
    AnalysisHandoffServiceV2,
)
from app.application.analysis_directive_service import resolve_analysis_output_shapes
from app.application.analysis_state_projector import project_analysis_state
from app.application.claim_verifier_v2 import ClaimVerifierV2
from app.application.evidence_bundle_reader import EvidenceBundleReader
from app.application.document_table_data_view_projector_v1 import (
    DocumentTableDataViewProjectorV1,
)
from app.application.legacy_capability_projector import LegacyCapabilityProjection
from app.application.structural_analysis_strategy import StructuralAnalysisStrategy
from app.application.verified_snapshot_builder_v2 import VerifiedSnapshotBuilderV2
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_handoff import (
    AnalysisHandoffRequestV1,
    AnalysisHandoffRequestV2,
    AnalysisHandoffResultV2,
)
from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.agent_run.delivery_ports import (
    DeliveryShadowObserverPort,
    ServerCatalogConsumerV1,
)
from app.domain.agent_run.evidence import GovernedEvidenceBundle
from app.domain.agent_run.sufficiency import EvidenceSufficiencyDecision
from app.domain.observability.analysis_shadow import (
    AnalysisShadowComparisonRecord,
    AnalysisShadowDirectiveProjection,
    AnalysisShadowEvidenceProjection,
    AnalysisShadowLegacyProjection,
    AnalysisShadowOutputProjection,
    AnalysisShadowStageProjection,
)
from app.domain.query_routing.analysis_directive import (
    AnalysisDirective,
    AnalysisDirectiveDecision,
    AnalysisKind,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan import RoutePlan

logger = logging.getLogger(__name__)

_GOAL_ANALYSIS_KIND: dict[str, AnalysisKind] = {
    "knowledge.question_answer": "grounded_answer",
    "business.order.lookup": "grounded_answer",
    "business.descriptive_analysis": "descriptive_analysis",
    "business.comparison": "comparison",
    "delivery.report_request": "report",
}
_KIND_PRIORITY: tuple[AnalysisKind, ...] = (
    "report",
    "comparison",
    "descriptive_analysis",
    "document_analysis",
    "grounded_answer",
)


@dataclass(frozen=True)
class AnalysisDirectiveResolution:
    directive: AnalysisDirective | None
    reason_codes: tuple[str, ...]


class RoutePlanAnalysisDirectiveResolver:
    """Resolve only governed RoutePlan and admitted Evidence fields.

    It never parses the natural-language query.  Until RoutePlan publishes a
    first-class AnalysisDirective, comparison dimensions are inventoried from
    admitted typed Evidence and explicitly marked as a Shadow fallback.
    """

    def resolve(
        self,
        route_plan: RoutePlan,
        evidence: GovernedEvidenceBundle,
        *,
        analysis_directive: AnalysisDirective | None = None,
        analysis_directive_decision: AnalysisDirectiveDecision | None = None,
    ) -> AnalysisDirectiveResolution:
        if analysis_directive_decision is not None:
            if analysis_directive_decision.outcome != "ready":
                return AnalysisDirectiveResolution(
                    directive=None,
                    reason_codes=analysis_directive_decision.reason_codes,
                )
            if (
                analysis_directive is None
                or analysis_directive_decision.route_plan_id != route_plan.route_plan_id
                or analysis_directive_decision.route_plan_revision != route_plan.revision
                or analysis_directive_decision.directive_ref != analysis_directive.to_ref()
            ):
                return AnalysisDirectiveResolution(
                    directive=None,
                    reason_codes=("ANALYSIS_ROUTING_DIRECTIVE_ARTIFACT_MISMATCH",),
                )
            return AnalysisDirectiveResolution(
                directive=analysis_directive,
                reason_codes=(
                    "ANALYSIS_DIRECTIVE_CONSUMED_FROM_ROUTING",
                    *analysis_directive.reason_codes,
                ),
            )
        reader = EvidenceBundleReader(evidence)
        kinds = {
            _GOAL_ANALYSIS_KIND[goal.goal_type]
            for goal in route_plan.goals
            if goal.goal_type in _GOAL_ANALYSIS_KIND
        }
        if not kinds:
            return AnalysisDirectiveResolution(
                directive=None,
                reason_codes=("ANALYSIS_ROUTE_GOAL_NOT_SUPPORTED",),
            )
        analysis_kind = next(kind for kind in _KIND_PRIORITY if kind in kinds)
        subjects = reader.subject_refs()
        dimensions = reader.dimension_ids() if analysis_kind == "comparison" else ()
        if analysis_kind == "comparison" and len(subjects) < 2:
            return AnalysisDirectiveResolution(
                directive=None,
                reason_codes=("ANALYSIS_ROUTE_COMPARISON_SUBJECTS_MISSING",),
            )
        if analysis_kind == "comparison" and not dimensions:
            return AnalysisDirectiveResolution(
                directive=None,
                reason_codes=("ANALYSIS_ROUTE_COMPARISON_DIMENSIONS_MISSING",),
            )
        output_shapes = resolve_analysis_output_shapes(route_plan, analysis_kind)
        fingerprint = canonical_sha256(
            {
                "route_plan_id": route_plan.route_plan_id,
                "route_plan_revision": route_plan.revision,
                "analysis_kind": analysis_kind,
                "goal_refs": [goal.goal_id for goal in route_plan.goals],
                "subjects": subjects,
                "dimensions": dimensions,
                "output_shapes": output_shapes,
            }
        )
        reasons = ["ANALYSIS_DIRECTIVE_RESOLVED_FROM_GOVERNED_ROUTE"]
        if analysis_kind == "comparison":
            reasons.append("ANALYSIS_DIMENSIONS_INVENTORIED_FROM_ADMITTED_EVIDENCE")
        return AnalysisDirectiveResolution(
            directive=AnalysisDirective(
                directive_id=f"analysis-directive-{fingerprint[:24]}",
                analysis_kind=analysis_kind,
                resolved_query=route_plan.query_resolution.effective_query,
                goal_refs=tuple(goal.goal_id for goal in route_plan.goals),
                subject_refs=subjects if analysis_kind == "comparison" else (),
                dimension_ids=dimensions,
                requested_output_shapes=output_shapes,
                derivation="legacy_fallback",
                reason_codes=tuple(reasons),
            ),
            reason_codes=tuple(reasons),
        )


class AnalysisShadowRunner:
    def __init__(
        self,
        *,
        retention_days: int = 30,
        max_claims: int = 256,
        max_comparison_cells: int = 4096,
        max_output_tokens: int = 8192,
        max_duration_ms: int = 15_000,
        resolver: RoutePlanAnalysisDirectiveResolver | None = None,
        strategy: StructuralAnalysisStrategy | None = None,
        verifier: ClaimVerifierV2 | None = None,
        snapshot_builder: VerifiedSnapshotBuilderV2 | None = None,
        data_view_projector: DocumentTableDataViewProjectorV1 | None = None,
        delivery_shadow: DeliveryShadowObserverPort | None = None,
    ) -> None:
        self._retention_days = retention_days
        self._budget = AnalysisBudget(
            max_claims=max_claims,
            max_comparison_cells=max_comparison_cells,
            max_output_tokens=max_output_tokens,
            max_duration_ms=max_duration_ms,
        )
        self._resolver = resolver or RoutePlanAnalysisDirectiveResolver()
        self._handoff_v1 = AnalysisHandoffService()
        self._handoff_v2 = AnalysisHandoffServiceV2()
        self._strategy = strategy or StructuralAnalysisStrategy()
        self._verifier = verifier or ClaimVerifierV2()
        self._snapshot_builder = snapshot_builder or VerifiedSnapshotBuilderV2()
        self._data_view_projector = data_view_projector or DocumentTableDataViewProjectorV1()
        self._delivery_shadow = delivery_shadow

    def run(
        self,
        *,
        route_plan: RoutePlan,
        evidence: GovernedEvidenceBundle,
        sufficiency: EvidenceSufficiencyDecision,
        legacy: LegacyCapabilityProjection,
        analysis_directive: AnalysisDirective | None = None,
        analysis_directive_decision: AnalysisDirectiveDecision | None = None,
        execution_evidence_comparison_id: str | None,
        observed_at: datetime,
        locale: str = "zh-CN",
        timezone: str = "Asia/Shanghai",
        delivery_view_consumer: Callable[[AnswerViewModelV1], None] | None = None,
        server_catalog_consumer: ServerCatalogConsumerV1 | None = None,
    ) -> AnalysisShadowComparisonRecord:
        stages: list[AnalysisShadowStageProjection] = []
        try:
            return self._run(
                route_plan=route_plan,
                evidence=evidence,
                sufficiency=sufficiency,
                legacy=legacy,
                analysis_directive=analysis_directive,
                analysis_directive_decision=analysis_directive_decision,
                execution_evidence_comparison_id=execution_evidence_comparison_id,
                observed_at=observed_at,
                locale=locale,
                timezone=timezone,
                stages=stages,
                delivery_view_consumer=delivery_view_consumer,
                server_catalog_consumer=server_catalog_consumer,
            )
        except Exception:
            failed_stage = {
                None: "directive",
                "directive": "handoff",
                "handoff": "candidate",
                "candidate": "verification",
                "verification": "snapshot",
                "snapshot": "snapshot",
            }[stages[-1].stage if stages else None]
            reasons = ("ANALYSIS_SHADOW_UNEXPECTED_FAILURE",)
            failed_projection = _stage(failed_stage, "failed", 0, reasons)
            if stages and stages[-1].stage == failed_stage:
                stages[-1] = failed_projection
            else:
                stages.append(failed_projection)
            return self._terminal_record(
                route_plan=route_plan,
                evidence=evidence,
                sufficiency=sufficiency,
                legacy=legacy,
                execution_evidence_comparison_id=execution_evidence_comparison_id,
                observed_at=observed_at,
                stages=stages,
                verdict="shadow_error",
                reason_codes=reasons,
                outcome="failed",
                directive=analysis_directive,
            )

    def _run(
        self,
        *,
        route_plan: RoutePlan,
        evidence: GovernedEvidenceBundle,
        sufficiency: EvidenceSufficiencyDecision,
        legacy: LegacyCapabilityProjection,
        analysis_directive: AnalysisDirective | None,
        analysis_directive_decision: AnalysisDirectiveDecision | None,
        execution_evidence_comparison_id: str | None,
        observed_at: datetime,
        locale: str,
        timezone: str,
        stages: list[AnalysisShadowStageProjection],
        delivery_view_consumer: Callable[[AnswerViewModelV1], None] | None,
        server_catalog_consumer: ServerCatalogConsumerV1 | None,
    ) -> AnalysisShadowComparisonRecord:
        reader = EvidenceBundleReader(evidence)
        resolution, elapsed = _timed(
            lambda: self._resolver.resolve(
                route_plan,
                evidence,
                analysis_directive=analysis_directive,
                analysis_directive_decision=analysis_directive_decision,
            )
        )
        if resolution.directive is None:
            stages.append(
                _stage(
                    "directive",
                    "blocked",
                    elapsed,
                    resolution.reason_codes,
                )
            )
            return self._terminal_record(
                route_plan=route_plan,
                evidence=evidence,
                sufficiency=sufficiency,
                legacy=legacy,
                execution_evidence_comparison_id=execution_evidence_comparison_id,
                observed_at=observed_at,
                stages=stages,
                verdict="routing_gap",
                reason_codes=resolution.reason_codes,
            )
        directive = resolution.directive
        stages.append(
            _stage(
                "directive",
                "completed",
                elapsed,
                resolution.reason_codes,
                artifact_ref=directive.directive_id,
                artifact_hash=canonical_sha256(directive),
            )
        )
        if sufficiency.outcome not in {"sufficient", "stop_with_limitations"}:
            reasons = ("ANALYSIS_EVIDENCE_NOT_READY", *sufficiency.reason_codes)
            stages.append(_stage("handoff", "blocked", 0, reasons))
            return self._terminal_record(
                route_plan=route_plan,
                evidence=evidence,
                sufficiency=sufficiency,
                legacy=legacy,
                execution_evidence_comparison_id=execution_evidence_comparison_id,
                observed_at=observed_at,
                stages=stages,
                verdict="evidence_gap",
                reason_codes=reasons,
                analysis_kind=directive.analysis_kind,
                directive=directive,
            )

        idempotency_key = f"analysis-shadow:{route_plan.request_ref.request_id}"
        handoff_v2: AnalysisHandoffResultV2 | None = None
        if (
            analysis_directive_decision is not None
            and analysis_directive_decision.outcome == "ready"
            and analysis_directive_decision.route_plan_id == evidence.plan_ref.route_plan_id
            and analysis_directive_decision.route_plan_revision
            == evidence.plan_ref.route_plan_revision
        ):
            request_fingerprint = canonical_sha256(
                {
                    "idempotency_key": idempotency_key,
                    "bundle_hash": evidence.bundle_hash,
                    "decision_hash": sufficiency.decision_hash,
                    "directive_decision_hash": analysis_directive_decision.decision_hash,
                }
            )
            request = AnalysisHandoffRequestV2.create(
                handoff_request_id=(f"analysis-handoff-request-v2-{request_fingerprint[:24]}"),
                idempotency_key=idempotency_key,
                evidence=evidence,
                sufficiency_decision=sufficiency,
                directive_decision=analysis_directive_decision,
                directive=directive,
                budget=self._budget,
                limitations=reader.limitation_codes(),
                handoff_at=observed_at,
            )
            handoff, elapsed = _timed(lambda: self._handoff_v2.prepare(request))
            handoff_v2 = handoff
        else:
            request = AnalysisHandoffRequestV1(
                idempotency_key=idempotency_key,
                evidence=evidence,
                sufficiency_decision=sufficiency,
                directive=directive,
                budget=self._budget,
                limitations=reader.limitation_codes(),
                handoff_at=observed_at,
            )
            handoff, elapsed = _timed(lambda: self._handoff_v1.prepare(request))
        if handoff.analysis_input is None:
            stages.append(
                _stage(
                    "handoff",
                    "blocked",
                    elapsed,
                    handoff.decision.reason_codes,
                    artifact_ref=handoff.decision.handoff_decision_id,
                    artifact_hash=handoff.decision.decision_hash,
                )
            )
            return self._terminal_record(
                route_plan=route_plan,
                evidence=evidence,
                sufficiency=sufficiency,
                legacy=legacy,
                execution_evidence_comparison_id=execution_evidence_comparison_id,
                observed_at=observed_at,
                stages=stages,
                verdict="analysis_gap",
                reason_codes=handoff.decision.reason_codes,
                analysis_kind=directive.analysis_kind,
                directive=directive,
            )
        analysis_input = handoff.analysis_input
        stages.append(
            _stage(
                "handoff",
                (
                    "limited"
                    if handoff.decision.outcome == "accepted_with_limitations"
                    else "completed"
                ),
                elapsed,
                handoff.decision.reason_codes,
                artifact_ref=analysis_input.analysis_input_id,
                artifact_hash=analysis_input.analysis_input_hash,
            )
        )
        candidates, elapsed = _timed(lambda: self._strategy.propose(analysis_input))
        candidate_status = {
            "ready": "completed",
            "ready_with_limitations": "limited",
            "budget_exceeded": "blocked",
            "unsupported": "unsupported",
        }[candidates.outcome]
        stages.append(
            _stage(
                "candidate",
                candidate_status,
                elapsed,
                candidates.reason_codes,
                artifact_ref=candidates.candidate_set_id,
                artifact_hash=candidates.candidate_set_hash,
                item_count=(
                    len(candidates.claims)
                    + len(candidates.calculations)
                    + sum(len(matrix.cells) for matrix in candidates.comparison_matrices)
                ),
            )
        )
        verification, elapsed = _timed(lambda: self._verifier.verify(analysis_input, candidates))
        verification_status = {
            "verified": "completed",
            "verified_with_limitations": "limited",
            "budget_exceeded": "blocked",
            "refused": "blocked",
        }[verification.outcome]
        stages.append(
            _stage(
                "verification",
                verification_status,
                elapsed,
                verification.reason_codes,
                artifact_ref=verification.verification_result_id,
                artifact_hash=verification.verification_result_hash,
                item_count=len(verification.verified_claims),
            )
        )
        snapshot_result, elapsed = _timed(
            lambda: self._snapshot_builder.build(analysis_input, verification)
        )
        stages.append(
            _stage(
                "snapshot",
                "completed" if snapshot_result.outcome == "built" else "blocked",
                elapsed,
                snapshot_result.reason_codes,
                artifact_ref=(
                    snapshot_result.snapshot.verified_snapshot_id
                    if snapshot_result.snapshot is not None
                    else snapshot_result.build_result_id
                ),
                artifact_hash=(
                    snapshot_result.snapshot.snapshot_hash
                    if snapshot_result.snapshot is not None
                    else snapshot_result.build_result_hash
                ),
                item_count=(
                    len(snapshot_result.snapshot.verified_claims)
                    if snapshot_result.snapshot is not None
                    else 0
                ),
            )
        )
        project_analysis_state(
            candidates,
            verification,
            snapshot_result,
            idempotency_key=request.idempotency_key,
        )
        verified_data_views = ()
        if snapshot_result.snapshot is not None:
            try:
                verified_data_views = self._data_view_projector.project(
                    directive,
                    evidence,
                    snapshot_result.snapshot,
                )
            except Exception:
                # The typed table is an optional delivery shape.  Projection
                # failure retains the compatible answer, but is never silent.
                logger.exception(
                    "document table data-view projection failed",
                    extra={
                        "request_id": route_plan.request_ref.request_id,
                        "route_plan_id": route_plan.route_plan_id,
                    },
                )
                verified_data_views = ()
        if self._delivery_shadow is not None and handoff_v2 is not None:
            self._delivery_shadow.observe_best_effort(
                evidence=evidence,
                handoff=handoff_v2,
                snapshot_result=snapshot_result,
                verified_data_views=verified_data_views,
                locale=locale,
                timezone=timezone,
                observed_at=observed_at,
                view_model_consumer=delivery_view_consumer,
                server_catalog_consumer=server_catalog_consumer,
            )
        verdict = {
            "verified": "shadow_verified",
            "verified_with_limitations": "shadow_verified_with_limitations",
            "budget_exceeded": "budget_exceeded",
            "refused": (
                "not_comparable" if candidates.outcome == "unsupported" else "analysis_gap"
            ),
        }[verification.outcome]
        snapshot = snapshot_result.snapshot
        return self._record(
            route_plan=route_plan,
            evidence=evidence,
            sufficiency=sufficiency,
            legacy=legacy,
            execution_evidence_comparison_id=execution_evidence_comparison_id,
            observed_at=observed_at,
            stages=stages,
            analysis_kind=directive.analysis_kind,
            directive=directive,
            verdict=verdict,
            shadow=AnalysisShadowOutputProjection(
                outcome=verification.outcome,
                strategy_id=candidates.strategy_ref.strategy_id,
                strategy_version=candidates.strategy_ref.strategy_version,
                verified_claim_count=len(verification.verified_claims),
                rejected_claim_count=len(verification.rejected_claims),
                comparison_matrix_count=len(verification.comparison_matrices),
                calculation_count=len(verification.calculations),
                limitation_count=len(verification.limitations),
                snapshot=snapshot,
                reason_codes=verification.reason_codes,
            ),
        )

    def _terminal_record(
        self,
        *,
        route_plan: RoutePlan,
        evidence: GovernedEvidenceBundle,
        sufficiency: EvidenceSufficiencyDecision,
        legacy: LegacyCapabilityProjection,
        execution_evidence_comparison_id: str | None,
        observed_at: datetime,
        stages: list[AnalysisShadowStageProjection],
        verdict: str,
        reason_codes: tuple[str, ...],
        analysis_kind: AnalysisKind | None = None,
        outcome: str = "not_run",
        directive: AnalysisDirective | None = None,
    ) -> AnalysisShadowComparisonRecord:
        return self._record(
            route_plan=route_plan,
            evidence=evidence,
            sufficiency=sufficiency,
            legacy=legacy,
            execution_evidence_comparison_id=execution_evidence_comparison_id,
            observed_at=observed_at,
            stages=stages,
            analysis_kind=analysis_kind,
            directive=directive,
            verdict=verdict,
            shadow=AnalysisShadowOutputProjection(
                outcome=outcome,
                reason_codes=tuple(dict.fromkeys(reason_codes)),
            ),
        )

    def _record(
        self,
        *,
        route_plan: RoutePlan,
        evidence: GovernedEvidenceBundle,
        sufficiency: EvidenceSufficiencyDecision,
        legacy: LegacyCapabilityProjection,
        execution_evidence_comparison_id: str | None,
        observed_at: datetime,
        stages: list[AnalysisShadowStageProjection],
        analysis_kind: AnalysisKind | None,
        directive: AnalysisDirective | None,
        verdict: str,
        shadow: AnalysisShadowOutputProjection,
    ) -> AnalysisShadowComparisonRecord:
        evidence_projection = _evidence_projection(evidence, sufficiency)
        legacy_projection = _legacy_projection(legacy)
        directive_projection = _directive_projection(directive, stages)
        fingerprint = canonical_sha256(
            {
                "request_ref": evidence.request_ref.model_dump(mode="json"),
                "bundle_hash": evidence.bundle_hash,
                "decision_hash": sufficiency.decision_hash,
                "analysis_kind": analysis_kind,
                "directive": directive_projection.model_dump(mode="json"),
                "legacy": legacy_projection.model_dump(mode="json"),
                "shadow": shadow.model_dump(mode="json"),
                "stages": [stage.model_dump(mode="json") for stage in stages],
            }
        )
        return AnalysisShadowComparisonRecord(
            comparison_id=f"analysis-shadow-{fingerprint[:24]}",
            execution_evidence_comparison_id=execution_evidence_comparison_id,
            request_ref=evidence.request_ref,
            analysis_kind=analysis_kind,
            directive=directive_projection,
            legacy=legacy_projection,
            evidence=evidence_projection,
            shadow=shadow,
            stages=tuple(stages),
            verdict=verdict,
            created_at=observed_at,
            expires_at=observed_at + timedelta(days=self._retention_days),
        )


def _evidence_projection(
    bundle: GovernedEvidenceBundle,
    decision: EvidenceSufficiencyDecision,
) -> AnalysisShadowEvidenceProjection:
    reader = EvidenceBundleReader(bundle)
    statuses = [coverage.status for coverage in bundle.requirement_coverage]
    return AnalysisShadowEvidenceProjection(
        bundle_id=bundle.bundle_id,
        bundle_revision=bundle.revision,
        bundle_hash=bundle.bundle_hash,
        requirement_count=len(bundle.requirements),
        evidence_item_count=len(bundle.items),
        covered_requirement_count=statuses.count("covered"),
        limited_requirement_count=statuses.count("limited"),
        missing_requirement_count=sum(
            status in {"insufficient", "conflicted", "missing"} for status in statuses
        ),
        duplicate_group_count=len(bundle.duplicate_groups),
        conflict_count=len(bundle.conflicts),
        subject_count=len(reader.subject_refs()),
        dimension_count=len(reader.dimension_ids()),
        subject_refs=reader.subject_refs(),
        dimension_ids=reader.dimension_ids(),
        sufficiency_outcome=decision.outcome,
        reason_codes=decision.reason_codes,
    )


def _directive_projection(
    directive: AnalysisDirective | None,
    stages: list[AnalysisShadowStageProjection],
) -> AnalysisShadowDirectiveProjection:
    stage_reasons = stages[0].reason_codes if stages else ()
    if directive is None:
        return AnalysisShadowDirectiveProjection(
            source="unavailable",
            reason_codes=stage_reasons or ("ANALYSIS_DIRECTIVE_UNAVAILABLE",),
        )
    source = "legacy_fallback" if directive.derivation == "legacy_fallback" else "routing"
    return AnalysisShadowDirectiveProjection(
        source=source,
        directive_id=directive.directive_id,
        directive_hash=directive.directive_hash,
        analysis_kind=directive.analysis_kind,
        subject_refs=directive.subject_refs,
        dimension_ids=directive.dimension_ids,
        dimension_selectors=tuple(
            requirement.selector for requirement in directive.dimension_requirements
        ),
        time_scope=directive.time_scope,
        requested_output_shapes=directive.requested_output_shapes,
        reason_codes=tuple(dict.fromkeys((*stage_reasons, *directive.reason_codes))),
    )


def _legacy_projection(
    legacy: LegacyCapabilityProjection,
) -> AnalysisShadowLegacyProjection:
    fingerprint = canonical_sha256(
        {
            "capability_id": legacy.capability_id,
            "result_status": legacy.result_status,
            "dimensions": [item.model_dump(mode="json") for item in legacy.dimensions],
            "item_count": legacy.item_count,
            "data_access_count": legacy.data_access_count,
        }
    )
    return AnalysisShadowLegacyProjection(
        capability_id=legacy.capability_id,
        result_status=legacy.result_status,
        item_count=legacy.item_count,
        data_access_count=legacy.data_access_count,
        dimension_count=len(legacy.dimensions),
        result_fingerprint=fingerprint,
    )


def _stage(
    name: str,
    status: str,
    duration_ms: int,
    reason_codes: tuple[str, ...],
    *,
    artifact_ref: str | None = None,
    artifact_hash: str | None = None,
    item_count: int = 0,
) -> AnalysisShadowStageProjection:
    return AnalysisShadowStageProjection(
        stage=name,
        status=status,
        duration_ms=duration_ms,
        artifact_ref=artifact_ref,
        artifact_hash=artifact_hash,
        item_count=item_count,
        reason_codes=tuple(dict.fromkeys(reason_codes)),
    )


def _timed(operation):
    started = perf_counter_ns()
    result = operation()
    return result, max(0, (perf_counter_ns() - started) // 1_000_000)
