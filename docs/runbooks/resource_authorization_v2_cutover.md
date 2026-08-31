# Resource Authorization V2 Cutover Runbook

## Current safe state

The repository-root local runtime profile (an untracked deployment configuration) is:

```text
FF_V2_RESOURCE_AUTHORIZATION_V2=true
FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE=shadow
```

`shadow` leaves V1 as the final normal-chat authorization truth. It is not an
enforce rollout. Never move to `enforce` merely because the code or configuration
supports it.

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

## Batch 5.1 hold point

As of 2026-08-26 the required decision is `NOT_READY_FOR_ENFORCE`.
`ORGANIZATION_POLICY_UNRESOLVED` blocks the cutover: one active Organization
grant currently gives the V1 `pdf` scope to four active users, while V2 has no
verified Organization membership source. Do not alter real grants,
memberships, users, or this runtime mode to remove the difference. The next
manual preflight must also show a green full backend suite and real restarted
shadow trace evidence with no `SHADOW_AUTHORIZATION_ERROR` before this runbook
may be used for an enforce decision.
