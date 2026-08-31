# Legacy Role Security Convergence (Batch 2.5)

> Status: implementation in progress. This plan executes Batch 2.5 only. It
> deliberately supersedes the previously prepared Batch 3 execution order and
> does not authorize Batch 3 or later work. No commit is part of this batch.

## Purpose

Remove `users.role`, `UserRole`, and legacy role strings from formal security
decisions. Formal functional authorization remains the responsibility of
`EffectiveCapabilityService` / capability dependencies. Resource authorization
for knowledge bases remains the existing V1 formula: an active authenticated
identity, its active primary Department, and active `QUERY` grants for that
Department or the canonical Organization.

## Frozen boundaries

- No Department, Membership, grant, or lifecycle schema/model change.
- No implicit administrator all-knowledge-base access.
- `ActorContext.role` may remain only as an explicitly documented compatibility
  projection; it must not decide access. Query-time security inputs are limited
  to identity/session binding, authorization revision, and primary Department.
- Legacy data/report policy that has no formal replacement goes through one
  deprecated, fail-closed adapter; it must not read `users.role`.
- Custom roles remain additive to an effective builtin base role until all
  legacy policy reads have been removed.

## Execution and acceptance

1. Classify every remaining role read and replace SECURITY decisions with
   formal capability, V1 resource authorization, or the central legacy-policy
   adapter.
2. Make request scope/replay bindings independent of the role compatibility
   projection, including the SQL authorization reader and cache key.
3. Enforce and test the builtin-base invariant for role assignment changes.
4. Freeze V1 knowledge scope with golden tests: Department grants admit only
   their granted KBs; no grant and disabled identity deny access; platform
   management does not broaden resource scope.
5. Add a narrow static contract test that blocks direct `users.role` reads in
   newly introduced security modules while allowing migrations, display,
   compatibility DTOs, and tests.
6. Run targeted backend tests, backend quality checks, full backend suite, and
   the required frontend checks. Record commands and results in the Batch 2.5
   planning files and final handoff.
