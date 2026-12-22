"""Synthetic acceptance through the real routing guard, Agent graph and history.

No real model, business database, shared service or enterprise document is used.
"""

from datetime import UTC, datetime, timedelta
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from openpyxl import load_workbook

from app.application.orchestration import bounded_agent_online as online
from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
from app.application.conversation.chat_service import run_chat_stream
from app.application.query_routing.route_plan_service import RoutePlanService
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.schemas.events import AnswerDeltaEvent, CitationsEvent, DoneEvent, StartEvent
from app.tests.test_bounded_chat_agent import Adapter, request, setup
from app.tests.test_delivery_planner_v1 import _delivery_case
from app.tests.test_goal_routing_service import (
    NOW,
    _Model,
    _envelope,
    _packet,
    _registries,
    _service,
)
from app.tests.test_route_plan_cutover import _enable_shared_context


@pytest.fixture
def anyio_backend():
    return "asyncio"


class Forbidden:
    def __init__(self):
        self.calls = []

    def fail(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        raise AssertionError("No capability I/O is permitted before the knowledge-goal guard")

    answer = query = stream = run = fail


def business_plan():
    text = "查询订单 RD3601803140042"
    envelope = _envelope(text)
    registry, _ = _registries()
    result = RoutePlanService(
        goal_routing=_service(_Model(RuntimeError("deterministic order slot"))),
        validator=RoutePlanValidator(registry),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(packet=_packet(text), envelope=envelope)
    assert result.status == "planned" and result.plan.disposition == "proceed"
    assert {goal.goal_type for goal in result.plan.goals} == {"business.order.lookup"}
    return text, envelope, result


@pytest.mark.anyio
async def test_real_chat_stream_rejects_business_plan_before_any_capability_io(monkeypatch):
    _enable_shared_context(monkeypatch)
    text, envelope, result = business_plan()
    forbidden = Forbidden()
    planned = []

    def plan(**kwargs):
        planned.append(kwargs)
        return result

    with pytest.raises(ValueError, match="GOAL_SELECTION_ORIGINAL_PLAN_UNAVAILABLE"):
        [
            event
            async for event in run_chat_stream(
                request().model_copy(
                    update={
                        "message": text,
                        "session_id": envelope.conversation_context.conversation_session_id,
                        "attachment_refs": [],
                    }
                ),
                query_envelope=envelope,
                route_plan_service=SimpleNamespace(plan=plan),
                answer_service=forbidden,
                db_service=forbidden,
                business_service=forbidden,
                goal_selection_parent_consumer=lambda *_: (_ for _ in ()).throw(
                    AssertionError("Unsupported old plan cannot be prepared")
                ),
            )
        ]
    assert len(planned) == 1 and not forbidden.calls


@pytest.mark.anyio
@pytest.mark.parametrize("missing", ["envelope", "routing", "both"])
async def test_knowledge_scope_without_routing_prerequisites_fails_closed(missing):
    forbidden = Forbidden()
    _, envelope, result = business_plan()
    with pytest.raises(ValueError, match="GOAL_SELECTION_ROUTING_PREREQUISITE_MISSING"):
        [
            event
            async for event in run_chat_stream(
                request(),
                query_envelope=None if missing in {"envelope", "both"} else envelope,
                route_plan_service=None
                if missing in {"routing", "both"}
                else SimpleNamespace(plan=lambda **kwargs: result),
                answer_service=forbidden,
                db_service=forbidden,
                business_service=forbidden,
                goal_selection_parent_consumer=lambda *_: None,
            )
        ]
    assert not forbidden.calls


@pytest.mark.anyio
async def test_old_chat_entry_without_selection_keeps_its_direct_response():
    calls = []
    generator = SimpleNamespace(
        generate=lambda *args, **kwargs: calls.append(args) or "你好，可以开始提问。"
    )
    events = [
        event
        async for event in run_chat_stream(
            request().model_copy(update={"message": "你好", "attachment_refs": []}),
            generator=generator,
        )
    ]
    assert events[-1].type == "done" and not any(event.type == "error" for event in events)
    assert any(event.type == "answer_delta" and event.content.strip() for event in events)


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["no_plan", "builder_error"])
async def test_missing_built_route_plan_cannot_fall_back_to_capability_io(monkeypatch, failure):
    _enable_shared_context(monkeypatch)
    text, envelope, _ = business_plan()
    forbidden = Forbidden()

    def plan(**kwargs):
        if failure == "builder_error":
            raise RuntimeError("synthetic plan builder failure")
        return None

    with pytest.raises(ValueError, match="GOAL_SELECTION_ORIGINAL_PLAN_UNAVAILABLE"):
        [
            event
            async for event in run_chat_stream(
                request().model_copy(
                    update={
                        "message": text,
                        "session_id": envelope.conversation_context.conversation_session_id,
                    }
                ),
                query_envelope=envelope,
                route_plan_service=SimpleNamespace(plan=plan),
                answer_service=forbidden,
                db_service=forbidden,
                business_service=forbidden,
                goal_selection_parent_consumer=lambda *_: (_ for _ in ()).throw(
                    AssertionError("A missing plan cannot execute")
                ),
            )
        ]
    assert not forbidden.calls


@pytest.mark.anyio
@pytest.mark.parametrize("selection", ["skill_selection", "instruction_skill_selection"])
async def test_knowledge_selection_cannot_enter_a_skill_before_routing(selection):
    from fastapi import HTTPException

    from app.api.chat import chat
    from app.domain.skill_runtime.manifest import SkillPinV1
    from app.schemas.chat import OfficeSkillSelectionV1, InstructionSkillSelectionV1

    pin = SkillPinV1(
        skill_id="synthetic.skill", revision=1, skill_version="1.0.0", content_hash="a" * 64
    )
    selected = (
        OfficeSkillSelectionV1(pin=pin)
        if selection == "skill_selection"
        else InstructionSkillSelectionV1(pin=pin)
    )
    forbidden = Forbidden()
    settings = SimpleNamespace(
        flags=SimpleNamespace(
            bounded_chat_agent_v1=True,
            attachment_shipment_continuation_v1=False,
            query_envelope_v1=True,
        )
    )
    with pytest.raises(HTTPException) as error:
        await chat(
            request(**{selection: selected}),
            role="user",
            container=forbidden,
            settings=settings,
            principal=None,
        )
    assert error.value.status_code == 410
    assert error.value.detail == {"code": "chat_skill_retired"}
    assert not forbidden.calls


def knowledge_view():
    _, snapshot, output, catalog, _, result = _delivery_case("rag")
    return DeterministicAnswerViewProjectorV1().project(result, output, snapshot, catalog)


def selected_knowledge_legacy(tmp_path, monkeypatch, original):
    """A real original-plan selection producer, with synthetic completions only."""
    from app.tests.test_goal_selection_analysis import prepared_case, finish
    from app.application.delivery.goal_delivery_projection import render_goal_delivery_text
    from app.application.conversation.chat_service import _project_primary_citation
    from app.domain.agent_run.execution_result import ArtifactRef

    original += "；总结《差旅制度.pdf》；总结《产品手册.pdf》"
    handoff, runtime, retrieval, compilation = prepared_case(
        tmp_path, monkeypatch, mixed=False, original=original
    )
    from app.tests.test_authorized_knowledge_base_snapshot import NOW as selection_now

    monkeypatch.setattr(
        "app.application.execution.bounded_knowledge_capability.time",
        SimpleNamespace(time=lambda: selection_now.timestamp()),
    )
    observed, delivered = [], []
    before = (
        canonical_sha256(handoff.route),
        handoff.grant.grant_hash,
        canonical_sha256(handoff.envelope),
    )

    async def legacy(candidate, **kwargs):
        assert candidate.message == original
        assert "query_plan_override" not in kwargs
        if kwargs.get("goal_selection_parent_consumer") is not None:
            assert not retrieval.calls
            kwargs["goal_selection_parent_consumer"](handoff, compilation)
            yield DoneEvent(request_id=handoff.grant.request_id, latency_ms=0)
            return
        selection = kwargs["execution_goal_selection"]
        selection.require_matches(handoff.route, handoff.grant, compilation)
        assert kwargs["goal_selection_parent"] == handoff
        outcome = await runtime.execute_goal_handoff(
            handoff,
            max_calls=2,
            max_elapsed_ms=20_000,
            selection=selection,
            selection_remaining_calls=kwargs.get("goal_selection_remaining_calls"),
            selection_deadline=kwargs.get("goal_selection_deadline"),
        )
        result = finish(handoff, outcome)
        assert result.projection is not None
        observed.append(tuple(selection.selected_goal_ids))
        delivered.append(result)

        def ref(prefix, value):
            return ArtifactRef(
                artifact_id=prefix + value.content_hash[:24],
                revision=1,
                artifact_hash=value.content_hash,
            )

        receipt = outcome.selection.model_copy(
            update={
                "sufficiency_ref": ref("sufficiency-", result.status),
                "verified_analysis_refs": (ref("analysis-", result.analysis),),
                "delivery_refs": (ref("delivery-", result.projection),),
                "outcome": result.projection.outcome,
            }
        )
        kwargs["goal_selection_result_consumer"](
            receipt, result.projection, outcome.batch.used_calls, outcome.batch
        )
        assert before == (
            canonical_sha256(handoff.route),
            handoff.grant.grant_hash,
            canonical_sha256(handoff.envelope),
        )
        yield AnswerDeltaEvent(content=render_goal_delivery_text(result.projection))
        yield CitationsEvent(
            items=[_project_primary_citation(item) for item in result.projection.citation_catalog]
        )
        yield DoneEvent(request_id=handoff.grant.request_id, latency_ms=1)

    return handoff, legacy, observed, delivered


@pytest.mark.anyio
async def test_knowledge_query_gap_loop_retains_sources_file_and_exact_history(
    tmp_path, monkeypatch
):
    from app.application.conversation.server_memory_service import ServerMemoryService
    from app.application.orchestration.bounded_agent_online import artifact_file
    from app.core.config import Settings
    from app.tests.test_server_memory_primary import (
        _enable_memory_flags,
        _service as history_service,
    )

    _enable_memory_flags(monkeypatch)
    original = "先核对企业规则，查询2025年前两个月订单数并生成Excel，再补查适用范围。"
    handoff, legacy, observed, delivered = selected_knowledge_legacy(
        tmp_path, monkeypatch, original
    )
    original = handoff.packet.envelope.raw_query
    chat = request().model_copy(update={"message": original, "attachment_refs": []})
    memory_store = history_service(tmp_path)
    memory_store.create_session(
        session_type="dialogue", title="Synthetic", session_id=chat.session_id
    )
    memory = ServerMemoryService(
        memory_store, Settings(server_session_memory_mode="primary", _env_file=None)
    )
    prepared = memory.prepare(chat)
    store, run = setup(tmp_path, prepared.request)
    scope = {
        "kb_ids": ["synthetic-policy"],
        "authorization_revision": 1,
        "expires_at": None,
        "releases": {"synthetic-policy": "release-original"},
    }
    checks = []
    pinned = []

    def guard():
        checks.append(canonical_sha256(scope))
        if "knowledge_scope" in store.read(run):
            assert store.read(run)["knowledge_scope"] == scope
        return [
            {
                "rule_id": "sales_order_count",
                "metric_id": "sales_order_count",
                "display_name": "合成订单数",
            }
        ]

    def pin():
        guard()
        store.update(run, knowledge_scope=scope)

    queried = []

    async def query(rule, start, end):
        queried.append((rule, start, end))
        return {
            "columns": ["month", "count"],
            "rows": [["2025-01", 10], ["2025-02", 20]],
            "source_id": "synthetic-sales",
            "source_profile": "validation_snapshot",
            "period_start": start,
            "period_end_exclusive": end,
        }

    envelope = handoff.envelope
    first_goal, second_goal = handoff.route.goals

    query_args = {
        "rule_id": "sales_order_count",
        "period_start": "2025-01-01",
        "period_end_exclusive": "2025-03-01",
        "excel": True,
    }
    turns = [
        (
            "search_enterprise_knowledge",
            {"query": "核对企业规则", "goal_ids": [first_goal.goal_id]},
        ),
        ("fixed_monthly_query", query_args),
        (
            "search_enterprise_knowledge",
            {
                "query": "核对规则适用范围",
                "gap": "首次结果未核对适用范围",
                "goal_ids": [second_goal.goal_id],
            },
        ),
        (
            "search_enterprise_knowledge",
            {"query": "核对企业规则", "goal_ids": [first_goal.goal_id]},
        ),
        ("fixed_monthly_query", query_args),
        (None, {"content": "UNVERIFIED_MODEL_FINAL_MUST_NOT_REPLACE_RESULTS"}),
    ]
    adapter = Adapter(turns)
    agent = BoundedChatAgent(
        store=store,
        run_id=run,
        guard=guard,
        query=query,
        read_sources=lambda: (),
        bind_sources=lambda ref: None,
        pin_knowledge=pin,
        pin_citations=lambda items: pinned.extend(items),
        knowledge_selection_enabled=True,
    )
    stream = agent.stream(
        prepared.request,
        runtime=SimpleNamespace(resolve=lambda *args: adapter),
        sources=None,
        legacy=legacy,
        query_envelope=envelope,
        request_id_override=handoff.grant.request_id,
    )
    token = online.CURRENT_RUN.set((store, run))
    try:
        events = [
            event
            async for event in memory.wrap_stream(
                stream, prepared, retrieval_progress_text="检索中"
            )
        ]
    finally:
        online.CURRENT_RUN.reset(token)
    assert not any(event.type == "error" for event in events)
    assert observed == [(first_goal.goal_id,), (second_goal.goal_id,)]
    assert queried == [("sales_order_count", "2025-01-01", "2025-03-01")]
    state = store.read(run)
    assert len(state["capability_results"]) == 2 and len(state["files"]) == 1
    assert state["knowledge_scope"] == scope and len(set(checks)) == 1
    tool_observations = [
        json.loads(message["content"])
        for payload in adapter.inputs
        for message in payload["messages"]
        if message["role"] == "tool" and "result_ref" in message["content"]
    ]
    assert tool_observations and all(
        "events" not in item and "citations" not in item and "view" not in item
        for item in tool_observations
    )
    answer = "".join(event.content for event in events if event.type == "answer_delta")
    assert delivered and all(
        claim.text in answer
        for result in delivered
        for entry in result.projection.entries
        for claim in entry.claims
    )
    assert "2025-01" in answer and "10" in answer and "2025-02" in answer and "20" in answer
    assert "UNVERIFIED_MODEL_FINAL" not in answer
    citations = next(event for event in reversed(events) if isinstance(event, CitationsEvent))
    from app.application.conversation.chat_service import _project_primary_citation

    expected_citations = [
        _project_primary_citation(item).model_dump(mode="json")
        for result in delivered
        for item in result.projection.citation_catalog
    ]
    assert [item.model_dump(mode="json") for item in citations.items] == expected_citations
    assert pinned and {item.citation_id for item in pinned} == {
        item["citation_id"] for item in expected_citations
    }
    files = next(event for event in reversed(events) if event.type == "agent_files")
    artifact, path = artifact_file(store, state, files.files[0].artifact_id)
    book = load_workbook(path, read_only=True)
    try:
        assert list(book["月度数据"].values) == [
            ("month", "count"),
            ("2025-01", 10),
            ("2025-02", 20),
        ]
    finally:
        book.close()
    history = memory_store.list_messages(chat.session_id)[-1]
    assert history.content == answer and history.citations == [
        item.model_dump(mode="json") for item in citations.items
    ]
    assert history.structured_result["agent_files"] == files.model_dump(mode="json")
    assert files.files[0].sha256 == artifact["sha256"]


@pytest.mark.anyio
async def test_cancel_after_knowledge_verification_cannot_execute_next_query(tmp_path, monkeypatch):
    original = "先核对规则再查询订单"
    handoff, selected_legacy, _, _ = selected_knowledge_legacy(tmp_path, monkeypatch, original)
    original = handoff.packet.envelope.raw_query
    chat = request().model_copy(update={"message": original, "attachment_refs": []})
    store, run = setup(tmp_path, chat)
    queries = []

    async def query(*args):
        queries.append(args)
        raise AssertionError("Cancelled task must not query")

    async def legacy(candidate, **kwargs):
        async for event in selected_legacy(candidate, **kwargs):
            if event.type == "answer_delta":
                store.update(run, status="cancelled")
            yield event

    adapter = Adapter(
        [
            (
                "search_enterprise_knowledge",
                {"query": "核对规则", "goal_ids": [handoff.route.goals[0].goal_id]},
            )
        ]
    )
    agent = BoundedChatAgent(
        store=store,
        run_id=run,
        guard=lambda: [{"rule_id": "sales_order_count"}],
        query=query,
        read_sources=lambda: (),
        bind_sources=lambda ref: None,
        knowledge_selection_enabled=True,
    )
    events = [
        event
        async for event in agent.stream(
            chat,
            runtime=SimpleNamespace(resolve=lambda *args: adapter),
            sources=None,
            legacy=legacy,
            request_id_override=handoff.grant.request_id,
        )
    ]
    assert not queries and not store.read(run).get("capability_results")
    assert not store.read(run)["files"] and not any(
        event.type == "answer_delta" for event in events
    )
    assert any(event.type == "error" and event.code == "AGENT_CANCELLED" for event in events)
    assert store.read(run)["error"] == "AGENT_CANCELLED"
    assert [event.type for event in events[-2:]] == ["error", "done"]


@pytest.mark.parametrize("change", ["release", "removed_kb", "legacy", "unbound"])
def test_real_scope_guard_pins_knowledge_release_without_breaking_old_records(
    tmp_path, monkeypatch, change
):
    chat = request().model_copy(update={"attachment_refs": []})
    store, run = setup(tmp_path, chat)
    pinned = {"kb_ids": ["policy"], "authorization_revision": 1, "expires_at": None}
    if change != "legacy":
        pinned["releases"] = {"policy": "release-original"}
    if change == "unbound":
        store.update(run, delegation="knowledge")
    else:
        store.update(run, knowledge_scope=pinned)
    actor = SimpleNamespace(authorization_revision=1)
    identities = SimpleNamespace(
        authorization=SimpleNamespace(resolve=lambda _: actor),
        store=SimpleNamespace(
            get_session=lambda _: SimpleNamespace(
                revoked_at=None, expires_at=datetime.now(UTC) + timedelta(hours=1)
            )
        ),
    )
    monkeypatch.setattr(
        online, "sessions", lambda *args: SimpleNamespace(current_revision=lambda _: 0)
    )
    current = {
        "kb_ids": [] if change == "removed_kb" else ["policy"],
        "releases": {"policy": "release-new"},
    }

    def authorize():
        return online.guard(
            store,
            run,
            SimpleNamespace(user_id="owner", session_id="auth"),
            SimpleNamespace(),
            identities,
            lambda _: current,
        )

    if change == "legacy":
        assert authorize()["run_id"] == run
    else:
        with pytest.raises(HTTPException) as error:
            authorize()
        assert error.value.status_code == 403


@pytest.mark.anyio
async def test_default_off_knowledge_preserves_full_runtime_delivery(tmp_path):
    view = knowledge_view()
    chat = request().model_copy(update={"message": "核对企业制度", "attachment_refs": []})
    store, run = setup(tmp_path, chat)
    scope = {"kb_ids": ["policy"], "authorization_revision": 1, "expires_at": None}
    pinned_citations = []

    async def legacy(candidate, **kwargs):
        from app.schemas.events import AnswerViewEvent

        assert candidate.message == chat.message and "query_plan_override" not in kwargs
        assert "execution_goal_selection" not in kwargs
        assert store.read(run)["knowledge_scope"] == scope
        kwargs["delivery_view_consumer"](view)
        yield AnswerViewEvent(view_model=view)
        yield AnswerDeltaEvent(
            content="\n\n".join(block.body for block in view.blocks if block.kind == "summary")
        )
        yield CitationsEvent(items=list(view.citations))
        yield DoneEvent(request_id=view.request_id, latency_ms=1)

    adapter = Adapter(
        [
            ("search_enterprise_knowledge", {"query": "核对企业制度"}),
            (None, {"content": "Unverified final"}),
        ]
    )
    agent = BoundedChatAgent(
        store=store,
        run_id=run,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda ref: None,
        pin_knowledge=lambda: store.update(run, knowledge_scope=scope),
        pin_citations=pinned_citations.extend,
    )
    events = [
        event
        async for event in agent.stream(
            chat,
            runtime=SimpleNamespace(resolve=lambda *args: adapter),
            sources=None,
            legacy=legacy,
            request_id_override=view.request_id,
        )
    ]
    body = "\n\n".join(block.body for block in view.blocks if block.kind == "summary")
    answer = "".join(event.content for event in events if event.type == "answer_delta")
    assert body and body in answer and "Unverified final" not in answer
    assert not any(event.type == "error" for event in events)
    assert any(event.type == "citations" and event.items for event in events)
    assert {item.citation_id for item in view.citations} <= {
        item.citation_id for item in pinned_citations
    }


@pytest.mark.anyio
async def test_knowledge_resume_executes_only_pending_goals_from_saved_plan(tmp_path, monkeypatch):
    handoff, legacy, observed, _ = selected_knowledge_legacy(tmp_path, monkeypatch, "核对企业制度")
    chat = request().model_copy(update={"message": handoff.packet.envelope.raw_query})
    store, run = setup(tmp_path, chat)
    first, second = handoff.route.goals
    adapter = Adapter(
        [
            ("search_enterprise_knowledge", {"goal_ids": [first.goal_id]}),
            (None, RuntimeError("SIMULATED_INTERRUPTION")),
            (
                "search_enterprise_knowledge",
                {"goal_ids": [second.goal_id], "gap": "剩余的原计划目标"},
            ),
            (None, {}),
        ]
    )
    agent = BoundedChatAgent(
        store=store,
        run_id=run,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda _: None,
        knowledge_selection_enabled=True,
    )

    async def attempt():
        return [
            event
            async for event in agent.stream(
                chat,
                runtime=SimpleNamespace(resolve=lambda *args: adapter),
                sources=None,
                legacy=legacy,
                query_envelope=handoff.envelope,
                request_id_override=handoff.grant.request_id,
            )
        ]

    interrupted = await attempt()
    assert observed == [(first.goal_id,)]
    assert any(
        event.type == "error" and event.code == "SIMULATED_INTERRUPTION" for event in interrupted
    )
    saved = store.read(run)
    store.update(run, resume=True, error=None)

    resumed = await attempt()
    assert not any(event.type == "error" for event in resumed)
    assert observed == [(first.goal_id,), (second.goal_id,)]
    final = store.read(run)
    assert final["knowledge_parent"] == saved["knowledge_parent"]
    assert final["knowledge_execution_budget"]["spent_calls"] == 2
    assert len(final["capability_results"]) == 2


@pytest.mark.anyio
@pytest.mark.parametrize("changed", [None, "actor_context", "runtime_snapshot"])
async def test_chat_resume_rebinds_current_scope_to_original_knowledge_request(
    tmp_path, monkeypatch, changed
):
    from app.api import chat as chat_api
    from app.application.execution.bounded_knowledge_capability import prepare_knowledge_parent
    from app.core.config import get_settings

    handoff, legacy, _, _ = selected_knowledge_legacy(tmp_path, monkeypatch, "核对企业制度")
    original = handoff.envelope
    chat = request().model_copy(
        update={
            "message": original.query_input.raw_query,
            "session_id": original.conversation_context.conversation_session_id,
        }
    )
    store, run_id = setup(tmp_path, chat)
    parent = await prepare_knowledge_parent(chat, legacy=legacy, kwargs={}, check=lambda: None)
    store.update(run_id, resume=True, knowledge_parent=parent)
    settings = SimpleNamespace(
        flags=get_settings().flags.model_copy(
            update={
                "bounded_goal_selection_v1": True,
                "query_envelope_v1": True,
            }
        )
    )
    monkeypatch.setattr(chat_api, "_owned_session_service", lambda *args: None)
    monkeypatch.setattr(chat_api, "_server_memory_service", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        chat_api,
        "get_identity_service",
        lambda _: SimpleNamespace(
            authorization=SimpleNamespace(resolve=lambda _: original.actor_context)
        ),
    )

    def build(ingress, **kwargs):
        assert kwargs["request_id"] == original.request_context.request_id
        assert kwargs["root_span_id"] == original.request_context.root_span_id
        assert kwargs["received_at"] == original.request_context.received_at
        updates = {
            "conversation_context": original.conversation_context.model_copy(
                update={
                    "message_store_revision": original.conversation_context.message_store_revision
                    + 1,
                }
            )
        }
        if changed == "actor_context":
            updates[changed] = original.actor_context.model_copy(
                update={"authorization_revision": 99}
            )
        if changed == "runtime_snapshot":
            updates[changed] = original.runtime_snapshot.model_copy(
                update={"release_id": "other-release"}
            )
        return original.model_copy(update=updates)

    class EnvelopeRestored(Exception):
        pass

    restore = chat_api._restore_knowledge_envelope

    def stop_after_restore(current, saved):
        assert restore(current, saved) == original
        raise EnvelopeRestored

    monkeypatch.setattr(chat_api, "_restore_knowledge_envelope", stop_after_restore)
    container = SimpleNamespace(
        legacy_chat_ingress_adapter=SimpleNamespace(to_ingress=lambda _: original),
        runtime_snapshot_provider=SimpleNamespace(freeze=lambda _: original.runtime_snapshot),
        query_envelope_service=SimpleNamespace(build=build),
    )
    principal = SimpleNamespace(
        user_id=original.actor_context.actor_id,
        role=SimpleNamespace(value=original.actor_context.role),
        session_id=original.actor_context.auth_session_id,
        primary_department_id=None,
    )
    token = online.CURRENT_RUN.set((store, run_id))
    try:
        with pytest.raises(HTTPException if changed else EnvelopeRestored) as error:
            await chat_api._chat(chat, principal.role.value, container, settings, principal, None)
        if changed:
            assert error.value.status_code == 409
            assert error.value.detail["code"] == "agent_knowledge_resume_context_changed"
    finally:
        online.CURRENT_RUN.reset(token)


@pytest.mark.anyio
async def test_completed_query_cannot_be_replayed_through_whole_runtime(tmp_path):
    chat = request().model_copy(
        update={"message": "查询2025年1月订单数并导出Excel，再解释原因", "attachment_refs": []}
    )
    store, run = setup(tmp_path, chat)
    queries = []
    runtime_calls = []

    async def query(rule, start, end):
        queries.append((rule, start, end))
        return {
            "columns": ["month", "count"],
            "rows": [["2025-01", 10]],
            "source_id": "synthetic",
            "source_profile": "validation_snapshot",
            "period_start": start,
            "period_end_exclusive": end,
        }

    async def legacy(*args, **kwargs):
        runtime_calls.append(True)
        raise AssertionError("Whole runtime must not re-execute a completed subtask")
        yield

    adapter = Adapter(
        [
            (
                "fixed_monthly_query",
                {
                    "rule_id": "sales_order_count",
                    "period_start": "2025-01-01",
                    "period_end_exclusive": "2025-02-01",
                    "excel": True,
                },
            ),
            ("existing_runtime", {}),
            (None, {"content": "An unsupported causal claim"}),
        ]
    )
    agent = BoundedChatAgent(
        store=store,
        run_id=run,
        guard=lambda: [{"rule_id": "sales_order_count"}],
        query=query,
        read_sources=lambda: (),
        bind_sources=lambda ref: None,
    )
    events = [
        event
        async for event in agent.stream(
            chat,
            runtime=SimpleNamespace(resolve=lambda *args: adapter),
            sources=None,
            legacy=legacy,
            request_id_override="request",
        )
    ]
    assert queries == [("sales_order_count", "2025-01-01", "2025-02-01")] and not runtime_calls
    assert len(store.read(run)["files"]) == 1
    answer = "".join(event.content for event in events if event.type == "answer_delta")
    assert "2025-01" in answer and "10" in answer and "下载 Excel" in answer
    assert "unsupported causal claim" not in answer
    assert any(
        event.type == "task_progress" and event.progress.status == "limited" for event in events
    )


@pytest.mark.anyio
@pytest.mark.parametrize("mismatch", ["view", "start", "session", "done"])
async def test_foreign_knowledge_receipt_is_never_admitted_as_current_evidence(
    tmp_path, monkeypatch, mismatch
):
    original = "核对制度并查询订单"
    handoff, selected_legacy, _, _ = selected_knowledge_legacy(tmp_path, monkeypatch, original)
    original = handoff.packet.envelope.raw_query
    chat = request().model_copy(update={"message": original, "attachment_refs": []})
    store, run = setup(tmp_path, chat)
    expected = handoff.grant.request_id
    queries = []

    async def query(*args):
        queries.append(args)
        raise AssertionError("Wrong-bound knowledge must stop dependent execution")

    async def legacy(candidate, **kwargs):
        if kwargs.get("goal_selection_parent_consumer") is not None:
            async for event in selected_legacy(candidate, **kwargs):
                yield event
            return
        if mismatch in {"start", "session"}:
            yield StartEvent(
                request_id="foreign" if mismatch == "start" else expected,
                session_id="foreign-session" if mismatch == "session" else candidate.session_id,
                timestamp="2026-11-05T00:00:00Z",
            )
        if mismatch == "view":
            consume = kwargs["goal_selection_result_consumer"]

            def foreign(receipt, projection, used_calls, batch):
                values = {
                    name: getattr(projection, name)
                    for name in type(projection).model_fields
                    if name not in {"content_hash", "schema_version"}
                }
                changed = type(projection).build(
                    **{**values, "request_id": "foreign-request", "trace_id": "foreign-request"}
                )
                consume(receipt, changed, used_calls, batch)

            async for event in selected_legacy(
                candidate, **{**kwargs, "goal_selection_result_consumer": foreign}
            ):
                yield event
        else:
            async for event in selected_legacy(candidate, **kwargs):
                yield (
                    DoneEvent(request_id="foreign", latency_ms=1)
                    if event.type == "done" and mismatch == "done"
                    else event
                )

    adapter = Adapter(
        [
            (
                "search_enterprise_knowledge",
                {"query": "核对制度", "goal_ids": [handoff.route.goals[0].goal_id]},
            )
        ]
    )
    agent = BoundedChatAgent(
        store=store,
        run_id=run,
        guard=lambda: [{"rule_id": "sales_order_count"}],
        query=query,
        read_sources=lambda: (),
        bind_sources=lambda ref: None,
        knowledge_selection_enabled=True,
    )
    events = [
        event
        async for event in agent.stream(
            chat,
            runtime=SimpleNamespace(resolve=lambda *args: adapter),
            sources=None,
            legacy=legacy,
            request_id_override=expected,
        )
    ]
    assert not queries and not store.read(run).get("capability_results")
    assert not any(event.type in {"answer_delta", "agent_files", "citations"} for event in events)
    expected_code = (
        "GOAL_SELECTION_DELIVERY_MISMATCH"
        if mismatch == "view"
        else "AGENT_KNOWLEDGE_REQUEST_CHANGED"
    )
    assert any(event.type == "error" and event.code == expected_code for event in events)
