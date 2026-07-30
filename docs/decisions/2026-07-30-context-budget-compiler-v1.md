# ADR: Context Budget Compiler v1

- **Date:** 2026-07-30
- **Status:** Accepted
- **Decision owner:** Human owner
- **Capability:** `context_budget_compiler_v1`
- **Contract:** [`ContextBudgetPlan v1`](../api/context_budget_plan_v1.md)

## Context

The current answer chain has strong evidence and delivery controls, but context
capacity is implicit across independent settings:

- query-type output limits;
- model context limit and safety margin;
- short-term-memory selection;
- retrieval/evidence context limits.

This makes it difficult to explain where the context window is consumed and
creates migration risk for a future LangGraph orchestration. Directly changing
memory selection or retrieval now would combine measurement, policy, and
cutover in one risky change.

## Decision

Introduce a versioned, deterministic `ContextBudgetPlanV1` owned by Query
Routing and deploy it first as a Shadow-only compiler.

The compiler:

1. resolves existing output, context, memory, and evidence limits;
2. estimates query tokens;
3. observes the memory tokens/turn counts selected by the current path;
4. calculates the remaining evidence budget;
5. emits only numeric, answer-safe telemetry to QueryLog and a trace span.

The compiler does not change the live request. Existing retrieval, memory
selection, prompt construction, model generation, citations, delivery, and
frontend behavior remain authoritative.

## Boundary

```text
existing request path
    |
    +-- Query Routing classification
            |
            +-- [flag on] ContextBudgetPlanV1 -> safe Trace / QueryLog
            |
            +-- existing RoutePlan and execution (unchanged)
```

The pure domain compiler has no IO. The application adapter handles the
enabled/disabled boundary. The chat service projects safe values into
observability. No downstream layer imports a concrete implementation.

This is intentionally compatible with a future LangGraph node: the graph will
exchange the typed artifact rather than invoke hidden globals or duplicate the
budget policy.

## Alternatives rejected

### Immediately trim memory and retrieval

Rejected for this phase because it would make answer changes inseparable from
measurement and would complicate rollback.

### Add budget values only to prompt-building code

Rejected because prompt construction is too late to be the cross-layer source
of truth and would couple Query Routing policy to Analysis/Delivery details.

### Store raw query or evidence text in the budget artifact

Rejected because the budget requires only counts. Raw content would increase
privacy risk and duplicate evidence and session stores.

### Implement the compiler as a LangGraph-specific node now

Rejected because the repository has not yet approved the orchestration
migration. The contract must remain framework-neutral.

## Runtime and rollout

- Flag: `FF_V2_CONTEXT_BUDGET_COMPILER`
- Safe default: `false`
- Local activation: set the flag to `true` in the runtime `.env`, then restart
  the API.
- Prerequisites: existing query-policy, generation, context, working-memory,
  QueryLog, and trace configuration.
- Rollback: set the flag to `false` and restart the API.
- Failure behavior: the Shadow compiler may record an error span but must not
  interrupt the request.

No flag may bypass RBAC, source binding, evidence verification, or any other
control-plane requirement.

## Observability

When enabled:

- QueryLog schema v4 records version, resolved budgets, estimates, overflow,
  and reason codes;
- trace contains a `context.budget.shadow` span with the same safe numeric
  projection;
- raw query, memory, evidence, and prompt content are excluded.

When disabled, the span is absent and new QueryLog fields use default values.

## Consequences

### Positive

- Context-window use becomes measurable before behavioral cutover.
- A single versioned artifact can later connect Query Routing to Execution and
  Evidence.
- The artifact is deterministic, immutable, independently testable, and
  framework-neutral.
- Rollback is immediate and preserves the current answer path.

### Costs and limitations

- `heuristic_v1` is an estimate, not a provider tokenizer.
- v1 reports the existing memory selection rather than improving it.
- evidence budget is observational and is not yet enforced.
- no frontend panel is added in this phase; validation uses Trace and QueryLog.

## Acceptance criteria

1. Default-off and explicit enabled/disabled behavior are tested.
2. The contract is immutable, deterministic, and contains no raw text.
3. Enabled mode records QueryLog and trace telemetry.
4. Disabled mode emits nothing and preserves defaults.
5. Compiler/configuration failure cannot interrupt chat.
6. Generation-budget behavior remains covered by existing tests.
7. Configuration names stay synchronized across code and repository mirrors.
