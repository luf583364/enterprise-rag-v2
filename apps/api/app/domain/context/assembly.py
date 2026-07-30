"""Deterministic, framework-neutral assembly of atomic context blocks."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CONTEXT_ASSEMBLY_SCHEMA_VERSION = "context_assembly_plan.v1"
ContextAssemblyStage = Literal["routing_memory", "analysis_evidence"]


class AtomicContextBlockV1(BaseModel):
    """Safe block descriptor; raw context content deliberately stays outside."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    block_id: str = Field(min_length=1)
    token_count: int = Field(ge=0)
    priority: int = 0
    ordinal: int = Field(ge=0)
    required: bool = False


class ContextAssemblyPlanV1(BaseModel):
    """Auditable keep/drop decision for one layer-owned context collection."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal["context_assembly_plan.v1"] = CONTEXT_ASSEMBLY_SCHEMA_VERSION
    stage: ContextAssemblyStage
    budget_tokens: int = Field(ge=0)
    candidate_tokens: int = Field(ge=0)
    required_tokens: int = Field(ge=0)
    selected_tokens: int = Field(ge=0)
    dropped_tokens: int = Field(ge=0)
    selected_block_ids: tuple[str, ...] = ()
    dropped_block_ids: tuple[str, ...] = ()
    selected_count: int = Field(ge=0)
    dropped_count: int = Field(ge=0)
    overflow: bool = False
    reason_codes: tuple[str, ...] = ()


def assemble_atomic_context(
    *,
    stage: ContextAssemblyStage,
    budget_tokens: int,
    blocks: list[AtomicContextBlockV1],
) -> ContextAssemblyPlanV1:
    """Select complete blocks under budget with stable, reviewable ordering."""

    normalized_budget = max(int(budget_tokens), 0)
    block_ids = [block.block_id for block in blocks]
    if len(set(block_ids)) != len(block_ids):
        raise ValueError("context block ids must be unique")
    required = [block for block in blocks if block.required]
    optional = sorted(
        (block for block in blocks if not block.required),
        key=lambda block: (-block.priority, block.ordinal, block.block_id),
    )
    selected_ids = {block.block_id for block in required}
    selected_tokens = sum(block.token_count for block in required)
    for block in optional:
        if selected_tokens + block.token_count <= normalized_budget:
            selected_ids.add(block.block_id)
            selected_tokens += block.token_count

    ordered = sorted(blocks, key=lambda block: (block.ordinal, block.block_id))
    selected = [block for block in ordered if block.block_id in selected_ids]
    dropped = [block for block in ordered if block.block_id not in selected_ids]
    candidate_tokens = sum(block.token_count for block in ordered)
    required_tokens = sum(block.token_count for block in required)
    overflow = required_tokens > normalized_budget
    reasons = ["ATOMIC_CONTEXT_ASSEMBLY"]
    if dropped:
        reasons.append("OPTIONAL_BLOCKS_DROPPED")
    if overflow:
        reasons.append("REQUIRED_BLOCKS_OVERFLOW")

    return ContextAssemblyPlanV1(
        stage=stage,
        budget_tokens=normalized_budget,
        candidate_tokens=candidate_tokens,
        required_tokens=required_tokens,
        selected_tokens=selected_tokens,
        dropped_tokens=max(candidate_tokens - selected_tokens, 0),
        selected_block_ids=tuple(block.block_id for block in selected),
        dropped_block_ids=tuple(block.block_id for block in dropped),
        selected_count=len(selected),
        dropped_count=len(dropped),
        overflow=overflow,
        reason_codes=tuple(reasons),
    )
