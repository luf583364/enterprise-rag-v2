"""One Delivery composition of verified Goal outputs and safe terminal states."""

from app.domain.agent_run.goal_product_analysis_request import GoalDeliveryRequestV6
from app.domain.observability.sink import observe_result
from app.domain.observability.operation_result_projection import stage_result

from typing import Literal
from datetime import datetime

from pydantic import Field, model_validator

from app.application.delivery.goal_delivery_projection import (
    project_goal_delivery,
    render_goal_delivery_entry,
)
from app.application.delivery.knowledge_answer_blocks import knowledge_answer_blocks
from app.domain.agent_run.goal_business_delivery import (
    ANALYTICS_METRIC_LABELS,
    GoalBusinessDeliveryProjectionV1,
    GoalBusinessDeliveryProjectionV2,
    render_goal_business_entry,
    monthly_summary_line,
)
from app.domain.agent_run.goal_catalog_delivery import (
    GoalCatalogDeliveryProjectionV2,
    _safe_markdown,
    render_goal_catalog_entry,
)
from app.domain.agent_run.goal_delivery import (
    GoalDeliveryEntryV2,
    GoalDeliveryRequestV2,
    GoalDeliveryRequestV3,
)
from app.domain.agent_run.answer_view_model import (
    AnswerViewModelV1,
    CitationItemV2,
    ContentBindingV1,
    RefusalBlockV1,
)
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.agent_run.goal_analysis_result import has_limited_answer
from app.domain.agent_run.goal_catalog_analysis_request import GoalDeliveryRequestV4
from app.domain.agent_run.goal_business_analysis import matches_business_payload
from app.domain.evidence.goal_evidence_status import GoalEvidenceStatusBatchV1
from app.domain.query_routing.continuation_route_plan import RoutePlanV4, RoutePlanV5
from app.domain.query_routing.analysis_binding import ANALYSIS_GOALS
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.query_routing.route_plan import RoutePlanV3, RoutePlanV6
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.domain.reporting.goal_report_result import GoalReportArtifactResultV1


class GoalCompositeDeliveryProjectionV1(ContractModel):
    schema_version: Literal["goal-composite-delivery-projection.v1"] = (
        "goal-composite-delivery-projection.v1"
    )
    route_plan: RoutePlanV3 | RoutePlanV4 | RoutePlanV5 | RoutePlanV6
    grant: AuthorizedScopeGrantV3
    status: GoalEvidenceStatusBatchV1
    knowledge_request: (
        GoalDeliveryRequestV6 | GoalDeliveryRequestV4 | GoalDeliveryRequestV2 | None
    ) = None
    catalog: GoalCatalogDeliveryProjectionV2 | None = None
    business: GoalBusinessDeliveryProjectionV1 | GoalBusinessDeliveryProjectionV2 | None = None
    report_enabled: bool = False
    report_artifacts: tuple[GoalReportArtifactResultV1, ...] = ()
    projected_at: datetime
    outcome: Literal["ready", "partial", "refused", "failed"]
    text: str = Field(min_length=1, max_length=200_000)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    @observe_result(
        "delivery.goal_composite", lambda result: stage_result("delivery", result.outcome)
    )
    def build(cls, **values):
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        draft = cls.model_construct(**payload)
        outcome, text, _, _ = _compose(draft)
        payload.update(outcome=outcome, text=text)
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _closed(self):
        outcome, text, _, _ = _compose(self)
        if (self.outcome, self.text) != (outcome, text) or self.content_hash != canonical_sha256(
            self.model_dump(mode="json", exclude={"content_hash"})
        ):
            raise ValueError("GOAL_COMPOSITE_DELIVERY_NOT_CLOSED")
        return self

    @property
    def citation_catalog(self):
        return _compose(self)[2]

    @property
    def reason_codes(self):
        return (f"GOAL_COMPOSITE_DELIVERY_{self.outcome.upper()}",)


class GoalCompositeDeliveryProjectionV2(GoalCompositeDeliveryProjectionV1):
    schema_version: Literal["goal-composite-delivery-projection.v2"] = (
        "goal-composite-delivery-projection.v2"
    )
    knowledge_request: GoalDeliveryRequestV3
    outcome: Literal["ready", "partial", "insufficient", "refused", "failed"]


def project_goal_composite_answer_view(
    projection: GoalCompositeDeliveryProjectionV1,
    *,
    locale: str,
    timezone: str,
    document_narrative: bool = False,
) -> AnswerViewModelV1:
    """Expose the sealed composite Delivery through the existing AnswerView boundary."""

    _, body, catalog, knowledge_entries = _compose(
        projection, document_narrative=document_narrative, canonical=False
    )
    business_evidence_ids = {
        citation.citation_id: evidence_id
        for entry in (projection.business.analysis.entries if projection.business else ())
        for evidence_id, citation in zip(entry.evidence_ids, entry.citations, strict=True)
    }
    citations = tuple(
        CitationItemV2.model_validate(
            {
                **item.model_dump(mode="json", exclude={"shipment_number"}),
                **(
                    {"evidence_id": item.evidence_id}
                    if hasattr(item, "evidence_id")
                    else {"evidence_id": business_evidence_ids[item.citation_id]}
                ),
            }
        )
        for item in catalog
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
                label=None,
                order=0,
                binding=ContentBindingV1(),
                citation_ids=(),
                title="当前结果无法交付",
                message=projection.text,
                reason_code=projection.reason_codes[0],
                recoverable=True,
            ),
        )
    else:
        blocks = knowledge_answer_blocks(
            body, knowledge_entries, citations, projection.content_hash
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
        request_id=projection.grant.request_id,
        trace_id=projection.grant.trace_id,
        status=status,
        locale=locale,
        timezone=timezone,
        blocks=blocks,
        citations=citations,
        reason_codes=projection.reason_codes,
        created_at=projection.projected_at,
    )


def render_goal_composite_delivery_text(
    projection: GoalCompositeDeliveryProjectionV1, *, document_narrative: bool = False
) -> str:
    """Present the sealed projection without changing its canonical text or hash."""
    if type(projection) not in {
        GoalCompositeDeliveryProjectionV1,
        GoalCompositeDeliveryProjectionV2,
    }:
        raise ValueError("GOAL_COMPOSITE_DELIVERY_VERSION_UNSUPPORTED")
    projection = type(projection).model_validate(projection.model_dump(mode="json"))
    from app.application.delivery.knowledge_answer_blocks import knowledge_answer_text

    _, body, catalog, entries = _compose(
        projection, document_narrative=document_narrative, canonical=False
    )
    return knowledge_answer_text(body, entries, catalog)


def independent_analytics_with_empty_search(route, status: GoalEvidenceStatusBatchV1) -> bool:
    """A zero-hit search has no document to admit. It cannot veto a separate
    verified calculation or supply a fact, citation or report input of its own.
    """
    if (
        type(status) is not GoalEvidenceStatusBatchV1
        or status.outcome != "refused"
        or not status.governance_hash
        or status.evidence_view_hash
        or route.unmapped_requirements
        or len(route.goals) != len(status.entries)
    ):
        return False
    analytics = searches = 0
    for goal, entry in zip(route.goals, status.entries, strict=True):
        if (
            goal.goal_id != entry.goal_id
            or goal.depends_on_goal_ids
            or entry.execution_disposition != "scheduled"
        ):
            return False
        if (
            goal.goal_type in ANALYSIS_GOALS
            and goal.analysis_binding
            and entry.outcome == "unsupported"
            and entry.reason_code == "GOAL_EVIDENCE_ADAPTER_UNAVAILABLE"
        ):
            analytics += 1
        elif (
            goal.goal_type == "knowledge.question_answer"
            and goal.output_intent == "answer"
            and goal.document_answer_purpose == "document_content"
            and entry.outcome == "insufficient"
            and entry.reason_code == "GOAL_EVIDENCE_EMPTY"
        ):
            searches += 1
        else:
            return False
    return bool(analytics and searches)


def _compose(
    request: GoalCompositeDeliveryProjectionV1,
    *,
    document_narrative: bool = False,
    canonical: bool = True,
):
    route, grant, status = request.route_plan, request.grant, request.status
    route_hash = canonical_sha256(route)
    deadline = min(filter(None, (grant.expires_at, grant.authorization_revalidate_at)))
    if (
        (
            status.request_id,
            status.trace_id,
            status.actor_id,
            status.release_id,
            status.route_hash,
            status.grant_hash,
        )
        != (
            grant.request_id,
            grant.trace_id,
            grant.actor_id,
            grant.release_id,
            route_hash,
            grant.grant_hash,
        )
        or route.scope.authorized_scope_grant_ref != grant.to_route_ref_v3()
        or request.projected_at.tzinfo is None
        or request.projected_at.utcoffset() is None
        or not grant.issued_at <= request.projected_at < deadline
    ):
        raise ValueError("GOAL_COMPOSITE_DELIVERY_LINEAGE_MISMATCH")
    goals = {goal.goal_id: goal for goal in route.goals}
    expected = {(item.ordinal, item.requirement_id, item.goal_id) for item in route.goals}
    expected.update(
        (item.ordinal, item.requirement_id, None) for item in route.unmapped_requirements
    )
    if expected != {(item.ordinal, item.requirement_id, item.goal_id) for item in status.entries}:
        raise ValueError("GOAL_COMPOSITE_DELIVERY_REQUIREMENTS_MISMATCH")
    knowledge = (
        project_goal_delivery(request.knowledge_request) if request.knowledge_request else None
    )
    if request.knowledge_request and (
        request.knowledge_request.route_hash != route_hash
        or request.knowledge_request.grant_ref != grant.to_route_ref_v3()
        or {
            (entry.ordinal, entry.requirement_id, entry.goal_id)
            for entry in request.knowledge_request.analysis_batch.entries
        }
        != expected
        or request.knowledge_request.requested_at > request.projected_at
    ):
        raise ValueError("GOAL_COMPOSITE_DELIVERY_KNOWLEDGE_MISMATCH")
    if type(request.knowledge_request) is GoalDeliveryRequestV4 and (
        request.catalog is None
        or request.catalog.analysis.evidence_hash
        != request.knowledge_request.analysis_request.evidence_view.catalog_evidence.content_hash
    ):
        raise ValueError("GOAL_COMPOSITE_DELIVERY_CATALOG_PROOF_MISMATCH")
    if type(request.knowledge_request) is GoalDeliveryRequestV6 and (
        request.business is None
        or request.business.analysis.evidence_hash
        != request.knowledge_request.analysis_request.evidence_view.product_evidence.content_hash
    ):
        raise ValueError("GOAL_COMPOSITE_DELIVERY_PRODUCT_PROOF_MISMATCH")
    if type(request) is GoalCompositeDeliveryProjectionV2:
        if status.outcome != "ready" or any(e.outcome != "ready" for e in status.entries):
            raise ValueError("GOAL_FACT_PARTIAL_ADMISSION_NOT_READY")
        if (
            request.catalog
            or request.business
            or request.report_enabled
            or request.report_artifacts
        ):
            raise ValueError("GOAL_FACT_PARTIAL_KNOWLEDGE_ONLY")
        from app.application.delivery.goal_delivery_projection import render_goal_claim_text

        text = (
            render_goal_claim_text(
                knowledge, document_narrative=document_narrative, canonical=canonical
            )
            if knowledge.outcome in {"ready", "partial", "insufficient"}
            else "\n\n".join(render_goal_delivery_entry(e, {}) for e in knowledge.entries)
        )
        return knowledge.outcome, text, knowledge.citation_catalog, knowledge.entries
    for projection in (request.catalog, request.business):
        if projection and (
            (
                projection.request_id,
                projection.actor_id,
                projection.grant_ref,
                projection.analysis.route_hash,
            )
            != (grant.request_id, grant.actor_id, grant.to_route_ref_v3(), route_hash)
            or projection.analysis.batch_hash != status.execution_batch_hash
            or projection.projected_at > request.projected_at
        ):
            raise ValueError("GOAL_COMPOSITE_DELIVERY_PROVIDER_MISMATCH")
    if status.outcome == "ready" and knowledge and knowledge.outcome == "refused":
        # Retain Analysis's safe missing-fact explanation; the refused projection
        # already withholds every claim, including otherwise-ready sibling Goals.
        return (
            "refused",
            "\n\n".join(render_goal_delivery_entry(entry, {}) for entry in knowledge.entries),
            (),
            (),
        )
    if (
        status.outcome == "refused"
        and not (
            request.business
            and not knowledge
            and not request.catalog
            and not request.report_artifacts
            and independent_analytics_with_empty_search(route, status)
            and {entry.goal_id for entry in request.business.analysis.entries}
            == {goal.goal_id for goal in route.goals if goal.goal_type in ANALYSIS_GOALS}
            and all(entry.outcome == "ready" for entry in request.business.analysis.entries)
        )
        or any(
            entry.outcome
            in {
                "not_ready",
                "covered_not_ready",
                "needs_clarification",
            }
            for entry in status.entries
        )
        or knowledge
        and knowledge.outcome == "refused"
        or request.catalog
        and request.catalog.outcome == "refused"
    ):
        return "refused", "本次请求未通过证据核验，不交付目录或事实内容。", (), ()
    citations = knowledge.citation_catalog if knowledge else ()
    if request.business:
        citations = (*citations, *request.business.citations)
    if len({item.citation_id for item in citations}) != len(citations):
        raise ValueError("GOAL_COMPOSITE_DELIVERY_CITATION_COLLISION")
    numbers = {item.citation_id: index for index, item in enumerate(citations, 1)}
    rendered, completed, limited = {}, set(), set()
    by_status = {entry.goal_id: entry for entry in status.entries if entry.goal_id is not None}
    if knowledge:
        for entry in knowledge.entries:
            if entry.outcome == "ready":
                source = by_status[entry.goal_id]
                used = tuple(
                    dict.fromkeys(cid for claim in entry.claims for cid in claim.citation_ids)
                )
                if source.outcome != "ready" or not set(used) <= set(source.citation_ids):
                    raise ValueError("GOAL_COMPOSITE_DELIVERY_KNOWLEDGE_STATUS_MISMATCH")
                rendered[entry.goal_id] = render_goal_delivery_entry(
                    entry, numbers, document_narrative=document_narrative, canonical=canonical
                )
                if has_limited_answer((entry,)):
                    limited.add(entry.goal_id)
                else:
                    completed.add(entry.goal_id)
            elif entry.outcome == "failed":
                rendered[entry.goal_id] = render_goal_delivery_entry(entry, numbers)
    for projection, render in (
        (request.catalog, render_goal_catalog_entry),
        (request.business, render_goal_business_entry),
    ):
        if projection is None:
            continue
        for entry in projection.analysis.entries:
            goal = goals.get(entry.goal_id)
            if entry.outcome in {"failed", "blocked"}:
                source = by_status.get(entry.goal_id)
                if (
                    goal is None
                    or source is None
                    or source.outcome != entry.outcome
                    or (entry.ordinal, entry.requirement_id, entry.standalone_query)
                    != (goal.ordinal, goal.requirement_id, goal.standalone_query)
                ):
                    raise ValueError("GOAL_COMPOSITE_DELIVERY_TERMINAL_MISMATCH")
                continue
            if (
                goal is None
                or projection is request.business
                and not matches_business_payload(goal.goal_type, entry.payload)
                or projection is request.catalog
                and (
                    goal.goal_type != "knowledge.question_answer"
                    or goal.output_intent != "document_catalog"
                )
                or goal.depends_on_goal_ids
                and not (
                    projection is request.business
                    and set(goal.depends_on_goal_ids)
                    == {proof.source_goal_id for proof in entry.relation_proofs}
                )
                or by_status[entry.goal_id].execution_disposition != "scheduled"
                or by_status[entry.goal_id].outcome != "unsupported"
                or (entry.ordinal, entry.requirement_id, entry.standalone_query)
                != (goal.ordinal, goal.requirement_id, goal.standalone_query)
                or entry.goal_id in completed
            ):
                raise ValueError("GOAL_COMPOSITE_DELIVERY_GOAL_MISMATCH")
            if request.knowledge_request:
                placeholder = next(
                    source
                    for source in request.knowledge_request.analysis_batch.entries
                    if source.goal_id == entry.goal_id
                )
                if (
                    placeholder.outcome != "unsupported"
                    or placeholder.allocated_budget is not None
                    or placeholder.candidate_set_hash is not None
                    or placeholder.verified_claims
                    or placeholder.rejected_claims
                    or placeholder.evidence_ids
                    or placeholder.citation_ids
                    or projection is request.catalog
                    and any(
                        not set(doc.subject_ids) <= set(placeholder.subject_ids)
                        for doc in entry.documents
                    )
                ):
                    raise ValueError("GOAL_COMPOSITE_DELIVERY_PLACEHOLDER_MISMATCH")
            if projection is request.business and entry.outcome == "ready":
                answer = entry.monthly_answer
                requested = answer.request if answer else entry.comparison_display
                if (
                    requested != goal.analysis_answer
                    or (entry.comparison_display and goal.goal_type != "business.comparison")
                    or (
                        answer
                        and (
                            not goal.analysis_binding
                            or goal.analysis_binding.comparison_period
                            or answer.threshold_reply_ref != goal.threshold_reply_ref
                            or answer.period != goal.analysis_binding.primary_period
                            or answer.metric_id != goal.analysis_binding.metric_id
                        )
                    )
                ):
                    raise ValueError("LF_ANSWER_PLAN_MISMATCH")
            rendered[entry.goal_id] = (
                render(
                    entry,
                    numbers,
                    binding=goal.analysis_binding,
                    sectioned=not canonical
                    and any(other.goal_type not in ANALYSIS_GOALS for other in route.goals),
                )
                if projection is request.business
                else render(entry)
            )
            if projection is request.business and goal.goal_type == "business.order_shipments":
                from app.domain.agent_run.goal_business_delivery import render_order_shipments

                parent = next(
                    (
                        p
                        for p in projection.analysis.entries
                        if p.goal_id in goal.depends_on_goal_ids
                    ),
                    None,
                )
                rendered[entry.goal_id] = render_order_shipments(parent, entry, numbers)
            if projection is request.business and entry.has_known_gaps:
                limited.add(entry.goal_id)
            else:
                completed.add(entry.goal_id)
    reports = {
        goal.goal_id: goal for goal in route.goals if goal.goal_type == "delivery.report_request"
    }
    if len({result.report_goal_id for result in request.report_artifacts}) != len(
        request.report_artifacts
    ):
        raise ValueError("GOAL_COMPOSITE_REPORT_DUPLICATE")
    for result in request.report_artifacts:
        goal = reports.get(result.report_goal_id)
        if (
            not request.report_enabled
            or goal is None
            or (result.request_id, result.trace_id) != (grant.request_id, grant.trace_id)
            or goal.output_intent != "report"
            or (
                result.outcome == "ready"
                and by_status[goal.goal_id].execution_disposition != "delivery_only"
            )
        ):
            raise ValueError("GOAL_COMPOSITE_REPORT_MISMATCH")
        if result.outcome != "ready":
            continue
        if not goal.depends_on_goal_ids or not set(goal.depends_on_goal_ids) <= completed:
            raise ValueError("GOAL_COMPOSITE_REPORT_DEPENDENCIES_NOT_READY")
        artifact = result.artifact
        rendered[goal.goal_id] = (
            f"### {goal.ordinal}. {_safe_markdown(goal.standalone_query)}\n\n"
            f"HTML 报告已保存：[预览](/api/reports/goal-artifacts/{artifact.report_snapshot_id}/preview)"
            f" · [下载 HTML](/api/reports/goal-artifacts/{artifact.report_snapshot_id}/export?format=html)"
        )
        completed.add(goal.goal_id)
    # Only explicit short answers use this chat presentation. Canonical text and
    # the citation catalog stay unchanged, including when one metric failed.
    inline_totals = (
        not canonical
        and isinstance(route, RoutePlanV6)
        and request.business is not None
        and all(
            g.goal_type == "business.descriptive_analysis"
            and g.output_intent == "answer"
            and g.analysis_binding
            and g.analysis_answer
            and g.analysis_answer.operation == "total"
            and g.analysis_answer.presentation == "brief"
            for g in route.goals
        )
    )
    sections = []
    report_results = {result.report_goal_id: result for result in request.report_artifacts}
    for item in status.entries:
        if item.goal_id in rendered:
            sections.append(rendered[item.goal_id])
            continue
        goal = goals.get(item.goal_id)
        if (
            goal
            and goal.goal_type == "business.order_shipments"
            and item.reason_code == "GOAL_DEPENDENCY_INPUT_EMPTY"
            and request.business
            and len(goal.depends_on_goal_ids) == 1
            and any(
                e.goal_id == goal.depends_on_goal_ids[0] and e.outcome == "empty"
                for e in request.business.analysis.entries
            )
        ):
            sections.append(
                f"### {item.ordinal}. 关联运单\n\n没有符合条件的销售订单，无须查询运单。"
            )
            completed.add(item.goal_id)
            continue
        title = goal.standalone_query if goal else "未支持的需求"
        if inline_totals and goal:
            title = ANALYTICS_METRIC_LABELS.get(goal.analysis_binding.metric_id, title)
        terminal = (
            "blocked"
            if goal and goal.depends_on_goal_ids
            else ("failed" if item.outcome == "failed" else "unsupported")
        )
        report_result = report_results.get(item.goal_id)
        reason_code = item.reason_code
        if report_result is not None:
            terminal = (
                "unsupported" if report_result.outcome == "unavailable" else report_result.outcome
            )
            reason_code = report_result.reason_code
        elif (
            goal
            and goal.goal_type == "delivery.report_request"
            and set(goal.depends_on_goal_ids) <= completed
        ):
            terminal, reason_code = "unsupported", "GOAL_REPORT_ARTIFACT_UNAVAILABLE"
        sections.append(
            render_goal_delivery_entry(
                GoalDeliveryEntryV2(
                    ordinal=item.ordinal,
                    goal_id=item.goal_id,
                    requirement_id=item.requirement_id,
                    standalone_query=title,
                    output_intent=goal.output_intent if goal else "answer",
                    subject_ids=tuple(part.subject_id for part in goal.subjects) if goal else (),
                    depends_on_goal_ids=goal.depends_on_goal_ids if goal else (),
                    outcome=terminal,
                    reason_codes=(reason_code,),
                ),
                numbers,
            )
        )
    outcome = (
        "failed"
        if not completed and not limited
        else "ready"
        if len(completed) == len(status.entries)
        else "partial"
    )
    if inline_totals and outcome == "ready":
        lines = {e.goal_id: monthly_summary_line(e) for e in request.business.analysis.entries}
        if len(lines) == len(status.entries) and all(lines.values()):
            return outcome, "\n".join(lines[g.goal_id] for g in route.goals), citations, ()
    return outcome, "\n\n".join(sections), citations, knowledge.entries if knowledge else ()
