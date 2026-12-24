"""Pure adapter from sealed Analysis artifacts to AnalysisOutputEnvelopeV1."""

from __future__ import annotations

from collections import Counter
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
from app.domain.query_routing.knowledge_inventory import INVENTORY_MISSING_PREFIX
from app.domain.db.result_status import DB_RECORD_SOURCE_TIMESTAMP_UNKNOWN
from app.domain.agent_run.attachment_analysis_draft import (
    ATTACHMENT_CITATION_SCOPE_INFO,
    ATTACHMENT_SELECTED_RANGE_ONLY,
)
from app.domain.agent_run.attachment_document_proposal import attachment_record_from_view
from app.domain.agent_run.analysis_candidates import (
    ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE,
    ATTACHMENT_TABLE_EVIDENCE_LIMITED,
)

DB_RECORD_FRESHNESS_LIMITATION_MESSAGE = "来源未提供数据更新时间；以下为本次查询返回的记录。"


def _attachment_check_summary(snapshot: VerifiedAnalysisSnapshotV2) -> str | None:
    counts = Counter(item.reason_code for item in snapshot.rejected_claims)
    if not any(code.startswith("ATTACHMENT_") for code in counts):
        return None
    groups = [
        ("缺少原文支持", counts.pop("ATTACHMENT_SEMANTIC_NOT_ENTAILED", 0)),
        (
            "未取得有效核验回执",
            sum(
                counts.pop("ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_" + suffix, 0)
                for suffix in ("INVALID", "EMPTY", "INCOMPLETE")
            ),
        ),
        ("核验回执引用超出所选依据", counts.pop("ATTACHMENT_SEMANTIC_VERIFIER_SCOPE_MISMATCH", 0)),
        ("核验超时", counts.pop("ATTACHMENT_SEMANTIC_VERIFIER_TIMEOUT", 0)),
        (
            "超出核验预算",
            sum(
                counts.pop(code, 0)
                for code in (
                    "ATTACHMENT_SEMANTIC_VERIFIER_INPUT_BUDGET_EXCEEDED",
                    "ATTACHMENT_SEMANTIC_VERIFIER_OUTPUT_BUDGET_EXCEEDED",
                    "ATTACHMENT_SEMANTIC_VERIFICATION_BUDGET_EXCEEDED",
                )
            ),
        ),
        ("核验服务不可用", counts.pop("ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_UNAVAILABLE", 0)),
    ]
    groups.append(("未通过其他核验要求", sum(counts.values())))
    return (
        "；".join(f"{count} 项{label}" for label, count in groups if count) + "。相关内容未交付。"
    )


_LIMITATION_MESSAGES = {
    "SALES_REPORT_EVIDENCE_LIMITED": "当前销售记录仅支持正文所列结论，待核对项见正文。",
    ATTACHMENT_TABLE_EVIDENCE_LIMITED: "附件表格证据不足，未返回未经核实的统计值。",
    "ATTACHMENT_REQUEST_COVERAGE_UNAVAILABLE": "本次未能完成请求覆盖核对，以下内容不能视为已完整回答全部要求。",
    "ATTACHMENT_REQUEST_COVERAGE_INCOMPLETE": "本次仅交付已核验的部分内容，尚未完成的请求列在下方。",
    ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE: "当前已核验材料不足以回答该问题。",
    ATTACHMENT_SELECTED_RANGE_ONLY: "正文中的陈述仅与引用的原文片段逐条核对。附件读取进度可在执行详情中查看。",
    ATTACHMENT_CITATION_SCOPE_INFO: "已核对本次请求；引用标明各项结论的原文依据。",
    DB_RECORD_SOURCE_TIMESTAMP_UNKNOWN: DB_RECORD_FRESHNESS_LIMITATION_MESSAGE,
    "RESULT_TRUNCATED": "结果已按当前查询的返回行数上限截断，仅展示本次允许交付的记录。",
    "KNOWLEDGE_SOURCE_UNAVAILABLE": "知识源暂时不可用，暂时无法生成可靠回答。",
    "KNOWLEDGE_SOURCES_PARTIALLY_UNAVAILABLE": "部分知识源暂时不可用，回答基于当前可用资料。",
    "ANALYSIS_SEMANTIC_VERIFICATION_INCOMPLETE": ("部分内容未取得完整核验结果。"),
    "ANALYSIS_CANDIDATE_CLAIMS_REJECTED": "已移除缺少证据支持或不满足证据约束的候选内容。",
    "CANDIDATE_LIMITATIONS_PRESENT": "本次使用的资料存在限制，请结合下列说明阅读。",
    "FRESHNESS_UNKNOWN_NOT_COVERED": "部分资料未提供更新时间，无法核实其时效性。",
    "SOURCE_FRESHNESS_NOT_EXPOSED": "数据来源未提供更新时间。",
    "REQUIREMENT_ONLY_PARTIALLY_USABLE": "部分证据存在使用限制。",
    "ANALYSIS_DATA_AS_OF_UNKNOWN": "无法确定本次分析所依据数据的截至时间。",
    "DELTA_BUDGET_UNAVAILABLE": "本次未追加检索，回答基于已取得并核验的证据。",
    "PUBLIC_WEB_SNIPPET_ONLY": "当前回答依据搜索结果摘要，打开引用来源可查看网页原文。",
    "PUBLIC_WEB_SEARCH_PARTIAL": "搜索服务仅返回了部分可用结果。",
    "PUBLIC_WEB_FETCH_FAILED": "部分网页正文暂时无法读取。",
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

        messages = dict(_LIMITATION_MESSAGES)
        summary = _attachment_check_summary(snapshot)
        if summary:
            messages["ANALYSIS_CANDIDATE_CLAIMS_REJECTED"] = summary
        limitations = tuple(
            AnalysisLimitationV1(
                limitation_id=_stable_id(
                    "analysis-limitation",
                    {
                        "snapshot_id": snapshot.verified_snapshot_id,
                        "text": text,
                    },
                ),
                code=(
                    "KNOWLEDGE_INVENTORY_FACET_MISSING"
                    if text.startswith(INVENTORY_MISSING_PREFIX)
                    else text
                    if text in _LIMITATION_MESSAGES
                    else "ANALYSIS_LIMITATION_LEGACY_TEXT"
                ),
                message=(
                    f"{text[len(INVENTORY_MISSING_PREFIX) :]}：暂无足够证据说明已收录哪些资料。"
                    if text.startswith(INVENTORY_MISSING_PREFIX)
                    else messages.get(text, text)
                ),
                severity="info" if text == ATTACHMENT_CITATION_SCOPE_INFO else "warning",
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
            verified_data_views=verified_data_views
            if all(attachment_record_from_view(view) is not None for view in verified_data_views)
            else tuple(sorted(verified_data_views, key=lambda item: item.data_view_id)),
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
