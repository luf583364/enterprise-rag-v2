"""A native E0 Tool; only the original PlanExecutor invokes it."""

import json
import math
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Protocol
from uuid import uuid4

import anyio
from pydantic import SecretStr, ValidationError

from app.application.execution.agent_tools import (
    ReadOnlySkillToolExecutionContextV1,
    ToolExecutionContextV2,
)
from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.access.network_policy_service import NetworkPolicyService, NetworkPolicyError
from app.application.skills.published_skill_catalog_provider import PublishedSkillCatalogProvider
from app.application.skills.skill_catalog_provider import SkillCatalogLookupError
from app.application.execution.fixed_e0_skill_plan_compiler import SourceBindingCapabilityReader
from app.application.execution.web_search_tool import _OBVIOUS_CREDENTIAL_RE
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.agent_run.execution_result import (
    CapabilityRef,
    ExecutionMetrics,
    Freshness,
    NodeRef,
    PolicyProof,
    RequirementBinding,
    SourceProvenance,
)
from app.domain.agent_run.execution_result_v2 import (
    ToolResultEnvelopeV2,
    describe_inline_payload_v2,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1
from app.domain.network_policy.contracts import (
    EgressCallV1,
    ResolvedNetworkContextV1,
    SourceAuthorizationV1,
    SourceVersionRefV1,
)
from app.domain.network_policy.targets import DestinationPolicy
from app.domain.network_policy.errors import EgressPolicyDenied
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.skill_runtime.external_news import (
    AIHotReadInputV1,
    ExternalNewsItemV1,
    ExternalNewsResultsPayloadV1,
    AIHotReadError,
    NEWS_CAPABILITY,
    NEWS_MAX_ELAPSED_MS,
    NEWS_MAX_RESPONSE_BYTES,
    NEWS_PERMISSION,
    NEWS_SOURCE_CAPABILITY,
)


class NewsReader(Protocol):
    def read(self, request: AIHotReadInputV1, *, authorize: Callable[[], None]) -> bytes: ...


class AIHotReadTool:
    tool_name = NEWS_CAPABILITY
    capability_ref = CapabilityRef(
        capability_id=NEWS_CAPABILITY,
        capability_version="v1",
        adapter_id="aihot-read",
        adapter_version="v1",
    )

    def __init__(
        self,
        reader: NewsReader,
        provider: PublishedSkillCatalogProvider,
        sources: SourceBindingCapabilityReader,
        *,
        destination: DestinationPolicy,
        network: NetworkPolicyService,
        network_context: ResolvedNetworkContextV1,
        enabled: Callable[[], bool],
        require_permission: Callable[[str, str], None],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.reader, self.provider, self.destination = reader, provider, destination
        self.sources = sources
        self.network, self.network_context = network, network_context
        self.enabled, self.require_permission, self.clock = enabled, require_permission, clock

    async def execute_v2(
        self,
        node: ExecutionNode,
        context: ToolExecutionContextV2,
        typed_input: ContractModel,
        runtime_lineage_ref: RuntimeLineageRefV1,
        cancellation: ExecutionCancellation,
        *,
        idempotency_key: str,
        execution_round: int,
        superstep: int,
    ) -> ToolResultEnvelopeV2:
        if not isinstance(context, ReadOnlySkillToolExecutionContextV1) or not isinstance(
            typed_input, AIHotReadInputV1
        ):
            raise ExecutionScopeViolation("AIHOT_EXECUTION_CONTRACT_MISMATCH")
        request = AIHotReadInputV1.model_validate(typed_input.model_dump())
        control = context.control
        bound = control.binding
        network = self.network_context
        if (
            node.tool_name != self.tool_name
            or node.capability_id != NEWS_CAPABILITY
            or node.inputs != bound.to_node_inputs()
            or bound.input_hash != canonical_sha256(request)
            or runtime_lineage_ref != bound.runtime_ref
            or context.source_ids != node.source_ids
            or network.answer_method != "web_search"
            or network.request_id != bound.request_ref.request_id
            or network.trace_id != bound.request_ref.trace_id
            or network.actor_id != bound.actor_id
            or network.conversation_session_id != context.session_id
            or network.authorization_revision != bound.scope_grant_ref.authorization_revision
            or network.release_id != bound.runtime_ref.release_id
            or network.data_profile_version
            != control.legacy_control.binding.runtime_ref.runtime_data_profile_version
            or network.source_binding_version
            != control.legacy_control.binding.runtime_ref.source_binding_version
        ):
            raise ExecutionScopeViolation("AIHOT_EXECUTION_CONTEXT_MISMATCH")
        if request.q and _OBVIOUS_CREDENTIAL_RE.search(request.q):
            raise ExecutionScopeViolation("WEB_SEARCH_QUERY_SENSITIVE")
        started = self.clock()

        def authorize() -> None:
            if not self.enabled():
                raise ExecutionScopeViolation("AIHOT_READ_DISABLED")
            context.assert_node_authorized(node, at=self.clock())
            if cancellation.is_cancelled:
                raise ExecutionScopeViolation("EXECUTION_CANCELLED")
            self.require_permission(bound.actor_id, NEWS_PERMISSION)
            if NEWS_SOURCE_CAPABILITY not in (
                self.sources.capability_ids_for(node.source_ids[0]) or ()
            ):
                raise ExecutionScopeViolation("EXTERNAL_NEWS_SOURCE_DENIED")
            try:
                if self.provider.get_release().to_ref() != bound.catalog_release_ref:
                    raise ExecutionScopeViolation("SKILL_RELEASE_INACTIVE")
                manifest = self.provider.resolve_manifest(bound.skill_pin)
            except SkillCatalogLookupError as exc:
                raise ExecutionScopeViolation(exc.code) from exc
            if manifest.to_ref().artifact_hash != bound.skill_pin.content_hash:
                raise ExecutionScopeViolation("SKILL_PACKAGE_HASH_MISMATCH")
            try:
                self._authorize_network(node, context, request, started)
            except NetworkPolicyError as exc:
                raise ExecutionScopeViolation("EXTERNAL_NEWS_SOURCE_DENIED") from exc

        authorize()
        try:
            # ponytail: stdlib reads end at the HTTP deadline; cancellation
            # abandons the worker and refuses admission. Add cooperative socket
            # close if live acceptance requires faster transport interruption.
            raw = await anyio.to_thread.run_sync(
                lambda: self.reader.read(request, authorize=authorize), abandon_on_cancel=True
            )
        except EgressPolicyDenied as exc:
            raise ExecutionScopeViolation(exc.code) from exc
        authorize()
        payload = decode_aihot_result(
            raw,
            request,
            source_id=node.source_ids[0],
            retrieved_at=self.clock(),
            destination=self.destination,
        )
        if not payload.items:
            # An explicit empty response remains a proved upstream outcome.
            return self._result(
                node,
                context,
                payload,
                runtime_lineage_ref,
                idempotency_key,
                execution_round,
                superstep,
                started,
                empty=True,
            )
        return self._result(
            node,
            context,
            payload,
            runtime_lineage_ref,
            idempotency_key,
            execution_round,
            superstep,
            started,
        )

    def _authorize_network(self, node, context, request, started):
        snapshot = self.network.models.load(self.network_context.model_access_release_id)
        bindings = tuple(
            b for b in snapshot.policy_bindings("web_search") if b.purpose == "web_search"
        )
        if len(bindings) != 1 or (bindings[0].destination_id, bindings[0].destination_revision) != (
            self.destination.destination_id,
            self.destination.destination_revision,
        ):
            raise ExecutionScopeViolation("EXTERNAL_NEWS_DESTINATION_MISMATCH")
        public_text = json.dumps(request.request_parts()[1], ensure_ascii=False, sort_keys=True)
        source = SourceVersionRefV1(
            kind="public_web",
            source_id=node.source_ids[0],
            version=self.network_context.source_binding_version,
            content_hash=canonical_sha256(public_text),
        )
        decision = self.network.authorize_call(
            EgressCallV1(
                call_id=uuid4().hex,
                context=self.network_context,
                binding=bindings[0],
                input_sources=(source,),
                input_text=SecretStr(public_text),
                input_tokens=len(public_text),
                max_input_tokens=1024,
                max_input_bytes=4096,
                deadline=started + timedelta(milliseconds=NEWS_MAX_ELAPSED_MS),
            ),
            source_authorizations=lambda _: (
                SourceAuthorizationV1(
                    source=source,
                    in_request_scope=True,
                    currently_readable=True,
                    lineage_resolved=True,
                ),
            ),
        )
        if decision.outcome != "allow":
            raise NetworkPolicyError("network_permission_denied")

    def _result(self, node, context, payload, runtime, key, round_, step, started, *, empty=False):
        bound = context.control.binding
        scope = bound.scope_grant_ref
        completed = self.clock()
        legacy = context.control.legacy_control.binding.runtime_ref
        limitations = ("EXTERNAL_NEWS_PROVIDER_GENERATED", "EXTERNAL_NEWS_ORIGINAL_NOT_FETCHED")
        if payload.truncated:
            limitations += ("EXTERNAL_NEWS_RESULTS_TRUNCATED",)
        return ToolResultEnvelopeV2(
            tool_call_id=f"news-call:{canonical_sha256([key, node.node_id])[:24]}",
            idempotency_key=f"{key}:{node.node_id}:attempt-1",
            request_ref=bound.request_ref,
            plan_ref=bound.plan_ref,
            scope_grant_ref=scope,
            runtime_lineage_ref=runtime,
            node_ref=NodeRef(
                node_id=node.node_id, attempt=1, execution_round=round_, superstep=step
            ),
            capability_ref=self.capability_ref,
            status="empty" if empty else "ok",
            requirement_bindings=tuple(
                RequirementBinding(
                    requirement_id=r, evidence_kind="public_web", subject_refs=context.source_ids
                )
                for r in node.requirement_ids
            ),
            policy_proof=PolicyProof(
                grant_id=scope.grant_id,
                grant_version=scope.grant_version,
                grant_hash=scope.grant_hash,
                authorized_capability_id=NEWS_CAPABILITY,
                authorized_source_ids=bound.authorized_source_ids,
                authorized_entity_refs=(),
                decision="allowed",
                output_classification="internal",
                policy_snapshot_version=runtime.policy_snapshot_version,
            ),
            provenance=(
                SourceProvenance(
                    source_kind="public_web",
                    source_id=payload.source_id,
                    source_version=self.network_context.source_binding_version,
                    release_id=runtime.release_id,
                    snapshot_id=payload.response_sha256,
                    connector_id="aihot-read",
                    connector_version="v1",
                    data_profile_id=legacy.runtime_data_profile_id,
                    data_profile_version=legacy.runtime_data_profile_version,
                    retrieved_at=payload.retrieved_at,
                ),
            ),
            freshness=Freshness(
                status="unknown", reason_code="EXTERNAL_NEWS_SOURCE_FRESHNESS_NOT_PROVEN"
            ),
            payload_descriptor=describe_inline_payload_v2(payload, data_classification="internal")
            if not empty
            else _empty_descriptor(),
            payload=None if empty else payload,
            limitation_codes=limitations,
            execution_metrics=ExecutionMetrics(
                started_at=started,
                completed_at=completed,
                duration_ms=max(0, int((completed - started).total_seconds() * 1000)),
            ),
        )


def _empty_descriptor():
    from app.domain.agent_run.execution_result_v2 import PayloadDescriptorV2

    return PayloadDescriptorV2(
        payload_kind="external_news_results.v1",
        storage_mode="none",
        data_classification="internal",
        item_count=0,
        content_hash=canonical_sha256(None),
    )


def decode_aihot_result(
    raw: bytes,
    request: AIHotReadInputV1,
    *,
    source_id: str,
    retrieved_at: datetime,
    destination: DestinationPolicy,
) -> ExternalNewsResultsPayloadV1:
    if len(raw) > NEWS_MAX_RESPONSE_BYTES:
        raise AIHotReadError("EXTERNAL_NEWS_RESPONSE_TOO_LARGE")
    try:
        document = json.loads(
            raw.decode("utf-8", errors="strict"),
            object_pairs_hook=_unique_object,
            parse_constant=_invalid_json_constant,
        )
        if (
            not isinstance(document, dict)
            or type(document.get("schemaVersion")) is not int
            or document["schemaVersion"] != 1
        ):
            raise ValueError()
        items = document["items"]
        if not isinstance(items, list) or len(items) > request.limit:
            raise ValueError()
        if request.operation != "hot":
            query = document["query"]
            if not isinstance(query, dict) or "q" not in query:
                raise ValueError()
            if any(
                query.get(k) != v for k, v in request.request_parts()[1].items() if k != "limit"
            ):
                raise ValueError()
            if query.get("q") != request.q or not isinstance(document["page"], dict):
                raise ValueError()
            if "nextCursor" not in document["page"] or (
                document["page"]["nextCursor"] is not None
                and not isinstance(document["page"]["nextCursor"], str)
            ):
                raise ValueError()
            truncated = document["page"].get("nextCursor") is not None
        else:
            if type(document["count"]) is not int or document["count"] != len(items):
                raise ValueError()
            truncated = False
        parsed = []
        for item in items:
            # Known required fields are checked; unknown upstream extensions stay out of answer DTOs.
            if request.operation != "hot":
                if (
                    not {
                        "id",
                        "title",
                        "originalTitle",
                        "summary",
                        "source",
                        "links",
                        "publishedAt",
                        "discoveredAt",
                        "category",
                        "score",
                        "selected",
                    }
                    <= item.keys()
                ):
                    raise ValueError()
                if item["selected"] is not True:
                    raise ValueError()
                if (
                    item["originalTitle"] is not None
                    and not isinstance(item["originalTitle"], str)
                    or item["category"] is not None
                    and not isinstance(item["category"], str)
                    or item["score"] is not None
                    and (
                        type(item["score"]) not in {int, float}
                        or not math.isfinite(item["score"])
                        or not 0 <= item["score"] <= 100
                    )
                ):
                    raise ValueError()
            elif (
                not {
                    "rank",
                    "id",
                    "title",
                    "source",
                    "links",
                    "sourceCount",
                    "signalCount",
                    "sourceNames",
                    "latestAt",
                }
                <= item.keys()
            ):
                raise ValueError()
            destination.check_url(item["links"]["aihot"])
            parsed.append(
                ExternalNewsItemV1(
                    item_id=item["id"],
                    title=item["title"],
                    summary=item.get("summary"),
                    source_name=item["source"]["name"],
                    service_url=item["links"]["aihot"],
                    original_url=item["links"]["original"],
                    published_at=item.get("publishedAt"),
                    discovered_at=item.get("discoveredAt"),
                    latest_at=item.get("latestAt"),
                    upstream_rank=item.get("rank"),
                    source_count=item.get("sourceCount"),
                    signal_count=item.get("signalCount"),
                    source_names=item.get("sourceNames", ()),
                )
            )
        return ExternalNewsResultsPayloadV1(
            request=request,
            source_id=source_id,
            retrieved_at=retrieved_at,
            response_sha256=sha256(raw).hexdigest(),
            items=tuple(parsed),
            truncated=truncated,
        )
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        ValidationError,
        RecursionError,
    ) as exc:
        raise AIHotReadError("EXTERNAL_NEWS_CONTRACT_MISMATCH") from exc


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON member")
        result[key] = value
    return result


def _invalid_json_constant(value):
    raise ValueError("non-JSON numeric constant")
