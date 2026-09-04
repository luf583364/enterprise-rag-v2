# Resource Authorization V2 Cutover Runbook

## Current safe state

The repository-root local runtime profile (an untracked deployment configuration) is:

```text
FF_V2_RESOURCE_AUTHORIZATION_V2=true
FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE=enforce
```

`enforce` makes V2 the only final normal-chat resource truth. It was selected
after the owner confirmed canonical Organization and Sales primary-membership
semantics and the real-data V1/V2 comparison reached zero differences. The
request-scoped grant still requires the independently resolved
`knowledge.query.execute` functional permission. This marker cannot add a
knowledge base, source, document, Goal, or execution capability.

## Manual enforcement procedure

1. Confirm the current values in the repository-root `.env` and restart state.
2. Run the read-only V1/V2 preflight against the real database; retain the report.
3. Require `UNEXPECTED=0`; review every `HIGH_IMPACT_RESTRICTION` with the owner.
4. Review shadow traces for `SAME`, `V2_ONLY`, `LEGACY_ONLY`, and
   `SHADOW_AUTHORIZATION_ERROR`. Resolve or explicitly accept every difference.
5. Run the designated `legacy`, `shadow`, and `enforce` test suites and the six
   manual identities: primary-only, secondary, direct grant, unassigned,
   platform admin without business Grant, and owner/shared-only.
6. Verify the V2 feature flag remains true, then change only this line:

   ```text
   FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE=enforce
   ```

7. Restart the existing API deployment process. Confirm startup logs show
   `enforce` and no configuration-validation error.
8. Smoke-test normal chat and inspect trace/operation-review output. Verify
   that no unauthorized KB reaches a snapshot or execution plan.

Do not alter users, memberships, Grants, roles, ScopeGrants, or database facts
to make the preflight appear clean.

## Rollback

If enforcement has an authorization or availability incident, change only:

```text
FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE=shadow
```

Restart the API, verify startup mode, verify normal chat returns to V1 final
authorization truth, and inspect shadow differences. Do not modify Grant or
membership data as part of rollback. `legacy` is a further rollback option when
sidecar computation itself must be disabled, but it removes runtime comparison.

## Current hold point

The 2026-09-04 owner decision resolved the Organization semantic:
`organization-default` represents every ACTIVE, enabled user. Resource
Authorization V2 now models that Grant directly and preserves it as an
`ORGANIZATION_GRANT` source. The earlier Organization-policy blocker no longer
applies.

The environment passed the Resource Authorization enforce preflight after the
confirmed Department membership update.
Authorization revision 27 contains one active `ORGANIZATION` Query grant from
`organization-default` to `policy-v2`, plus three active department grants to
`PP`, `pdf`, and `xlsx`. Every stored department membership is currently
`access_enabled=false`.

The 2026-09-04 real-data comparator reports all seven user/resource projections
as `SAME`: `policy-v2` for all three ACTIVE users and `PP`, `pdf`, `xlsx` for
`dhe04750`. Its ACTIVE primary Sales membership now has `access_enabled=true`;
the Logistics secondary membership and all unrelated memberships remain
unchanged.

Authorization revision 28 records the owner-confirmed governed membership
change. Production promotion remains separately subject to release, deployment,
and authenticated smoke gates.
