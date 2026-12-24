"""Deterministic Delivery projection for verified Goal Analysis results."""

from datetime import datetime
from app.domain.agent_run.goal_product_analysis_request import (
    GoalAnalysisRequestV7,
    GoalDeliveryRequestV6,
)
from app.domain.observability.sink import observe_result
from app.domain.observability.operation_result_projection import goal_delivery

from app.domain.agent_run.goal_analysis_request import (
    GoalAnalysisRequestV1,
    GoalAnalysisRequestV2,
    GoalAnalysisRequestV3,
)
from app.domain.agent_run.goal_analysis_result import (
    GoalAnalysisBatchV1,
    GoalAnalysisBatchV2,
    GoalAnalysisBatchV3,
    has_limited_answer,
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
from app.domain.query_routing.knowledge_overview import OverviewPoint
from app.domain.agent_run.goal_revision_analysis_request import GoalAnalysisRequestV4
from app.domain.agent_run.goal_catalog_analysis_request import (
    GoalAnalysisRequestV5,
    GoalDeliveryRequestV4,
)
from app.domain.agent_run.goal_selection_analysis import (
    GoalAnalysisRequestV6,
    GoalAnalysisBatchV4,
    GoalDeliveryRequestV5,
    GoalDeliveryProjectionV4,
)
from app.domain.agent_run.goal_supplement_analysis import GoalDeliveryRequestV7
from app.domain.agent_run.answer_view_model import (
    AnswerViewModelV1,
    CitationItemV2,
    ContentBindingV1,
    LimitationItemV1,
    LimitationsBlockV1,
    RefusalBlockV1,
    SummaryBlockV1,
)
from app.application.delivery.knowledge_answer_blocks import (
    SHORT_FACT_LENGTH,
    claim_with_references,
    fact_paragraphs,
    knowledge_answer_blocks,
    knowledge_answer_text,
    preserve_reading_order,
    reading_groups,
    reading_preference,
    statement_key,
)
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.analytics.data_profile import LfPeriodCoverageV1
from app.domain.analytics.sales_provider import PROVIDER_ERROR_MESSAGES
from app.domain.evidence.freshness import DOCUMENT_CONTENT_DATE_UNREVIEWED

DOCUMENT_DATE_NOTICE = "业务日期未审核：仅描述所引文档内容，不代表当前状态或政策有效性。"
LEGACY_DOCUMENT_DATE_NOTICE = "业务日期未审核：以下仅描述所引文档内容，不代表当前状态或政策有效性。"
LEGACY_DATE_ONLY_INTRO = "以下内容已按所引资料核验，资料时效性限制见正文。"


def lf_period_coverage_message(coverage: LfPeriodCoverageV1) -> str:
    return (
        f"所选期间为 {coverage.requested_first_month:%Y年%m月}至{coverage.requested_last_month:%Y年%m月}。"
        f"当前授权数据源的记录覆盖 {coverage.covered_first_month:%Y年%m月}至{coverage.covered_last_month:%Y年%m月}，"
        "无法计算所选整段期间的结果。"
    )


def build_goal_delivery_request_v6(analysis_request, analysis_batch, grant, *, requested_at):
    analysis_request = GoalAnalysisRequestV6.model_validate(
        analysis_request.model_dump(mode="json")
    )
    return _build_goal_delivery_request(
        analysis_request, analysis_batch, grant, requested_at=requested_at
    )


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


def build_goal_delivery_request_v5(
    analysis_request: GoalAnalysisRequestV5,
    analysis_batch: GoalAnalysisBatchV2,
    grant: AuthorizedScopeGrantV3,
    *,
    requested_at: datetime,
) -> GoalDeliveryRequestV4:
    analysis_request = GoalAnalysisRequestV5.model_validate(
        analysis_request.model_dump(mode="json")
    )
    return _build_goal_delivery_request(
        analysis_request, analysis_batch, grant, requested_at=requested_at
    )


def build_goal_delivery_request_v7(
    analysis_request: GoalAnalysisRequestV7,
    analysis_batch: GoalAnalysisBatchV2,
    grant: AuthorizedScopeGrantV3,
    *,
    requested_at: datetime,
) -> GoalDeliveryRequestV6:
    analysis_request = GoalAnalysisRequestV7.model_validate(
        analysis_request.model_dump(mode="json")
    )
    return _build_goal_delivery_request(
        analysis_request, analysis_batch, grant, requested_at=requested_at
    )


def _build_goal_delivery_request(
    analysis_request: GoalAnalysisRequestV1
    | GoalAnalysisRequestV2
    | GoalAnalysisRequestV3
    | GoalAnalysisRequestV4
    | GoalAnalysisRequestV5,
    analysis_batch: GoalAnalysisBatchV1 | GoalAnalysisBatchV2,
    grant: AuthorizedScopeGrantV3,
    *,
    requested_at: datetime,
) -> GoalDeliveryRequestV1 | GoalDeliveryRequestV2:
    batch_type = (
        GoalAnalysisBatchV4
        if type(analysis_request) is GoalAnalysisRequestV6
        else GoalAnalysisBatchV2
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
    if isinstance(analysis_request, (GoalAnalysisRequestV3, GoalAnalysisRequestV6)):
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
    from app.domain.evidence.freshness import is_undated_document_content

    undated_goals = {
        item.goal_id
        for item in analysis_request.evidence_view.items
        if item.goal_id in goals
        and goals[item.goal_id].goal_type == "knowledge.question_answer"
        and is_undated_document_content(item.freshness, item.temporal_scope)
    }
    if any(
        entry.outcome == "verified"
        and entry.goal_id in undated_goals
        and DOCUMENT_CONTENT_DATE_UNREVIEWED not in entry.limitation_codes
        for entry in analysis_batch.entries
    ):
        raise ValueError("GOAL_DELIVERY_DATE_LIMITATION_MISSING")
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
    if type(analysis_request) is GoalAnalysisRequestV5:
        request_type = GoalDeliveryRequestV4
    if type(analysis_request) is GoalAnalysisRequestV7:
        request_type = GoalDeliveryRequestV6
    if type(analysis_request) is GoalAnalysisRequestV6:
        if analysis_batch.selection_context != analysis_request.selection_context:
            raise ValueError("GOAL_SELECTION_DELIVERY_COVERAGE_MISMATCH")
        request_type = GoalDeliveryRequestV5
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
        **(
            {"analysis_request": analysis_request}
            if request_type in {GoalDeliveryRequestV4, GoalDeliveryRequestV5, GoalDeliveryRequestV6}
            else {}
        ),
    )


@observe_result("chat.goal_delivery", goal_delivery)
def project_goal_delivery(
    request: GoalDeliveryRequestV1 | GoalDeliveryRequestV2,
) -> GoalDeliveryProjectionV1 | GoalDeliveryProjectionV2:
    if type(request) not in {
        GoalDeliveryRequestV1,
        GoalDeliveryRequestV2,
        GoalDeliveryRequestV3,
        GoalDeliveryRequestV4,
        GoalDeliveryRequestV5,
        GoalDeliveryRequestV6,
        GoalDeliveryRequestV7,
    }:
        raise ValueError("GOAL_DELIVERY_REQUEST_VERSION_UNSUPPORTED")
    request = type(request).model_validate(request.model_dump(mode="json"))
    by_goal = {entry.goal_id: entry for entry in request.analysis_batch.entries}
    resolved: dict[str, str] = {}
    catalog_dependencies = (
        request.analysis_request.evidence_view.catalog_dependencies
        if type(request) is GoalDeliveryRequestV4
        else {}
    )
    if type(request) is GoalDeliveryRequestV6:
        catalog_dependencies = request.analysis_request.evidence_view.product_dependencies
    if type(request) is GoalDeliveryRequestV5:
        context = request.analysis_batch.selection_context
        dependency_ids = {ref.source_goal_id for ref in context.dependency_result_refs}
        catalog_dependencies = {
            entry.goal_id: tuple(dependency_ids) for entry in request.analysis_batch.entries
        }

    def outcome(goal_id: str) -> str:
        if goal_id in resolved:
            return resolved[goal_id]
        entry = by_goal[goal_id]
        if entry.outcome not in {"verified", "partial"}:
            resolved[goal_id] = entry.outcome
        elif any(
            dependency_id not in catalog_dependencies.get(goal_id, ())
            and outcome(dependency_id) != "ready"
            for dependency_id in entry.depends_on_goal_ids
        ):
            resolved[goal_id] = "blocked"
        else:
            resolved[goal_id] = "partial" if entry.outcome == "partial" else "ready"
        return resolved[goal_id]

    statuses = {entry.goal_id: outcome(entry.goal_id) for entry in request.analysis_batch.entries}
    request_refused = "refused" in statuses.values()
    fact_mode = type(request.analysis_batch) is GoalAnalysisBatchV3
    request_blocked = request_refused or fact_mode and request.analysis_batch.outcome == "failed"
    citations = {item.evidence_id: item for item in request.citation_catalog}
    entries = []
    for source in request.analysis_batch.entries:
        status = statuses[source.goal_id]
        if request_blocked and status in {"ready", "partial"}:
            status = "withheld"
        claims = ()
        if status in {"ready", "partial"}:
            verified = source.verified_claims
            if (
                len(request.analysis_batch.entries) > 1
                or len(source.subject_ids) > 1
                or source.output_intent == "comparison"
            ):
                order = {subject_id: index for index, subject_id in enumerate(source.subject_ids)}
                verified = sorted(
                    verified,
                    key=lambda claim: min(
                        (order[item] for item in claim.scope.subject_refs if item in order),
                        default=len(order),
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
                for claim in verified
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
            if isinstance(request, GoalDeliveryRequestV2)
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
    elif overall == "ready" and has_limited_answer(entries):
        overall = "partial"
    projection_type = (
        GoalDeliveryProjectionV4
        if type(request) is GoalDeliveryRequestV5
        else GoalDeliveryProjectionV3
        if fact_mode
        else GoalDeliveryProjectionV2
        if isinstance(request, GoalDeliveryRequestV2)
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
        **(
            {"selection_context": request.analysis_batch.selection_context}
            if projection_type is GoalDeliveryProjectionV4
            else {}
        ),
    )


def _only_document_date_limited(projection: GoalDeliveryProjectionV1) -> bool:
    return (
        projection.outcome == "partial"
        and all(entry.outcome == "ready" for entry in projection.entries)
        and {code for entry in projection.entries for code in entry.limitation_codes}
        == {DOCUMENT_CONTENT_DATE_UNREVIEWED}
    )


def render_goal_delivery_text(
    projection: GoalDeliveryProjectionV1 | GoalDeliveryProjectionV2,
    *,
    document_narrative: bool = False,
) -> str:
    body = render_goal_claim_text(projection, document_narrative=document_narrative)
    return knowledge_answer_text(body, projection.entries, projection.citation_catalog)


def render_goal_claim_text(
    projection: GoalDeliveryProjectionV1 | GoalDeliveryProjectionV2,
    *,
    document_narrative: bool = False,
    canonical: bool = False,
) -> str:
    """Present only Delivery-approved claims in Goal order, with stable citation numbers."""
    if type(projection) not in {
        GoalDeliveryProjectionV1,
        GoalDeliveryProjectionV2,
        GoalDeliveryProjectionV3,
        GoalDeliveryProjectionV4,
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
        # Composite v2 signs its original representation. Adapt only the public reading copy.
        if not canonical and _prefer_fact_sections(projection.entries):
            prefix = (
                "部分完成：已核实内容与资料缺口分别列出。\n\n"
                if projection.outcome == "partial" and not _only_document_date_limited(projection)
                else ""
            )
            return prefix + "\n\n".join(
                _render_fact_sections(
                    entry, citation_numbers, include_query=len(projection.entries) > 1
                )
                for entry in projection.entries
            )
        if _single_subject_narrative(projection.entries):
            return _render_subject_narrative(projection.entries[0], citation_numbers)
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
        prefix = (
            "部分完成："
            if projection.outcome == "partial" and not _only_document_date_limited(projection)
            else ""
        )
        title = (
            "查询结果"
            if len(projection.entries) > 1
            else " ".join(projection.entries[0].standalone_query.splitlines())
        )
        return f"### {title}\n\n{prefix}{summary}。\n\n" + _render_subject_table(
            projection.entries,
            citation_numbers,
            include_query=len(projection.entries) > 1,
            canonical=canonical,
        )
    single_ready = len(projection.entries) == 1 and projection.entries[0].outcome == "ready"
    return (
        "部分完成：已核实内容与资料缺口分别列出。\n\n"
        if projection.outcome == "partial" and not _only_document_date_limited(projection)
        else ""
    ) + "\n\n".join(
        render_goal_delivery_entry(
            entry,
            citation_numbers,
            document_narrative=document_narrative,
            include_heading=not single_ready,
            canonical=canonical,
        )
        for entry in projection.entries
    )


def reflow_goal_delivery_history(view: object, content: str) -> AnswerViewModelV1 | None:
    """Re-present this Delivery's legacy preface without rewriting its saved result."""
    if (
        type(view) is not AnswerViewModelV1
        or not view.view_model_id.startswith("goal-answer-")
        or len(view.blocks) != 1
        or not isinstance(view.blocks[0], SummaryBlockV1)
        or content != view.blocks[0].body
    ):
        return None
    paragraphs = content.split("\n\n")
    if paragraphs[0] == LEGACY_DATE_ONLY_INTRO:
        paragraphs = paragraphs[1:]
    if len(paragraphs) < 2:
        return None
    if paragraphs[0] == LEGACY_DOCUMENT_DATE_NOTICE:
        paragraphs = paragraphs[1:]
    elif paragraphs[-1] == "> " + DOCUMENT_DATE_NOTICE:
        paragraphs = paragraphs[:-1]
    else:
        return None
    body = "\n\n".join(["> " + DOCUMENT_DATE_NOTICE, *paragraphs])
    return AnswerViewModelV1.create(
        **view.model_dump(exclude={"blocks", "view_model_id"}),
        view_model_id=view.view_model_id + "-reading",
        blocks=(view.blocks[0].model_copy(update={"body": body}),),
    )


def unmapped_requirement_message(reason: str) -> str:
    return {
        "CANCELLED_BY_USER": "该需求已取消",
        "SEMANTIC_UNCERTAIN": "该需求尚未明确，未执行",
    }.get(reason, "该需求的能力尚未就绪")


LF_ANALYTICS_FAILURE_MESSAGES = {
    **PROVIDER_ERROR_MESSAGES,
    "LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE": "所选统计期间超出当前业务数据源的已发布覆盖范围，本次无法计算。请改查该数据源覆盖的期间",
    "LF_ANALYTICS_PREFLIGHT_TIMEOUT": "业务数据源预检超时，本次未取得统计结果。请稍后重试，或联系管理员检查数据源连接",
    "LF_ANALYTICS_PREFLIGHT_BUSY": "数据源正在处理其他预检请求，请稍后重试",
    "LF_RUNTIME_SCHEMA_PREFLIGHT_FAILED": "无法核验业务数据源的表结构，本次未取得统计结果。请联系管理员检查数据源连接和表结构",
    "LF_RUNTIME_SCHEMA_FINGERPRINT_MISMATCH": "业务表结构与已发布的版本不一致，请联系管理员核对数据源版本",
    "LF_RUNTIME_ARTIFACT_INVALID": "数据源的已发布配置未通过校验，请联系管理员检查数据源绑定",
    "LF_RUNTIME_QUERY_NOT_APPROVED": "该统计口径尚未发布到当前数据源，请联系管理员核对查询规则",
    "LF_RUNTIME_POLICY_SCOPE_INVALID": "本次统计的指标或维度未通过数据访问规则校验，请联系管理员核对查询规则",
    "LF_RUNTIME_SCOPE_INVALID": "本次统计请求的数据访问范围校验失败，请联系管理员核对授权绑定",
    "LF_RUNTIME_SCOPE_CONTRACT_INVALID": "系统传递的统计授权格式无法通过执行校验，请联系管理员检查查询服务版本",
    "LF_RUNTIME_SCOPE_REQUEST_MISMATCH": "统计授权与当前请求不匹配，查询已停止，请重新发起查询",
    "LF_RUNTIME_SCOPE_EXPIRED": "本次统计授权已失效，请重新发起查询",
    "LF_RUNTIME_SCOPE_SOURCE_MISMATCH": "本次统计授权绑定的数据源与查询所需来源不一致，请联系管理员核对来源绑定",
    "LF_RUNTIME_SCOPE_PROFILE_VERSION_MISMATCH": "本次统计授权的数据版本与已发布版本不一致，请联系管理员核对数据版本",
    "LF_RUNTIME_SCOPE_BINDING_VERSION_MISMATCH": "本次统计授权的来源绑定版本与已发布版本不一致，请联系管理员核对来源绑定",
    "LF_RUNTIME_SCOPE_CAPABILITY_DENIED": "本次授权未覆盖请求的统计操作，请联系管理员核对该数据源的查询能力",
    "LF_RUNTIME_SCOPE_ENTITY_UNSUPPORTED": "当前汇总查询无法按本次授权的实体范围筛选，已停止计算",
    "LF_RUNTIME_SCOPE_ROW_POLICY_INVALID": "本次查询的行访问规则未通过校验，请联系管理员核对可查询的数据范围",
    "LF_RUNTIME_SCOPE_FIELD_POLICY_INVALID": "本次查询的字段访问规则未通过校验，请联系管理员核对可查询的字段范围",
    "LF_ANALYTICS_BIND_FAILED": "系统未能绑定本次统计查询，请联系管理员核对统计规则和来源配置",
    "LF_ANALYTICS_EXECUTION_NOT_BOUND": "系统未能为当前统计任务建立有效的执行绑定，请联系管理员核对运行配置",
    "LF_ANALYTICS_METRIC_NOT_APPROVED": "当前数据源尚未开放所选指标，请确认可查询的统计口径",
    "GOVERNED_ANALYTICS_RESULT_REJECTED": "返回的统计结果未通过校验，本次无法交付数值",
    "DATA_QUERY_RULE_FORBIDDEN": "当前账号未获准执行所选查询规则，请联系管理员核对规则授权",
    "SCOPE_SOURCE_NOT_AUTHORIZED": "本次查询所需的数据源未包含在授权范围内，请联系管理员核对数据源授权",
}


GOAL_FAILURE_MESSAGES = {
    "GOAL_EVIDENCE_EMPTY": "本次在获准的知识库中未检索到相关资料，无法确认该项。请补充对应文档",
    **LF_ANALYTICS_FAILURE_MESSAGES,
    "CAPABILITY_GRAIN_UNAVAILABLE": "当前获准工具不支持本次要求的统计粒度，未擅自改用其它粒度计算",
    "RELATION_NOT_APPROVED": "这两个来源之间尚无已核验的关联规则，未根据同名字段拼接结果",
    "RELATION_AMBIGUOUS": "存在多个已登记的关联方式，尚不能确定本次应使用哪一种",
    "RELATION_KEY_MISSING": "前一步结果缺少必要的关联标识，无法可靠地继续查询",
    "RELATION_KEY_LIMIT": "关联标识数量超出本次查询上限，请缩小范围；未将截断集合当作全部结果",
    "RELATION_CARDINALITY_VIOLATION": "实际关联数量与已核验的关系定义不一致，本次未合并这些记录",
    "RELATION_SOURCE_IDENTITY_CONFLICT": "前一步同一标识对应的记录存在冲突，尚不能确定关联对象",
    "RELATION_TARGET_IDENTITY_CONFLICT": "关联来源中同一标识存在冲突，本次关联结果未能核实",
    "PRODUCT_SELECTION_REQUIRED": "前一步没有得到唯一产品，请明确需要继续查询哪个产品",
    "PRODUCT_BINDING_MISSING": "已取得业务产品标识，但尚无经确认的产品资料映射，不能凭同名资料解释性能",
    "PRODUCT_BINDING_AMBIGUOUS": "该业务产品标识对应多个资料候选，需要先明确具体产品",
    "PRODUCT_BINDING_NOT_ENABLED": "该产品资料映射尚未启用，本次不能据此交付性能说明",
    "KNOWLEDGE_SEMANTIC_SOURCE_EGRESS_DENIED": "已找到相关资料，当前回答方式未获准把这些资料发送给所用模型，无法继续生成回答",
    "LF_DETAIL_ORDER_SET_LIMIT": "订单集合超出单次运单核验上限，请缩小范围；物流明细未能核实",
    "LF_DETAIL_RESULT_LIMIT": "明细超过本次核验行数上限，请缩小范围；未将截断结果作为全量交付",
    "LF_DETAIL_QUALITY_UNVERIFIED": "同一标识的登记信息存在冲突，本次明细未能核实",
    "LF_DETAIL_READ_FAILED": "明细查询未成功，本次未能核实是否存在匹配记录",
    "GOAL_DEPENDENCY_INPUT_EMPTY": "前一步查询在可见范围内没有返回记录，本项无需继续查询",
    "KNOWLEDGE_DOCUMENT_QUOTE_UNSUPPORTED": "原文摘录无法与所引资料逐字对应，暂不交付该回答",
    "KNOWLEDGE_FULLTEXT_BYTE_LIMIT": "文档大小超出本次处理上限，请缩小文档范围",
    "KNOWLEDGE_FULLTEXT_CHAR_LIMIT": "文档正文超出本次处理上限，请缩小文档范围",
    "KNOWLEDGE_FULLTEXT_PAYLOAD_LIMIT": "所选文档总量超出本次处理上限，请减少文档数量或大小",
    "KNOWLEDGE_FULLTEXT_SOURCE_EMPTY": "文档没有可读取正文，暂不能完成归纳或比较",
    "KNOWLEDGE_FULLTEXT_ENCODING_UNSUPPORTED": "文本文件编码无法读取，请提供 UTF-8 编码版本",
    "KNOWLEDGE_FULLTEXT_PARSER_COMPLETENESS_UNAVAILABLE": "该文档格式的完整解析能力尚未启用或不可用",
    "KNOWLEDGE_FULLTEXT_NEEDS_OCR": "文档含无法完整读取的扫描页、图片或文字，需要完成文字识别后再比较",
    "KNOWLEDGE_FULLTEXT_ENCRYPTED": "文档已加密，请提供可读取的版本",
    "KNOWLEDGE_FULLTEXT_PARSE_FAILED": "文档无法完整解析，请检查文件是否损坏或提供可读取版本",
    "KNOWLEDGE_FULLTEXT_DOCUMENT_STRUCTURE_UNSUPPORTED": "文档含尚无法完整解析的图片、嵌入对象或复杂结构，暂不能完成整篇比较",
    "KNOWLEDGE_FULLTEXT_DOCUMENT_INCOMPLETE": "未能完整读取文档内容，暂不能完成整篇比较",
    "KNOWLEDGE_FULLTEXT_STRUCTURE_LIMIT": "文档结构或解压规模超出本次处理上限，请缩小文档范围",
    "KNOWLEDGE_ANSWER_INCOMPLETE": "已核验的内容尚未覆盖本次问题的全部必要部分，请补充对应资料或缩小问题范围",
    "KNOWLEDGE_ANSWER_REQUIRES_CLARIFICATION": "现有回答仍需补充条件，尚未完成本次查询",
    "KNOWLEDGE_ANSWER_CONFLICT": "现有结论存在未解决的冲突，无法交付确定答案",
    "KNOWLEDGE_ANSWER_REQUIREMENTS_UNRESOLVED": "所需分析维度尚未完成绑定，无法判断回答是否完整",
    "KNOWLEDGE_ANSWER_COVERAGE_INVALID": "本次回答完整性检查未完成，请重试",
    "KNOWLEDGE_SEMANTIC_OUTPUT_BUDGET_EXCEEDED": "分析或核验结果超过本次输出上限，无法确认答案完整，请缩小问题范围",
    "KNOWLEDGE_DOCUMENT_SYNTHESIS_DISABLED": "文档内容比较能力尚未启用",
    "KNOWLEDGE_DOCUMENT_SYNTHESIS_FULL_TEXT_REQUIRED": "需要所选文档的完整可用正文，当前证据不足以完成归纳或比较",
    "KNOWLEDGE_DOCUMENT_COMPARISON_NEEDS_MULTIPLE_DOCUMENTS": "请明确选择至少两份文档进行内容比较",
    "KNOWLEDGE_ANSWER_COVERAGE_SCOPE_MISMATCH": "本次回答完整性校验未通过，请重试",
    "RETRIEVAL_BACKEND_UNAVAILABLE": "知识检索服务暂时不可用，未取得可核验证据，请稍后重试",
    "RETRIEVAL_TIMEOUT": "知识检索超时，未取得可核验证据，请稍后重试",
    "RETRIEVAL_READ_FAILURE": "知识资料读取失败，未取得可核验证据，请联系管理员检查资料索引",
    "TOOL_TIMEOUT": "本次工具调用超时，未取得可核验证据，请稍后重试",
    "RECORD_DATABASE_RANGE_UNAVAILABLE": "当前数据库查询能力尚未配置牌号与订单/销售日期的联合筛选，无法执行该范围明细查询",
    "ORDER_RANGE_DATE_OR_JOIN_INVALID": "候选记录缺少订单/销售日期，或订单与商品明细关联异常，无法可靠筛选该时间范围；请先核对源数据",
    "ORDER_RANGE_ROW_BUDGET_EXCEEDED": "结果超出本次查询的明细数量上限，请缩小订单日期范围",
    "ORDER_RANGE_DUPLICATE_ITEM": "源数据存在重复商品明细标识，无法核验记录对应关系",
    "ORDER_RANGE_HEADER_CONFLICT": "同一订单的日期或总额存在冲突，暂不交付该批明细",
    "ORDER_RANGE_RESULT_INCOMPLETE": "本次返回的记录不完整，无法作为完整范围结果交付",
    "ORDER_RANGE_RESULT_INVALID": "查询结果与已批准的产品、日期或字段合同不一致，未交付明细",
    "RECORD_ORDER_DATE_FIELD_MISSING": "资料缺少订单/销售日期字段，无法按该时间范围筛选；请补充带该日期的资料",
    "RECORD_ORDER_DATE_FIELD_AMBIGUOUS": "资料存在多个订单/销售日期字段，请先确认使用的业务日期口径",
    "RECORD_ORDER_DATE_VALUE_INVALID": "资料中的订单/销售日期缺失或无法解析，无法可靠筛选记录",
    "RECORD_REQUESTED_FIELDS_UNAVAILABLE": "资料缺少所要求的字段，无法完整交付明细",
    "RECORD_TABLE_BINDING_AMBIGUOUS": "记录涉及多个尚未明确绑定的表格，请指定对应资料",
    "RECORD_TIME_SCOPE_MISSING": "缺少订单/销售日期或时间范围，请补充查询条件",
    "RECORD_RESULT_BUDGET_EXCEEDED": "结果超出本次交付预算，请缩小查询时间范围",
}


def render_goal_delivery_entry(
    entry: GoalDeliveryEntryV1 | GoalDeliveryEntryV2,
    citation_numbers: dict[str, int],
    *,
    document_narrative: bool = False,
    include_heading: bool = True,
    canonical: bool = False,
) -> str:
    """Render a verified Delivery section without rebuilding citation identity."""
    if type(entry) not in {GoalDeliveryEntryV1, GoalDeliveryEntryV2, GoalDeliveryEntryV3}:
        raise ValueError("GOAL_DELIVERY_ENTRY_VERSION_UNSUPPORTED")
    entry = type(entry).model_validate(entry.model_dump(mode="json"))
    narrative = (
        document_narrative
        and entry.output_intent in {"summary", "comparison"}
        and entry.outcome == "ready"
        and not (type(entry) is GoalDeliveryEntryV3 and entry.subject_results)
    )
    title = entry.standalone_query.replace("\n", " ").strip()
    if narrative:
        title = "文档归纳" if entry.output_intent == "summary" else "文档比较"
    lines = [f"{'##' if narrative else '###'} {entry.ordinal}. {title}"] if include_heading else []
    if type(entry) is GoalDeliveryEntryV3 and entry.subject_results:
        if not canonical and _prefer_fact_sections((entry,)):
            lines.append(_render_fact_sections(entry, citation_numbers, include_query=False))
            return "\n\n".join(lines)
        lines.extend(
            [
                "",
                _render_subject_narrative(entry, citation_numbers)
                if _single_subject_narrative((entry,))
                else _render_subject_table((entry,), citation_numbers, canonical=canonical),
            ]
        )
    elif entry.outcome == "ready":
        if DOCUMENT_CONTENT_DATE_UNREVIEWED in entry.limitation_codes:
            lines.append("> " + DOCUMENT_DATE_NOTICE)
        if "KNOWLEDGE_ANSWER_INCOMPLETE" in entry.limitation_codes:
            lines.append(
                _overview_gap_notice(entry.limitation_codes)
                or "以下仅为已核验的部分回答，尚未覆盖本次问题的全部必要内容。"
            )
        if "RECORD_RETRIEVAL_COVERAGE_LIMITED" in entry.limitation_codes:
            lines.append("以下为本次检索并核验的记录，不代表该时间范围内的全部记录。")
        if "RECORD_SOURCE_UPDATE_TIME_UNKNOWN" in entry.limitation_codes:
            lines.append("记录按行内订单/销售日期筛选；资料更新时间尚未核实。")
        claims = entry.claims
        if narrative and include_heading:
            groups: dict[tuple[str, str], list[GoalDeliveryClaimV1]] = {}
            for claim in claims:
                key = (
                    ("dimension", claim.dimension_id)
                    if claim.dimension_id
                    else ("claim", claim.claim_id)
                )
                groups.setdefault(key, []).append(claim)
            claims = tuple(claim for group in groups.values() for claim in group)
        adaptive = (
            not canonical
            and entry.output_intent in {"answer", "summary", "comparison"}
            and "RECORD_RETRIEVAL_COVERAGE_LIMITED" not in entry.limitation_codes
        )
        if adaptive and not include_heading:
            lines.extend(fact_paragraphs(claims, entry.standalone_query, citation_numbers))
        else:
            display = (
                reading_groups(claims, entry.standalone_query)
                if adaptive
                else [[c] for c in claims]
            )
            for claim, *repeats in display:
                text = claim_with_references(claim, citation_numbers, repeats=repeats)
                lines.append(
                    text if narrative or not include_heading or "\n" in claim.text else f"- {text}"
                )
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
        if include_heading and entry.reason_codes != ("GOAL_EVIDENCE_EMPTY",):
            reason += "，暂无可交付的事实回答"
        lines.append(("- " if include_heading else "") + reason + "。")
    return (
        "\n\n" if narrative or not include_heading or any("\n" in line for line in lines) else "\n"
    ).join(lines)


def _single_subject_narrative(entries: tuple[GoalDeliveryEntryV3, ...]) -> bool:
    return (
        len(entries) == 1
        and len(entries[0].subject_results) == 1
        and entries[0].output_intent != "comparison"
    )


def _shared_statement(entry: GoalDeliveryEntryV3) -> tuple[GoalDeliveryClaimV1, ...]:
    """Only share an independently verified closing statement, preserving prior facts."""
    subjects = entry.subject_results
    if (
        entry.output_intent != "answer"
        or entry.outcome != "ready"
        or len(subjects) < 2
        or "KNOWLEDGE_ANSWER_INCOMPLETE" in entry.limitation_codes
        or preserve_reading_order(entry.standalone_query)
        or any(not s.verified_claim_ids for s in subjects)
        or any(s.reason_codes != subjects[0].reason_codes for s in subjects)
    ):
        return ()
    by_id = {c.claim_id: c for c in entry.claims}
    closing = tuple(by_id[s.verified_claim_ids[-1]] for s in subjects)
    first = closing[0]
    key = statement_key(first.text)
    if not key or any(
        c.dimension_id != first.dimension_id or statement_key(c.text) != key for c in closing[1:]
    ):
        return ()
    # An unlabelled continuation could inherit a different preceding section.
    if "\n" not in key and any(
        "\n" in by_id[cid].text for s in subjects for cid in s.verified_claim_ids[:-1]
    ):
        return ()
    # A label inside another label or a heading alone does not bind the statement.
    body = key.splitlines()[-1]
    labels = [s.display_label for s in subjects]
    if len(set(labels)) == len(labels) and all(
        label in body and not any(label in other for other in labels if other != label)
        for label in labels
    ):
        return closing
    return ()


def _prefer_fact_sections(entries: tuple[GoalDeliveryEntryV3, ...]) -> bool:
    """A compact subject comparison fits in cells. Independent topics and nested blocks do not."""
    return _single_subject_narrative(entries) or any(
        reading_preference(entry.standalone_query) != "auto"
        or _shared_statement(entry)
        or any(len(s.verified_claim_ids) > 1 for s in entry.subject_results)
        or any("\n" in c.text or len(c.text) > SHORT_FACT_LENGTH for c in entry.claims)
        for entry in entries
    )


def _render_fact_sections(
    entry: GoalDeliveryEntryV3, numbers: dict[str, int], *, include_query: bool
) -> str:
    by_id = {c.claim_id: c for c in entry.claims}
    lines = []
    if include_query:
        query = " ".join(entry.standalone_query.splitlines())
        lines.append(f"# {entry.ordinal}. {query}")

    # A shared notice is safe only when all verified subjects have the same limitations.
    notices = {
        _subject_limitation(entry, s) for s in entry.subject_results if s.outcome == "verified"
    }
    common = next(iter(notices)) if len(notices) == 1 else None
    date_first = DOCUMENT_CONTENT_DATE_UNREVIEWED in entry.limitation_codes
    if common and date_first:
        lines.append("> " + common)
    shared = _shared_statement(entry) if common else ()
    multiple = len(entry.subject_results) > 1
    if shared:
        multiple = sum(len(s.verified_claim_ids) > 1 for s in entry.subject_results) > 1
    for subject in entry.subject_results:
        ids = subject.verified_claim_ids[:-1] if shared else subject.verified_claim_ids
        if shared and not ids:
            continue
        if multiple:
            lines.append("## " + " ".join(subject.display_label.splitlines()))
        if not ids:
            label = "" if multiple else subject.display_label + "："
            lines.append(label + "暂无可核验答案。")
        else:
            lines.extend(
                fact_paragraphs([by_id[cid] for cid in ids], entry.standalone_query, numbers)
            )
        if not common or not ids:
            lines.append("> " + _subject_limitation(entry, subject))
    if shared:
        lines.append(claim_with_references(shared[0], numbers, repeats=shared[1:]))
    if common and not date_first:
        lines.append("> " + common)
    return "\n\n".join(lines)


def _overview_gap_notice(codes: tuple[str, ...]) -> str:
    missing = [point.value for point in OverviewPoint if point.missing_code in codes]
    return "本次回答尚未核实" + "、".join(missing) + "。" if missing else ""


def _subject_limitation(entry: GoalDeliveryEntryV3, subject) -> str:
    if subject.outcome == "insufficient":
        if "KNOWLEDGE_SEMANTIC_SOURCE_EGRESS_DENIED" in entry.reason_codes:
            return GOAL_FAILURE_MESSAGES["KNOWLEDGE_SEMANTIC_SOURCE_EGRESS_DENIED"] + "。"
        return "现有获准资料不足以证明该主体所问事实，请补充相关文档；暂无可核验的适用时间。"
    coverage = _overview_gap_notice(subject.reason_codes) or (
        "仅为已核验的部分回答，尚未覆盖本次问题的全部必要内容。"
        if "KNOWLEDGE_ANSWER_INCOMPLETE" in entry.limitation_codes
        else ""
    )
    if "DOCUMENT_EXCERPT_FIELDS_VERIFIED" in subject.reason_codes:
        coverage += "仅核对两份资料所引片段中的指定字段，未作全文比较。"
    if "DOCUMENT_MEASUREMENT_UNCONFIRMED" in subject.reason_codes:
        coverage += "仅凭这些记载不能直接认定任一数值为最终实测值。"
    if DOCUMENT_CONTENT_DATE_UNREVIEWED in entry.limitation_codes:
        return coverage + DOCUMENT_DATE_NOTICE
    return coverage + "时间范围以所引资料明确记载为限；未记载的时间不作推定。"


def _render_subject_narrative(entry: GoalDeliveryEntryV3, citation_numbers: dict[str, int]) -> str:
    subject = entry.subject_results[0]
    allowed = set(subject.verified_claim_ids)
    lines = [
        claim_with_references(claim, citation_numbers)
        for claim in entry.claims
        if claim.claim_id in allowed
    ]
    if not lines:
        lines.append(f"{subject.display_label}：暂无可核验答案。")
    notice = "> " + _subject_limitation(entry, subject)
    if DOCUMENT_CONTENT_DATE_UNREVIEWED in entry.limitation_codes and subject.outcome == "verified":
        lines.insert(0, notice)
    else:
        lines.append(notice)
    return "\n\n".join(lines)


def _render_subject_table(
    entries: tuple[GoalDeliveryEntryV3, ...],
    citation_numbers: dict[str, int],
    *,
    canonical: bool,
    include_query: bool = False,
) -> str:
    """Compare approved results without merging their query or citation identities."""
    first_column = "查询事项" if include_query else "查询主体"
    # A ready entry binds every subject to verified claims. Only the reading
    # copy may move a shared notice above them. Preserve per-row gaps and signatures.
    entry = entries[0]
    subjects = entry.subject_results
    shared = (
        not canonical
        and len(entries) == 1
        and entry.outcome == "ready"
        and len(subjects) > 1
        and all(code == DOCUMENT_CONTENT_DATE_UNREVIEWED for code in entry.limitation_codes)
        and not _overview_gap_notice(subjects[0].reason_codes)
        and all(s.reason_codes == subjects[0].reason_codes for s in subjects[1:])
    )
    if shared:
        lines = [
            "> " + _subject_limitation(entry, subjects[0]),
            "",
            f"| {first_column} | 核验结果 |",
            "| --- | --- |",
        ]
    else:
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
            cells = (
                (label, answer) if shared else (label, answer, _subject_limitation(entry, subject))
            )
            lines.append("| " + " | ".join(_markdown_table_cell(value) for value in cells) + " |")
    return "\n".join(lines)


def _markdown_table_cell(value: str) -> str:
    """Keep approved text in a single cell without changing citation identity."""
    return " ".join(value.splitlines()).replace("\\", "\\\\").replace("|", "\\|")


def project_goal_delivery_answer_view(
    projection: GoalDeliveryProjectionV1,
    *,
    locale: str,
    timezone: str,
    document_narrative: bool = False,
) -> AnswerViewModelV1:
    """Expose a single-goal Delivery projection through the AnswerView boundary.

    The composite projection already owns its own answer-view projection; this is the
    matching boundary for the ordinary single-goal ``GoalDeliveryProjection`` so that a
    Supervisor ``limited``/``ready`` terminal progress still emits a final result event.
    """
    citations = tuple(
        CitationItemV2.model_validate(item.model_dump(mode="json", exclude={"shipment_number"}))
        for item in projection.citation_catalog
    )
    delivery_ref = ArtifactRef(
        artifact_id=f"goal-delivery-{projection.content_hash[:24]}",
        revision=1,
        artifact_hash=projection.content_hash,
    )
    if projection.outcome == "refused":
        blocks = (
            RefusalBlockV1(
                block_id=f"goal-refusal-{projection.content_hash[:24]}",
                order=0,
                binding=ContentBindingV1(),
                title="当前结果无法交付",
                message="\n\n".join(
                    render_goal_delivery_entry(
                        entry, {}, include_heading=len(projection.entries) > 1
                    )
                    for entry in projection.entries
                ),
                reason_code=projection.reason_codes[0],
                recoverable=True,
            ),
        )
    elif projection.outcome == "failed":
        # Failed execution carries no refusal and must not be presented as an access denial.
        items = tuple(
            LimitationItemV1(
                limitation_id=f"goal-failure-{entry.ordinal}",
                code=entry.reason_codes[0],
                message=render_goal_delivery_entry(entry, {}, include_heading=False),
                severity="blocking",
            )
            for entry in projection.entries
        )
        blocks = (
            LimitationsBlockV1(
                block_id=f"goal-failure-{projection.content_hash[:24]}",
                order=0,
                binding=ContentBindingV1(
                    limitation_ids=tuple(item.limitation_id for item in items)
                ),
                items=items,
            ),
        )
    else:
        blocks = knowledge_answer_blocks(
            render_goal_claim_text(projection, document_narrative=document_narrative),
            projection.entries,
            citations,
            projection.content_hash,
        )
    status = (
        "ready"
        if projection.outcome == "ready"
        else "refused"
        if projection.outcome == "refused"
        else "failed"
        if projection.outcome == "failed"
        else "partial"
    )
    return AnswerViewModelV1.create(
        view_model_id=f"goal-answer-{projection.content_hash[:24]}",
        delivery_plan_ref=delivery_ref,
        request_id=projection.request_id,
        trace_id=projection.trace_id,
        status=status,
        locale=locale,
        timezone=timezone,
        blocks=blocks,
        citations=citations,
        reason_codes=(*projection.reason_codes, "GOAL_DELIVERY_DOCUMENT_DATE_ONLY")
        if _only_document_date_limited(projection)
        else projection.reason_codes,
        created_at=projection.projected_at,
    )
