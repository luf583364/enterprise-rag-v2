# Knowledge Base Owner Contract

## Rule

Every knowledge base created through an HTTP API is owned by the authenticated
principal that created it. Clients cannot submit or override ownership fields.

## Fields

- `owner_actor_id`: stable server-authenticated user or compatibility-principal ID.
- `owner_display_name`: display snapshot captured from the same trusted principal.

Both fields are returned by knowledge-base list, admin-management, and runtime
console projections. They are nullable only for knowledge bases created before
revision `20260725_0021`; the UI must label those records as historical ownership
data rather than inventing an owner.

## Archive and restore

Administrators use `POST /api/admin/kb/{kb_id}/archive` with no body.
The existing `DELETE /api/admin/kb/{kb_id}` now has the same semantics.
Clients must never fall back to DELETE against older servers that may purge files.
Both operations require the admin credentials and UI flag. Success returns an
`ActionResult` with `ok=true` and `fields.kb_id`. Missing or already deleted
entries return 404.

The registry marks the entry `archived` and excludes it from active lists,
publication and retrieval. The operation retains ownership, files, ingestion
records, grants and release history. Reusing a deleted ID returns 409, including
when creating through the non-admin knowledge-base API. There is no automatic
reactivation. Older server builds that allow ID reuse are incompatible with
this retention rule.

The admin-only `GET /api/admin/kb/archived` returns records with `kb_id`, `name`,
`archived_at`, `row_version` and `purging`. Old tombstones with status `deleted`
are excluded because older applications may already have removed their files.
`POST /api/admin/kb/{kb_id}/restore` requires the archived `row_version`. It
restores visibility under the existing grants, publication and eligibility
rules. The archive and restore transitions increment the version. Stale
versions and in-progress purges cannot be restored.

## Permanent removal

`POST /api/admin/kb/{kb_id}/purge` requires `row_version` and an exact
`confirm_kb_id`. Both restore and purge return the same success envelope as
archive. HTTP 409 indicates a state conflict or safety restriction. HTTP 503
indicates incomplete cleanup. Refresh the archive before retrying. The ID
remains occupied even after success. Only the SQLite backend with migration
`20261216_0063` supports physical cleanup. The in-memory development registry
supports archive and restore only.

Apply the migration before exposing the feature. Do not run old writers
alongside this build. The downgrade refuses to discard reservations or make
archived or deleted IDs reusable. See the [retention contract](knowledge_base_release_snapshot_v1.md#归档知识库清理)
for the required safety checks.
