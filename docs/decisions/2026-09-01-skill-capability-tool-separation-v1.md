# Skill, Capability, and Tool Separation V1

- Status: Accepted
- Date: 2026-09-01
- Decision owner: repository owner
- Source review: `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md` (`D-02`)

## Context

The enterprise Skill Runtime needs future extensibility without creating a new
authorization system or an alternate execution path. Existing project contracts
already distinguish product authorization, Execution capabilities, controlled
tool adapters, `ExecutionPlan`, and `PlanExecutor`.

Using the word “Skill” for permissions, executable code, or a DAG would blur
those boundaries and allow a model-facing instruction artifact to become an
unreviewed authority.

## Decision

1. A **Skill** is a versioned, declarative description of an allowed capability
   use or composition. It carries no credential, connection, database access,
   execution function, authorization grant, or independent retry/scheduling
   loop.
2. A **Capability** is an existing controlled authorization/execution fact. It
   remains owned by the control plane and current registries; a Skill can only
   reference it and can never grant, widen, or override it.
3. A **Tool** is the controlled Execution-layer adapter that invokes one
   approved capability under the existing `ExecutionPlan`, `PlanExecutor`, and
   `ScopeGrant` controls. It retains typed input/output and canonical result
   contracts.
4. A Skill may only become executable after server-side validation compiles it
   into the existing `ExecutionPlan`; it must not call a Tool, database, vector
   store, network, Evidence, Analysis, or Delivery directly.
5. The four identifiers remain explicit and non-interchangeable: functional
   permission ID, execution capability ID, source capability ID, and Skill ID.

## Consequences

- The future Skill Catalog is discovery and version metadata, never an
  authorization truth source.
- Existing `AgentToolV2` and `ToolResultEnvelopeV2` remain the execution/result
  boundary; a Skill does not introduce a second Tool protocol.
- `.agents/skills/*/SKILL.md` remains a development/incubation asset, not a
  production runtime plugin format.
- Concrete Skill manifest fields, model-selection authority, first-release scope,
  plan compilation, progress UI, effects, and rollout remain subject to the
  outstanding decisions in the source review.

## Verification

- Future contracts and tests reject a Skill that carries credentials, code,
  direct executor access, authorization fields, or arbitrary tool parameters.
- Future runtime wiring proves every executable Skill reaches a typed
  `ExecutionPlan` and the existing `PlanExecutor`.
- Authorization checks prove a Skill cannot turn a denied capability or resource
  scope into an allowed one.

## References

- `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md`
- `docs/decisions/2026-09-01-dsh-structure-adaptation-boundary-v1.md`
- `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`
- `docs/api/agent_run_state_v2.md`
- `apps/api/app/domain/agent_run/execution_plan.py`
- `apps/api/app/application/agent_tools.py`
