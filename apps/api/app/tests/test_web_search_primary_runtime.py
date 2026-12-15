from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.conversation.chat_service import run_chat_stream
from app.application.orchestration.web_search_primary import WebSearchPrimary, WebSearchPrimaryError
from app.application.analysis.web_search_answer_analysis import WebSearchAnswerAnalysis
from app.tests.test_web_search_answer_analysis import Completion
from app.domain.agent_run.goal_execution_resolution import GoalExecutionResolution
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.query_routing.hashing import canonical_sha256
from app.infrastructure.web_search.browser_common import BrowserSearchBlocked
from app.tests.test_web_search_execution_plan_compiler import (
    NOW,
    QUERY,
    _grant,
    _registry,
    _route,
)
from app.tests.test_web_search_execution_tool import (
    _FixedBingProvider,
    _Network,
    _Session,
)
from app.tests.test_web_search_goal_routing import _envelope, _packet
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, ErrorEvent, RouteEvent


def _runtime_inputs():
    base = _envelope(QUERY)
    network_context = base.network_context.model_copy(
        update={
            "request_id": "request-web-search",
            "trace_id": "request-web-search",
            "conversation_session_id": "session-web-search",
            "release_id": "release-v1",
            "data_profile_version": "profile-v1",
            "source_binding_version": "binding-v1",
            "model_access_release_id": "model-access-v1",
        }
    )
    envelope = base.model_copy(
        update={
            "request_context": base.request_context.model_copy(
                update={
                    "request_id": "request-web-search",
                    "trace_id": "request-web-search",
                }
            ),
            "actor_context": base.actor_context.model_copy(update={"role": "analyst"}),
            "conversation_context": base.conversation_context.model_copy(
                update={"conversation_session_id": "session-web-search"}
            ),
            "runtime_snapshot": base.runtime_snapshot.model_copy(
                update={
                    "release_id": "release-v1",
                    "capability_registry_version": "cap-v1",
                    "data_profile_version": "profile-v1",
                    "source_binding_version": "binding-v1",
                }
            ),
            "network_context": network_context,
        }
    )
    base_packet = _packet(QUERY, QUERY)
    packet = base_packet.model_copy(
        update={
            "context_packet_id": "context-web-search",
            "envelope": base_packet.envelope.model_copy(
                update={
                    "agent_run_id": "run-web-search",
                    "request_id": "request-web-search",
                    "session_id": "session-web-search",
                    "workspace_mode": "knowledge",
                    "release_id": "release-v1",
                }
            ),
        }
    )
    grant = _grant()
    base_route = _route(grant)
    route = base_route.model_copy(
        update={
            "request_ref": base_route.request_ref.model_copy(
                update={"query_envelope_hash": canonical_sha256(envelope)}
            )
        }
    )
    session = _Session()
    session.search = lambda query, limit, timeout_ms, authorize: (
        authorize(),
        {
            "title": "Python documentation",
            "url": "https://docs.python.org/3/",
            "snippet": "Official Python documentation",
        },
    )[1:]
    return envelope, packet, route, grant, network_context, session


@pytest.mark.parametrize("history_revision", [0, 1, 35])
def test_web_search_primary_delivers_public_web_answer_and_citations(history_revision: int) -> None:
    envelope, packet, route, grant, network_context, session = _runtime_inputs()
    envelope = envelope.model_copy(
        update={
            "conversation_context": envelope.conversation_context.model_copy(
                update={"message_store_revision": history_revision},
            )
        }
    )
    route = route.model_copy(
        update={
            "request_ref": route.request_ref.model_copy(
                update={"query_envelope_hash": canonical_sha256(envelope)},
            )
        }
    )
    primary = WebSearchPrimary(
        registry=_registry(),
        evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        provider=_FixedBingProvider(session=session),
        network=_Network(),
        network_context=network_context,
        enabled=lambda: True,
        runtime_data_profile_id="public-web-v1",
        analysis_factory=lambda evidence: WebSearchAnswerAnalysis(
            Completion(
                [
                    {
                        "evidence_id": evidence.evidence.items[0].evidence_id,
                        "excerpt": "Official Python documentation",
                    }
                ]
            )
        ),
        clock=lambda: NOW,
    )

    result = asyncio.run(
        primary.run(
            query_envelope=envelope,
            context_packet=packet,
            route_plan=route,
            grant=grant,
        )
    )

    assert "Official Python documentation" in result.compatibility_text
    assert result.view_model.status in {"ready", "partial"}
    assert len(result.citations) == 1
    assert result.citations[0].source_type == "public_web"
    assert result.citations[0].source_span == "https://docs.python.org/3/"


def test_web_search_primary_preserves_browser_execution_failure() -> None:
    envelope, packet, route, grant, network_context, _session = _runtime_inputs()
    session = _Session(error=BrowserSearchBlocked("SEARCH_BROWSER_UNAVAILABLE"))
    primary = WebSearchPrimary(
        registry=_registry(),
        evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        provider=_FixedBingProvider(session=session),
        network=_Network(),
        network_context=network_context,
        enabled=lambda: True,
        runtime_data_profile_id="public-web-v1",
        clock=lambda: NOW,
    )

    with pytest.raises(WebSearchPrimaryError) as captured:
        asyncio.run(
            primary.run(
                query_envelope=envelope,
                context_packet=packet,
                route_plan=route,
                grant=grant,
            )
        )

    assert captured.value.code == "WEB_SEARCH_PRIMARY_EXECUTION_FAILED"
    assert "SEARCH_BROWSER_UNAVAILABLE" in captured.value.reason_codes
    assert captured.value.terminal_stage == "execution"


@pytest.mark.parametrize(
    "configured, code",
    [
        (False, "WEB_SEARCH_ANSWER_PROVIDER_UNAVAILABLE"),
        (True, "WEB_SEARCH_ANSWER_UNCONFIRMED"),
    ],
)
def test_web_search_primary_never_returns_first_hit_when_analysis_is_unavailable(configured, code):
    envelope, packet, route, grant, network_context, session = _runtime_inputs()
    primary = WebSearchPrimary(
        registry=_registry(),
        evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        provider=_FixedBingProvider(session=session),
        network=_Network(),
        network_context=network_context,
        enabled=lambda: True,
        runtime_data_profile_id="public-web-v1",
        clock=lambda: NOW,
        analysis_factory=(lambda evidence: WebSearchAnswerAnalysis(Completion([])))
        if configured
        else None,
    )
    with pytest.raises(WebSearchPrimaryError) as captured:
        asyncio.run(
            primary.run(
                query_envelope=envelope, context_packet=packet, route_plan=route, grant=grant
            )
        )
    assert captured.value.code == code
    assert captured.value.terminal_stage == "analysis"
    assert captured.value.execution_invoked is True


def test_chat_web_search_runtime_missing_fails_closed_and_projects_chat_route(
    monkeypatch,
) -> None:
    envelope, _packet_value, route, grant, _network_context, _session = _runtime_inputs()
    directive = AnalysisDirectiveService().build(route)
    route_planning = SimpleNamespace(
        status="planned",
        multi_goal_handoff=None,
        plan=route,
        grant=grant,
        reason_codes=(),
        analysis_directive=directive.directive,
        analysis_directive_decision=directive.decision,
    )

    class _RoutePlanService:
        def plan(self, **_kwargs):
            return route_planning

    resolution = GoalExecutionResolution(
        route_plan_id=route.route_plan_id,
        route_plan_revision=route.revision,
        route_plan_hash=canonical_sha256(route),
        grant_id=grant.grant_id,
        grant_hash=grant.grant_hash,
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        actor_id=grant.actor_id,
        role=grant.role,
        workspace=grant.workspace,
        release_id=envelope.runtime_snapshot.release_id,
        capability_registry_version=grant.capability_registry_version,
        data_profile_version=grant.data_profile_version,
        source_binding_version=grant.source_binding_version,
        authorized_capability_ids=grant.authorized_capability_ids,
        authorized_source_ids=grant.authorized_source_ids,
        authorized_entity_ids=grant.authorized_entity_ids,
        knowledge_base_ids=grant.knowledge_base_ids,
        document_ids=grant.document_ids,
        attachment_refs=grant.attachment_refs,
        row_policy_refs=grant.row_policy_refs,
        field_policy_refs=grant.field_policy_refs,
        reason_codes=("GOAL_EXECUTION_RESOLVED",),
        target="web_search",
        goal_ids=(route.goals[0].goal_id,),
    )

    class _Resolver:
        def resolve(self, **_kwargs):
            return resolution

    monkeypatch.setattr(
        "app.application.conversation.chat_service._shared_context_tool_enabled", lambda: True
    )
    monkeypatch.setattr(
        "app.application.conversation.chat_service._conversation_memory_actions_enabled",
        lambda: True,
    )

    async def collect():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message=QUERY, session_id="session-web-search"),
                query_envelope=envelope,
                route_plan_service=_RoutePlanService(),
                goal_execution_resolver=_Resolver(),
                web_search_primary=None,
            )
        ]

    events = asyncio.run(collect())
    route_event = next(item for item in events if isinstance(item, RouteEvent))
    assert route_event.route == "chat"
    assert route_event.flags["execution_target"] == "web_search"
    assert any(
        isinstance(item, ErrorEvent) and item.code == "web_search_primary_runtime_missing"
        for item in events
    )
    assert not any(isinstance(item, AnswerDeltaEvent) for item in events)
