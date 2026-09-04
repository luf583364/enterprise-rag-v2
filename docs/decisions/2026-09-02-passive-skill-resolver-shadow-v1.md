# Passive Skill Resolver Shadow V1

- Status: Accepted and implemented as an internal, default-off construction seam
- Date: 2026-09-02
- Decision owner: repository owner
- Scope: Resolver observation only; no chat cutover or execution authority

## Context

The original first-version release decision deferred all uses of the word
"Shadow" until a later multi-version upgrade. The owner has now approved one
narrower capability: an independent Resolver Shadow that records an
already-produced model suggestion, deterministic server validation, and safe
rejection reasons without affecting real routing or execution.

This is distinct from an upgrade-comparison Shadow that runs alternate models,
prompts, providers, Skill versions, retrieval paths, or tool calls.

## Decision

1. `SkillResolverShadowV1` is a passive consumer of an existing
   `SkillSelectionCandidateV1`. It does not call a model or construct a
   candidate.
2. It reuses the authoritative pure server validator. It cannot grant access,
   compile an `ExecutionPlan`, call a Tool, submit work to `PlanExecutor`, or
   emit an executable selection.
3. It writes only a frozen, hash-sealed `SkillResolverShadowRecordV1` containing
   request/snapshot/candidate bindings, the validation contract reference,
   the deterministic decision, accepted Skill references when valid, and
   stable safe reason codes when rejected.
4. Candidate payloads, prompts, SQL, credentials, raw rows, retrieved content,
   internal policy details, and model reasoning are not audit fields.
5. Audit-sink failure is contained. The caller's Primary routing and execution
   result are unchanged. Disabling `FF_V2_SKILL_RESOLVER_SHADOW_V1` prevents
   construction and emits no Shadow audit record.
6. The Shadow has no Tool, database, knowledge-base, filesystem, network,
   scheduler, retry, DAG, or cross-layer dependency.

## Conflict resolution

This decision supersedes only the blanket statement that the first version has
no Shadow of any kind. It does not supersede the fixed-version Primary,
immutable Catalog release, owner gate, Canary, rollback, unique
`ExecutionPlan -> PlanValidator -> PlanExecutor` path, or the deferral of
multi-version/upgrade-comparison Shadow.

The implementation is an internal observation seam, not evidence that online
model-assisted selection or production routing is enabled.

## Verification

- Contract rejects extra fields and mutation, and detects hash drift.
- Valid and invalid candidates produce deterministic safe audit records.
- Expiry and binding failures preserve stable reason codes.
- Audit-sink failure never changes caller-visible Primary behavior.
- Flag-off construction returns no Shadow and causes zero audit/tool calls.
- Static boundary tests reject Tool, SQL, knowledge-base, filesystem, network,
  executor, scheduler, retry, and orchestration imports.

## Rollback

Set `FF_V2_SKILL_RESOLVER_SHADOW_V1=false` in `.env` and restart the API. No
database rollback, data migration, SSE change, or route restoration is needed.

## References

- `docs/api/enterprise_skill_runtime_v1.md`
- `docs/decisions/2026-09-01-model-proposes-server-validates-skill-selection-v1.md`
- `docs/decisions/2026-09-01-skill-release-and-rollout-governance-v1.md`
- `apps/api/app/domain/skill_runtime/resolver_shadow.py`
- `apps/api/app/application/skill_resolver_shadow.py`
- `apps/api/app/tests/test_skill_resolver_shadow_v1.py`
