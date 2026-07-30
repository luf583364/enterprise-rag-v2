# ADR: Context Assembly v1

- Status: accepted for local verification
- Date: 2026-07-30
- Owners: Query Routing, Analysis
- Contract: `docs/api/context_assembly_plan_v1.md`
- Rollout switch: `FF_V2_CONTEXT_BUDGET_ASSEMBLY`

## Context

The runtime already had independent limits for working memory, retrieval
context, model input, and model output. Those limits prevented some individual
overflows, but they did not define one deterministic rule for selecting the
actual semantic units sent across the Query Routing and Analysis boundaries.

That gap created three risks:

1. a history window could retain half of a user/assistant round;
2. Evidence text could be truncated away from its provenance and citation;
3. a later LangGraph migration would have to reverse-engineer hidden prompt
   assembly behavior from application services.

The existing `ContextBudgetPlanV1` remains a Shadow observation contract. It
describes the available budget but deliberately does not change selection.

## Decision

Introduce `ContextAssemblyPlanV1`, a framework-neutral and immutable decision
contract for selecting complete context blocks.

The same schema is instantiated independently at two layer-owned stages:

- `routing_memory`: Query Routing selects complete history rounds.
- `analysis_evidence`: Analysis prompt preparation selects complete
  `EvidenceItem` objects.

This is not one mutable cross-layer context object. Each stage receives its own
candidate blocks and emits its own auditable plan. Raw text stays with the
owning layer and is never stored in the plan.

## Selection semantics

1. Required blocks are retained even when they exceed the budget.
2. Optional blocks are ranked by priority, ordinal, and stable block ID.
3. A block is either retained whole or dropped whole.
4. Selected blocks are restored to original ordinal order before use.
5. Duplicate block IDs are rejected.
6. Required overflow and optional drops are explicit reason codes.

The caller owns block meaning. In v1:

- one memory block is one complete user/assistant round;
- one Evidence block is one complete `EvidenceItem`.

Table rows, Evidence provenance, and citation boundaries must never be split by
this assembler.

## Runtime integration

When `FF_V2_CONTEXT_BUDGET_ASSEMBLY=true`:

1. Query Routing first performs its existing relevance selection, then applies
   the memory assembly plan using `working_memory.max_memory_tokens`.
2. Retrieval continues to return the normal governed `EvidencePack`.
3. Analysis computes the remaining Evidence budget from the model context
   limit, output reserve, safety margin, mandatory prompt, and configured
   query policy.
4. Analysis applies the Evidence assembly plan before prompt construction.
5. Only selected Evidence items are passed to the generator and citation path.

The plan is an internal diagnostic value. It is excluded from `AnswerResult`
serialization and does not change the frozen SSE or frontend contracts.

## Failure and rollback

- The flag defaults to `false`.
- Enabled construction fails fast when generation, context, or query-policy
  configuration is absent.
- Invalid or duplicate block definitions fail explicitly; there is no silent
  truncation.
- Setting the flag to `false` restores the previous working-memory and
  Evidence prompt paths without changing logs, SSE events, or frontend DTOs.
- Authorization, source binding, Evidence verification, and citation rules are
  unchanged and cannot be bypassed by this flag.

## Configuration

The repository-safe defaults are:

- `.env.example`: `FF_V2_CONTEXT_BUDGET_ASSEMBLY=false`
- `application.example.yaml`: `context_budget_assembly: false`

The real local `.env` remains the runtime source of truth. Enabling or disabling
the switch requires an API restart.

## LangGraph migration

`AtomicContextBlockV1 -> ContextAssemblyPlanV1` is a pure deterministic
transition with no FastAPI, database, model-provider, or vector-store
dependency. During migration it can become a LangGraph node without changing
the contract:

- node input: stage, budget, safe block descriptors;
- node output: immutable selection plan;
- state reducer: layer-owned code maps selected IDs back to raw objects;
- trace: safe numeric fields and reason codes only.

The graph must keep separate routing-memory and analysis-evidence nodes. It
must not introduce a shared mutable prompt state or let Analysis read session
storage.

## Acceptance

The capability is accepted for local verification when tests prove:

- deterministic selection and stable output order;
- whole-round and whole-Evidence atomicity;
- required overflow and duplicate-ID behavior;
- disabled-path compatibility;
- enabled-path configuration and selection;
- no raw content in the plan;
- no serialized `AnswerResult` or SSE contract change;
- synchronized safe configuration defaults.
