# Resource Authorization V2 (Batch 4)

## Status and boundary

- **CURRENT:** Resource Authorization V1 powers normal chat: ACTIVE user + one ACTIVE V1 primary membership + ACTIVE Department/Organization `QUERY` grant.
- **RUNTIME SELECTOR:** Batch 5 introduces the independent `FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE=legacy|shadow|enforce` setting. `shadow` computes V2 alongside ordinary chat but V1 remains final; `enforce` makes V2 the only ordinary `USER_QUERY` resource truth and forbids V1/owner/shared fallback.
- **CURRENT LOCAL PROFILE:** `FF_V2_RESOURCE_AUTHORIZATION_V2=true` and `FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE=enforce`. V2 is the only local ordinary-query resource truth after the owner-approved zero-difference preflight; a process restart is required after changing either value.

V2 evolves the existing `knowledge_base_access_grants` table in place. It does not create another grant authority. `resource_grant_audit` is immutable history, not a source of authorization truth.

## P0 frozen V1 membership truth table

| Predicate | V1 reader uses it? | V2 uses it? |
| --- | --- | --- |
| User ACTIVE / session current | Yes | Yes |
| Department ACTIVE | Yes | Yes |
| `is_primary` / PRIMARY | Yes; exactly one | No priority; PRIMARY and SECONDARY are equal |
| Membership ACTIVE status | Yes | Yes |
| Membership `valid_from` / `valid_until` | No | Yes, `[from, until)` |
| Membership `access_enabled` | No | Yes |
| Grant ACTIVE status | Yes | Yes |
| Grant validity window | Not present before 0033; V1 ignores it | Yes, `[from, until)` |

This is an intentional dual truth during pre-cutover. SECONDARY and `access_enabled` can add or remove V2 candidates but never change the existing V1 ordinary-query result.

## V2 effective authorization

```text
Department-derived = ACTIVE User ∩ ACTIVE Department ∩ ACTIVE Membership in [valid_from, valid_until) ∩ access_enabled ∩ ACTIVE Department KNOWLEDGE_BASE/QUERY Grant in [valid_from, valid_until)
Organization-derived = ACTIVE User ∩ ACTIVE canonical Organization KNOWLEDGE_BASE/QUERY Grant in [valid_from, valid_until)
User-direct = ACTIVE User ∩ ACTIVE USER KNOWLEDGE_BASE/QUERY Grant in [valid_from, valid_until)
V2 result = Organization-derived ALLOW UNION Department-derived ALLOW UNION User-direct ALLOW
```

PRIMARY and SECONDARY are organizational attributes, not V2 permission levels. A real KB query additionally needs the functional capability `knowledge.query.execute`; Batch 4 exposes this only as a structured composition, not as ScopeGrant runtime policy.

## Grant model, source and lifecycle

The single grant table supports `ORGANIZATION`, `DEPARTMENT`, and `USER`; its first resource/action shape is `KNOWLEDGE_BASE` / `QUERY`. The configured canonical Organization represents every ACTIVE, enabled user. USER grants require non-empty `grant_reason` and non-null `valid_until`, are ALLOW-only, and are exceptions rather than a default path.

Each Grant mutation uses one serialized transaction: grant fact + `authorization_revision` increment + `RESOURCE_GRANT_CREATED`, `RESOURCE_GRANT_UPDATED`, or `RESOURCE_GRANT_REVOKED` audit. Natural expiry writes no state and does not increment revision, so future caches must consider nearest expiry as well as revision.

Every V2 result preserves all Organization, Department/membership, and direct-user-grant sources. `owner_actor_id` and owner/shared compatibility are not V2 sources; a V1-only result is reported as `LEGACY_ONLY`, never patched with an implicit V2 grant.

## Non-goals

No descendants inheritance, DENY rules, row/field policy, owner/shared cleanup,
general resource types, Effective Access Explain, Access Review, or Data Policy
are included. The Batch 5 ScopeGrant cutover contract and manual rollback are
documented in `scope_grant_v2_runtime_cutover.md` and
`../runbooks/resource_authorization_v2_cutover.md`.

## Batch 6 read-only operations

Effective Access Explain and Access Review now project the existing V1/V2
authorization facts for administrators. They do not alter the V2 formula,
Organization policy, ScopeGrant runtime, or Grant data. See
`effective_access_explain_v1.md` and `../runbooks/access_review_v1.md`.

## 2026-09-04 Organization decision

The owner confirmed that `organization-default` represents all ACTIVE users.
V2 therefore derives canonical Organization Grants directly from active account
state, without inventing an Organization membership table or copying per-user
Grants. See
`../decisions/2026-09-04-canonical-organization-active-user-authorization-v1.md`.
Department eligibility remains independently controlled by effective,
`access_enabled` memberships.
