# AgentRun Task Progress Projection V1

- Status: Accepted
- Date: 2026-09-01
- Decision owner: repository owner
- Source review: `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md` (`D-06`)

## Context

Enterprise users need a safe indication of work in progress, but a mutable Todo
store or a second scheduler would duplicate execution truth and create an
authorization/audit bypass. The repository already has bounded execution facts:
`AgentRunState`, `ExecutionPlan`, and typed `ExecutionResultBatch` artifacts.

## Decision

1. User-visible task progress is a read-only `AgentRun` orchestration projection.
   Its only execution facts are the current `AgentRunState`, the exact bound
   `ExecutionPlan`, and the corresponding `ExecutionResultBatch` artifacts.
2. `AgentRunState` owns lifecycle, next action, cancellation, revision, and safe
   error state. `ExecutionPlan` owns planned Execution capability nodes and their
   dependencies. Result batches own terminal execution facts and budget usage.
3. A progress projection must not mutate any of those artifacts, trigger a Tool,
   create a plan node, retry a call, request broader scope, or advance the
   five-layer runtime. It is not a sixth runtime layer or an execution command.
4. The user-facing projection may expose only safe labels, coarse status, bounded
   timestamps, and approved progress summaries. It must not expose Tool inputs,
   SQL, raw rows, credentials, internal policy details, ScopeGrant contents, or
   unrestricted error payloads.
5. Conflicting, incomplete, or inaccessible artifacts fail closed to an explicit
   safe degraded status; the client must not infer completion or fabricate state.
6. A personal/business Todo remains a separate future E1 write capability. Durable
   checkpointing and cross-session recovery remain deferred; this decision creates
   neither a task database nor an AgentRun persistence guarantee.

## Consequences

- Todo-style UI can be added later without introducing a second Agent loop, DAG,
  retry controller, scheduler, or authorization authority.
- Any future API, SSE, persistence, or UI work remains separately gated and must
  preserve the existing five-layer and control-plane contracts.
- Progress cannot be used as approval, authorization, or a request to resume an
  expired ScopeGrant.

## Verification

- Contract tests must prove that source artifacts are not mutable through the
  projection and that no progress operation invokes a Tool or PlanExecutor.
- Projection tests must cover plan/result/state disagreement, missing artifacts,
  cancellation, timeout, bounded Delta, and safe error redaction.
- Future transport changes must satisfy the repository SSE contract-update rule;
  this ADR does not add an endpoint or event.

## References

- `apps/api/app/domain/agent_run/state_v2.py`
- `apps/api/app/domain/agent_run/state_v3.py`
- `apps/api/app/domain/agent_run/execution_plan.py`
- `apps/api/app/domain/agent_run/execution_result.py`
- `docs/decisions/2026-09-01-skill-execution-plan-entry-v1.md`
