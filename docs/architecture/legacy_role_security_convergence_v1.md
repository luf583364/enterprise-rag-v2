# Legacy Role Security Convergence V1

**Status: CURRENT — Batch 2.5 complete.** This document freezes the security authority boundary after legacy-role convergence. It does not authorize Batch 3 or Resource Authorization V2 work.

## Frozen authority model

- `RoleAssignment -> Role -> RoleCapability -> EffectiveCapabilityService` is the only authority for functional permissions.
- `users.role` is a deprecated compatibility projection only: migration, display, old DTO serialization, and isolated tests. It must not decide a production security outcome.
- `ActorContext.role` and `ScopeRegistryContext.role` remain wire-compatible trace fields only. Request security is resolved server-side as `AuthorizationContext`.
- Resource Authorization V1 remains active identity + PRIMARY membership/department + active `DEPARTMENT`/`ORGANIZATION` QUERY grant + existing source/scope rules. `system.platform.manage` does not add business KB query scope.

## Legacy role audit and disposition

| Area | Former role meaning | Classification | Current authority | Action |
| --- | --- | --- | --- | --- |
| Department and membership administration | directory operation | FUNCTION_CAPABILITY | `identity.department.read/manage/assign` | formal session guards |
| KB governance and QUERY grants | read/change grant | FUNCTION_CAPABILITY | `authorization.grant.read/manage`, `knowledge.kb.manage` | formal session guards |
| Query scope reader | bind identity to QUERY grants | RESOURCE_AUTHORIZATION | persistent active identity + authorization revision + V1 grants | removed role equality/admin catalog bypass |
| Query envelope and scope registry | compatibility trace | COMPATIBILITY | server `AuthorizationContext` snapshot | role is documented non-authoritative |
| KB release/workflow/write lock | operate KB/release | FUNCTION_CAPABILITY + RESOURCE_AUTHORIZATION | formal capability plus exact owner check | no `UserRow.role` read under the lock |
| Reports | ownership bypass | RESOURCE_AUTHORIZATION | creator identity or centralized formal-role compatibility policy | direct role reads removed |
| Observability | sensitive diagnostic visibility | FUNCTION_CAPABILITY | `system.audit.read` / `system.badcase.manage` | formal context; anonymous remains restricted |
| Analytics field/metric shaping | data policy | DATA_POLICY | `LegacyAuthorizationPolicyAdapter` | custom-only role sets fail closed; Data Policy follow-up |

The adapter is the sole deprecated seam for remaining data-policy semantics. It accepts only server-resolved `AuthorizationContext`, never client role input, and is not a permanent authorization centre.

## Compatibility and role invariants

Formal users must retain one active non-expiring BUILTIN base role while direct legacy security dependencies are removed. Role mutations that violate this fail with `BUILTIN_BASE_ROLE_REQUIRED`; custom roles may be additive but not the only effective role. This changes no existing assignment and does not increment `authorization_state.revision`.

Legacy `PATCH user.role` still translates to formal builtin assignment replacement and never directly writes `users.role`.

## Explicit boundaries and follow-up ownership

- No Department/Membership schema, lifecycle, or data cleanup occurred.
- No Department-to-KB QUERY Grant semantics, owner/shared selection, ordinary chat selection, or ScopeGrant semantics changed.
- Revised Batch 3 owns Department/Membership hardening; Batch 4 owns Resource Authorization V2; Batch 5 owns ScopeGrant cutover.
- Analytics/data policy remains a centralized, fail-closed debt for a future Data Policy batch.

Static contract tests prohibit direct `users.role`/`UserRole` decisions in converged security modules. Resource-scope regression tests retain the V1 Department QUERY-grant result, including the rule that platform-management capability alone does not create all-KB query access.
