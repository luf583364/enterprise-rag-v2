"""H8. In-memory sessions, real routing, compiler and governed tool, synthetic providers."""

from datetime import UTC, date, datetime, timedelta
from unittest.mock import Mock

import pytest

from app.domain.context.tool import ConversationContextTool
from app.domain.query_routing.pending_state import PendingRouteResume
from app.infrastructure.persistence.sqlite_goal_continuation_store import (
    SqliteGoalContinuationStore,
)
from app.tests.test_multi_goal_original_context_store import _Secrets
from app.tests.test_multi_goal_route_plan_v6 import compile_route, execute, provider  # noqa: F401
from app.tests.test_semantic_task_context import runtime, proposal, decision

QUESTION = "麻烦帮我盘一盘，最近这几个月咱们生意做得怎么样？"
ACCEPT = "行，就这么看。"


class Talk:
    def __init__(
        self,
        query=QUESTION,
        *,
        enabled=True,
        review=True,
        denied=False,
        when=None,
        extra=(),
        alternatives=(),
    ):
        task = proposal(query, "business.descriptive_analysis", output="summary")
        if alternatives:
            task["requirements"][0]["metric_alternatives"] = [
                {"start": query.index(label), "end": query.index(label) + len(label)}
                for label in alternatives
            ]
        if review:
            task["requirements"][0]["recent_business_review"] = True
        s, self.model, self.store, sessions, e, self.packet = runtime(query, tasks=[task, *extra])
        self.service = s
        self.e = e.model_copy(
            update={
                "request_context": e.request_context.model_copy(
                    update={"received_at": when or datetime(2026, 12, 18, 6, tzinfo=UTC)}
                )
            }
        )
        r = s._goal_routing
        self.router = r
        r._analysis_clarification_enabled = enabled
        r._understanding._understander._analysis_clarification_enabled = enabled
        r._compact_date_range_enabled = True
        self.guard = Mock(side_effect=PermissionError if denied else None)
        r.attach_data_query_rule_guard(
            self.guard, enable_single_lf_projection=True, goal_analytics_available=True
        )
        s._multi_goal_execution_enabled = True
        s._goal_continuation_references = SqliteGoalContinuationStore(
            sessions, _Secrets(), enabled=True
        )
        self.first = s.plan(packet=self.packet, envelope=self.e)
        self.count = 0

    def resume(self, result=None, *, visible=True):
        c = (result or self.first).clarification
        return PendingRouteResume(
            pending_route_state_id=c.pending_route_state_ref,
            resume_token=c.resume_token,
            displayed_metric_choice=dict(ref=c.metric_choice_ref, question=c.safe_question)
            if visible and c.metric_choice_ref
            else None,
            displayed_proposal=dict(ref=c.proposal_ref, question=c.safe_question)
            if visible and c.proposal_ref
            else None,
        )

    def send(self, query=ACCEPT, action="accept_proposal", *, resume=None, envelope=None, **kw):
        self.count += 1
        self.model.replies = iter(
            [
                decision(
                    action,
                    target_ordinal=None if action in {"new_question", "cancel", "uncertain"} else 1,
                    **kw,
                )
            ]
        )
        token = resume or self.resume()
        e = envelope or self.e
        rid = f"reply-{self.count}"
        current = e.model_copy(
            update={
                "request_context": e.request_context.model_copy(
                    update={"request_id": rid, "trace_id": rid}
                ),
                "query_input": e.query_input.model_copy(update={"raw_query": query}),
            }
        )
        plan = self.service.prepare_subject_reply(
            envelope=current, continuation=token, query_rewriter=None
        )
        packet = ConversationContextTool().build_packet(
            envelope=self.packet.envelope.model_copy(
                update={"request_id": rid, "raw_query": query}
            ),
            full_history=[],
            query_plan=plan,
        )
        return self.service.plan(envelope=current, packet=packet, continuation=token)


def no_query(result):
    handoff = result.multi_goal_handoff
    assert not handoff or not any(goal.analysis_binding for goal in handoff.route.goals)
    if handoff and any(goal.goal_type.startswith("business.") for goal in handoff.route.goals):
        assert handoff.route.disposition != "proceed"
    assert not result.analysis_directive_v2


def test_d01_unique_display_and_one_query(provider):
    talk = Talk()
    first = talk.first
    assert first.status == "clarify" and first.clarification.proposal_ref, first.reason_codes
    assert "2026年9月到2026年11月" in first.clarification.safe_question
    no_query(first)
    from app.tests.test_routing_intent_delivery_regression import compile_handoff

    assert compile_handoff(talk.service, first.multi_goal_handoff, True).plan is None
    result = talk.send()
    h = result.multi_goal_handoff
    assert h and h.route.disposition == "proceed", (
        result.status,
        result.reason_codes,
        result.clarification,
    )
    binding = h.route.goals[0].analysis_binding
    assert binding == first.multi_goal_handoff.resolved.analysis_proposal
    assert binding.origin == "confirmed_proposal"
    assert talk.guard.call_count >= 2
    args = execute(compile_route(talk.service, h), h, provider)
    assert (args["start"], args["end"]) == (date(2026, 9, 1), date(2026, 12, 1))
    no_query(talk.send())
    from app.tests.test_multi_goal_route_plan_v6 import route, D03, SEPARATE

    for path in (D03, SEPARATE):
        service, direct = route(*path)
        assert execute(compile_route(service, direct), direct, provider) == args


@pytest.mark.parametrize("query", ["只看 10 月和 11 月的销售额", "只看 10 月和 11 月"])
def test_branch_a_change_period(query, provider):
    talk = Talk()
    result = talk.send(query, "correct", slot_type="time_scope", value_span=dict(start=3, end=12))
    h = result.multi_goal_handoff
    assert h and h.route.disposition == "proceed", (result.reason_codes, result.clarification)
    args = execute(compile_route(talk.service, h), h, provider)
    assert (args["start"], args["end"]) == (date(2026, 10, 1), date(2026, 12, 1))
    assert args["metric_ids"] == ("sales_amount_total",)


@pytest.mark.parametrize(
    "fault",
    [
        "hidden",
        "truncated",
        "wrong_receipt",
        "expired",
        "session",
        "actor",
        "workspace",
        "revoked",
        "version",
        "disabled",
        "auth_session",
        "identity",
        "timezone",
    ],
)
def test_proposal_must_still_be_current_and_visible(fault):
    talk = Talk()
    token = talk.resume(visible=fault != "hidden")
    e = talk.e
    if fault in ("truncated", "wrong_receipt"):
        change = (
            {"question": token.displayed_proposal.question[:-2]}
            if fault == "truncated"
            else {"ref": "0" * 64}
        )
        token = token.model_copy(
            update={"displayed_proposal": token.displayed_proposal.model_copy(update=change)}
        )
    elif fault == "expired":
        talk.service._clock = lambda: talk.first.clarification.expires_at + timedelta(seconds=1)
    elif fault == "session":
        e = e.model_copy(
            update={
                "conversation_context": e.conversation_context.model_copy(
                    update={"conversation_session_id": "other"}
                )
            }
        )
    elif fault in {"actor", "auth_session", "identity"}:
        field = {
            "actor": "actor_id",
            "auth_session": "auth_session_id",
            "identity": "identity_version",
        }[fault]
        e = e.model_copy(
            update={"actor_context": e.actor_context.model_copy(update={field: "other"})}
        )
    elif fault == "workspace":
        e = e.model_copy(update={"workspace_preference": "knowledge"})
    elif fault == "timezone":
        e = e.model_copy(
            update={"query_input": e.query_input.model_copy(update={"timezone": "UTC"})}
        )
    elif fault == "revoked":
        talk.guard.side_effect = PermissionError
    elif fault == "version":
        e = e.model_copy(
            update={
                "runtime_snapshot": e.runtime_snapshot.model_copy(
                    update={"configuration_version": "old"}
                )
            }
        )
    elif fault == "disabled":
        talk.router._analysis_clarification_enabled = False
    result = talk.send(resume=token, envelope=e)
    no_query(result)
    if fault in {"truncated", "wrong_receipt", "disabled", "hidden"}:
        assert result.status == "clarify" and not result.clarification.proposal_ref
    if fault == "revoked":
        assert talk.guard.call_count >= 2


@pytest.mark.parametrize(
    "enabled,review,denied", [(False, True, False), (True, False, False), (True, True, True)]
)
def test_no_implicit_review_or_unauthorized_offer(enabled, review, denied):
    talk = Talk(enabled=enabled, review=review, denied=denied)
    assert talk.first.status == "clarify" and not talk.first.clarification.proposal_ref
    if denied:
        assert "销售额" not in talk.first.clarification.safe_question
    no_query(talk.first)
    followup = talk.send()
    no_query(followup)
    if enabled:
        assert followup.status == "clarify" and not followup.clarification.proposal_ref


@pytest.mark.parametrize(
    "initial,response",
    [(QUESTION, "别看金额，我要看卖了多少吨"), ("看看销售额", "改看卖出去多少吨")],
)
def test_d06_branch_b_withdraws_metric(initial, response):
    talk = Talk(initial, review=initial == QUESTION)
    result = talk.send(response, "unsupported_metric")
    no_query(result)
    assert "不能用实际出库量替代" in result.clarification.safe_question
    assert not result.multi_goal_handoff.resolved.goal_resolutions[0].metric_id
    no_query(talk.send())


def test_d07_branch_c_explain_then_cancel():
    talk = Talk("最近生意怎么样")
    explained = talk.send("先别查，告诉我准备怎么算", "explain")
    no_query(explained)
    assert "按订单日期逐月汇总" in explained.clarification.safe_question
    resume = talk.resume(explained)
    no_query(talk.send("取消", "cancel", resume=resume))
    assert not talk.store.find_open(
        actor_id=talk.e.actor_context.actor_id,
        session_id=talk.e.conversation_context.conversation_session_id,
        now=talk.service._clock(),
    )
    no_query(talk.send(resume=resume))


def test_d11_new_topic_does_not_inherit_or_revive_proposal():
    topic = "换个问题，年假怎么算"
    talk = Talk(
        "这几个月情况如何", extra=[proposal(topic, "knowledge.question_answer", output="answer")]
    )
    result = talk.send(topic, "new_question")
    no_query(result)
    assert result.multi_goal_handoff, result.reason_codes
    (goal,) = result.multi_goal_handoff.route.goals
    assert goal.goal_type == "knowledge.question_answer" and goal.standalone_query == topic
    assert not any(ref.kind in {"time", "metric"} for ref in goal.constraint_refs)
    no_query(talk.send())


def test_unresolved_year_asks_and_never_extends_range():
    talk = Talk()
    result = talk.send(
        "只看二月", "correct", slot_type="time_scope", value_span={"start": 2, "end": 4}
    )
    no_query(result)
    assert "年份" in result.clarification.safe_question


def test_timezone_and_cross_month_confirmation():
    talk = Talk(when=datetime(2026, 1, 31, 16, tzinfo=UTC))
    e = talk.e
    e = e.model_copy(
        update={
            "request_context": e.request_context.model_copy(
                update={"received_at": datetime(2026, 3, 1, tzinfo=UTC)}
            )
        }
    )
    result = talk.send(envelope=e)
    assert result.multi_goal_handoff.route.goals[0].analysis_binding.primary_period.bounds == (
        date(2025, 11, 1),
        date(2026, 2, 1),
    )


def deliver(talk, handoff, rows, provider):
    from app.application.evidence.goal_business_evidence import build_goal_business_evidence
    from app.domain.agent_run.goal_business_analysis import analyze_goal_business
    from app.domain.agent_run.goal_business_delivery import project_goal_business
    from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1, GoalToolResultV1

    context = compile_route(talk.service, handoff)
    response = execute(context, handoff, provider, rows=rows)
    compilation = context.compilation
    (node,) = compilation.plan.nodes
    (scope,) = compilation.node_scopes
    grant = handoff.grant
    now = grant.issued_at
    ids = dict(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        actor_id=grant.actor_id,
        release_id=grant.release_id,
        parent_grant_hash=grant.grant_hash,
    )
    result = GoalToolResultV1.build(
        **ids,
        node_id=node.node_id,
        goal_id=scope.goal_id,
        requirement_id=scope.requirement_id,
        node_scope_hash=scope.content_hash,
        capability_id="descriptive_analytics",
        tool_name="descriptive_analytics",
        status="ok",
        typed_payload=response.typed_payload,
        source_versions=response.source_versions,
        started_at=now,
        completed_at=now + timedelta(seconds=1),
        duration_ms=1000,
    )
    batch = GoalExecutionBatchV1.build(
        **ids,
        compilation_hash=compilation.content_hash,
        disposition="completed",
        results=(result,),
        used_calls=1,
        elapsed_ms=1000,
        max_calls=1,
        max_elapsed_ms=15000,
        max_parallel_nodes=1,
    )
    evidence = build_goal_business_evidence(
        handoff, compilation, batch, None, assessed_at=now + timedelta(seconds=2)
    )
    analysis = analyze_goal_business(
        evidence, handoff.route, grant, analyzed_at=now + timedelta(seconds=3)
    )
    return project_goal_business(analysis, grant, projected_at=now + timedelta(seconds=4))


@pytest.mark.parametrize("values", [(100, 120, 108), (100, 0, 108), (100, None, 108)])
def test_verified_answer_and_citations(values, provider):
    from decimal import Decimal

    talk = Talk()
    rows = [
        (f"2026-{month:02d}", Decimal(value) * 10000)
        for month, value in enumerate(values, 9)
        if value is not None
    ]
    delivery = deliver(talk, talk.send().multi_goal_handoff, rows, provider)
    text = delivery.text.replace("\\-", "-")
    assert len(delivery.citations) == len(rows) + 1
    for month, value in rows:
        assert month in text and f"{value:,}" in text
    if values[1] is None:
        assert "已有月份小计" in text and "缺少2026-10" in text and "%" not in text
    elif not values[1]:
        assert "基数非正" in text
    else:
        for phrase in ("先升后降", "减少 12 万元", "下降 10%", "上升 8%", "【2】 【3】 【4】"):
            assert phrase in text
    assert not any(word in text for word in ("利润", "销量", "因为"))


def test_multiple_goals_cannot_hold_or_accept_a_single_offer():
    from app.domain.query_routing.analysis_proposal import verified_display
    from app.domain.query_routing.pending_state import PendingRouteStateV2

    talk = Talk()
    state = talk.first.multi_goal_handoff.pending_state
    source = talk.service._clarification.slot_context_for_resume(state, now=talk.service._clock())
    other = state.goal_states[0].model_copy(
        update=dict(goal_id="g-extra", candidate_id="c-extra", ordinal=2, requirement_id="r-extra")
    )
    duplicate = state.model_copy(update={"goal_states": (*state.goal_states, other)})
    with pytest.raises(ValueError, match="PROPOSAL_INVALID"):
        PendingRouteStateV2.model_validate(duplicate.model_dump())
    assert verified_display(duplicate, source, talk.e, talk.resume().displayed_proposal) is None
    no_query(talk.first)


@pytest.mark.parametrize("menu", [False, True])
def test_sse_receipt_is_bound_to_the_complete_question(menu):
    import time
    import anyio
    from types import SimpleNamespace
    from app.application.conversation.chat_service import _route_plan_terminal_events

    talk = (
        Talk(
            "2025年5月销售额和实际应付，先让我选", review=False, alternatives=("销售额", "实际应付")
        )
        if menu
        else Talk()
    )
    c = talk.first.clarification
    assert bool(c.metric_choice_ref) == menu

    async def stream():
        return [
            event
            async for event in _route_plan_terminal_events(
                request=SimpleNamespace(session_id="one", message=QUESTION, kb_id=None),
                request_id="r",
                started=time.monotonic(),
                disposition="clarify",
                reason="ROUTE_PLAN_CLARIFY",
                message=c.safe_question,
                clarification=c,
                sink=Mock(),
                badcase_store=None,
                release_id=None,
                terminal_stage="routing",
                authorization_outcome="full",
                workspace_trace_id=None,
            )
        ]

    events = anyio.run(stream)
    event = next(x for x in events if x.type == "route")
    assert event.clarification.metric_choice_ref == c.metric_choice_ref
    assert "sales_amount_total" not in event.model_dump_json()
    assert event.clarification.proposal_ref == c.proposal_ref
    assert "binding_hash" not in event.model_dump_json()
    assert event.flags["execution_skipped"] and event.flags["retrieval_skipped"]
    assert "".join(x.content for x in events if x.type == "answer_delta") == c.safe_question


@pytest.mark.parametrize("enabled", [False, True])
def test_flag_wires_dedicated_understander_and_routing(monkeypatch, enabled):
    from types import SimpleNamespace
    from pathlib import Path
    from app.core.config import FeatureFlags
    from app.tests._configuration_surface_fixtures import configuration_surface_path
    from app.application.bootstrap.container import (
        validate_query_routing_runtime_dependencies,
        build_query_understanding_runtime,
    )
    from app.infrastructure.llm.factory import build_semantic_understander

    name = "FF_V2_SUPERVISOR_ANALYSIS_CLARIFICATION_V1"
    monkeypatch.delenv(name, raising=False)
    assert not FeatureFlags(_env_file=None).supervisor_analysis_clarification_v1
    monkeypatch.setenv(name, str(enabled).lower())
    if enabled:
        with pytest.raises(RuntimeError, match="analysis clarification"):
            validate_query_routing_runtime_dependencies(
                FeatureFlags(_env_file=None), persistence_backend="sqlite"
            )
    root = Path(__file__).resolve().parents[4]
    from dotenv import dotenv_values

    config = dotenv_values(configuration_surface_path(root, ".env"))
    flags = FeatureFlags(
        _env_file=None,
        **{
            field: config["FF_V2_" + field.upper()]
            for field in FeatureFlags.model_fields
            if field != "supervisor_analysis_clarification_v1"
            and "FF_V2_" + field.upper() in config
        },
    )
    assert flags.supervisor_analysis_clarification_v1 is enabled
    validate_query_routing_runtime_dependencies(flags, persistence_backend="sqlite")
    _, active = build_query_understanding_runtime(
        enabled=flags.query_understanding_brain_v1,
        legacy=None,
        dedicated_factory=lambda: build_semantic_understander(
            SimpleNamespace(flags=flags), contract_version="v2"
        ),
    )
    assert active._analysis_clarification_enabled is enabled
    talk = Talk(enabled=flags.supervisor_analysis_clarification_v1)
    assert bool(talk.first.clarification.proposal_ref) is enabled
    assert ("recent_business_review=true" in talk.model.calls[0]) is enabled


@pytest.mark.parametrize(
    "reply", ["行，只看10月", "改看2026年第一季度", "只查销售订单数", "改看销量"]
)
def test_confirmation_cannot_override_contradictory_business_slots(reply):
    talk = Talk()
    result = talk.send(reply)
    no_query(result)
    assert result.status == "clarify"


def test_expired_while_interpreting_confirmation(monkeypatch):
    talk = Talk()
    decide = talk.router.interpret_pending_reply

    def delayed(*args, **kwargs):
        decision = decide(*args, **kwargs)
        talk.service._clock = lambda: talk.first.clarification.expires_at + timedelta(seconds=1)
        return decision

    monkeypatch.setattr(talk.router, "interpret_pending_reply", delayed)
    no_query(talk.send())


def test_period_supplement_does_not_drop_proposed_metric(provider):
    talk = Talk()
    h = talk.send("只看10月和11月", "supplement").multi_goal_handoff
    args = execute(compile_route(talk.service, h), h, provider)
    assert (args["start"], args["end"]) == (date(2026, 10, 1), date(2026, 12, 1))
    assert args["metric_ids"] == ("sales_amount_total",)


def test_pending_digest_must_match_the_original_proposal():
    from app.domain.query_routing.analysis_proposal import display_ref, verified_display

    talk = Talk()
    state = talk.first.multi_goal_handoff.pending_state
    source = talk.store.read_original_context_for_resume(state, now=talk.service._clock())
    assert (
        source.original.resolved_goals.analysis_proposal.binding_hash == state.proposal_binding_hash
    )
    altered = state.model_copy(update={"proposal_binding_hash": "0" * 64})
    receipt = talk.resume().displayed_proposal.model_copy(update={"ref": display_ref(altered)})
    assert verified_display(altered, source, talk.e, receipt) is None


def test_expired_while_rechecking_metric_permissions():
    talk = Talk()

    def slow_guard(*_):
        talk.service._clock = lambda: talk.first.clarification.expires_at + timedelta(seconds=1)

    talk.guard.side_effect = slow_guard
    no_query(talk.send())
    assert talk.guard.call_count >= 2


def test_old_token_cannot_approve_replaced_or_undisplayed_terms():
    talk = Talk()
    ask = talk.send(resume=talk.resume(visible=False))
    no_query(ask)
    assert ask.clarification and not ask.clarification.proposal_ref
    no_query(talk.send())
    stale = talk.resume(ask).model_copy(
        update={"displayed_proposal": talk.resume().displayed_proposal}
    )
    no_query(talk.send(resume=stale))


def test_month_comparison_composes_signed_difference_with_both_periods(monkeypatch, provider):
    from decimal import Decimal
    from types import SimpleNamespace
    from app.application.delivery.goal_composite_delivery_projection import (
        GoalCompositeDeliveryProjectionV1,
    )
    from app.application.evidence import goal_business_evidence
    from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
    from app.tests.test_multi_goal_route_plan_v6 import route

    capture = Mock(wraps=goal_business_evidence.build_goal_business_evidence)
    monkeypatch.setattr(goal_business_evidence, "build_goal_business_evidence", capture)
    service, handoff = route("以2024年七月为基准，比较2024年四月的销售额")

    def rows(start):
        key = str(start)[:7]
        return [(key, Decimal({"2024-04": 60, "2024-07": 80}[key]))]

    business = deliver(SimpleNamespace(service=service), handoff, rows, provider)
    _, compilation, batch, _ = capture.call_args.args
    now = handoff.grant.issued_at + timedelta(seconds=5)
    status = build_goal_evidence_status_batch(
        handoff.route, compilation, batch, handoff.grant, assessed_at=now
    )
    projection = GoalCompositeDeliveryProjectionV1.build(
        route_plan=handoff.route,
        grant=handoff.grant,
        status=status,
        business=business,
        projected_at=now,
    )
    text = projection.text
    assert projection.outcome == "ready" and projection.citation_catalog
    assert "主期 2024-04-01 至 2024-04-30" in text
    assert "基期 2024-07-01 至 2024-07-31" in text
    assert "主期减基期" in text and "-20 CNY" in text and "-25.00%" in text
    assert "同比" not in text
