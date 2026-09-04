# P3 prerequisite gate report — 2026-09-02

- Scope: Resolver Shadow and P3.5 entry prerequisites
- Runtime status: internal, default-off, no chat/API/SSE cutover
- P3.5 status: not entered; no `PlanAmendment` implementation

## 1. Resolver Shadow decision reconciliation

The 2026-09-01 blanket wording "the first version does not use Shadow" is
partially superseded by the owner's 2026-09-02 decision. The fixed-version
Primary still does not consume Shadow output. The approved
`SkillResolverShadowV1` is a passive observer of an already-produced safe
candidate and deterministic server validation only. It cannot route, compile,
execute, retry, retrieve, or change a five-layer outcome.

Upgrade-comparison Shadow for alternate models, prompts, providers, Skill
versions, retrieval, or Tool execution remains deferred.

## 2. Real P3 path evidence

`test_fixed_e0_primary_reaches_delivery_ready_through_real_plan_executor`
constructs `CurrentOrchestrationRuntime` with the existing `PlanExecutor` and a
registered E0 read-only tool. The execution reaches `delivery_ready` with one
tool invocation. The sealed replay projection verifies:

- exact `ExecutionPlan` revision and content hash;
- exact compile request hash, Catalog release, Skill ID/version/digest and no
  `latest` resolution;
- exact ScopeGrant and runtime lineage references;
- plan call budget and observed one-call usage;
- invocation idempotency fingerprint and policy proof;
- result document lineage and release provenance;
- Evidence limited/sufficient lifecycle facts, verified Analysis, Delivery,
  and exact Evidence-owned citation identity.

Negative tests reject unauthorized knowledge-base scope and stale plan revision
with zero Tool calls. A document-filter test proves that a tool result outside
an explicit document subset is normalized to `DOCUMENT_SCOPE_MISMATCH` with no
payload rather than broadening scope.

## 3. Resolver Shadow contract and audit

`SkillResolverShadowRecordV1` is immutable, `extra=forbid`, versioned and
hash-sealed. It binds request, authorized snapshot, candidate hash, validation
contract, deterministic decision, safe Skill references, safe stable reason
codes and observation time. It excludes candidate payloads, raw evidence,
prompts, model reasoning, SQL, credentials, Tool parameters, and policy data.

The observer reuses `validate_skill_selection_candidate`; it has no model or
execution dependency. Audit-sink failure is contained and cannot affect the
caller. The feature flag controls a real construction boundary.

## 4. Systemic Bad Case evidence audit

Sources were inspected read-only; customer query text was not copied into this
report.

| Source | Observed records | Required three-stage proof |
|---|---:|---|
| `data/app.db` bad-case table | 18 total; 0 reviewed/governed links | absent |
| `logs/query_log/queries.jsonl` | 687 log rows; 0 plan/parent-plan references | absent |
| smoke query log | 9 rows; 0 plan references | absent |
| frozen execution/evidence set | 16 cases | no strict-subset/new-node counterfactual fields |
| frozen regression set | 41 cases | no strict-subset/new-node counterfactual fields |

The database records are all pending: 11 are labeled
`evidence_answer_conflict`, 7 `governed_route_terminal_failure`; target-layer
coverage is 6 routing, 1 execution and 11 blank. None records
`parent_plan_ref/hash`, `unresolved_requirement_refs`, `proposed_node_specs`, a
strict-subset delta result, or an authorized-new-node counterfactual.

Therefore **zero real systemic Bad Cases are confirmed** for the complete
causal sequence:

```text
fixed plan fails
  -> strict-subset Delta remains insufficient
  -> only an additional authorized E0 read-only node resolves the requirement
```

This is an evidence gap, not a negative claim about whether such cases exist.
Synthetic fixtures must not be counted as real Bad Cases. The P3.5 evidence
entry gate remains red until reviewed records capture all three stages with
scope, plan, result, Evidence decision and human-confirmation lineage.

## 5. Gate interpretation

P3's internal technical implementation passes its code, contract, governance,
rollback and affected-regression gates. It is not a production cutover. The
specific evidence gate for proposing/implementing dynamic P3.5 behavior is not
satisfied by focused or full test success.

No chat main-chain integration, database mutation, SSE event, general dynamic
loop, write effect, LangGraph/DSH runtime, persistent checkpoint, or
`PlanAmendment` was added in this work.

## 6. Reproducible verification

- Focused Skill/Execution/Evidence/Citation suite: 128 passed.
- Configuration synchronization gate: 5 passed.
- Complete backend suite: 3,601 tests collected, exit code 0.
- Complete repository evaluation suite: 117 passed, 31 skipped.
- Query Routing read-only pilot gate: PASS for all checks.
- Ruff on the changed runtime/test/gate files: PASS.

The first complete-backend run exposed seven attachment-contract fixture
mismatches. Existing required manifest/chunker lineage and deterministic
execution binding fields were added to those fixtures; the seven cases passed
in isolation and the complete backend rerun was green. The repository-level
evaluation harness was also corrected to treat
`FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE` as its declared enum rather than a
Boolean. Neither correction changes runtime authorization semantics.

## 7. Rollback

Set these switches to `false` and restart API:

- `FF_V2_SKILL_RESOLVER_SHADOW_V1`
- `FF_V2_SKILL_FIXED_E0_COMPILATION_V1`
- `FF_V2_SKILL_FIXED_E0_PRIMARY_V1`
- `FF_V2_TASK_PROGRESS_VIEW_V1`

Safe examples already default to `false`. Rollback does not alter stored data,
existing chat/SSE behavior, or mandatory governance controls.
