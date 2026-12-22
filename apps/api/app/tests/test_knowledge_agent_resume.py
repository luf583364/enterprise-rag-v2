"""Knowledge recovery must revalidate retained material before resuming any graph node."""

import json
from types import SimpleNamespace as NS

import pytest

from app.application.orchestration.knowledge_agent_exchange import KnowledgeAgentExchange
from app.tests.test_knowledge_agent_materials import prepare, proposals, _chat


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
@pytest.mark.parametrize("node", ["finish_submitted.before_model", "model", "tools"])
@pytest.mark.parametrize("change", [None, "hash", "request", "expired", "authorization", "source"])
async def test_material_checked_before_checkpoint_continuation(tmp_path, monkeypatch, node, change):
    from app.application.orchestration import bounded_chat_agent as module
    from app.application.conversation.chat_service import run_chat_stream
    from app.tests.test_bounded_chat_agent import Adapter, setup

    handoff, runtime, retrieval, request, completion = prepare(tmp_path, monkeypatch)
    exchange = KnowledgeAgentExchange()
    initial = [
        e
        async for e in _chat(
            handoff,
            runtime,
            completion,
            request=request,
            knowledge_agent_exchange=exchange,
            entry=run_chat_stream,
        )
    ]
    assert exchange.snapshot, initial
    snapshot = exchange.snapshot
    store, run = setup(tmp_path, request)
    store.update(run, knowledge_material=snapshot)
    calls = []
    denied = []

    def guard():
        if denied and change == "authorization":
            raise PermissionError("CURRENT_ACCESS_DENIED")
        return []

    def bind(lineages):
        calls.append("bind")
        assert tuple(lineages)
        if denied and change == "source":
            raise PermissionError("SOURCE_VERSION_CHANGED")

    async def legacy(candidate, **kwargs):
        calls.append("legacy")
        async for event in _chat(
            handoff,
            runtime,
            completion,
            request=candidate,
            entry=run_chat_stream,
            knowledge_agent_exchange=kwargs.get("knowledge_agent_exchange"),
            delivery_view_consumer=kwargs.get("delivery_view_consumer"),
        ):
            yield event

    args = {"material_ref": snapshot["content_hash"], "drafts": proposals(snapshot)}
    adapter = Adapter([("submit_knowledge_answer", args)])
    agent = module.BoundedChatAgent(
        store=store,
        run_id=run,
        guard=guard,
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda _: None,
        knowledge_exchange_factory=KnowledgeAgentExchange,
    )
    create = module.create_agent
    next_nodes = []

    def interrupted_graph(*a, **kw):
        graph = create(*a, **kw, interrupt_before=[node])
        invoke = graph.ainvoke

        async def capture(*args, **kwargs):
            result = await invoke(*args, **kwargs)
            next_nodes.extend((await graph.aget_state(kwargs["config"])).next)
            return result

        monkeypatch.setattr(graph, "ainvoke", capture)
        return graph

    monkeypatch.setattr(module, "create_agent", interrupted_graph)

    async def attempt(envelope):
        return [
            e
            async for e in agent.stream(
                request,
                runtime=NS(resolve=lambda *a: adapter),
                sources=NS(bind_agent_knowledge=bind),
                legacy=legacy,
                query_envelope=envelope,
                request_id_override=envelope.request_context.request_id,
            )
        ]

    await attempt(handoff.envelope)
    assert next_nodes == [node]
    monkeypatch.setattr(module, "create_agent", create)
    before = len(adapter.inputs), len(calls), list(retrieval.calls)
    store.update(run, resume=True, status="recovering", error=None, attempt=1)
    envelope = handoff.envelope
    if change == "hash":
        damaged = json.loads(json.dumps(snapshot))
        damaged["material"]["evidence"][0]["text"] = "changed"
        store.update(run, knowledge_material=damaged)
    elif change == "request":
        envelope = envelope.model_copy(
            update={
                "request_context": envelope.request_context.model_copy(
                    update={"request_id": "another-request"}
                )
            }
        )
    elif change == "expired":
        from datetime import timedelta
        from app.application.orchestration import knowledge_agent_exchange as exchange_module
        from app.tests.test_authorized_knowledge_base_snapshot import NOW

        class Expired(exchange_module.datetime):
            @classmethod
            def now(cls, tz=None):
                return NOW + timedelta(days=1)

        monkeypatch.setattr(exchange_module, "datetime", Expired)
    denied.append(True)
    events = await attempt(envelope)
    if change:
        expected = {
            "hash": "KNOWLEDGE_MATERIAL_CHANGED",
            "request": "KNOWLEDGE_MATERIAL_REQUEST_CHANGED",
            "expired": "KNOWLEDGE_MATERIAL_AUTHORIZATION_EXPIRED",
            "authorization": "CURRENT_ACCESS_DENIED",
            "source": "SOURCE_VERSION_CHANGED",
        }[change]
        assert any(e.type == "error" and e.code == expected for e in events), events
        assert len(adapter.inputs) == before[0]
        assert "legacy" not in calls[before[1] :]
        assert not store.read(run).get("knowledge_drafts")
    else:
        assert not any(e.type == "error" for e in events), events
        assert completion.text in "".join(e.content for e in events if e.type == "answer_delta")
        assert completion.operations == ["knowledge_verify"]
    assert retrieval.calls == before[2]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "change",
    [None, "owner", "auth_session", "actor", "session", "runtime", "network", "source", "scope"],
)
async def test_http_resume_preserves_origin_and_rechecks_current_context(
    tmp_path, monkeypatch, change
):
    from datetime import datetime, timezone, timedelta
    import httpx
    from fastapi import FastAPI
    from app.api import chat, bounded_agent as api, network_policy, chat_model_runtime
    from app.application.orchestration import bounded_agent_online as online
    from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
    from app.application.conversation.chat_service import run_chat_stream
    from app.application.conversation.legacy_chat_ingress_adapter import LegacyChatIngressAdapter
    from app.application.query_routing.query_envelope_service import QueryEnvelopeService
    from app.application.query_routing.route_plan_service import RoutePlanningResult
    from app.application.evidence.evidence_assembler import EvidenceAssembler
    from app.application.analysis.knowledge_semantic_analysis import (
        KnowledgeQuestionAnswerStrategy,
        KnowledgeSemanticEntailmentVerifier,
    )
    from app.domain.evidence.normalizers import default_normalizer_registry
    from app.domain.agent_run.analysis import AnalysisBudget
    from app.domain.identity.models import UserRole
    from app.domain.observability.sink import NullSink
    from app.infrastructure.storage.bounded_agent_runs import AgentRunStore
    from app.infrastructure.llm.model_runtime_scope import RequestEmbeddingCache
    from app.core.config import Settings
    from app.tests import test_goal_feedback_knowledge_runtime as fixtures
    from app.tests.test_bounded_chat_agent import Adapter
    from app.tests.test_route_plan_cutover import _FixedRoutePlanService

    sessions = NS(
        current_revision=lambda _: 0,
        fail_turn=lambda *a, **kw: None,
        _renew_agent_turn_lease=lambda *a, **kw: True,
    )
    builder = QueryEnvelopeService()
    ingress = LegacyChatIngressAdapter()
    context = {}
    original_handoff = fixtures.runtime_fixtures._handoff_runtime

    def build_handoff(*args, **kwargs):
        old_case = fixtures.route_fixtures._case

        def case():
            candidate, base, packet = old_case()
            actor = base.actor_context
            principal = NS(
                user_id=actor.actor_id,
                session_id=actor.auth_session_id,
                role=UserRole(actor.role),
                department=actor.department,
                primary_department_id=actor.primary_department_id,
                username="audit",
                display_name="audit",
                credential_kind="auth_session",
            )
            authorization = NS(
                actor_id=actor.actor_id,
                authorization_revision=actor.authorization_revision,
                role_keys=actor.formal_role_keys,
                has_capability=lambda name: name == "knowledge.query.execute",
            )
            from app.schemas.chat import ChatRequest

            request = ChatRequest(
                message=base.query_input.raw_query,
                session_id=base.conversation_context.conversation_session_id,
                client_correlation_id="knowledge-test",
                expected_session_revision=0,
                stream=True,
                network_contract_version="network-policy.v1",
                answer_method="intranet",
                expected_network_binding_revision=1,
            )
            envelope = builder.build(
                ingress.to_ingress(request),
                principal=principal,
                authorization_context=authorization,
                session_revisions=sessions,
                runtime_snapshot=base.runtime_snapshot,
                request_id=base.request_context.request_id,
                root_span_id=base.request_context.root_span_id,
                received_at=base.request_context.received_at,
                restricted_snapshot_enabled=False,
                network_context=base.network_context,
            )
            context.update(principal=principal, authorization=authorization, request=request)
            return candidate, envelope, packet

        monkeypatch.setattr(fixtures.route_fixtures, "_case", case)
        return original_handoff(*args, **kwargs)

    monkeypatch.setattr(fixtures.runtime_fixtures, "_handoff_runtime", build_handoff)
    handoff, runtime, retrieval, _, completion = prepare(tmp_path, monkeypatch, network=True)
    original = handoff.envelope
    principal, authorization, request = (
        context[k] for k in ("principal", "authorization", "request")
    )
    store = AgentRunStore(tmp_path / "r")
    state, _ = store.bind(principal.user_id, request, 300)
    run = state["run_id"]
    scope = dict(
        kb_ids=["kb-a"],
        authorization_revision=authorization.authorization_revision,
        expires_at=None,
    )
    store.update(run, knowledge_scope=scope)
    first_adapter = Adapter(
        [("search_enterprise_knowledge", {}), (None, RuntimeError("synthetic interruption"))]
    )
    agent = BoundedChatAgent(
        store=store,
        run_id=run,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda _: None,
        knowledge_exchange_factory=KnowledgeAgentExchange,
    )

    async def legacy(candidate, **kwargs):
        async for event in _chat(
            handoff,
            runtime,
            completion,
            request=candidate,
            entry=run_chat_stream,
            knowledge_agent_exchange=kwargs.get("knowledge_agent_exchange"),
            delivery_view_consumer=kwargs.get("delivery_view_consumer"),
        ):
            yield event

    initial = [
        e
        async for e in agent.stream(
            request,
            runtime=NS(resolve=lambda *a: first_adapter),
            sources=None,
            legacy=legacy,
            query_envelope=original,
            request_id_override=original.request_context.request_id,
        )
    ]
    snapshot = store.read(run).get("knowledge_material")
    assert snapshot, initial
    store.update(
        run,
        status="failed",
        error="RuntimeError",
        knowledge_documents=[{"kb_id": "kb-a", "document_id": "doc-a"}],
    )
    reads = list(retrieval.calls)
    adapter = Adapter(
        [
            (
                "submit_knowledge_answer",
                {"material_ref": snapshot["content_hash"], "drafts": proposals(snapshot)},
            )
        ]
    )
    for flag in (
        "QUERY_ENVELOPE_V1",
        "NETWORK_MODES_V1",
        "UNIFIED_CHAT_INGRESS_V1",
        "BOUNDED_CHAT_AGENT_V1",
        "DELIVERY_VIEW_SSE_V1",
        "SERVER_SESSION_MEMORY",
        "SHARED_CONTEXT_TOOL",
        "CONVERSATION_MEMORY_ACTIONS",
    ):
        monkeypatch.setenv("FF_V2_" + flag, "true")
    monkeypatch.setenv("FF_V2_BOUNDED_GOAL_SELECTION_V1", "false")
    monkeypatch.setenv("SERVER_SESSION_MEMORY_MODE", "primary")
    settings = Settings()
    identities = NS(
        authorization=NS(resolve=lambda _: authorization),
        store=NS(
            get_session=lambda _: NS(
                revoked_at=datetime.now(timezone.utc) if change == "auth_session" else None,
                expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            )
        ),
    )
    frozen = original.runtime_snapshot
    network_context = original.network_context
    if change == "owner":
        principal.user_id = "another-user"
    if change == "actor":
        authorization.authorization_revision += 1
    if change == "session":
        sessions.current_revision = lambda _: 1
    if change == "runtime":
        frozen = frozen.model_copy(update={"release_id": "changed-release"})
        network_context = network_context.model_copy(update={"release_id": frozen.release_id})
    if change == "network":
        network_context = network_context.model_copy(update={"network_policy_revision": 2})
    source_checks = []

    def bind(lineages):
        source_checks.append(tuple(lineages))
        assert source_checks[-1]

    def history(*args):
        # History selection can invoke a Query model, so binding must already exist.
        assert source_checks
        return []

    sources = NS(
        safe_history=[],
        select_history=history,
        query_plan_override=None,
        observe_bundle=lambda *a: None,
        observe_event=lambda *a: None,
        bind_agent_attachment=lambda *a: None,
        bind_agent_knowledge=bind,
    )
    container = NS(
        legacy_chat_ingress_adapter=ingress,
        query_envelope_service=builder,
        runtime_snapshot_provider=NS(freeze=lambda _: frozen),
        observability_sink=NullSink(),
        release_id=original.runtime_snapshot.release_id,
        answer_service=None,
        db_service=None,
        generator=None,
        route_plan_service=_FixedRoutePlanService(
            RoutePlanningResult(
                status="planned", authorization_outcome="full", multi_goal_handoff=handoff
            )
        ),
        goal_orchestration_runtime=runtime,
        evidence_ingress=EvidenceAssembler(default_normalizer_registry()),
        goal_knowledge_strategy=KnowledgeQuestionAnswerStrategy(completion),
        goal_knowledge_verifier=KnowledgeSemanticEntailmentVerifier(completion),
        goal_analysis_budget=AnalysisBudget(
            max_claims=8, max_comparison_cells=8, max_output_tokens=2048, max_duration_ms=10_000
        ),
        knowledge_base_change_store=NS(
            get_document=lambda *a: (
                None if change == "source" else NS(emergency_disabled=False, tombstoned_at=None)
            )
        ),
    )
    for module in (api, chat):
        monkeypatch.setattr(module, "get_identity_service", lambda *a: identities)
    monkeypatch.setattr(api, "get_settings", lambda: settings)
    monkeypatch.setattr(api, "get_container", lambda: container)
    monkeypatch.setattr(api, "store_for", lambda _: store)
    monkeypatch.setattr(api, "sessions", lambda *a: sessions)
    monkeypatch.setattr(
        api, "knowledge_scope", lambda *a: dict(scope, kb_ids=[] if change == "scope" else ["kb-a"])
    )
    monkeypatch.setattr(online, "sessions", lambda *a: sessions)
    monkeypatch.setattr(chat, "_owned_session_service", lambda *a: sessions)
    monkeypatch.setattr(chat, "_server_memory_service", lambda *a, **kw: None)
    monkeypatch.setattr(
        network_policy,
        "network_control_service",
        lambda *a, **kw: NS(
            resolve_context=lambda *a, **kw: network_context.model_copy(
                update={"request_id": kw["request_id"], "trace_id": kw["trace_id"]}
            )
        ),
    )
    monkeypatch.setattr(
        chat_model_runtime,
        "prepare_chat_models",
        lambda *a, **kw: (
            NS(resolve=lambda *a: adapter, embedding_cache=RequestEmbeddingCache()),
            sources,
        ),
    )
    built = []
    real_build = builder.build

    def observe(*args, **kwargs):
        result = real_build(*args, **kwargs)
        built.append(result)
        return result

    monkeypatch.setattr(builder, "build", observe)
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.require_authenticated] = lambda: principal
    app.dependency_overrides[api.router.dependencies[0].dependency] = lambda: None
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        if change in {"owner", "auth_session", "actor", "scope", "source"}:
            response = await client.post(f"{api.router.prefix}/{run}/resume")
            expected = (
                (404, "agent_run_not_found")
                if change == "owner"
                else (401, "session_expired")
                if change == "auth_session"
                else (403, "agent_current_scope_denied")
            )
            assert (response.status_code, response.json()["detail"]) == expected
            assert not adapter.inputs and retrieval.calls == reads
            return
        response = await client.post(f"{api.router.prefix}/{run}/resume")
        job = online.JOBS.get(run)
        if job:
            await job
        if change:
            if change == "session":
                assert (
                    response.status_code == 409
                    and response.json()["detail"] == "agent_stale_resume"
                )
            else:
                assert store.read(run)["error"] == "agent_knowledge_resume_context_changed"
            assert not adapter.inputs and retrieval.calls == reads
            assert not store.read(run).get("knowledge_drafts")
        else:
            assert response.status_code == 200, response.text
            detail = await client.get(f"{api.router.prefix}/{run}")
            final = store.read(run)
            assert final["status"] == "completed", json.dumps(
                {"error": final["error"], "locations": final.get("error_locations")}
            )
            assert detail.json()["run_id"] == run and detail.json()["status"] == "completed"
            assert built[-1] == original
            assert completion.text in "".join(
                e["content"] for e in final["events"] if e["type"] == "answer_delta"
            )
            assert completion.operations == ["knowledge_verify"] and retrieval.calls == reads
            assert source_checks and len(adapter.inputs) == 1
