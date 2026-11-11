from datetime import UTC, datetime, timedelta

from app.application.execution.agent_tools import ToolExecutionContext
from app.application.execution.execution_control_context import (
    bind_execution_plan,
    build_execution_control_context,
)
from app.domain.agent_run.execution_plan import (
    ExecutionNode,
    ExecutionPlan,
    ExecutionScopeBinding,
)
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

NOW = datetime(2026, 7, 22, 9, 0, tzinfo=UTC)


def bound_plan(
    nodes: list[ExecutionNode],
    *,
    execution_id: str = "exec-1",
    max_calls: int | None = None,
    max_elapsed_ms: int = 1000,
    entities: tuple[str, ...] = (),
    knowledge_base_ids: tuple[str, ...] = ("kb_default",),
    document_ids: tuple[str, ...] = (),
    attachment_refs: tuple[str, ...] = (),
    source_ids: tuple[str, ...] = ("kb_default", "sales_smoke"),
    request_actor_id: str = "user-1",
    request_workspace: str = "hybrid",
    requirement_types: dict[str, str] | None = None,
    now: datetime = NOW,
) -> ExecutionPlan:
    capabilities = tuple(
        sorted(
            {
                node.capability_id
                or ("report_generation" if node.tool_name == "report_generate" else node.tool_name)
                for node in nodes
            }
        )
    )
    plan = ExecutionPlan(
        execution_id=execution_id,
        shape="single" if len(nodes) == 1 else "composite",
        nodes=nodes,
        dependencies={node.node_id: list(node.depends_on) for node in nodes},
        approved_capabilities=list(capabilities),
        source_binding_id=None,
        required_evidence_ids=sorted({item for node in nodes for item in node.requirement_ids}),
        requirement_types=requirement_types or {},
        max_calls=max_calls if max_calls is not None else max(1, len(nodes)),
        max_elapsed_ms=max_elapsed_ms,
    )
    grant = AuthorizedScopeGrant(
        grant_id="grant-1",
        request_id="req-1",
        trace_id="req-1",
        actor_id="user-1",
        role="analyst",
        workspace="hybrid",
        capability_registry_version="cap-v1",
        data_profile_version="smoke-v1",
        source_binding_version="binding-v1",
        requested_goal_types=("test.execution",),
        authorized_goal_types=("test.execution",),
        authorized_capability_ids=capabilities,
        authorized_source_ids=tuple(sorted(source_ids)),
        authorized_entity_ids=tuple(sorted(entities)),
        knowledge_base_ids=tuple(sorted(knowledge_base_ids)),
        document_ids=tuple(sorted(document_ids)),
        attachment_refs=tuple(sorted(attachment_refs)),
        row_policy_refs=("row-v1",),
        field_policy_refs=("field-v1",),
        scope_outcome="full",
        issued_at=now,
        expires_at=now + timedelta(minutes=5),
    )
    return bind_execution_plan(
        plan,
        grant=grant,
        request_ref=RequestRef(
            request_id="req-1",
            trace_id="req-1",
            agent_run_id="run-1",
            actor_id=request_actor_id,
            workspace=request_workspace,
            query_envelope_hash="a" * 64,
            context_packet_id="packet-1",
            context_packet_revision=1,
        ),
        runtime_ref=RuntimeRef(
            release_id="rel-1",
            runtime_data_profile_id="smoke",
            runtime_data_profile_version="smoke-v1",
            capability_registry_version="cap-v1",
            source_binding_version="binding-v1",
            policy_snapshot_version="policy-v1",
        ),
        route_plan_id="route-1",
        route_plan_revision=1,
        route_plan_hash="b" * 64,
    )


def tool_context(
    plan: ExecutionPlan,
    *,
    entities: tuple[str, ...] = (),
    knowledge_base_id: str | None = None,
    source_ids: tuple[str, ...] = (),
    document_ids: tuple[str, ...] = (),
    attachment_refs: tuple[str, ...] = (),
    validated_at: datetime = NOW,
) -> ToolExecutionContext:
    return ToolExecutionContext(
        control=build_execution_control_context(plan, validated_at=validated_at),
        effective_query="safe test query",
        knowledge_base_id=knowledge_base_id,
        source_ids=source_ids,
        entity_refs=entities,
        document_ids=document_ids,
        attachment_refs=attachment_refs,
    )


def grant_for_binding(
    binding: ExecutionScopeBinding,
    *,
    grant_id: str = "grant-copy",
) -> AuthorizedScopeGrant:
    return AuthorizedScopeGrant(
        grant_id=grant_id,
        request_id=binding.request_ref.request_id,
        trace_id=binding.request_ref.trace_id,
        actor_id=binding.actor_id,
        role=binding.role,
        workspace=binding.workspace,
        capability_registry_version=binding.runtime_ref.capability_registry_version,
        data_profile_version=binding.runtime_ref.runtime_data_profile_version,
        source_binding_version=binding.runtime_ref.source_binding_version,
        requested_goal_types=("test.execution",),
        authorized_goal_types=("test.execution",),
        authorized_capability_ids=binding.authorized_capability_ids,
        authorized_source_ids=binding.authorized_source_ids,
        authorized_entity_ids=binding.authorized_entity_ids,
        knowledge_base_ids=binding.knowledge_base_ids,
        document_ids=binding.document_ids,
        attachment_refs=binding.attachment_refs,
        row_policy_refs=binding.row_policy_refs,
        field_policy_refs=binding.field_policy_refs,
        scope_outcome="full",
        issued_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )
