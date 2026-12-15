"""Original-plan selection at the existing chat orchestration boundary."""

from datetime import datetime, timezone

import anyio

from app.core.config import get_settings
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.query_routing.route_plan import RoutePlanV3
from app.schemas.events import (
    StartEvent,
    AnswerDeltaEvent,
    CitationsEvent,
    DoneEvent,
    ErrorEvent,
    WarningEvent,
)


def _ref(prefix, value):
    return ArtifactRef(
        artifact_id=prefix + value.content_hash[:24], revision=1, artifact_hash=value.content_hash
    )


async def selected_goal_events(
    request,
    *,
    request_id,
    planning,
    runtime,
    assembler,
    strategy,
    verifier,
    budget,
    prepare,
    selection,
    consume,
    check,
    remaining_calls,
    deadline,
    dependency_results,
    business_date_reader,
    topic_review_reader,
    business_date_review_enabled,
    document_topics_enabled,
):
    from app.application.conversation.chat_service import (
        MAX_EXECUTION_ELAPSED_MS,
        _goal_terminal_status_message,
        _project_primary_citation,
    )
    from app.application.delivery.goal_delivery_projection import render_goal_delivery_text
    from app.application.orchestration.goal_selection_delivery import finish_selected_knowledge

    handoff = planning.multi_goal_handoff if planning is not None else None
    if (
        handoff is None
        or type(handoff.route) is not RoutePlanV3
        or handoff.route.clarification is not None
        or handoff.pending_state is not None
        or handoff.previous_pending_state is not None
        or runtime is None
    ):
        raise ValueError("GOAL_SELECTION_ORIGINAL_PLAN_UNAVAILABLE")
    if check is not None:
        check()
    if handoff.packet.envelope.raw_query != request.message:
        raise ValueError("GOAL_SELECTION_ORIGINAL_REQUEST_MISMATCH")
    options = dict(
        max_calls=len(handoff.route.goals) + int(get_settings().flags.goal_execution_feedback_v1),
        max_elapsed_ms=MAX_EXECUTION_ELAPSED_MS,
    )
    compilation = runtime.compile_goal_handoff(handoff, **options)
    if prepare is not None:
        if selection is not None:
            raise ValueError("GOAL_SELECTION_PREPARE_EXECUTE_CONFLICT")
        prepare(handoff, compilation)
        return
    if selection is None or consume is None:
        raise ValueError("GOAL_SELECTION_CONSUMER_REQUIRED")
    selection.require_matches(handoff.route, handoff.grant, compilation)
    goals = {goal.goal_id: goal for goal in handoff.route.goals}
    if any(
        goals[identity].goal_type != "knowledge.question_answer"
        or goals[identity].output_intent in {"document_catalog", "document_full_text"}
        for identity in selection.selected_goal_ids
    ):
        raise ValueError("GOAL_SELECTION_CAPABILITY_UNSUPPORTED")
    yield StartEvent(
        request_id=request_id,
        session_id=request.session_id,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
    outcome = await runtime.execute_goal_handoff(
        handoff,
        selection=selection,
        **options,
        selection_remaining_calls=remaining_calls,
        selection_deadline=deadline,
        dependency_results=dependency_results,
    )
    if check is not None:
        check()
    if outcome.batch is None:
        consume(outcome.selection, None, 0, None)
        yield ErrorEvent(
            code="GOAL_SELECTION_BLOCKED",
            message="所选原目标当前不可执行，请先解决原计划中的缺失条件。",
        )
        yield DoneEvent(request_id=request_id, latency_ms=0)
        return
    finished = await anyio.to_thread.run_sync(
        lambda: finish_selected_knowledge(
            handoff,
            outcome,
            assembler=assembler,
            strategy=strategy,
            verifier=verifier,
            budget=budget,
            clock=lambda: datetime.now(timezone.utc),
            check_active=check,
            business_date_reader=business_date_reader,
            topic_review_reader=topic_review_reader,
            business_date_review_enabled=business_date_review_enabled,
            document_topics_enabled=document_topics_enabled,
            quality_v1=get_settings().flags.goal_analysis_quality_v1,
            document_synthesis_v1=get_settings().flags.goal_document_synthesis_v1,
        )
    )
    if check is not None:
        check()
    projection = finished.projection
    terminal_outcome = (
        "failed"
        if any(entry.outcome == "failed" for entry in finished.status.entries)
        else "insufficient"
    )
    receipt = outcome.selection.model_copy(
        update={
            "sufficiency_ref": _ref("sufficiency-", finished.status),
            "verified_analysis_refs": (_ref("analysis-", finished.analysis),)
            if finished.analysis
            else (),
            "delivery_refs": (_ref("delivery-", projection),) if projection else (),
            "outcome": projection.outcome if projection is not None else terminal_outcome,
        }
    )
    consume(receipt, projection, outcome.batch.used_calls, outcome.batch)
    if projection is not None:
        text = render_goal_delivery_text(
            projection, document_narrative=get_settings().flags.goal_document_synthesis_v1
        )
        if text:
            yield AnswerDeltaEvent(content=text)
        yield CitationsEvent(
            items=[_project_primary_citation(item) for item in projection.citation_catalog]
        )
    else:
        reasons = tuple(dict.fromkeys(entry.reason_code for entry in finished.status.entries))
        yield WarningEvent(
            code=reasons[0] if len(reasons) == 1 else "GOAL_SELECTION_RESULT_NOT_DELIVERABLE",
            message=_goal_terminal_status_message(finished.status),
        )
    yield DoneEvent(request_id=request_id, latency_ms=0)
