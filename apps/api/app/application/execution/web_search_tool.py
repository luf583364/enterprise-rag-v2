"""Small Execution entry point for a separately authorized public query."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import anyio
from pydantic import SecretStr

from app.application.execution.agent_tools import ToolExecutionContext, ToolResultEnvelope
from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.access.network_policy_service import NetworkPolicyError, NetworkPolicyService
from app.domain.agent_run.execution_plan import (
    WEB_SEARCH_EXECUTION_MAX_ELAPSED_MS,
    ExecutionNode,
)
from app.domain.agent_run.execution_result import (
    PublicWebResultItemV1,
    PublicWebResultsPayloadV1,
)
from app.domain.network_policy.contracts import (
    EgressCallV1,
    ResolvedNetworkContextV1,
    SourceAuthorizationV1,
    SourceVersionRefV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.tokens.estimator import estimate_messages_tokens
from app.domain.web_search.ports import (
    WEB_SEARCH_CONTRACT_VERSION,
    WebSearchProvider,
    WebSearchQueryV1,
    WebSearchResultV1,
)
from app.infrastructure.web_search.browser_common import BrowserSearchBlocked

_OBVIOUS_CREDENTIAL_RE = re.compile(
    r"(?i)(?:\b(?:api[_-]?key|password|passwd|authorization)\s*[:=]\s*\S{6,}"
    r"|\bbearer\s+[a-z0-9._~-]{8,})"
)


class WebSearchDenied(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class WebSearchTool:
    """No history, attachment or source body can cross this narrow interface."""

    def __init__(
        self,
        provider: WebSearchProvider,
        *,
        enabled: Callable[[], bool],
    ) -> None:
        self._provider = provider
        self._enabled = enabled

    def search(
        self,
        request: WebSearchQueryV1,
        *,
        authorize: Callable[[], None],
    ) -> WebSearchResultV1:
        if not self._enabled():
            raise WebSearchDenied("WEB_SEARCH_DISABLED")
        if _OBVIOUS_CREDENTIAL_RE.search(request.query):
            raise WebSearchDenied("WEB_SEARCH_QUERY_SENSITIVE")

        # The first check prevents browser startup without authority. The
        # provider receives the same fresh check for the actual navigation.
        authorize()
        return self._provider.search(request, authorize=authorize)


class WebSearchExecutionTool:
    """Request-scoped AgentTool for one already authorized public-web query."""

    tool_name = "web_search"

    def __init__(
        self,
        provider: WebSearchProvider,
        *,
        network: NetworkPolicyService,
        network_context: ResolvedNetworkContextV1,
        enabled: Callable[[], bool],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._search = WebSearchTool(provider, enabled=enabled)
        self._network = network
        self._network_context = network_context
        self._clock = clock

    async def execute(
        self,
        node: ExecutionNode,
        context: ToolExecutionContext,
    ) -> ToolResultEnvelope:
        started_at = self._clock()
        self._require_node(node, context, at=started_at)
        request = WebSearchQueryV1(query=node.inputs["query"])
        try:
            authorize = self._authorizer(node, context, request, started_at=started_at)
            result = await anyio.to_thread.run_sync(
                lambda: self._search.search(request, authorize=authorize),
                abandon_on_cancel=True,
            )
        except WebSearchDenied as exc:
            return _execution_error(node, context, status="denied", code=exc.code)
        except NetworkPolicyError as exc:
            status = (
                "denied"
                if exc.code
                in {
                    "network_permission_denied",
                    "egress_source_denied",
                    "sensitive_input_detected",
                }
                else "failed"
            )
            return _execution_error(node, context, status=status, code=exc.code)
        except BrowserSearchBlocked as exc:
            return _execution_error(
                node,
                context,
                status="timeout" if str(exc) == "SEARCH_TIMEOUT" else "failed",
                code=str(exc),
            )
        return _execution_result(node, context, result)

    def _require_node(
        self,
        node: ExecutionNode,
        context: ToolExecutionContext,
        *,
        at: datetime,
    ) -> None:
        context.assert_node_authorized(node, at=at)
        binding = context.control.binding
        runtime = binding.runtime_ref
        network = self._network_context
        if (
            node.tool_name != self.tool_name
            or node.capability_id != "web.search"
            or set(node.inputs) != {"query"}
            or len(node.source_ids) != 1
            or node.entity_refs
            or node.knowledge_base_ids
            or node.document_ids
            or node.attachment_refs
            or network.answer_method != "web_search"
            or network.request_id != binding.request_ref.request_id
            or network.trace_id != binding.request_ref.trace_id
            or network.actor_id != binding.actor_id
            or network.conversation_session_id != context.session_id
            or network.authorization_revision != binding.scope_grant_ref.authorization_revision
            or network.release_id != runtime.release_id
            or network.data_profile_version != runtime.runtime_data_profile_version
            or network.source_binding_version != runtime.source_binding_version
        ):
            raise ExecutionScopeViolation("WEB_SEARCH_EXECUTION_CONTEXT_MISMATCH")

    def _authorizer(
        self,
        node: ExecutionNode,
        context: ToolExecutionContext,
        request: WebSearchQueryV1,
        *,
        started_at: datetime,
    ) -> Callable[[], None]:
        try:
            snapshot = self._network.models.load(self._network_context.model_access_release_id)
            bindings = tuple(
                item
                for item in snapshot.policy_bindings("web_search")
                if item.purpose == "web_search"
            )
        except Exception as exc:
            raise NetworkPolicyError("web_search_unavailable", 503) from exc
        if len(bindings) != 1:
            raise NetworkPolicyError("web_search_unavailable", 503)
        source = SourceVersionRefV1(
            kind="public_web",
            source_id=node.source_ids[0],
            version=context.control.binding.runtime_ref.source_binding_version,
            content_hash=canonical_sha256(request.query),
        )
        deadline = started_at + timedelta(milliseconds=WEB_SEARCH_EXECUTION_MAX_ELAPSED_MS)

        def authorize() -> None:
            call = EgressCallV1(
                call_id=uuid4().hex,
                context=self._network_context,
                binding=bindings[0],
                input_sources=(source,),
                input_text=SecretStr(request.query),
                input_tokens=estimate_messages_tokens([request.query]),
                max_input_tokens=512,
                max_input_bytes=4_096,
                deadline=deadline,
            )
            self._network.authorize_call(
                call,
                source_authorizations=lambda _call: (
                    SourceAuthorizationV1(
                        source=source,
                        in_request_scope=True,
                        currently_readable=True,
                        lineage_resolved=True,
                    ),
                ),
            )

        return authorize


def _execution_result(
    node: ExecutionNode,
    context: ToolExecutionContext,
    result: WebSearchResultV1,
) -> ToolResultEnvelope:
    hits = tuple(hit for hit in result.hits if hit.snippet)
    partial = result.partial or len(hits) != len(result.hits)
    payload = PublicWebResultsPayloadV1(
        query=result.query,
        status="partial" if partial else "complete",
        results=tuple(
            PublicWebResultItemV1(
                rank=hit.rank,
                source_id=f"public-web:{canonical_sha256(hit.url)[:24]}",
                url=hit.url,
                title=hit.title,
                snippet=hit.snippet,
                fetched_at=result.fetched_at,
                fetch_status="snippet_only",
            )
            for hit in hits
        ),
        reason_codes=("PUBLIC_WEB_RESULTS_FILTERED",) if partial else (),
    )
    source_version = (
        f"{context.control.binding.runtime_ref.source_binding_version}:"
        f"{result.provider_id}:{WEB_SEARCH_CONTRACT_VERSION}"
    )
    if not hits:
        return ToolResultEnvelope(
            agent_run_id=context.agent_run_id,
            context_packet_id=context.context_packet_id,
            node_id=node.node_id,
            tool_name=node.tool_name,
            status="empty",
            source_versions={node.source_ids[0]: source_version},
            data_as_of=result.fetched_at,
            permission_scope=context.role,
            limitation_codes=("PUBLIC_WEB_RESULTS_FILTERED",) if partial else (),
        )
    return ToolResultEnvelope(
        agent_run_id=context.agent_run_id,
        context_packet_id=context.context_packet_id,
        node_id=node.node_id,
        tool_name=node.tool_name,
        status="ok",
        source_versions={node.source_ids[0]: source_version},
        data_as_of=result.fetched_at,
        permission_scope=context.role,
        payload={"provider_id": result.provider_id, "result_count": len(hits)},
        typed_payload=payload,
        limitation_codes=tuple(
            code
            for code in (
                "PUBLIC_WEB_SNIPPET_ONLY",
                "PUBLIC_WEB_RESULTS_FILTERED" if partial else None,
            )
            if code is not None
        ),
    )


def _execution_error(
    node: ExecutionNode,
    context: ToolExecutionContext,
    *,
    status: str,
    code: str,
) -> ToolResultEnvelope:
    return ToolResultEnvelope(
        agent_run_id=context.agent_run_id,
        context_packet_id=context.context_packet_id,
        node_id=node.node_id,
        tool_name=node.tool_name,
        status=status,
        permission_scope=context.role,
        error_code=code.upper(),
    )
