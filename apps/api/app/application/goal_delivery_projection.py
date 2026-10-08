"""Deterministic Delivery projection for verified Goal Analysis results."""

from datetime import datetime

from app.domain.agent_run.goal_analysis_request import (
    GoalAnalysisRequestV1,
    GoalAnalysisRequestV2,
    GoalAnalysisRequestV3,
)
from app.domain.agent_run.goal_analysis_result import GoalAnalysisBatchV1, GoalAnalysisBatchV2
from app.domain.agent_run.goal_delivery import (
    GoalDeliveryClaimV1,
    GoalDeliveryEntryV1,
    GoalDeliveryProjectionV1,
    GoalDeliveryRequestV1,
    GoalDeliveryRequestV2,
    GoalDeliveryEntryV2,
    GoalDeliveryProjectionV2,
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


def project_goal_delivery(
    request: GoalDeliveryRequestV1 | GoalDeliveryRequestV2,
) -> GoalDeliveryProjectionV1 | GoalDeliveryProjectionV2:
    if type(request) not in {GoalDeliveryRequestV1, GoalDeliveryRequestV2}:
        raise ValueError("GOAL_DELIVERY_REQUEST_VERSION_UNSUPPORTED")
    request = type(request).model_validate(request.model_dump(mode="json"))
    by_goal = {entry.goal_id: entry for entry in request.analysis_batch.entries}
    resolved: dict[str, str] = {}

    def outcome(goal_id: str) -> str:
        if goal_id in resolved:
            return resolved[goal_id]
        entry = by_goal[goal_id]
        if entry.outcome != "verified":
            resolved[goal_id] = entry.outcome
        elif any(outcome(dependency_id) != "ready" for dependency_id in entry.depends_on_goal_ids):
            resolved[goal_id] = "blocked"
        else:
            resolved[goal_id] = "ready"
        return resolved[goal_id]

    statuses = {entry.goal_id: outcome(entry.goal_id) for entry in request.analysis_batch.entries}
    request_refused = "refused" in statuses.values()
    citations = {item.evidence_id: item for item in request.citation_catalog}
    entries = []
    for source in request.analysis_batch.entries:
        status = statuses[source.goal_id]
        if request_refused and status == "ready":
            status = "withheld"
        claims = ()
        if status == "ready":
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
            GoalDeliveryEntryV2 if type(request) is GoalDeliveryRequestV2 else GoalDeliveryEntryV1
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
    projection_type = (
        GoalDeliveryProjectionV2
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
    if type(projection) not in {GoalDeliveryProjectionV1, GoalDeliveryProjectionV2}:
        raise ValueError("GOAL_DELIVERY_PROJECTION_VERSION_UNSUPPORTED")
    projection = type(projection).model_validate(projection.model_dump(mode="json"))
    if projection.outcome not in {"ready", "partial"}:
        raise ValueError("GOAL_DELIVERY_TEXT_NOT_READY")
    citation_numbers = {
        item.citation_id: index for index, item in enumerate(projection.citation_catalog, 1)
    }
    return "\n\n".join(
        render_goal_delivery_entry(entry, citation_numbers) for entry in projection.entries
    )


def unmapped_requirement_message(reason: str) -> str:
    return {
        "CANCELLED_BY_USER": "该需求已取消",
        "SEMANTIC_UNCERTAIN": "该需求尚未明确，未执行",
    }.get(reason, "该需求的能力尚未就绪")


def render_goal_delivery_entry(
    entry: GoalDeliveryEntryV1 | GoalDeliveryEntryV2, citation_numbers: dict[str, int]
) -> str:
    """Render a verified Delivery section without rebuilding citation identity."""
    if type(entry) not in {GoalDeliveryEntryV1, GoalDeliveryEntryV2}:
        raise ValueError("GOAL_DELIVERY_ENTRY_VERSION_UNSUPPORTED")
    entry = type(entry).model_validate(entry.model_dump(mode="json"))
    title = entry.standalone_query.replace("\n", " ").strip()
    lines = [f"### {entry.ordinal}. {title}"]
    if entry.outcome == "ready":
        for claim in entry.claims:
            references = "".join(f"〔{citation_numbers[item]}〕" for item in claim.citation_ids)
            lines.append(f"- {claim.text}{references}")
    else:
        reason = (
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
                    else "该目标未形成可核验结论"
                )
            )
        )
        lines.append(f"- {reason}，暂无可交付的事实回答。")
    return "\n".join(lines)
