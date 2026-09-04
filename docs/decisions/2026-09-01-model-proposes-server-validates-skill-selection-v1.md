# Model-Proposes, Server-Validates Skill Selection V1

- Status: Accepted; passive Resolver Shadow observation implemented 2026-09-02
- Date: 2026-09-01
- Decision owner: repository owner
- Source review: `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md` (`D-03`)

## Context

Natural-language understanding is valuable for choosing a useful enterprise
Skill or combination of Skills. It is not, however, an authorization decision.
Model output can be incomplete, manipulated by retrieved content, stale, or
incompatible with the request-scoped authorization closure.

The project already has deterministic RoutePlan, ScopeGrant, capability,
ExecutionPlan, and PlanExecutor controls. Their authority must survive future
model-assisted Skill selection.

## Decision

1. A model may produce only an untrusted Skill-selection candidate from the
   safe summaries in the request's authorized Skill snapshot.
2. The model cannot select a Skill outside that snapshot and cannot emit Tool
   names, SQL, physical resources, roles, policies, retry loops, concurrency,
   budgets, or an execution command.
3. A server-side deterministic validator is the sole authority that checks the
   candidate's Skill version/digest, supported Goal, typed business inputs,
   functional permissions, execution/source capabilities, ScopeGrant, effect
   class, release compatibility, and the smallest applicable budget.
4. Only a validated selection may be compiled into the existing
   `ExecutionPlan`. E0 read-only work may continue automatically after this
   validation; a failed validation must clarify or refuse without Tool calls.
5. No prompt, retrieved document, attachment, Tool output, approval, or
   downstream provider may turn a denied candidate into an allowed execution.
6. A separately gated passive Resolver Shadow may receive an already-produced
   safe candidate and run this same deterministic validation for observation.
   Its record is not a selection, cannot be compiled or executed, and cannot
   change clarification, routing, execution, Evidence, Analysis, or Delivery.

## Consequences

- The agent remains autonomous within pre-authorized E0 boundaries, while the
  server retains deterministic control over what actually runs.
- The user receives a safe clarification or refusal for missing parameters,
  unavailable capabilities, expired ScopeGrant, or inconsistent versions rather
  than a guessed fallback.
- The concrete candidate/validation contracts now exist. The passive Shadow
  intentionally does not own a model provider or prompt and is not connected
  to chat. An upstream caller may submit only the safe candidate DTO. Primary
  selection and execution remain independently gated.

## Verification

- Contract tests reject candidate fields outside the declared selection schema.
- Authorization tests prove an unavailable/denied Skill cannot be requested,
  selected, or executed through model output.
- Runtime tests prove validation failure produces zero Tool calls and that every
  successful candidate is bound to the exact RoutePlan, ScopeGrant, catalog
  release, Skill version, and digest before plan compilation.
- Shadow tests prove accepted and rejected candidates create safe hash-sealed
  audit records, sink failure cannot affect Primary behavior, and disabling
  `FF_V2_SKILL_RESOLVER_SHADOW_V1` prevents Shadow construction.

## References

- `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md`
- `docs/decisions/2026-09-01-skill-capability-tool-separation-v1.md`
- `docs/api/route_plan_v1.md`
- `docs/api/query_envelope_v1.md`
- `apps/api/app/application/authorized_scope_service.py`
- `apps/api/app/domain/agent_run/execution_plan.py`
- `docs/decisions/2026-09-02-passive-skill-resolver-shadow-v1.md`
