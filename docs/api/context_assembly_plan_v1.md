# ContextAssemblyPlan v1

## Purpose

`ContextAssemblyPlan v1` is the deterministic contract used to fit atomic
context blocks into a declared token budget. It is intentionally independent
from FastAPI, SSE, model providers, vector stores, and concrete orchestration
frameworks so it can later become a LangGraph node input/output without a
contract rewrite.

The contract is used at two separate boundaries:

- `routing_memory`: Query Routing selects complete user/assistant history
  rounds. It never reads Evidence.
- `analysis_evidence`: Analysis prompt preparation selects complete Evidence
  items. It never reads conversation storage or invokes retrieval.

## Atomicity rule

Every candidate is an `AtomicContextBlockV1`. The assembler may keep or drop a
block, but it must never slice it. Callers define the semantic boundary:

- one history block is a complete user/assistant round;
- one evidence block is one complete `EvidenceItem`, including its source
  binding.

This prevents half conversations, broken table rows, and citation text that no
longer matches the selected Evidence pack.

## Schema

`ContextAssemblyPlanV1` contains:

- `schema_version = context_assembly_plan.v1`
- `stage`: `routing_memory` or `analysis_evidence`
- declared budget and required/optional token counts
- selected and dropped block IDs, counts, and token estimates
- `overflow`: required blocks alone exceed the declared budget
- bounded `reason_codes`

Raw query text, history content, Evidence text, credentials, and policy details
are forbidden in the plan.

## Deterministic selection

1. Required blocks are always retained.
2. Optional blocks are ordered by descending priority, then ascending ordinal,
   then stable block ID.
3. An optional block is retained only when the complete block fits.
4. Selected blocks are returned to the caller in original ordinal order.
5. Required overflow is explicit; there is no silent truncation or hidden
   fallback.

## Rollback

The runtime integration is guarded by `FF_V2_CONTEXT_BUDGET_ASSEMBLY`.
Disabling it restores the previous memory and Evidence prompt assembly paths.
The existing `FF_V2_CONTEXT_BUDGET_COMPILER` remains observation-only and is
not reused as the cutover switch.
