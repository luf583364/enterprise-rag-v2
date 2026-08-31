# Access Review V1 Runbook

Use `GET /api/admin/authorization/reviews` with optional `severity`, `category`,
`code`, and `user_id` filters. Findings are read-only and stable by code,
subject, and resource. Review does not repair data or change runtime mode.

`GET /api/admin/authorization/cutover-readiness` aggregates runtime mode,
review blockers, comparator impact counts, and authorization revision. In the
current real environment it must remain `NOT_READY` while Organization is
unresolved and V2 effective resource scope is empty for affected users.
