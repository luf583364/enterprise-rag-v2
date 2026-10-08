"""Strict sealed-node marker for the existing knowledge-search capability."""

from typing import Literal, Mapping, cast

from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.skill_runtime.knowledge_scope import KnowledgeSkillScopeV1

KNOWLEDGE_MULTI_KB_RETRIEVAL_V1 = "knowledge-multi-kb-retrieval.v1"
RankingStage = Literal["evidence_fusion", "retrieval_finalized"]


def ranking_stage_for_strategy(strategy: str) -> RankingStage:
    if strategy == "per_resource":
        return "evidence_fusion"
    if strategy == "global":
        return "retrieval_finalized"
    raise ValueError("MULTI_KB_RERANK_STRATEGY_INVALID")


def parse_multi_kb_ranking_stage(inputs: Mapping[str, str]) -> RankingStage:
    if set(inputs) != {"knowledge_retrieval_contract", "ranking_stage"}:
        raise ValueError("MULTI_KB_NODE_INPUTS_INVALID")
    if inputs["knowledge_retrieval_contract"] != KNOWLEDGE_MULTI_KB_RETRIEVAL_V1:
        raise ValueError("MULTI_KB_NODE_INPUTS_INVALID")
    stage = inputs["ranking_stage"]
    if stage not in {"evidence_fusion", "retrieval_finalized"}:
        raise ValueError("MULTI_KB_NODE_INPUTS_INVALID")
    return cast(RankingStage, stage)


def require_exact_multi_kb_node_scope(
    node: ExecutionNode, scope: KnowledgeSkillScopeV1
) -> RankingStage:
    """The node's sets must equal, not merely fit inside, its selected scope."""

    stage = parse_multi_kb_ranking_stage(node.inputs)
    if (
        node.tool_name != "knowledge_search"
        or node.capability_id != "knowledge_search"
        or not 2 <= len(scope.sources) <= 3
        or node.source_ids != tuple(sorted({source.source_id for source in scope.sources}))
        or node.knowledge_base_ids != tuple(sorted(source.kb_id for source in scope.sources))
        or node.document_ids
        or node.attachment_refs
        or scope.grant.document_ids
        or scope.grant.attachment_refs
        or any(source.document_ids for source in scope.sources)
    ):
        raise ValueError("MULTI_KB_NODE_SCOPE_MISMATCH")
    return stage
