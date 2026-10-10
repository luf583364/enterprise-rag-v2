"""Verify provider-reported metadata from admitted news; no retrieval or IO."""

from dataclasses import dataclass
from datetime import datetime

from app.domain.agent_run.analysis import SufficiencyDecisionRef
from app.domain.agent_run.analysis_output import (
    AnalysisLimitationV1,
    AnalysisOutputEnvelopeV1,
    VerifiedDataCellV1,
    VerifiedDataColumnV1,
    VerifiedDataRowV1,
    VerifiedDataViewV1,
)
from app.domain.agent_run.claims import (
    ClaimScopeV2,
    EvidenceReferenceV2,
    VerifiedAnalysisSnapshotV2,
    VerifiedClaimV2,
)
from app.domain.agent_run.evidence import RequirementCoverage
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.agent_run.state import NextAction
from app.domain.agent_run.sufficiency import EvidenceSufficiencyDecision
from app.domain.evidence.external_news import NewsEvidenceBundleV1

_FIELD_LABELS = {
    "title": "AIHOT 返回标题",
    "summary": "AIHOT 生成摘要",
    "source_name": "AIHOT 标注来源",
    "published_at": "报道发布时间",
    "discovered_at": "AIHOT 发现时间",
    "latest_at": "AIHOT 最新记录时间",
    "upstream_rank": "AIHOT 排名",
    "source_count": "AIHOT 来源计数",
    "signal_count": "AIHOT 信号计数",
    "original_url": "未抓取的原文链接",
}
_LIMITATION_MESSAGES = {
    "EXTERNAL_NEWS_PROVIDER_GENERATED": "标题和摘要由外部服务生成，仅核验服务返回值。",
    "EXTERNAL_NEWS_ORIGINAL_NOT_FETCHED": "本次未读取原文，不能据此认定事件事实已证实。",
    "EXTERNAL_NEWS_PUBLICATION_DATE_UNKNOWN": "部分资讯没有可信发布时间；没有用发现或抓取时间代替。",
    "EXTERNAL_NEWS_RESULTS_TRUNCATED": "本次仅返回受限页，不能视为完整资讯清单。",
    "EXTERNAL_NEWS_NO_RESULTS": "资讯服务本次没有返回可交付条目。",
    "ANALYSIS_DATA_AS_OF_UNKNOWN": "本次服务返回值不能证明事件事实的业务有效日期。",
}


@dataclass(frozen=True, slots=True)
class NewsAnalysisResultV1:
    output: AnalysisOutputEnvelopeV1
    snapshot: VerifiedAnalysisSnapshotV2 | None
    sufficiency: EvidenceSufficiencyDecision


def analyze_external_news(
    evidence: NewsEvidenceBundleV1, *, analyzed_at: datetime
) -> NewsAnalysisResultV1:
    evidence = NewsEvidenceBundleV1.model_validate(evidence.model_dump())
    bound = evidence.scope_binding
    limitation_codes = tuple(
        sorted(set(evidence.limitation_codes) | {"ANALYSIS_DATA_AS_OF_UNKNOWN"})
    )
    if (
        not bound.scope_grant_ref.issued_at <= analyzed_at < bound.scope_grant_ref.expires_at
        or analyzed_at < evidence.assessed_at
    ):
        raise ValueError("NEWS_ANALYSIS_SCOPE_EXPIRED")
    coverage = tuple(
        RequirementCoverage(
            coverage_id=f"news-coverage:{r}",
            requirement_id=r,
            status="limited" if evidence.items else "missing",
            required_distinct_items=1,
            matching_item_ids=tuple(i.evidence_id for i in evidence.items if i.requirement_id == r),
            limited_item_ids=tuple(i.evidence_id for i in evidence.items if i.requirement_id == r),
            reason_codes=("EXTERNAL_NEWS_ORIGINAL_NOT_FETCHED",),
        )
        for r in evidence.required_requirement_ids
    )
    sufficiency = EvidenceSufficiencyDecision(
        decision_id=f"news-sufficiency:{evidence.content_hash[:24]}",
        bundle_ref=evidence.to_ref(),
        bundle_hash=evidence.content_hash,
        outcome="stop_with_limitations" if evidence.items else "refused",
        requirement_coverage=coverage,
        unresolved_requirement_ids=evidence.required_requirement_ids,
        reason_codes=("EXTERNAL_NEWS_PROVIDER_METADATA_ONLY",),
        next_action=NextAction(
            action="continue_to_analysis_limited" if evidence.items else "refuse",
            reason_code="EXTERNAL_NEWS_PROVIDER_METADATA_ONLY",
        ),
        assessed_at=analyzed_at,
    )
    limitations = tuple(
        AnalysisLimitationV1(
            limitation_id=f"news-limitation:{code}",
            code=code,
            message=_LIMITATION_MESSAGES.get(code, "该外部资讯结果存在限制。"),
            severity="warning",
        )
        for code in limitation_codes
    )
    common = dict(
        analysis_output_id=f"news-analysis:{evidence.content_hash[:24]}",
        request_ref=bound.request_ref,
        plan_ref=bound.plan_ref,
        scope_grant_ref=bound.scope_grant_ref,
        runtime_ref=evidence.runtime_ref,
        limitations=limitations,
        produced_at=analyzed_at,
        reason_codes=("EXTERNAL_NEWS_PROVIDER_METADATA_ONLY",),
    )
    if not evidence.items:
        return NewsAnalysisResultV1(
            AnalysisOutputEnvelopeV1.create(**common, outcome="refused"), None, sufficiency
        )
    refs = tuple(
        EvidenceReferenceV2(
            evidence_id=i.evidence_id,
            evidence_hash=i.evidence_hash,
            requirement_id=i.requirement_id,
        )
        for i in evidence.items
    )
    claims = tuple(
        VerifiedClaimV2(
            claim_id=f"news-claim:{i.evidence_id}",
            statement_kind="fact",
            text=f"AIHOT 返回标题：{i.item.title}",
            scope=ClaimScopeV2(subject_refs=bound.authorized_source_ids),
            evidence_refs=(ref,),
            verification_reason_code="EXTERNAL_NEWS_PROVIDER_FIELD_VERIFIED",
        )
        for i, ref in zip(evidence.items, refs, strict=True)
    )
    snapshot = VerifiedAnalysisSnapshotV2.create(
        verified_snapshot_id=f"news-snapshot:{evidence.content_hash[:24]}",
        request_ref=bound.request_ref,
        plan_ref=bound.plan_ref,
        evidence_bundle_ref=evidence.to_ref(),
        sufficiency_decision_ref=SufficiencyDecisionRef(
            decision_id=sufficiency.decision_id, decision_hash=sufficiency.decision_hash
        ),
        directive_id=bound.analysis_directive.directive_id,
        verified_claims=claims,
        evidence_refs=refs,
        limitations=limitation_codes,
    )
    fields = tuple(
        f
        for f in _FIELD_LABELS
        if f in {"title", "summary", "source_name", "published_at", "original_url"}
        or any(getattr(i.item, f) is not None for i in evidence.items)
    )
    columns = tuple(
        VerifiedDataColumnV1(
            column_id=f,
            semantic_field_id=f"external_news.{f}",
            label_key=_FIELD_LABELS[f],
            value_type="integer"
            if f in {"upstream_rank", "source_count", "signal_count"}
            else "datetime"
            if f.endswith("_at")
            else "string",
            sensitivity="public",
        )
        for f in fields
    )
    rows = []
    for item in evidence.items:
        cells = []
        for field in fields:
            value = getattr(item.item, field)
            if isinstance(value, datetime):
                value = value.isoformat()
            cells.append(
                VerifiedDataCellV1(
                    column_id=field,
                    value=value,
                    status="supported" if value is not None else "missing",
                    evidence_ids=(item.evidence_id,) if value is not None else (),
                    reason_code="EXTERNAL_NEWS_FIELD_UNKNOWN" if value is None else None,
                )
            )
        rows.append(
            VerifiedDataRowV1(
                row_id=f"news-row:{item.evidence_id}",
                subject_ref=item.item.item_id,
                cells=tuple(cells),
            )
        )
    view = VerifiedDataViewV1.create(
        data_view_id=f"news-view:{evidence.content_hash[:24]}",
        kind="record_set",
        title_key="AIHOT 返回的资讯",
        columns=columns,
        rows=tuple(rows),
        subject_refs=bound.authorized_source_ids,
    )
    output = AnalysisOutputEnvelopeV1.create(
        **common,
        outcome="deliverable_with_limitations",
        verified_data_views=(view,),
        verified_snapshot_ref=ArtifactRef(
            artifact_id=snapshot.verified_snapshot_id,
            revision=1,
            artifact_hash=snapshot.snapshot_hash,
        ),
        verified_snapshot_hash=snapshot.snapshot_hash,
    )
    return NewsAnalysisResultV1(output, snapshot, sufficiency)
