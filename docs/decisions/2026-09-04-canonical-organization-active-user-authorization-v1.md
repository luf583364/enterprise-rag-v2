# ADR: Canonical Organization Grant covers all ACTIVE users

## Status

Accepted by the owner on 2026-09-04 and implemented in Resource Authorization
V2. Runtime cutover remains independently gated by the V1/V2 comparator and
the production release checklist.

## Decision

The single configured `canonical_organization_id` denotes the complete dynamic
population of application users for whom both account predicates are true:

```text
user.status == ACTIVE AND user.is_active == true
```

An active, in-window `ORGANIZATION` / `KNOWLEDGE_BASE` / `QUERY` Grant whose
subject ID exactly equals that configured ID therefore authorizes every member
of this population. It does not require a Department membership. Users joining
or leaving the ACTIVE population are included or excluded by account state;
the system does not materialize duplicate per-user Grants.

The resolver preserves the source as `ORGANIZATION_GRANT`, includes Grant time
boundaries in `authorization_revalidate_at`, and continues to require the
independent `knowledge.query.execute` capability before query execution.

## Security and control-plane constraints

- No arbitrary Organization ID is accepted: only the server-configured
  canonical ID participates.
- Missing, disabled, archived, or `is_active=false` users fail closed.
- Revoked, inactive, not-yet-valid, and expired Grants do not participate.
- A client-provided organization or knowledge-base identifier never expands
  scope.
- Organization scope does not bypass KB release availability, Evidence
  verification, row/field policy, or read-only database enforcement.
- Grant mutations remain audited and increment the authorization revision;
  natural time-window transitions are covered by revalidation time.

## Alternatives considered

### Duplicate the Grant for every current user

Rejected. It would not cover future ACTIVE users automatically and would create
multiple authorization facts whose lifecycle could drift.

### Create synthetic Organization memberships

Rejected. The owner defined the canonical organization as the ACTIVE account
population itself; a second membership authority would duplicate that truth.

### Keep Organization shadow-only

Rejected after the business semantic was supplied. Continuing to report the
policy as unresolved would make the diagnostic layer contradict the approved
authorization model.

## Rollout and rollback

No new feature flag is introduced. The existing
`FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE` boundary remains authoritative:
`shadow` compares this rule without making it final; `enforce` makes the V2
result final. Rollback is `shadow` plus process restart. A cutover still
requires all remaining Department differences and release gates to be resolved.
