"""Deterministic Delivery projection for verified Goal Analysis results."""

from datetime import datetime
from app.domain.observability.sink import observe_stage

from app.domain.agent_run.goal_analysis_request import (
    GoalAnalysisRequestV1,
    GoalAnalysisRequestV2,
    GoalAnalysisRequestV3,
)
from app.domain.agent_run.goal_analysis_result import (
    GoalAnalysisBatchV1,
    GoalAnalysisBatchV2,
    GoalAnalysisBatchV3,
)
from app.domain.agent_run.goal_delivery import (
    GoalDeliveryClaimV1,
    GoalDeliveryEntryV1,
    GoalDeliveryProjectionV1,
    GoalDeliveryRequestV1,
    GoalDeliveryRequestV2,
    GoalDeliveryEntryV2,
    GoalDeliveryProjectionV2,
    GoalDeliveryRequestV3,
    GoalDeliveryEntryV3,
    GoalDeliveryProjectionV3,
    fact_delivery_outcome,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.domain.agent_run.goal_revision_analysis_request import GoalAnalysisRequestV4


def build_goal_delivery_request(
    analysis_request: GoalAnalysisRequestV1,
    analysis_batch: GoalAnalysisBatchV1,
    grant: AuthorizedScopeGrantV3,
    *,
    requested_at: datetime,
) -> GoalDeliveryRequestV1:
    analysis_request = GoalAnalysisRequestV1.model_validate(
        analysis_request.model_dump(mode="json")
    )
    return _build_goal_delivery_request(
        analysis_request, analysis_batch, grant, requested_at=requested_at
    )


def build_goal_delivery_request_v2(
    analysis_request: GoalAnalysisRequestV2,
    analysis_batch: GoalAnalysisBatchV1,
    grant: AuthorizedScopeGrantV3,
    *,
    requested_at: datetime,
) -> GoalDeliveryRequestV1:
    analysis_request = GoalAnalysisRequestV2.model_validate(
        analysis_request.model_dump(mode="json")
    )
    return _build_goal_delivery_request(
        analysis_request, analysis_batch, grant, requested_at=requested_at
    )


def build_goal_delivery_request_v3(
    analysis_request: GoalAnalysisRequestV3,
    analysis_batch: GoalAnalysisBatchV2,
    grant: AuthorizedScopeGrantV3,
    *,
    requested_at: datetime,
) -> GoalDeliveryRequestV2:
    analysis_request = GoalAnalysisRequestV3.model_validate(
        analysis_request.model_dump(mode="json")
    )
    return _build_goal_delivery_request(
        analysis_request, analysis_batch, grant, requested_at=requested_at
    )


def build_goal_delivery_request_v4(
    analysis_request: GoalAnalysisRequestV4,
    analysis_batch: GoalAnalysisBatchV2,
    grant: AuthorizedScopeGrantV3,
    *,
    requested_at: datetime,
) -> GoalDeliveryRequestV2:
    analysis_request = GoalAnalysisRequestV4.model_validate(
        analysis_request.model_dump(mode="json")
    )
    return _build_goal_delivery_request(
        analysis_request, analysis_batch, grant, requested_at=requested_at
    )


def _build_goal_delivery_request(
    analysis_request: GoalAnalysisRequestV1
    | GoalAnalysisRequestV2
    | GoalAnalysisRequestV3
    | GoalAnalysisRequestV4,
    analysis_batch: GoalAnalysisBatchV1 | GoalAnalysisBatchV2,
    grant: AuthorizedScopeGrantV3,
    *,
    requested_at: datetime,
) -> GoalDeliveryRequestV1 | GoalDeliveryRequestV2:
    batch_type = (
        GoalAnalysisBatchV2
        if isinstance(analysis_request, GoalAnalysisRequestV3)
        else GoalAnalysisBatchV1
    )
    if type(analysis_batch) is GoalAnalysisBatchV3:
        batch_type = GoalAnalysisBatchV3
        if any(e.outcome != "ready" for e in analysis_request.status_batch.entries):
            raise ValueError("GOAL_FACT_PARTIAL_ADMISSION_NOT_READY")
    analysis_batch = batch_type.model_validate(analysis_batch.model_dump(mode="json"))
    grant = AuthorizedScopeGrantV3.model_validate(grant.model_dump(mode="json"))
    deadline = min(filter(None, (grant.expires_at, grant.authorization_revalidate_at)))
    status_entries = analysis_request.status_batch.entries
    if isinstance(analysis_request, GoalAnalysisRequestV3):
        goals = {goal.goal_id: goal for goal in analysis_request.route_plan.goals}
        if any(
            (
                result.outcome != status.outcome
                or result.allocated_budget is not None
                or result.candidate_set_hash is not None
                or result.verified_claims
                or result.rejected_claims
                or result.evidence_ids
                or result.citation_ids
                or result.reason_codes != (status.reason_code,)
            )
            for result, status in zip(analysis_batch.entries, status_entries, strict=True)
            if status.outcome != "ready"
        ):
            raise ValueError("GOAL_DELIVERY_V3_TERMINAL_FACTS_FORBIDDEN")
    elif type(analysis_request) is GoalAnalysisRequestV2:
        goals = {entry.goal.goal_id: entry.goal for entry in analysis_request.ready_entries}
        goals.update({goal.goal_id: goal for goal in analysis_request.terminal_goals})
        if any(
            (
                result.outcome != "failed"
                or result.allocated_budget is not None
                or result.candidate_set_hash is not None
                or result.verified_claims
                or result.rejected_claims
                or result.reason_codes != (status.reason_code,)
            )
            for result, status in zip(analysis_batch.entries, status_entries, strict=True)
            if status.outcome == "failed"
        ):
            raise ValueError("GOAL_DELIVERY_PARTIAL_TERMINAL_FACTS_FORBIDDEN")
    else:
        goals = {entry.goal.goal_id: entry.goal for entry in analysis_request.entries}
    expected = tuple(
        (
            status.ordinal,
            status.goal_id,
            status.requirement_id,
            goal.standalone_query if goal is not None else "未支持的请求目标",
            goal.output_intent if goal is not None else "answer",
            tuple(item.subject_id for item in goal.subjects) if goal is not None else (),
            goal.depends_on_goal_ids if goal is not None else (),
            status.evidence_ids,
            status.citation_ids,
        )
        for status in status_entries
        for goal in (goals.get(status.goal_id),)
    )
    actual = tuple(
        (
            entry.ordinal,
            entry.goal_id,
            entry.requirement_id,
            entry.standalone_query,
            entry.output_intent,
            entry.subject_ids,
            entry.depends_on_goal_ids,
            entry.evidence_ids,
            entry.citation_ids,
        )
        for entry in analysis_batch.entries
    )
    if (
        analysis_batch.analysis_request_hash != analysis_request.content_hash
        or expected != actual
        or (grant.request_id, grant.trace_id, grant.actor_id, grant.release_id, grant.grant_hash)
        != (
            analysis_batch.request_id,
            analysis_batch.trace_id,
            analysis_batch.actor_id,
            analysis_batch.release_id,
            analysis_batch.grant_hash,
        )
        or grant.scope_outcome != "full"
        or requested_at.tzinfo is None
        or requested_at.utcoffset() is None
        or not grant.issued_at <= requested_at < deadline
    ):
        raise ValueError("GOAL_DELIVERY_HANDOFF_NOT_READY")
    citations = {item.evidence_id: item.citation for item in analysis_request.evidence_view.items}
    catalog = tuple(
        citations[evidence_id]
        for entry in analysis_batch.entries
        for evidence_id in entry.evidence_ids
    )
    request_type = (
        GoalDeliveryRequestV2
        if isinstance(analysis_request, GoalAnalysisRequestV3)
        else GoalDeliveryRequestV1
    )
    if type(analysis_batch) is GoalAnalysisBatchV3:
        request_type = GoalDeliveryRequestV3
        for result in analysis_batch.entries:
            goal = goals[result.goal_id]
            labels = {s.subject_id: s.display_label for s in goal.subjects}
            if any(labels.get(s.subject_id) != s.display_label for s in result.subject_results):
                raise ValueError("GOAL_DELIVERY_SUBJECT_LABEL_MISMATCH")
    return request_type.build(
        request_id=analysis_batch.request_id,
        trace_id=analysis_batch.trace_id,
        actor_id=analysis_batch.actor_id,
        release_id=analysis_batch.release_id,
        route_hash=analysis_batch.route_hash,
        grant_ref=grant.to_route_ref_v3(),
        analysis_batch=analysis_batch,
        citation_catalog=catalog,
        requested_at=requested_at,
    )


@observe_stage("chat.goal_delivery")
def project_goal_delivery(
    request: GoalDeliveryRequestV1 | GoalDeliveryRequestV2,
) -> GoalDeliveryProjectionV1 | GoalDeliveryProjectionV2:
    if type(request) not in {GoalDeliveryRequestV1, GoalDeliveryRequestV2, GoalDeliveryRequestV3}:
        raise ValueError("GOAL_DELIVERY_REQUEST_VERSION_UNSUPPORTED")
    request = type(request).model_validate(request.model_dump(mode="json"))
    by_goal = {entry.goal_id: entry for entry in request.analysis_batch.entries}
    resolved: dict[str, str] = {}

    def outcome(goal_id: str) -> str:
        if goal_id in resolved:
            return resolved[goal_id]
        entry = by_goal[goal_id]
        if entry.outcome not in {"verified", "partial"}:
            resolved[goal_id] = entry.outcome
        elif any(outcome(dependency_id) != "ready" for dependency_id in entry.depends_on_goal_ids):
            resolved[goal_id] = "blocked"
        else:
            resolved[goal_id] = "partial" if entry.outcome == "partial" else "ready"
        return resolved[goal_id]

    statuses = {entry.goal_id: outcome(entry.goal_id) for entry in request.analysis_batch.entries}
    request_refused = "refused" in statuses.values()
    fact_mode = type(request) is GoalDeliveryRequestV3
    request_blocked = request_refused or fact_mode and request.analysis_batch.outcome == "failed"
    citations = {item.evidence_id: item for item in request.citation_catalog}
    entries = []
    for source in request.analysis_batch.entries:
        status = statuses[source.goal_id]
        if request_blocked and status in {"ready", "partial"}:
            status = "withheld"
        claims = ()
        if status in {"ready", "partial"}:
            order = {subject_id: index for index, subject_id in enumerate(source.subject_ids)}
            sorted_claims = sorted(
                enumerate(source.verified_claims),
                key=lambda pair: (
                    min(
                        (order[item] for item in pair[1].scope.subject_refs if item in order),
                        default=len(order),
                    ),
                    pair[0],
                ),
            )
            claims = tuple(
                GoalDeliveryClaimV1(
                    claim_id=claim.claim_id,
                    text=claim.text,
                    dimension_id=claim.dimension_id,
                    subject_ids=claim.scope.subject_refs,
                    evidence_ids=tuple(ref.evidence_id for ref in claim.evidence_refs),
                    citation_ids=tuple(
                        citations[ref.evidence_id].citation_id for ref in claim.evidence_refs
                    ),
                )
                for _, claim in sorted_claims
            )
        reason_codes = {
            "ready": ("GOAL_DELIVERY_READY",),
            "withheld": ("GOAL_DELIVERY_WITHHELD_BY_REQUEST_REFUSAL",),
            "blocked": ("GOAL_DELIVERY_DEPENDENCY_BLOCKED",),
        }.get(status, source.reason_codes)
        entry_type = (
            GoalDeliveryEntryV3
            if fact_mode
            else GoalDeliveryEntryV2
            if type(request) is GoalDeliveryRequestV2
            else GoalDeliveryEntryV1
        )
        entries.append(
            entry_type(
                ordinal=source.ordinal,
                goal_id=source.goal_id,
                requirement_id=source.requirement_id,
                standalone_query=source.standalone_query,
                output_intent=source.output_intent,
                subject_ids=source.subject_ids,
                depends_on_goal_ids=source.depends_on_goal_ids,
                outcome=status,
                claims=claims,
                limitation_codes=source.limitation_codes,
                reason_codes=reason_codes,
                **(
                    {
                        "subject_results": source.subject_results
                        if status in {"ready", "partial", "insufficient"}
                        else ()
                    }
                    if fact_mode
                    else {}
                ),
            )
        )
    used_ids = tuple(
        dict.fromkeys(
            citation_id
            for entry in entries
            for claim in entry.claims
            for citation_id in claim.citation_ids
        )
    )
    by_citation = {item.citation_id: item for item in request.citation_catalog}
    status_set = {entry.outcome for entry in entries}
    overall = (
        "refused"
        if request_refused
        else "failed"
        if not status_set & {"ready", "withheld"}
        else "partial"
        if status_set - {"ready", "withheld"}
        else "ready"
    )
    if fact_mode:
        overall = fact_delivery_outcome(entries)
    projection_type = (
        GoalDeliveryProjectionV3
        if fact_mode
        else GoalDeliveryProjectionV2
        if type(request) is GoalDeliveryRequestV2
        else GoalDeliveryProjectionV1
    )
    return projection_type.build(
        request_id=request.request_id,
        trace_id=request.trace_id,
        actor_id=request.actor_id,
        release_id=request.release_id,
        delivery_request_hash=request.content_hash,
        outcome=overall,
        entries=tuple(entries),
        citation_catalog=tuple(by_citation[item] for item in used_ids),
        projected_at=request.requested_at,
        reason_codes=(f"GOAL_DELIVERY_{overall.upper()}",),
    )


def render_goal_delivery_text(
    projection: GoalDeliveryProjectionV1 | GoalDeliveryProjectionV2,
) -> str:
    """Present only Delivery-approved claims in Goal order, with stable citation numbers."""
    if type(projection) not in {
        GoalDeliveryProjectionV1,
        GoalDeliveryProjectionV2,
        GoalDeliveryProjectionV3,
    }:
        raise ValueError("GOAL_DELIVERY_PROJECTION_VERSION_UNSUPPORTED")
    projection = type(projection).model_validate(projection.model_dump(mode="json"))
    if projection.outcome not in {"ready", "partial", "insufficient"}:
        raise ValueError("GOAL_DELIVERY_TEXT_NOT_READY")
    citation_numbers = {
        item.citation_id: index for index, item in enumerate(projection.citation_catalog, 1)
    }
    if all(
        type(entry) is GoalDeliveryEntryV3 and entry.subject_results for entry in projection.entries
    ):
        if _single_subject_narrative(projection.entries):
            entry = projection.entries[0]
            title = " ".join(entry.standalone_query.splitlines())
            return f"### {title}\n\n" + _render_subject_narrative(entry, citation_numbers)
        verified = sum(
            subject.outcome == "verified"
            for entry in projection.entries
            for subject in entry.subject_results
        )
        missing = sum(
            subject.outcome == "insufficient"
            for entry in projection.entries
            for subject in entry.subject_results
        )
        summary = f"已找到 {verified} 项有资料支持的答案"
        if missing:
            summary += f"，{missing} 项资料不足"
        prefix = "部分完成：" if projection.outcome == "partial" else ""
        title = (
            "查询结果"
            if len(projection.entries) > 1
            else " ".join(projection.entries[0].standalone_query.splitlines())
        )
        return f"### {title}\n\n{prefix}{summary}。\n\n" + _render_subject_table(
            projection.entries,
            citation_numbers,
            include_query=len(projection.entries) > 1,
        )
    return (
        "部分完成：已核实内容与资料缺口分别列出。\n\n" if projection.outcome == "partial" else ""
    ) + "\n\n".join(
        render_goal_delivery_entry(entry, citation_numbers) for entry in projection.entries
    )


def unmapped_requirement_message(reason: str) -> str:
    return {
        "CANCELLED_BY_USER": "该需求已取消",
        "SEMANTIC_UNCERTAIN": "该需求尚未明确，未执行",
    }.get(reason, "该需求的能力尚未就绪")


GOAL_FAILURE_MESSAGES = {
    "RETRIEVAL_BACKEND_UNAVAILABLE": "知识检索服务暂时不可用，未取得可核验证据，请稍后重试",
    "RETRIEVAL_TIMEOUT": "知识检索超时，未取得可核验证据，请稍后重试",
    "RETRIEVAL_READ_FAILURE": "知识资料读取失败，未取得可核验证据，请联系管理员检查资料索引",
    "TOOL_TIMEOUT": "本次工具调用超时，未取得可核验证据，请稍后重试",
    "RECORD_DATABASE_RANGE_UNAVAILABLE": "当前数据库查询能力尚未配置牌号与订单/销售日期的联合筛选，无法执行该范围明细查询",
    "RECORD_ORDER_DATE_FIELD_MISSING": "资料缺少订单/销售日期字段，无法按该时间范围筛选；请补充带该日期的资料",
    "RECORD_ORDER_DATE_FIELD_AMBIGUOUS": "资料存在多个订单/销售日期字段，请先确认使用的业务日期口径",
    "RECORD_ORDER_DATE_VALUE_INVALID": "资料中的订单/销售日期缺失或无法解析，无法可靠筛选记录",
    "RECORD_REQUESTED_FIELDS_UNAVAILABLE": "资料缺少所要求的字段，无法完整交付明细",
    "RECORD_TABLE_BINDING_AMBIGUOUS": "记录涉及多个尚未明确绑定的表格，请指定对应资料",
    "RECORD_TIME_SCOPE_MISSING": "缺少订单/销售日期或时间范围，请补充查询条件",
    "RECORD_RESULT_BUDGET_EXCEEDED": "结果超出本次交付预算，请缩小查询时间范围",
}


def render_goal_delivery_entry(
    entry: GoalDeliveryEntryV1 | GoalDeliveryEntryV2, citation_numbers: dict[str, int]
) -> str:
    """Render a verified Delivery section without rebuilding citation identity."""
    if type(entry) not in {GoalDeliveryEntryV1, GoalDeliveryEntryV2, GoalDeliveryEntryV3}:
        raise ValueError("GOAL_DELIVERY_ENTRY_VERSION_UNSUPPORTED")
    entry = type(entry).model_validate(entry.model_dump(mode="json"))
    title = entry.standalone_query.replace("\n", " ").strip()
    lines = [f"### {entry.ordinal}. {title}"]
    if type(entry) is GoalDeliveryEntryV3 and entry.subject_results:
        lines.extend(
            [
                "",
                _render_subject_narrative(entry, citation_numbers)
                if _single_subject_narrative((entry,))
                else _render_subject_table((entry,), citation_numbers),
            ]
        )
    elif entry.outcome == "ready":
        from app.domain.evidence.freshness import DOCUMENT_CONTENT_DATE_UNREVIEWED

        if DOCUMENT_CONTENT_DATE_UNREVIEWED in entry.limitation_codes:
            lines.append("业务日期未审核：以下仅描述所引文档内容，不代表当前状态或政策有效性。")
        if "RECORD_RETRIEVAL_COVERAGE_LIMITED" in entry.limitation_codes:
            lines.append("以下为本次检索并核验的记录，不代表该时间范围内的全部记录。")
        if "RECORD_SOURCE_UPDATE_TIME_UNKNOWN" in entry.limitation_codes:
            lines.append("记录按行内订单/销售日期筛选；资料更新时间尚未核实。")
        for claim in entry.claims:
            references = "".join(f"〔{citation_numbers[item]}〕" for item in claim.citation_ids)
            lines.append(f"- {claim.text}{references}")
    else:
        reason = next(
            (
                GOAL_FAILURE_MESSAGES[code]
                for code in entry.reason_codes
                if code in GOAL_FAILURE_MESSAGES
            ),
            None,
        ) or (
            unmapped_requirement_message(entry.reason_codes[0])
            if entry.outcome == "unsupported"
            else (
                "依赖目标未完成"
                if entry.outcome == "blocked"
                else (
                    "该目标执行超时"
                    if "GOAL_EXECUTION_TIMEOUT" in entry.reason_codes
                    else "报告生成超时"
                    if "GOAL_REPORT_TIMEOUT" in entry.reason_codes
                    else "报告保存或审计失败"
                    if any(
                        code
                        in {
                            "GOAL_REPORT_ARTIFACT_FAILED",
                            "GOAL_REPORT_AUDIT_PERSISTENCE_UNAVAILABLE",
                        }
                        for code in entry.reason_codes
                    )
                    else "分析超时"
                    if any(
                        "TIMEOUT" in code or "DURATION_BUDGET" in code
                        for code in entry.reason_codes
                    )
                    else "该目标执行失败"
                    if "GOAL_EXECUTION_FAILED" in entry.reason_codes
                    else "该目标执行已取消"
                    if "GOAL_EXECUTION_CANCELLED" in entry.reason_codes
                    else "分析服务不可用"
                    if any("PROVIDER_UNAVAILABLE" in code for code in entry.reason_codes)
                    else "该主体所问事实的一致性核验未通过，无法确定可采用的记录；请补充能够核对该事实的权威文档"
                    if "KNOWLEDGE_FACT_EVIDENCE_CONFLICT" in entry.reason_codes
                    else "现有资料不能证明所要求时间的事实；请补充对应时期的文档"
                    if "KNOWLEDGE_FACT_TIME_UNVERIFIED" in entry.reason_codes
                    else "候选答案与查询主体不一致，已停止交付；请补充能证明该主体所问事实的文档"
                    if "KNOWLEDGE_SUBJECT_CLAIM_SCOPE_MISMATCH" in entry.reason_codes
                    else "现有获准资料不足以证明所问主体的该项事实；请补充相关文档"
                    if any(
                        code
                        in {
                            "KNOWLEDGE_EVIDENCE_DOES_NOT_ANSWER_QUERY",
                            "KNOWLEDGE_SEMANTIC_NOT_ENTAILED",
                        }
                        for code in entry.reason_codes
                    )
                    else "该目标未形成可核验结论"
                )
            )
        )
        lines.append(f"- {reason}，暂无可交付的事实回答。")
    return "\n".join(lines)


def _single_subject_narrative(entries: tuple[GoalDeliveryEntryV3, ...]) -> bool:
    return (
        len(entries) == 1
        and len(entries[0].subject_results) == 1
        and entries[0].output_intent != "comparison"
    )


def _subject_limitation(entry: GoalDeliveryEntryV3, *, insufficient: bool) -> str:
    from app.domain.evidence.freshness import DOCUMENT_CONTENT_DATE_UNREVIEWED

    if insufficient:
        return "现有获准资料不足以证明该主体所问事实，请补充相关文档；暂无可核验的适用时间。"
    if DOCUMENT_CONTENT_DATE_UNREVIEWED in entry.limitation_codes:
        return "业务日期未审核：仅描述所引文档内容，不代表当前状态或政策有效性。"
    return "时间范围以所引资料明确记载为限；未记载的时间不作推定。"


def _render_subject_narrative(entry: GoalDeliveryEntryV3, citation_numbers: dict[str, int]) -> str:
    subject = entry.subject_results[0]
    by_id = {claim.claim_id: claim for claim in entry.claims}
    lines = [
        by_id[cid].text
        + "".join(f"〔{citation_numbers[item]}〕" for item in by_id[cid].citation_ids)
        for cid in subject.verified_claim_ids
    ]
    if not lines:
        lines.append(f"{subject.display_label}：暂无可核验答案。")
    lines.append("> " + _subject_limitation(entry, insufficient=subject.outcome == "insufficient"))
    return "\n\n".join(lines)


def _render_subject_table(
    entries: tuple[GoalDeliveryEntryV3, ...],
    citation_numbers: dict[str, int],
    *,
    include_query: bool = False,
) -> str:
    """Compare approved results without merging their query or citation identities."""
    first_column = "查询事项" if include_query else "查询主体"
    lines = [f"| {first_column} | 核验结果 | 资料与时间限制 |", "| --- | --- | --- |"]
    for entry in entries:
        by_id = {claim.claim_id: claim for claim in entry.claims}
        for subject in entry.subject_results:
            label = subject.display_label
            if include_query:
                query = " ".join(entry.standalone_query.splitlines())
                label = (
                    query
                    if len(entry.subject_results) == 1 and label in query
                    else f"{label}：{query}"
                )
            if subject.outcome == "insufficient":
                answer = "暂无可核验答案"
            else:
                answer = "；".join(
                    by_id[cid].text
                    + "".join(f"〔{citation_numbers[item]}〕" for item in by_id[cid].citation_ids)
                    for cid in subject.verified_claim_ids
                )
            status = _subject_limitation(entry, insufficient=subject.outcome == "insufficient")
            lines.append(
                "| "
                + " | ".join(_markdown_table_cell(value) for value in (label, answer, status))
                + " |"
            )
    return "\n".join(lines)


def _markdown_table_cell(value: str) -> str:
    """Keep approved text in a single cell without changing citation identity."""
    return " ".join(value.splitlines()).replace("\\", "\\\\").replace("|", "\\|")
