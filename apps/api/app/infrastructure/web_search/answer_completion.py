"""Published answer binding for the already-authorized public-search Evidence.

This adapter makes no page requests. Every model HTTP boundary retains the
request's selected model, recipient set, source hash and current policy checks.
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from pydantic import SecretStr

from app.application.access.network_policy_service import NetworkPolicyError, NetworkPolicyService
from app.application.analysis.web_search_answer_analysis import WebAnswerCompletionRequest
from app.domain.agent_run.analysis import AnalysisInputV1
from app.domain.evidence.candidates import PublicWebSupportContentV1
from app.domain.network_policy.contracts import (
    EgressCallV1,
    ResolvedNetworkContextV1,
    SourceAuthorizationV1,
    SourceVersionRefV1,
)
from app.domain.observability.sink import observe_stage, require_recording_available
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.tokens.estimator import estimate_messages_tokens
from app.infrastructure.governed_http import GovernedHttpClient
from app.infrastructure.llm.model_access_generator import PublishedModelGenerator


class PublishedWebAnswerCompletion:
    def __init__(
        self,
        network: NetworkPolicyService,
        context: ResolvedNetworkContextV1,
        evidence: AnalysisInputV1,
    ) -> None:
        if (
            context.answer_method != "web_search"
            or context.request_id != evidence.request_ref.request_id
            or context.trace_id != evidence.request_ref.trace_id
            or context.actor_id != evidence.request_ref.actor_id
            or context.authorization_revision != evidence.scope_grant_ref.authorization_revision
            or context.release_id != evidence.runtime_ref.release_id
            or context.source_binding_version != evidence.runtime_ref.source_binding_version
            or context.data_profile_version != evidence.runtime_ref.runtime_data_profile_version
            or not evidence.evidence.items
            or any(
                not isinstance(item.candidate.content, PublicWebSupportContentV1)
                for item in evidence.evidence.items
            )
        ):
            raise NetworkPolicyError("egress_source_denied")
        self._network, self._context, self._evidence = network, context, evidence

    def complete(self, request: WebAnswerCompletionRequest) -> str:
        network, context, evidence = self._network, self._context, self._evidence
        snapshot = network.models.load(context.model_access_release_id)
        connection, model, binding = snapshot.model_binding(
            "answer",
            "web_search",
            context.answer_model_entry_id,
        )
        policy_binding = next(
            item
            for item in snapshot.policy_bindings(
                "web_search",
                context.answer_model_entry_id,
            )
            if item.purpose == "answer"
        )
        source = SourceVersionRefV1(
            kind="public_web",
            source_id=evidence.evidence.bundle_id,
            version=evidence.runtime_ref.source_binding_version,
            content_hash=canonical_sha256(
                {
                    "bundle": evidence.evidence_bundle_hash,
                    "query": evidence.directive.resolved_query,
                }
            ),
        )
        deadline = min(
            datetime.now(UTC)
            + timedelta(milliseconds=min(request.timeout_ms, binding.timeout_seconds * 1000)),
            evidence.scope_grant_ref.expires_at,
        )

        def authorize(prompt: str) -> None:
            require_recording_available()
            # Only this strategy's exact bounded prompt may use this evidence closure.
            if prompt != request.prompt:
                raise NetworkPolicyError("egress_source_denied")
            network.authorize_call(
                EgressCallV1(
                    call_id=uuid4().hex,
                    context=context,
                    binding=policy_binding,
                    input_sources=(source,),
                    input_text=SecretStr(prompt),
                    input_tokens=estimate_messages_tokens([prompt]),
                    max_input_tokens=model.capabilities.context_tokens,
                    max_input_bytes=5_242_880,
                    deadline=deadline,
                ),
                source_authorizations=lambda _call: (
                    SourceAuthorizationV1(
                        source=source,
                        in_request_scope=True,
                        currently_readable=True,
                        lineage_resolved=True,
                    ),
                ),
            )

        generator = PublishedModelGenerator(
            connection,
            model,
            binding,
            network.models.destination(connection),
            secret=lambda: network.models.secret(snapshot, connection),
            authorize=authorize,
            client=GovernedHttpClient(request_id=context.request_id),
        )
        with observe_stage("model.completion", purpose="answer", operation="web_answer_selection"):
            return generator.complete(request)
