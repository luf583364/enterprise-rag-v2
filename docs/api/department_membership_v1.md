# Department Membership Administration API V1

All endpoints require a current browser session. Department reads require `identity.department.read`; Department writes require `identity.department.manage`; Membership writes require `identity.department.assign`. API keys are rejected.

## Department endpoints

- `GET /api/admin/departments`
- `POST /api/admin/departments`
- `PATCH /api/admin/departments/{department_id}`

Department writes use `expected_revision` for updates. `department_code` is immutable after creation. A supplied `parent_id` is cycle checked. `parent_id: null` detaches the Department from its parent.

## Membership endpoints

- `GET /api/admin/users/{user_id}/memberships`
- `POST /api/admin/users/{user_id}/memberships`
- `PATCH /api/admin/users/{user_id}/memberships/{membership_id}`

Responses include the canonical nested Department reference for display. Membership writes accept `membership_type`, `access_enabled`, `valid_from`, `valid_until`, lifecycle `status`, and `assign_reason`; updates also require `expected_revision`.

`access_enabled` means only that a current effective Membership may be considered by a future authorization model. It grants no resource permission today. Neither a PRIMARY nor a SECONDARY Membership automatically grants Knowledge Base access. A PRIMARY promotion must be currently effective because V1 compatibility remains frozen.
