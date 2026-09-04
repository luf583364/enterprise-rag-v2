# Skill Release and Rollout Governance V1

- Status: Accepted
- Date: 2026-09-01
- Decision owner: repository owner
- Source review: `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md` (`D-12`)

## Context

Skill Runtime capabilities must be independently reversible without allowing a
configuration change to weaken authorization, evidence verification, or the
single execution path. A component-level runtime switch and an immutable Skill
release solve different problems and must not be conflated.

## Decision

1. Every future runtime component receives its own default-disabled `FF_V2_*`
   Feature Flag following the repository configuration standard: typed config,
   root `.env`, `.env.example`, local/example YAML mirrors, a real runtime
   boundary, and enabled/disabled/config-sync tests.
2. A Feature Flag may disable a capability or restore the prior compatible path;
   it must not bypass RBAC, Capability checks, ScopeGrant, row/field policy,
   read-only enforcement, audit, budget, Evidence verification, Analysis, or
   Delivery boundaries.
3. Each executable Skill release is immutable and exact: `skill_id`, revision,
   version, schema references, content hash, Catalog Release, adapter/capability
   version, and configuration/release provenance are pinned. Runtime code must
   never resolve `latest` for an active or resumed execution.
4. Skill lifecycle and component rollout are separate controls. A future Skill
   lifecycle may publish, activate, retire, revoke, or quarantine an immutable
   release; it does not install code, grant authority, or override a disabled
   component Feature Flag.
5. Before a Skill becomes primary, it requires its own owner-reviewed acceptance
   evidence, compatibility tests, authorization/scope tests, failure/rollback
   tests, audit/replay checks, and a bounded Canary. The first production
   version uses one Owner-approved exact Skill Pin and does not introduce a
   Candidate, Resolver, or Shadow comparison. Optional Shadow comparison is a
   V2+ read-only verification capability and cannot change live execution.
6. First-version rollback order is: disable the user projection where
   applicable, disable Skill execution, then disable catalog exposure. A later
   Shadow/comparison surface must be disabled before Catalog exposure, but is
   not a first-version prerequisite.
   A revoked release blocks new execution; audit/history preserve the exact
   historical pin and do not reinterpret it as a newer release.

## Consequences

- Batch 1 remains default-inert. Its current Catalog contract intentionally has no
  activation/canary lifecycle, no Feature Flag, and no production traffic; those
  controls are required only when a separately approved runtime batch is wired.
- A deployment cannot silently turn an unreviewed Skill into an executable Tool or
  broaden its authority through configuration.
- Each rollout remains component- and Skill-scoped, while the existing five-layer
  runtime and PlanExecutor remain the sole execution authority.

## Verification

- Future flag tests cover default-off, local intended-on, enabled behavior,
  disabled compatibility/rollback, and all configuration mirrors.
- Future release tests cover hash/pin mismatch, revoked/retired release, config
  mismatch, stale candidate, scope/budget denial, Canary failure, rollback, and
  audit/replay provenance.
- A release is not eligible for primary traffic until its owner gate has passed;
  passing a Catalog validation alone is insufficient.

## References

- `AGENTS.md` (Feature flags)
- `apps/api/app/core/config.py`
- `docs/api/enterprise_skill_runtime_v1.md`
- `docs/decisions/2026-09-01-skill-execution-plan-entry-v1.md`
- `docs/decisions/2026-09-01-effect-class-boundary-v1.md`
