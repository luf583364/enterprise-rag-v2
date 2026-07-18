"""Assemble only compatible, fresh, permission-scoped tool results as evidence."""

from __future__ import annotations

import hashlib
import json

from app.application.agent_tools import ToolResultEnvelope
from app.application.plan_executor import PlanExecutionResult
from app.domain.agent_run.evidence import (
    EvidenceAssemblyContext,
    EvidenceBundle,
    EvidenceBundleItem,
)
from app.domain.agent_run.execution_plan import ExecutionPlan


class EvidenceAssembler:
    """Never turns document excerpts into data facts or fills missing evidence."""

    def assemble(
        self,
        plan: ExecutionPlan,
        execution: PlanExecutionResult,
        context: EvidenceAssemblyContext,
    ) -> EvidenceBundle:
        nodes = {node.node_id: node for node in plan.nodes}
        items: list[EvidenceBundleItem] = []
        accepted_calls: list[str] = []
        for envelope in execution.envelopes:
            node = nodes.get(envelope.node_id)
            if node is None or not _eligible(envelope, context):
                continue
            additions = _items_for(envelope, node.requirement_ids)
            if additions:
                items.extend(additions)
                accepted_calls.append(envelope.tool_call_id)
        covered = {item.requirement_id for item in items}
        return EvidenceBundle(
            plan_id=context.plan_id,
            items=items,
            requirement_coverage={
                requirement_id: "covered" if requirement_id in covered else "missing"
                for requirement_id in plan.required_evidence_ids
            },
            tool_call_ids=list(dict.fromkeys(accepted_calls)),
        )


def _eligible(envelope: ToolResultEnvelope, context: EvidenceAssemblyContext) -> bool:
    return (
        envelope.status == "ok"
        and bool(envelope.source_versions)
        and envelope.data_as_of is not None
        and envelope.permission_scope == context.permission_scope
        and envelope.entity_refs == context.entity_refs
        and envelope.period_start == context.period_start
        and envelope.period_end == context.period_end
        and envelope.payload is not None
    )


def _items_for(
    envelope: ToolResultEnvelope, requirement_ids: list[str]
) -> list[EvidenceBundleItem]:
    if envelope.tool_name in {"descriptive_analytics", "business_lookup"}:
        if envelope.tool_name == "descriptive_analytics" and "result" not in envelope.payload:
            return []
        if envelope.tool_name == "business_lookup" and not {"columns", "rows"} <= set(
            envelope.payload
        ):
            return []
        return [
            _item(envelope, requirement_id, "fact_payload", envelope.payload)
            for requirement_id in requirement_ids
        ]
    if envelope.tool_name == "knowledge_search":
        citations = envelope.payload.get("citations")
        if not isinstance(citations, list):
            return []
        return [
            _item(envelope, requirement_id, "knowledge_excerpt", citation)
            for requirement_id in requirement_ids
            for citation in citations
            if _valid_citation(citation)
        ]
    return []


def _valid_citation(value: object) -> bool:
    return isinstance(value, dict) and bool(value.get("file_id")) and bool(value.get("text"))


def _item(
    envelope: ToolResultEnvelope,
    requirement_id: str,
    item_type: str,
    content: dict,
) -> EvidenceBundleItem:
    serialized = json.dumps(content, ensure_ascii=False, sort_keys=True, default=str)
    return EvidenceBundleItem(
        requirement_id=requirement_id,
        item_type=item_type,  # type: ignore[arg-type]
        tool_call_id=envelope.tool_call_id,
        node_id=envelope.node_id,
        source_versions=envelope.source_versions,
        data_as_of=envelope.data_as_of,
        permission_scope=envelope.permission_scope,
        entity_refs=envelope.entity_refs,
        period_start=envelope.period_start,
        period_end=envelope.period_end,
        content=content,
        content_hash=hashlib.sha256(serialized.encode("utf-8")).hexdigest(),
    )
