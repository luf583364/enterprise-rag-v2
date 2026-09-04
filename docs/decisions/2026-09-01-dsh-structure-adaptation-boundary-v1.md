# DSH Structure Adaptation Boundary V1

- Status: Accepted
- Date: 2026-09-01
- Decision owner: repository owner
- Source review: `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md` (`D-01`)

## Context

The repository needs a governed way to evolve enterprise Agent capabilities,
including future Skill discovery and task-progress experiences. DeepSeek Harness
(DSH) offers useful architectural patterns, but its current runtime is a
developer-preview ecosystem with its own Agent loop, plugin lifecycle, tool
registry, session model, and security assumptions.

This repository already has an authoritative five-layer runtime:

```text
Query Routing -> Execution -> Evidence -> Analysis -> Delivery
```

It also has one macro orchestrator and one execution micro-DAG authority:
`CurrentFiveLayerRuntime`/`FiveLayerRuntime` and `ExecutionPlan`/`PlanExecutor`.
Replacing or parallelizing those authorities would create an ungoverned second
runtime path.

## Decision

1. `enterprise-rag-v2` may reference DSH architectural patterns, including
   provider/consumer separation, progressive disclosure, typed tool contracts,
   bounded execution, append-only audit facts, and fail-closed approval.
2. `enterprise-rag-v2` will not import, embed, fork, or make a production
   dependency on the DSH runtime, its Agent loop, dynamic plugin lifecycle,
   session storage, model-authored workflow execution, Alpha APIs, or on-disk
   formats.
3. Any future Skill capability must attach to one declared extension point of
   the existing five-layer architecture. It must not add a second Agent loop,
   scheduler, execution DAG, authorization source, or memory/checkpoint path.
4. This decision does not approve a concrete Skill contract, runtime wiring,
   feature flag, database migration, external provider, autonomous write,
   durable objective, or production cutover. Those decisions remain governed by
   `D-02` through `D-12` in the source review.

## Consequences

- The project can borrow durable design ideas without accepting DSH's runtime
  lifecycle or security model as an enterprise control boundary.
- New work must reuse existing `ExecutionPlan`, `PlanExecutor`, `ScopeGrant`,
  evidence verification, and release provenance mechanisms.
- Dynamic loading of `.agents/skills` or third-party Skill packages is not
  authorized by this ADR.
- This ADR is deliberately narrow: it records only the owner-accepted DSH
  dependency boundary, not the full enterprise Skill Runtime design.

## Verification

- Review future Skill-related changes for new DSH package dependencies,
  alternate orchestration loops, alternate execution DAGs, and dynamic plugin
  loading.
- Confirm all future runtime contracts retain the five-layer route and existing
  execution/control-plane ownership.

## References

- `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md`
- `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`
- `docs/decisions/2026-08-20-governed-capability-mainline-v1.md`
- `docs/decisions/2026-08-21-governed-analytics-agent-run-state-v3.md`
- `docs/decisions/2026-08-21-governed-delivery-effects-v3.md`
- <https://github.com/deepseek-ai/deepseek-harness>
- <https://github.com/deepseek-ai/deepseek-harness/blob/master/SAFETY.md>
