# Context Quality Cutover v1

## Purpose

`ContextQualityComparisonV1`, `ContextQualityGateDecisionV1`, and
`ContextRolloutDecisionV1` close the third and final context-budget rollout
step. They compare Legacy and budget-v1 behavior, require an explicit human
quality gate, and choose the authoritative assembler for each request.

The contracts are framework-neutral. They contain only metrics, counts,
fingerprints, IDs, rollout decisions, and reason codes. Raw queries, history,
Evidence, prompts, answers, credentials, and authorization details are
forbidden.

## Paired quality comparison

Each comparison binds a Legacy side and a budget-v1 side to the same
`query_fingerprint`, `scope_fingerprint`, and release. The four mandatory
measurements are:

- Evidence recall;
- answer completeness;
- citation correctness;
- latency.

The two request IDs may be identical for a same-request Shadow run or different
for an auditable paired replay. A comparison is not valid if either side ran
under a broader actor, tenant, workspace, knowledge-base, source, row, or field
scope.

## Gate decision

The deterministic evaluator checks:

- minimum paired sample count;
- absolute budget-v1 recall, completeness, and citation correctness;
- permitted regression relative to Legacy;
- p95 latency delta.

Passing metrics are necessary but insufficient. `passed=true` additionally
requires `owner_approved=true`. Models and automated agents cannot set or infer
human approval.

## Rollout

The runtime modes are:

- `shadow`: Legacy is always authoritative; budget-v1 is observed.
- `canary`: a passed, owner-approved quality gate is required. A stable SHA-256
  bucket over the governed subject selects budget-v1 traffic.
- `primary`: a passed quality gate and a separate explicit Primary approval are
  required.

The bucket range is `0..9999`. The subject text is never retained in the
decision or Trace.

Any disabled prerequisite, missing gate, unapproved Primary state, invalid
configuration, or budget-v1 assembly failure selects Legacy and records a
bounded reason code.

## Trace projection

QueryLog and the safe `context.quality.cutover` span expose:

- requested mode, stable bucket, selected assembler, gate status, and reasons;
- Query, Memory, Evidence, and Output allocation and actual use;
- dropped Memory/Evidence block counts and drop reason codes;
- whether a runtime fallback selected Legacy.

No SSE or persisted-message contract changes.

## Configuration and rollback

- Capability switch: `FF_V2_CONTEXT_QUALITY_CUTOVER`
- Mode: `CONTEXT_BUDGET_ROLLOUT_MODE=shadow|canary|primary`
- Canary share: `CONTEXT_BUDGET_CANARY_BASIS_POINTS=0..10000`
- Gate identity/status: `CONTEXT_QUALITY_GATE_ID`,
  `CONTEXT_QUALITY_GATE_PASSED`, `CONTEXT_QUALITY_GATE_OWNER_APPROVED`
- Primary approval: `CONTEXT_BUDGET_PRIMARY_APPROVED`

The switch defaults off and the mode defaults to Shadow. Disabling the switch,
failing a gate, or revoking approval restores Legacy without changing
authorization, retrieval, Evidence verification, citations, SSE, or delivery.
Configuration changes require an API restart.
