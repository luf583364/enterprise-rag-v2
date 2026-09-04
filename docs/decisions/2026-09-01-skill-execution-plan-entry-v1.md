# Skill ExecutionPlan Entry V1

- Status: Accepted
- Date: 2026-09-01
- Decision owner: repository owner
- Source review: `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md` (`D-05`)

## Context

The repository already has a governed Execution-layer authority:
`ExecutionPlan` represents the bounded capability DAG and `PlanExecutor`
enforces dependencies, authorization, budget, cancellation, timeout, result
contracts, and failure behavior. Allowing a Skill to execute itself would create
an alternate control path and split the execution audit trail.

## Decision

1. Every executable Enterprise Skill must first be compiled into the existing
   `ExecutionPlan`; no Skill has a direct execution entry point.
2. The existing `PlanExecutor` remains the only capability micro-DAG scheduler.
   A Skill cannot own a scheduler, retry loop, delta replan, cancellation model,
   budget counter, or nested Agent loop.
3. The compiler may instantiate only server-published declarative templates and
   may only narrow the already-authorized ScopeGrant and budget. It cannot
   introduce arbitrary Tool names, physical resources, SQL, or provider calls.
4. Every Tool result follows the existing typed result path into Evidence. A
   Skill cannot produce Evidence, Analysis, citations, a final answer, or a
   Delivery view directly.
5. P2 authorizes only a fixed-pin, feature-flagged server compiler. It may use
   one Owner-reviewed mapping from the P1 catalog pin
   `knowledge.answer-policy@1.0.0` to the existing `knowledge_search`
   ExecutionPlan node after current ScopeGrant, source binding, functional
   permission, budget and `PlanValidator` checks. It binds the result through
   the existing `ExecutionScopeBinding` seam.
6. P2 does not authorize a model provider, Candidate, Resolver, Shadow path,
   public compile API, chat/SSE/frontend wiring, Tool invocation, or production
   user traffic. `PlanExecutor` may consume a P2-produced plan only after the
   separate P3 Owner gate.

## Consequences

- Skill extensibility reuses the existing control plane and audit lineage.
- The first compiler batch has an explicit default-off kill switch and can be
  validated in isolation without changing the chat or Tool path.
- Any future new ToolName remains a versioned execution-contract change rather
  than catalog data.

## Verification

- Domain tests prove Skill contracts carry no executable callable, credentials,
  arbitrary Tool name, SQL, or direct data-access field.
- Compiler tests prove the exact fixed pin produces one existing scope-bound
  `ExecutionPlan`, requires the normal PlanValidator and ScopeGrant binding,
  and refuses before Tool access for Catalog, permission, source and expiry
  violations.
- Regression tests prove no Skill contract changes existing chat or capability
  execution when no runtime wiring is enabled.

## References

- `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md`
- `docs/decisions/2026-09-01-skill-capability-tool-separation-v1.md`
- `apps/api/app/domain/agent_run/execution_plan.py`
- `apps/api/app/application/plan_executor.py`
- `apps/api/app/application/agent_tools.py`
