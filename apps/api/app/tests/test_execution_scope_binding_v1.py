import asyncio
from datetime import timedelta

import pytest

from app.application.execution.agent_tools import BusinessLookupTool, KnowledgeSearchTool
from app.application.execution.execution_control_context import (
    ExecutionScopeViolation,
    bind_execution_plan,
)
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.execution_plan import ExecutionNode
from app.tests._execution_control_fixtures import (
    NOW,
    bound_plan,
    grant_for_binding,
    tool_context,
)


class _NeverCalledService:
    def __init__(self) -> None:
        self.called = False

    def query(self, *args, **kwargs):
        self.called = True
        raise AssertionError("database access must not occur")

    def retrieve(self, *args, **kwargs):
        self.called = True
        raise AssertionError("retrieval access must not occur")


def test_entity_mismatch_is_rejected_before_database_access() -> None:
    node = ExecutionNode(
        node_id="lookup",
        tool_name="business_lookup",
        source_ids=("sales_smoke",),
        requirement_ids=["record"],
    )
    plan = bound_plan([node], entities=("company-allowed",))
    context = tool_context(plan, entities=("company-denied",))
    service = _NeverCalledService()

    with pytest.raises(ExecutionScopeViolation, match="ENTITY_SCOPE_MISMATCH"):
        asyncio.run(BusinessLookupTool(service).execute(node, context))
    assert service.called is False


def test_kb_mismatch_is_rejected_before_retrieval_access() -> None:
    node = ExecutionNode(
        node_id="knowledge",
        tool_name="knowledge_search",
        source_ids=("kb_default",),
        requirement_ids=["docs"],
    )
    plan = bound_plan([node], knowledge_base_ids=("kb-allowed",))
    context = tool_context(plan, knowledge_base_id="kb-denied")
    service = _NeverCalledService()

    with pytest.raises(ExecutionScopeViolation, match="KB_SCOPE_MISMATCH"):
        asyncio.run(KnowledgeSearchTool(service).execute(node, context))
    assert service.called is False


def test_executor_rejects_a_different_plan_even_when_node_ids_match() -> None:
    node = ExecutionNode(node_id="lookup", tool_name="business_lookup", requirement_ids=["record"])
    bound = bound_plan([node])
    other = bound.model_copy(update={"execution_id": "exec-other"})

    with pytest.raises(ValueError, match="scope-bound control context"):
        asyncio.run(PlanExecutor([], clock=lambda: NOW).execute(other, tool_context(bound)))


def test_executor_returns_safe_denial_for_scope_violation_without_data_access() -> None:
    node = ExecutionNode(node_id="lookup", tool_name="business_lookup", requirement_ids=["record"])
    plan = bound_plan([node], entities=("company-allowed",))
    service = _NeverCalledService()

    result = asyncio.run(
        PlanExecutor([BusinessLookupTool(service)], clock=lambda: NOW).execute(
            plan,
            tool_context(plan, entities=("company-denied",)),
        )
    )

    assert result.results[0].status == "denied"
    assert result.results[0].error is not None
    assert result.results[0].error.code == "ENTITY_SCOPE_MISMATCH"
    assert service.called is False


def test_forged_node_with_same_id_is_rejected_before_data_access() -> None:
    planned = ExecutionNode(
        node_id="shared-id",
        tool_name="business_lookup",
        requirement_ids=["record"],
    )
    forged = ExecutionNode(
        node_id="shared-id",
        tool_name="descriptive_analytics",
        requirement_ids=["record"],
    )
    plan = bound_plan([planned])
    service = _NeverCalledService()

    with pytest.raises(ExecutionScopeViolation, match="NODE_DEFINITION_MISMATCH"):
        asyncio.run(BusinessLookupTool(service).execute(forged, tool_context(plan)))
    assert service.called is False


def test_runtime_scope_must_fit_both_grant_and_narrower_node_scope() -> None:
    node = ExecutionNode(
        node_id="knowledge",
        tool_name="knowledge_search",
        source_ids=("kb_default",),
        knowledge_base_ids=("kb-a",),
        requirement_ids=["docs"],
    )
    plan = bound_plan(
        [node],
        knowledge_base_ids=("kb-a", "kb-b"),
    )
    service = _NeverCalledService()

    with pytest.raises(ExecutionScopeViolation, match="KB_PLAN_SCOPE_MISMATCH"):
        asyncio.run(
            KnowledgeSearchTool(service).execute(
                node,
                tool_context(plan, knowledge_base_id="kb-b"),
            )
        )
    assert service.called is False


def test_runtime_source_must_fit_the_narrower_node_source_before_database_access() -> None:
    node = ExecutionNode(
        node_id="lookup",
        tool_name="business_lookup",
        source_ids=("sales-a",),
        requirement_ids=["record"],
    )
    plan = bound_plan([node], source_ids=("sales-a", "sales-b"))
    service = _NeverCalledService()

    with pytest.raises(ExecutionScopeViolation, match="SOURCE_PLAN_SCOPE_MISMATCH"):
        asyncio.run(
            BusinessLookupTool(service).execute(
                node,
                tool_context(plan, source_ids=("sales-b",)),
            )
        )
    assert service.called is False


@pytest.mark.parametrize(
    ("context_updates", "expected_code"),
    [
        ({"document_ids": ("doc-b",)}, "DOCUMENT_PLAN_SCOPE_MISMATCH"),
        ({"attachment_refs": ("attachment-b",)}, "ATTACHMENT_PLAN_SCOPE_MISMATCH"),
    ],
)
def test_document_and_attachment_scope_mismatch_fail_before_retrieval(
    context_updates,
    expected_code,
) -> None:
    node = ExecutionNode(
        node_id="knowledge",
        tool_name="knowledge_search",
        source_ids=("kb_default",),
        knowledge_base_ids=("kb-a",),
        document_ids=("doc-a",),
        attachment_refs=("attachment-a",),
        requirement_ids=["docs"],
    )
    plan = bound_plan(
        [node],
        knowledge_base_ids=("kb-a",),
        document_ids=("doc-a", "doc-b"),
        attachment_refs=("attachment-a", "attachment-b"),
    )
    service = _NeverCalledService()

    with pytest.raises(ExecutionScopeViolation, match=expected_code):
        asyncio.run(
            KnowledgeSearchTool(service).execute(
                node,
                tool_context(plan, knowledge_base_id="kb-a", **context_updates),
            )
        )
    assert service.called is False


def test_authorized_document_filter_fails_closed_until_connector_can_enforce_it() -> None:
    node = ExecutionNode(
        node_id="knowledge",
        tool_name="knowledge_search",
        source_ids=("kb_default",),
        knowledge_base_ids=("kb-a",),
        document_ids=("doc-a",),
        requirement_ids=["docs"],
    )
    plan = bound_plan(
        [node],
        knowledge_base_ids=("kb-a",),
        document_ids=("doc-a",),
    )
    service = _NeverCalledService()

    result = asyncio.run(
        PlanExecutor([KnowledgeSearchTool(service)], clock=lambda: NOW).execute(
            plan,
            tool_context(
                plan,
                knowledge_base_id="kb-a",
                document_ids=("doc-a",),
            ),
        )
    )

    assert result.results[0].status == "denied"
    assert result.results[0].error is not None
    assert result.results[0].error.code == "DOCUMENT_FILTER_NOT_ENFORCED"
    assert service.called is False


def test_mutated_plan_hash_is_rejected_before_data_access() -> None:
    node = ExecutionNode(
        node_id="lookup",
        tool_name="business_lookup",
        requirement_ids=["record"],
    )
    plan = bound_plan([node])
    context = tool_context(plan)
    service = _NeverCalledService()
    plan.dependencies["lookup"] = ["forged-dependency"]

    with pytest.raises(ExecutionScopeViolation, match="EXECUTION_PLAN_HASH_MISMATCH"):
        asyncio.run(BusinessLookupTool(service).execute(node, context))
    assert service.called is False


def test_grant_expiry_is_rechecked_for_each_invocation() -> None:
    node = ExecutionNode(
        node_id="lookup",
        tool_name="business_lookup",
        requirement_ids=["record"],
    )
    plan = bound_plan([node])
    service = _NeverCalledService()
    clock_calls = 0

    def advancing_clock():
        nonlocal clock_calls
        clock_calls += 1
        return NOW if clock_calls <= 2 else NOW + timedelta(minutes=6)

    result = asyncio.run(
        PlanExecutor([BusinessLookupTool(service)], clock=advancing_clock).execute(
            plan,
            tool_context(plan),
        )
    )

    assert result.results[0].status == "denied"
    assert result.results[0].error is not None
    assert result.results[0].error.code == "SCOPE_GRANT_EXPIRED"
    assert service.called is False


def test_bound_plan_cannot_be_rebound_to_another_grant() -> None:
    node = ExecutionNode(
        node_id="lookup",
        tool_name="business_lookup",
        requirement_ids=["record"],
    )
    plan = bound_plan([node])
    binding = plan.scope_binding
    assert binding is not None

    with pytest.raises(ExecutionScopeViolation, match="EXECUTION_PLAN_ALREADY_SCOPE_BOUND"):
        bind_execution_plan(
            plan,
            grant=grant_for_binding(binding, grant_id="grant-other"),
            request_ref=binding.request_ref,
            runtime_ref=binding.runtime_ref,
            route_plan_id=binding.route_plan_id,
            route_plan_revision=binding.route_plan_revision,
            route_plan_hash=binding.route_plan_hash,
        )
