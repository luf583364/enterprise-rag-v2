# ADR: Fixed E0 Skill cockpit validation V1

- Status: Accepted for local validation only
- Date: 2026-09-03
- Decision owner: Human owner

## Context

P1/P2/P3 had a sealed, tested fixed E0 read-only path, but no user-visible
way to validate it through the existing intelligent-chat cockpit. Creating a
new page, SSE protocol, agent loop or execution scheduler would duplicate
runtime responsibility and obscure whether the governed plan was actually
used.

## Decision

Expose only `knowledge.answer-policy@1.0.0` through the existing chat path,
guarded by `FF_V2_SKILL_FIXED_E0_CHAT_PRIMARY_V1` (safe default: `false`). The
composition root may construct the adapter only after all existing governed
dependencies are enabled. The adapter accepts an already server-built
QueryEnvelope, shared ContextPacket, RoutePlan, ScopeGrant, authorized
resource decision and Routing Analysis authority.

The adapter is eligible only for one executable `knowledge.question_answer`
goal and exactly one selected source binding / knowledge base that equals the
grant scope. It emits the fixed P2 compilation request, then delegates to the
existing P3 `CurrentOrchestrationRuntime -> PlanExecutor` path. Evidence,
Analysis and Delivery remain mandatory. The existing AnswerView, citation
event and trace UI are reused; a route display marker identifies this fixed E0
path but is not a policy input.

## Consequences

- The cockpit can validate a real, fixed E0 path without a second tool route,
  plan graph, retry loop or SSE event.
- Invalid lineage, scope, source multiplicity, catalog pin and compile inputs
  fail before a Tool call. A failure after entering the governed run is
  terminal and cannot fall back to legacy tools.
- Disabling the new flag restores the previous document-chat path without
  changing its SSE contract.
- This is not generic Skill routing. It does not support model-selected skills,
  multiple skills, multiple resources, PlanAmendment, dynamic planning, write
  effects, approvals, checkpoints, LangGraph or DSH runtime.

## Verification and rollback

Verification covers the real `CurrentOrchestrationRuntime -> PlanExecutor`
composition, chat SSE projection, citation display, terminal failure with no
legacy fallback, configuration synchronization, and flag-off compatibility.
Restart the API after changing the flag. Roll back by setting
`FF_V2_SKILL_FIXED_E0_CHAT_PRIMARY_V1=false` and restarting; no data migration
or persisted feature state is involved.

## References

- `docs/api/enterprise_skill_runtime_v1.md`
- `docs/architecture/system_operating_guide.md`
- `apps/api/app/application/fixed_e0_chat_primary.py`
- `apps/api/app/application/fixed_e0_primary_runtime.py`
