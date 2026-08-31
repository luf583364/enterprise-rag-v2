# Batch 5.1: Resource Authorization Cutover Readiness

Date: 2026-08-26  
Scope: read-only real-data audit, regression isolation, isolated validation, and
cutover decision. No real authorization mutation was applied.

## Real-environment baseline

- `FF_V2_RESOURCE_AUTHORIZATION_V2=true`
- `FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE=shadow`
- Alembic head/current: `20260826_0033`
- `authorization_state.revision=1`
- SQLite integrity check: `ok`; foreign-key check: no violations.

The real environment has not been changed to `enforce` and no restart was
performed by this Batch.

## V1/V2 review and remediation disposition

| Active actor | V1 KBs | V2 KBs | V1 source | Decision | Apply |
| --- | --- | --- | --- | --- | --- |
| `admin` | `pdf` | none | canonical Organization grant | `REQUIRES_BUSINESS_DECISION` | no |
| `dhe04750` | `pdf` | none | canonical Organization grant | `REQUIRES_BUSINESS_DECISION` | no |
| `showcase_codex_20260811_c` | `pdf` | none | canonical Organization grant | `REQUIRES_BUSINESS_DECISION` | no |
| `v1-sales-acceptance` | `pdf` | none | canonical Organization grant | `REQUIRES_BUSINESS_DECISION` | no |

Comparator summary: active `4`; same `0`; V2-only `0`; legacy-only `4`;
V2-empty `4`; unassigned `3`; high-impact `4`; unexpected `0`.

The sole active legacy-only source is:

```text
grant-99f8344d-2c6c-41ba-a5e0-0d5ba6210503
ORGANIZATION / organization-default -> KNOWLEDGE_BASE pdf / QUERY
ACTIVE; no validity boundary; reason "Migrated from P0 QUERY grant"
```

There are no Department grants, no User Direct grants, no future or expired
grants, and no resource-grant audit entries in the real database.

## Organization decision

`ORGANIZATION: UNRESOLVED`

V1 deliberately includes a configured canonical Organization grant and has a
supported management endpoint for it. The real database, however, has no
Organization entity or Organization membership authority; the configured
canonical identifier would implicitly cover active users, including a platform
administrator. This is insufficient evidence to select either a formal V2
Organization subject or a legacy-only disposition.

Consequently, this Batch does not change the V2 authorization formula, copy
the grant, create memberships, create User Direct grants, infer a department,
or change grant validity. A future plan must be reviewed and explicitly
approved before any `--apply` authorization-data action.

## Membership and owner/shared review

| Actor | Legacy department | Formal membership | Finding |
| --- | --- | --- | --- |
| `admin` | `IT` | none | no exact authoritative formal match |
| `showcase_codex_20260811_c` | null | none | unassigned |
| `v1-sales-acceptance` | null | none | unassigned |
| `dhe04750` | `销售` | `sales` PRIMARY, `logistics` SECONDARY; both access-disabled | `REQUIRES_REVIEW`; no fuzzy match or enablement |

No membership is future-dated or expired. `owner_actor_id` exists for five of
eight active KBs, but no shared metadata exists; neither V1 nor V2 uses
owner/shared as a query-authorization source. Owner/shared-only differences:
`0`. No owner/shared migration is proposed.

## Readiness decision

`NOT_READY_FOR_ENFORCE`

Blocking conditions:

1. `ORG_GRANT_POLICY_UNRESOLVED`
2. `ACTIVE_USER_V2_SCOPE_EMPTY`
3. `HIGH_IMPACT_RESTRICTION_UNAPPROVED`
4. Real restarted-shadow trace evidence has not yet been collected.
5. A final full-backend regression result is required before any new decision.

This document deliberately does not provide an enforcement command because the
readiness decision is not `READY_FOR_ENFORCE`.
