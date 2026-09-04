# Governed Effect Foundation V1 Contract

Status: P4-A1 contract implemented but runtime-inert. This document does not
declare E1/E2 production availability.

## Purpose

This contract defines the minimum immutable artifacts needed to decide whether
one already-planned business Effect could be admitted in a future P4 runtime.
It is owned by the Execution layer. It is not an HTTP API, Tool definition,
provider command, database schema or authorization source.

## Artifact Graph

```text
EffectOperationRef + EffectTargetBindingV1
                    |
RequestRef + PlanRef + ScopeGrantRef + RuntimeLineageRefV1
                    |
                    v
          GovernedEffectIntentV1
                    |
          EffectApprovalRequestV1  (E2 required)
                    |
          EffectApprovalReceiptV1  (one-shot)
                    |
     validate_governed_effect_admission(...)
               |               |
            denied          admitted
          stable code     admission fingerprint
                               |
                    future PlanExecutor dispatch
                    (not implemented in P4-A1)
                               |
                    DurableEffectRecordV1
                    (contract only in P4-A1)
```

## Contracts

All models inherit the repository `ContractModel`: `extra=forbid`, frozen and
immutable. All timestamps are timezone-aware. All refs are exact revisions and
SHA-256 hashes; `latest` is forbidden.

### EffectOperationRefV1

- `operation_id`
- `operation_version`
- `operation_manifest_ref` (`effect-operation-manifest.v1`)

It identifies one server-published operation. It cannot carry a Tool name,
callable, SQL, URL, credential, filesystem path, provider payload or retry
policy.

### EffectTargetBindingV1

- `target_kind`: `user_owned | shared | external`
- `target_ref`: logical resource identifier
- `target_version`
- `owner_actor_id`: required only for `user_owned`
- `target_snapshot_hash`
- `safe_target_summary`

For create-like operations, `target_ref` is a server-reserved logical resource
ID and `target_snapshot_hash` seals the expected absence/precondition snapshot.
It is not a physical endpoint.

### GovernedEffectIntentV1

- `effect_intent_id`, `revision`, `schema_version`, `content_hash`
- `request_ref`, `plan_ref`, `scope_grant_ref`, `runtime_lineage_ref`
- optional exact `requested_by_skill_ref`
- `execution_node_id`
- `effect_class`: E1 or E2 only
- `operation_ref`, `target_binding`
- `parameter_hash`, `safe_effect_summary`
- `idempotency_key`
- `requested_at`, `expires_at`

Invariants:

- request/trace identity comes from `RequestRef`;
- intent time is inside ScopeGrant validity;
- runtime policy version equals the policy frozen in the approval chain;
- E1 is only `user_owned`, and owner equals `request_ref.actor_id`;
- E2 is only `shared` or `external`;
- the Skill ref, if present, is an exact `enterprise-skill-manifest.v1` ref;
- content hash seals the complete payload.

### EffectApprovalRequestV1

The request binds one exact intent ref and copies its authority closure so an
approval UI cannot silently substitute another plan, scope, target, parameters
or idempotency key. It also binds an exact `effect-approval-policy.v1` ref,
approver mode, creation and expiry.

### EffectApprovalReceiptV1

The receipt binds the exact approval request and Effect intent, decision
`approved`, approver actor, approval timestamp, expiry, policy ref and
`one_shot=true`. A receipt is not a ScopeGrant and cannot widen authority.

### DurableEffectRecordV1

The record is a sealed description of one effect lifecycle observation:

- `prepared`
- `dispatching`
- `succeeded`
- `failed`
- `outcome_unknown`
- `compensation_required`
- `compensated`
- `reconciliation_required`

P4-A1 defines the DTO only. Atomic transitions, unique constraints, Outbox,
Inbox, compensation and reconciliation are P4-A2/P4-A3 work.

The P4-A2 persistence contract is now proposed in
`docs/api/governed_effect_persistence_v1_proposal.md`. It remains unimplemented
and does not change this P4-A1 runtime-inert status.

### EffectAdmissionDecisionV1

The pure validator returns `admitted` or `denied`, a stable `reason_code`, the
exact Effect intent ref and, only when admitted, a deterministic
`admission_fingerprint`. Denial never invokes a Tool.

## Stable Reason Codes

| Code | Meaning |
|---|---|
| `EFFECT_ADMITTED` | All P4-A1 checks passed; this is not permission to bypass PlanExecutor |
| `EFFECT_CLASS_PROHIBITED` | Effect class is outside E1/E2, including E3 |
| `EFFECT_CONTRACT_INVALID` | Candidate cannot satisfy the strict V1 contract |
| `EFFECT_VERSION_NOT_EXACT` | A version is `latest` or an expected schema is not exact |
| `EFFECT_REQUEST_MISMATCH` | Current request does not match the sealed intent |
| `EFFECT_PLAN_MISMATCH` | Current ExecutionPlan ref/hash/revision does not match |
| `EFFECT_SCOPE_GRANT_MISMATCH` | Current ScopeGrant does not match |
| `EFFECT_SCOPE_GRANT_EXPIRED` | ScopeGrant is not valid at admission time |
| `EFFECT_INTENT_EXPIRED` | Effect intent is no longer valid at admission time |
| `EFFECT_RUNTIME_LINEAGE_MISMATCH` | Release/profile/capability/policy lineage changed |
| `EFFECT_TARGET_OWNERSHIP_MISMATCH` | E1 target is not owned by the requesting actor |
| `EFFECT_BUDGET_NOT_RESERVED` | Existing PlanExecutor budget has not been reserved |
| `EFFECT_IDEMPOTENCY_CONFLICT` | Same idempotency key is bound to a different intent |
| `EFFECT_APPROVAL_REQUIRED` | E2 has no complete approval chain |
| `EFFECT_APPROVAL_MISMATCH` | Request/receipt does not bind the exact intent closure |
| `EFFECT_APPROVAL_EXPIRED` | Request or receipt expired before admission |
| `EFFECT_APPROVAL_REPLAYED` | One-shot receipt has already been consumed |

## Security Boundary

- Skill, model, Resolver and LangGraph may propose only declarative candidates;
  they cannot construct trusted current refs or dispatch an Effect.
- The server revalidates request, plan, ScopeGrant, runtime lineage, budget,
  idempotency and receipt state immediately before future dispatch.
- Typed approval objects are revalidated from their serialized payloads at the
  admission boundary; an in-process copied object cannot bypass content-hash or
  cross-field validation.
- Approval cannot add a capability, source, entity, row, field, knowledge base,
  document or external target outside the existing authority closure.
- P4-A1 has no network, filesystem, SQL, database or Tool dependency.
- Future outcomes enter Evidence as typed Tool results. Approval artifacts are
  audit/control evidence, not factual answer evidence or citations.

## Deferred

- HTTP/SSE/frontend approval surfaces;
- database persistence and Alembic migration;
- atomic receipt consumption and idempotency uniqueness;
- transactional Outbox/Inbox;
- provider dispatch and ambiguous-timeout recovery;
- compensation/reconciliation implementation;
- audit store and operator UI;
- any E1/E2 Skill manifest or business Todo;
- feature flag and runtime wiring;
- P3.5 PlanAmendment.
