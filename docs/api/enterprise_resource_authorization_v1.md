# Enterprise resource authorization v1

This extension is selected by `FF_V2_ENTERPRISE_RESOURCE_AUTHORIZATION_V1` together with Resource Authorization V2 `enforce` mode. It evolves the existing grant authority; no alternative resource ACL is introduced.

## Resource identity and authorization

`KNOWLEDGE_BASE` / `QUERY` retains its existing identity and API. `DATABASE_SOURCE` / `QUERY` identifies exactly one server-registered source:

- A governed lookup connection uses its QueryCatalog `db_slot`, for example `sales_db` or `express_db`.
- A registered analytics source retains its own source ID. A grant on `sales_db` does not authorize `sales_lf_2024_2025`, or vice versa.
- Registry capabilities remain binding: a lookup-only connection does not gain aggregation capability.

Effective access intersects ACTIVE account, current formal functional capabilities, effective resource grants, original request scope, current source registration, and existing row/field, read-only, audit, and evidence controls. Knowledge queries use `knowledge.query.execute`; database work uses `business.analytics.execute`. A granted resource alone cannot confer the functional capability.

The additional protected built-in `super_admin` role explicitly carries `authorization.resource.query_all`. Its current effective assignment authorizes all logical KBs and registered database sources, with source lineage `SUPER_ADMIN_ROLE`. The role must be active, protected, built-in, and contain that capability; an arbitrary custom role containing the capability cannot act as a super administrator. The role does not require Department membership. The migration defines the role and never assigns it to an existing account.

Assignment, membership and grant time windows use `[valid_from, valid_until)`. Natural expiry does not require an authorization-revision write; its next boundary is carried as `authorization_revalidate_at`. A running request may only retain or lose its initial scope. Revocation or source disablement cannot expand or silently replace that scope.

## Database grant administration API

All routes below require an authenticated interactive session, the relevant capability, and the enterprise feature flag. Deployment API keys cannot manage grants. Database connection URLs, credentials, SQL, physical schema details, and arbitrary client-supplied resource definitions are not accepted or returned.

| Method / path | Capability | Response |
| --- | --- | --- |
| `GET /api/admin/database-sources` | `authorization.grant.read` | `DatabaseSourceResponse[]` |
| `GET /api/admin/database-sources/{source_id}/grants` | `authorization.grant.read` | `DatabaseQueryGrantResponse[]` |
| `POST /api/admin/database-sources/{source_id}/grants` | `authorization.grant.manage` | `DatabaseQueryGrantResponse` |
| `PATCH /api/admin/database-sources/{source_id}/grants/{grant_id}` | `authorization.grant.manage` | `DatabaseQueryGrantResponse` |

The source catalog contains `source_id`, `display_name`, `source_kind` (`query_connection` or `analytics_source`), `status` (`draft`, `enabled`, or `disabled`), and declared `capabilities`. It retains registered disabled/draft sources so their existing grants remain readable and revocable. New/upsert grants and reactivation require an enabled source; inactive/revoked transitions remain available after source disablement. Runtime authorization uses only enabled source IDs. Source removal is distinct from disablement and must not strand unreviewed grant history.

POST fields: `subject_type` (`ORGANIZATION`, `DEPARTMENT`, `USER`), `subject_id`, `status` (default `ACTIVE`), optional `valid_from`, optional `valid_until`, and mandatory `grant_reason`. Timestamps must include a timezone. USER grants require `valid_until`; Organization grants must target the configured canonical organization. Grant subjects must exist. Grant, immutable mutation audit, and authorization revision commit in the same transaction.

PATCH fields: `status` (`ACTIVE`, `INACTIVE`, `REVOKED`) and `expected_revision`. A revision mismatch returns 409. Revocation preserves the record and audit history.

The response identifies `resource_type=DATABASE_SOURCE`, `resource_id`, subject, action `capability=QUERY`, validity, reason, lifecycle status, revocation facts, revision, and creation/update actor/time. It does not reuse `knowledge_base_id` to disguise database identity.

`POST /api/admin/authorization/explain` also accepts `resource_type=DATABASE_SOURCE`, `resource_id`, `action=QUERY`, and `user_id`. It reports the formal functional capability and resource provenance using the existing explanation DTO, including `SUPER_ADMIN_ROLE` assignment validity. Disabled registered sources report `DATABASE_SOURCE_DISABLED`; unknown IDs report `DATABASE_SOURCE_NOT_REGISTERED`. This read-only endpoint does not promise network connectivity or execute a query. The existing batched KB access-readiness review recognizes effective super-administrator assignments under the same feature flag, avoiding false no-resource/no-department blockers; database expiry findings retain the database resource ID.

## Executor qualification and bounded timeouts

The new registered lookup path currently enables only `oracle+oracledb`, whose adapter enforces the approved catalog, read-only transaction, field, row, timeout and byte budgets. Declaring an old MySQL connection `readonly=true` does not qualify its legacy adapter: it remains visible as unavailable and cannot receive new active grants. If invoked through the enterprise executor factory, a refusal adapter returns `governed_database_executor_unavailable` without constructing or connecting MySQL. The flag-off legacy adapter remains available for compatibility; enabling governed MySQL requires a separately verified adapter and target-server acceptance.

Record execution keeps at most four in-flight blocking database workers per shared runtime. A caller's execution deadline may expire before a blocked driver returns; the late result is discarded while its capacity permit remains held until the worker completes its database audit. Repeated timeouts therefore cannot create unlimited background SQL work. This does not promise to forcibly cancel a blocked driver, and the execution budget is not a hard wall-clock deadline for every authorization/Analysis phase.

## Unbound legacy business exits

Query Routing and Execution share the same goal-availability predicate. With enterprise authorization enabled, a combined `knowledge.question_answer` + `business.order.lookup` request cannot select the ungoverned `legacy_hybrid` target. When the separately governed composite capability is disabled, routing returns a non-retryable typed unsupported outcome (`COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE`, `route.capability.not_available`) before any database or retrieval invocation. Execution also rejects a previously issued compatible hybrid plan. Separate governed knowledge and record requests remain available; the enterprise flag-off default preserves existing hybrid compatibility.

The legacy `BusinessService` smoke/validation-snapshot source has no registered `DATABASE_SOURCE` identity or request ScopeGrant. When this flag is enabled, `/api/business/analytics` returns the existing response shape with `result=null`, `detail=null`, `warnings=["access_denied"]`, and decision reason `legacy_business_source_unbound`; its capabilities are empty with an explicit limitation. Legacy streaming lookups return no table, and detail/freeze endpoints return 403 even for cached handles or super administrators. Defensive interlocks also stop the underlying SQLite query and knowledge-enrichment callback. These sources must never be aliased to `sales_db` or a governed analytics source to preserve old output. The formal intelligent-dialogue, governed record lookup and governed reporting paths retain their own source-bound execution. The old `BusinessView` and historical `AnalysisMessageCard` clients still call these compatibility APIs and receive this explicit refusal; a future migration must bind them through the formal main chain before restoring their data output.

## Governed knowledge and record node authorization

The controlled composite path retains one request-bound parent ScopeGrant and one ExecutionPlan/Evidence provenance chain. It does not mint weaker child grants or combine independently generated answers. The parent authorizes exactly `business.order.lookup` and `knowledge.question_answer`; each existing ExecutionNode is an immutable, plan-hashed invocation projection. Its `inputs` contain exactly `query` and `goal_id`, taken from the approved Goal, and its requirement IDs equal that Goal's requirements.

An enabled knowledge capability registration with an empty actor-specific KB/document/attachment projection does not authorize a knowledge Goal, including `auto` and `all_authorized` selection. Empty sources are excluded from the grant. If either required Goal lacks authority, the existing `AUTHORIZED_GOALS_LIMITED` policy rejects the composite before tools run; the actor's independent database query remains available under its original database grant.

The database factory's optional `execution_plan` and `node` arguments must be supplied together. This explicit entry verifies the complete parent grant/RoutePlan binding, exact query and Goal, request/runtime binding, one database node, the registered QueryCatalog slot, and every knowledge node's Goal/requirement identity. A database node has one database source and no KB, document or attachment scope. The resulting access context freezes the plan hash and rechecks it, the source, identity, functional capability and live resource rights at every SQL/Delivery check. The existing single-record entry continues to reject a union grant.

`ToolExecutionContext.for_node` projects each node's query and selected source. Database invocations discard the knowledge scope and all KB/document/attachment values. Knowledge invocations retain the original selected snapshot, use exactly one selected source and KB plus its document scope, and discard database entity refs. Existing KB access checks accept the knowledge Goal within this composite while retaining original-grant/current-policy intersection at backend read, Evidence admission and Delivery. Neither a composite grant nor the super-administrator role can substitute an unrelated source or skip revocation/expiry checks.

Resource selection uses the approved knowledge Goal's `standalone_query` for both deterministic matching and semantic selection/reranking, rather than adding the order query's vocabulary. The sealed selection-to-scope conversion checks request/trace, actor/role/session, original grant identity/hash, and the selected candidate/source correspondence. Chat accepts only the formal `knowledge_record` execution target, calls the composite primary once, and projects its verified view and existing citation IDs. Composite failures preserve their typed reason, actual terminal stage and whether execution started in the query audit; no failed composite is recorded as `proceed`, retried through legacy dispatch or delivered as a database-only answer.

## Migration and rollback

Alembic `20260911_0043` extends `knowledge_base_access_grants` and `resource_grant_audit` with nullable `database_source_id`, permits a nullable KB foreign key for database resources, and enforces exactly one correctly typed resource identifier. Existing KB foreign keys, grants, audit history, subject triggers and revision semantics remain intact. A separate uniqueness constraint prevents duplicate grants for the same subject, database source and action.

Flag-off selects previous authorization behavior without deleting new grants or role assignments. Schema downgrade refuses to discard database grant/audit history or assigned super-admin roles. A rollback must not remove security history merely to make an older schema accept it.
