# Resource Authorization V2 API (Shadow / Pre-Cutover)

All V2 routes require `FF_V2_RESOURCE_AUTHORIZATION_V2=true`, an authenticated browser session, and the stated formal Capability. They are management/diagnostic routes only; no request changes normal `/api/chat` authorization.

- `GET /api/admin/resource-authorization/users/{user_id}` requires `authorization.grant.read` and returns server-resolved V2 resources, actions, all sources, evaluation time and authorization revision.
- `GET /api/admin/resource-authorization/users/{user_id}/comparison` requires `authorization.grant.read` and returns the frozen V1 projection, V2 result, and `SAME` / `V2_ONLY` / `LEGACY_ONLY` differences.
- Existing Department/Organization Grant endpoints remain compatible. Optional `valid_from`, `valid_until`, and `grant_reason` update the same Grant fact, revision and audit history.
- `POST /api/admin/knowledge-bases/{kb_id}/query-grants/users/{user_id}` requires `authorization.grant.manage`, `valid_until`, and `grant_reason`; it creates/updates an expiring USER exception in the existing Grant table.
- `POST /api/admin/resource-authorization/preview` requires `authorization.grant.manage`, validates a proposed canonical Department or User source, writes nothing, and returns `mutation=false`, impact counts, revision and evaluation time.

The browser never provides a Grant, Department, Membership, or Role as an input to the final resolver. All sources in results are read by the server from persisted control-plane facts.

## Batch 5 runtime mode

`FF_V2_RESOURCE_AUTHORIZATION_V2` continues to control the V2 management and
diagnostic surface. Ordinary chat uses the separate
`FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE` selector:

- `legacy`: V1 remains production truth.
- `shadow`: V1 remains production truth; V2 is sidecar-only comparison and may
  not alter a client-visible resource scope, snapshot, retrieval, or answer.
- `enforce`: V2 is the only ordinary `USER_QUERY` resource truth. There is no
  V1 or owner/shared authorization fallback.

`shadow` and `enforce` with V2 disabled are invalid application configuration
and fail during settings load. Current local configuration is `shadow`; API
restart is required after a mode change. See
`../architecture/scope_grant_v2_runtime_cutover.md` for the ScopeGrant and
revalidation contract.
