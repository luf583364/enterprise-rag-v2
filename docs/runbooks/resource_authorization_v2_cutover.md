# Resource Authorization V2 Cutover Runbook

## Current safe state

The repository-root local runtime profile (an untracked deployment configuration) is:

```text
FF_V2_RESOURCE_AUTHORIZATION_V2=true
FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE=shadow
```

`shadow` leaves V1 as the final normal-chat authorization truth. It is not an
enforce rollout. Never move to `enforce` merely because the code or configuration
supports it. The request-scoped grant still carries the independently resolved
`knowledge.query.execute` functional permission so the governed executor can
honor an already-authorized V1 knowledge scope. This marker cannot add a knowledge
base, source, document, Goal, or execution capability; all resource selection
continues to come from the V1 scope while in `shadow`.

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

The 2026-09-03 read-only preflight still requires `NOT_READY_FOR_ENFORCE`.
Authorization revision 27 contains one active `ORGANIZATION` Query grant from
`organization-default` to `policy-v2`, plus three active department grants to
`PP`, `pdf`, and `xlsx`. The active users resolve to six `LEGACY_ONLY`
knowledge-base assignments in total and zero V2 assignments. Every stored
department membership is currently `access_enabled=false`, and V2 has no
verified Organization-membership authority.

Changing the runtime mode to `enforce` in this state would remove all currently
visible knowledge bases for all three active users. Do not mutate grants,
memberships, users, or this runtime mode merely to make the preflight green.
The owner must first decide whether `organization-default` means every active
user or a narrower population, which department owns `policy-v2`, and which
stored department memberships are data-access-bearing. After that decision is
implemented through the governed authorization operations, rerun the exact
V1/V2 comparison and require zero unexplained differences before enforce.
