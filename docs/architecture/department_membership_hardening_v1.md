# Department and Membership Hardening V1

## Scope

Batch 3 upgrades the existing `departments` and `user_department_memberships` authority in place. It does not implement Resource Authorization V2, change `ScopeGrant`, modify owner/shared semantics, or create a Department-to-resource grant path.

## Organization authority

- A Department has an immutable normalized code, mutable display name, `ACTIVE`/`INACTIVE` lifecycle, optional `parent_id`, `sort_order`, and optimistic `revision`.
- Tree changes reject self-parenting and cycles with `DEPARTMENT_HIERARCHY_CYCLE`. Deactivating a Department never cascades to descendants or Membership records.
- A Membership records `PRIMARY` or `SECONDARY`, `access_enabled`, validity bounds, lifecycle state, assignment provenance, and revision. Records are retained; revocation is an `INACTIVE` lifecycle update.
- An organization-effective Membership requires an active user, active Department, active Membership, and a current `[valid_from, valid_until)` interval. `access_enabled` is only future authorization-source eligibility.

## Frozen V1 compatibility

`SqliteKnowledgeScopeAuthorizationReader` is unchanged. It reads only the existing V1 projection: `is_primary=true`, active Membership, active Department, and existing Department/Organization QUERY grants. It does not read hierarchy, membership validity, `membership_type`, or `access_enabled`.

Service writes keep normal SECONDARY records `is_primary=false`. A scheduled or expired PRIMARY promotion is rejected because the frozen V1 reader cannot safely interpret its interval. Thus a SECONDARY record, even with `access_enabled=true`, cannot gain a KB grant in Batch 3.

## Revision, audit, and history

Department creation, lifecycle and hierarchy changes, and Membership changes are serialized. In the same transaction they advance `authorization_state.revision` and create `department_membership_audit`. Display-name and sort-order-only changes remain revision-neutral. The Membership user foreign key is `RESTRICT`; identity purge continues to treat Department history as a blocker.

## Explicitly deferred

Resource Grants, user exceptions, descendant-grant semantics, `ScopeGrant` integration, owner/shared cleanup, data policy, effective-access explain, authorization audit UI, and all Batch 4+ work remain deferred.
