import asyncio

from app.application.execution.agent_tools import ToolExecutionContext
from app.application.execution.execution_control_context import build_execution_control_context
from app.application.access.network_policy_service import NetworkPolicyError
from app.application.execution.plan_executor import PlanExecutor
from app.application.execution.web_search_execution_plan_compiler import (
    WebSearchExecutionPlanCompiler,
)
from app.application.execution.web_search_tool import WebSearchExecutionTool
from app.domain.agent_run.execution_result import PublicWebResultsPayloadV1
from app.domain.network_policy.contracts import (
    PurposeDestinationBindingV1,
    ResolvedNetworkContextV1,
)
from app.infrastructure.web_search.bing_browser import BingBrowserSearchProvider
from app.infrastructure.web_search.browser_common import BrowserSearchBlocked
from app.tests.test_web_search_execution_plan_compiler import (
    NOW,
    QUERY,
    SOURCE_ID,
    _grant,
    _registry,
    _request_ref,
    _route,
    _runtime_ref,
)


class _Session:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.error = error
        self.queries: list[str] = []

    def search(self, query, limit, timeout_ms, authorize):
        del limit, timeout_ms
        self.queries.append(query)
        authorize()
        if self.error is not None:
            raise self.error
        return (
            {
                "title": "Python documentation",
                "url": "https://docs.python.org/3/",
                "snippet": "Official Python documentation",
            },
        )


class _FixedBingProvider(BingBrowserSearchProvider):
    def search(self, request, *, authorize):
        return super().search(request, authorize=authorize).model_copy(update={"fetched_at": NOW})


class _Snapshot:
    def policy_bindings(self, method):
        assert method == "web_search"
        return (
            PurposeDestinationBindingV1(
                model_access_release_id="model-access-v1",
                purpose="web_search",
                network_mode="connected",
                connection_id="bing-connection",
                connection_revision=1,
                destination_id="bing-destination",
                destination_revision=1,
            ),
        )


class _Models:
    def load(self, release_id):
        assert release_id == "model-access-v1"
        return _Snapshot()


class _Network:
    def __init__(self, error: NetworkPolicyError | None = None) -> None:
        self.models = _Models()
        self.error = error
        self.calls = []

    def authorize_call(self, call, *, source_authorizations):
        authorizations = source_authorizations(call)
        assert len(authorizations) == 1
        assert authorizations[0].source == call.input_sources[0]
        assert authorizations[0].source.kind == "public_web"
        self.calls.append(call)
        if self.error is not None:
            raise self.error


def _network_context() -> ResolvedNetworkContextV1:
    return ResolvedNetworkContextV1(
        schema_version="resolved-network-context.v1",
        request_id="request-web-search",
        trace_id="request-web-search",
        actor_id="actor-1",
        auth_session_id="auth-1",
        workspace_id="workspace-1",
        conversation_session_id="session-web-search",
        network_binding_revision=1,
        answer_method="web_search",
        recipient_set_hash="b" * 64,
        release_id="release-v1",
        data_profile_version="profile-v1",
        source_binding_version="binding-v1",
        model_access_release_id="model-access-v1",
        authorization_revision=0,
        network_policy_revision=1,
    )


def _plan_and_context():
    grant = _grant()
    plan = WebSearchExecutionPlanCompiler(registry=_registry(), clock=lambda: NOW).compile(
        route_plan=_route(grant),
        scope_grant=grant,
        request_ref=_request_ref(),
        runtime_ref=_runtime_ref(),
    )
    return plan, ToolExecutionContext(
        control=build_execution_control_context(plan, validated_at=NOW),
        effective_query="this context query must not be used",
        session_id="session-web-search",
        source_ids=(SOURCE_ID,),
    )


def _execute(session: _Session, network: _Network):
    plan, context = _plan_and_context()
    tool = WebSearchExecutionTool(
        _FixedBingProvider(session=session),
        network=network,  # type: ignore[arg-type]
        network_context=_network_context(),
        enabled=lambda: True,
        clock=lambda: NOW,
    )
    return asyncio.run(PlanExecutor([tool], clock=lambda: NOW).execute(plan, context)).results[0]


def test_registered_bing_tool_uses_only_node_query_and_returns_public_web_payload() -> None:
    session = _Session()
    network = _Network()

    result = _execute(session, network)

    assert result.status == "ok"
    assert session.queries == [QUERY]
    assert len(network.calls) == 2
    assert all(call.input_text.get_secret_value() == QUERY for call in network.calls)
    assert isinstance(result.payload, PublicWebResultsPayloadV1)
    assert result.payload.query == QUERY
    assert result.payload.results[0].fetched_at == NOW
    assert result.payload.results[0].fetch_status == "snippet_only"
    assert result.freshness.data_as_of == NOW
    assert result.provenance[0].source_kind == "public_web"
    assert result.provenance[0].source_id == SOURCE_ID
    assert "bing_browser:web-search.v1" in result.provenance[0].source_version


def test_network_policy_denial_stops_before_bing_provider() -> None:
    session = _Session()
    network = _Network(NetworkPolicyError("network_permission_denied"))

    result = _execute(session, network)

    assert result.status == "denied"
    assert result.error is not None
    assert result.error.code == "NETWORK_PERMISSION_DENIED"
    assert result.payload is None
    assert session.queries == []
    assert len(network.calls) == 1


def test_bing_browser_failure_returns_safe_execution_error() -> None:
    result = _execute(
        _Session(error=BrowserSearchBlocked("SEARCH_VERIFICATION_REQUIRED")),
        _Network(),
    )

    assert result.status == "failed"
    assert result.error is not None
    assert result.error.code == "SEARCH_VERIFICATION_REQUIRED"
    assert result.payload is None
