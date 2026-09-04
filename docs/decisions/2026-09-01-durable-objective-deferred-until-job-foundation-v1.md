# Durable Objective Deferred Until Job Foundation V1

- Status: Accepted
- Date: 2026-09-01
- Decision owner: repository owner
- Source review: `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md` (`D-08`)

## Context

The current AgentRun and artifact resolver are request-scoped. They retain
revisioned control state and artifact references for a bounded run, but the
resolver is in-memory and explicitly cannot resume after a process restart. A
cross-session Goal would therefore need durable execution ownership rather than
an extended chat session or a hidden second scheduler.

## Decision

1. The current Skill Runtime does not create, pause, resume, schedule, or recover
   a cross-session Durable Objective.
2. A future Durable Objective must be a separate Durable Job boundary, not a
   longer-lived `AgentRunState`, `ExecutionPlan`, Task Progress record, or model
   memory entry.
3. Before such work begins, the owner must approve a durable store, worker/lease
   ownership, cancellation, expiry, idempotency, crash recovery, reconciliation,
   notification, retention, and operational observability design.
4. Every resumed action must acquire a new, current authorization and ScopeGrant.
   Persisted identity, an old plan, a previous approval, or a cached Skill choice
   cannot authorize resumed execution.
5. Durable Job work remains after E1/E2 effect controls and is not authorized by
   this ADR to add a scheduler, checkpoint store, background worker, or API.

## Consequences

- The existing five-layer runtime remains request-bounded and no false restart or
  cross-session recovery guarantee is made.
- Task Progress remains a read-only view of a bounded run rather than a durable
  work queue.
- A future implementation must attach to the existing control plane and reuse the
  controlled ExecutionPlan/PlanExecutor boundary; it cannot create a parallel
  Tool executor or grant-refresh bypass.

## Verification

- Current documentation and contracts must not claim cross-process AgentRun or
  ArtifactResolver recovery.
- A future Durable Job proposal must demonstrate crash/lease recovery, duplicate
  prevention, explicit cancellation, reauthorization before every resume, and a
  disabled rollback path before it can receive traffic.

## References

- `apps/api/app/application/artifact_resolver.py`
- `apps/api/app/domain/agent_run/state_v2.py`
- `docs/decisions/2026-09-01-agent-run-task-progress-projection-v1.md`
- `docs/decisions/2026-09-01-business-todo-deferred-e1-capability-v1.md`
