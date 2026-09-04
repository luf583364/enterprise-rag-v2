# Entity Registry v1 contract

## Status and purpose

`entity-registry.v1` is the versioned administrative contract for governed entity aliases and logical source bindings. It is disabled by default behind `FF_V2_ENTITY_REGISTRY_V1`.

The contract is an administration and runtime-registry boundary. It does not expose executable database details and does not grant data access. Query Routing may resolve an entity only from a published snapshot; ScopeGrant and Execution still apply their independent authorization controls.

## Trust and lifecycle

```text
administrator draft -> deterministic validation -> immutable release
-> active release pointer -> runtime snapshot/source_binding_version
```

- Only an administrator may create, update, validate, publish or activate a release.
- Drafts are editable and never visible to Query Routing.
- Releases are immutable snapshots. Activation and rollback switch only the active release pointer.
- An LLM, ordinary user or query request cannot mutate registry state.
- `entity_type` and `logical_field_ref` are owner-approved logical identifiers. They are not physical schema expressions.

## Canonical objects

All API objects use JSON keys shown below and reject unknown fields. Strings are trimmed by the server; semantic normalization and collision handling are defined by the domain validator, not by the client.

### `EntityAlias`

| Field | Type | Required | Meaning |
|---|---|---:|---|
| `value` | string | yes | Human-maintained entity alias. |

### `EntitySourceBinding`

This object is deliberately closed. It contains exactly these fields:

| Field | Type | Required | Meaning |
|---|---|---:|---|
| `source_id` | string | yes | Approved logical data-source identifier. |
| `logical_field_ref` | string | yes | Approved logical data-dictionary field identifier. |
| `match_value` | string | yes | Approved source-side value used by the governed Execution binding. |

The following are forbidden: connection strings, hostnames, schema/table/column names, SQL, arbitrary filters, credentials, token values and provider-specific physical expressions.

### `EntityRegistryBindingOption`

`GET /api/admin/entity-registry/binding-options` returns reviewed logical
source/field pairs for the administration selector. Each item contains only
`source_id`, `logical_field_ref`, and a display-only `display_name`; it never
discovers a database schema or returns physical table/column names, SQL,
credentials, or arbitrary filters. An empty list means the catalogue is
fail-closed: drafts can be saved but cannot be enabled and published with a
binding.

### `EntityRegistryBindingSource`

`GET /api/admin/entity-registry/binding-sources` returns every currently
enabled source in the governed runtime registry, including the knowledge
source. Each item has `source_id`, `display_name`, `source_type`, and
`binding_enabled`.

- `binding_enabled: true` means that source has at least one independently
  approved logical field and may appear as an active entity-binding selection.
- `binding_enabled: false` means that the source is visible for system
  consistency only. Knowledge sources are document-retrieval sources; they
  must not be treated as structured entity fields until a separate reviewed
  document-binding contract is introduced.

### `EntityDraft`

| Field | Type | Required | Meaning |
|---|---|---:|---|
| `entity_id` | string | yes | Immutable opaque entity identifier. |
| `revision` | integer | yes | Positive optimistic-lock revision. |
| `canonical_name` | string | yes | Owner-approved canonical display name. |
| `entity_type` | string | yes | Owner-approved logical entity-type key. |
| `aliases` | `EntityAlias[]` | yes | Draft aliases; an enabled entity needs at least one. |
| `source_bindings` | `EntitySourceBinding[]` | yes | Draft bindings; an enabled entity needs at least one. |
| `enabled` | boolean | yes | Whether the entity participates after publication. |
| `created_at` | RFC 3339 string | yes | Server timestamp. |
| `updated_at` | RFC 3339 string | yes | Server timestamp. |

### `EntityRegistryValidationResult`

| Field | Type | Required | Meaning |
|---|---|---:|---|
| `valid` | boolean | yes | Whether the candidate state can be published. |
| `blocking_issues` | `EntityRegistryValidationIssue[]` | yes | Deterministic publication blockers. |
| `warnings` | `EntityRegistryValidationIssue[]` | yes | Non-blocking safe diagnostics. |

`EntityRegistryValidationIssue` contains `code`, `path`, and `message`. The message must never contain secrets or physical-source details.

### `EntityRegistryRelease`

| Field | Type | Required | Meaning |
|---|---|---:|---|
| `release_id` | string | yes | Immutable opaque release identifier. |
| `release_version` | integer | yes | Monotonically increasing release version. |
| `content_sha256` | string | yes | SHA-256 of normalized snapshot content. |
| `entity_content_version` | string | yes | Entity-only content version derived from this immutable snapshot. It is one input to the complete runtime `source_binding_version`. |
| `entities` | `EntityDraft[]` | yes | Immutable entity snapshot. |
| `published_at` | RFC 3339 string | yes | Server timestamp. |
| `published_by` | string | yes | Actor identifier safe for administration audit. |
| `change_summary` | string | yes | Safe server-generated summary. |

### `EntityRegistryRuntimeState`

| Field | Type | Required | Meaning |
|---|---|---:|---|
| `active_release_id` | string or `null` | yes | Current published release pointer. |
| `active_release_version` | integer or `null` | yes | Current release version. |
| `entity_content_version` | string or `null` | yes | Active entity-only content version; null before a first release. QueryEnvelope uses the complete `source_binding_version`, not this component token. |
| `updated_at` | RFC 3339 string | yes | Pointer update timestamp. |

### Execution-only logical filter contract

This contract is server-internal and connector-neutral. It is compiled after
`ExecutionControlContext.assert_can_invoke` succeeds and before a future
business-data connector is called. It is not accepted from HTTP clients or an
LLM and does not contain SQL, physical tables or physical column names.

`EntityExecutionBindingRequest` contains the request-pinned
`source_binding_version`, requested source/entity IDs from the Execution node,
and authorized source/entity IDs from `ExecutionScopeBinding`.

`GovernedEntityFilter` contains exactly:

| Field | Meaning |
|---|---|
| `entity_id` | Authorized published entity ID. |
| `source_id` | Requested and authorized logical source ID. |
| `logical_field_ref` | Owner-approved logical data-dictionary field. |
| `match_value` | Published equality value for that logical source field. |

Resolution is all-or-nothing. Every requested entity must have an approved
binding for every requested source. A missing/disabled entity, unavailable or
mismatched version, unauthorized source/entity, unapproved logical field, empty
binding or conflicting binding returns a typed fail-closed outcome. It never
falls back to an unfiltered query.

No business connector is attached in Batch 6. A later connector-owned adapter
may translate `logical_field_ref` into a parameterized physical query, but it
must explicitly support this contract; otherwise it must return
`ENTITY_FILTER_CONNECTOR_UNAVAILABLE` without reading business data.

## Mutation requests

### `CreateEntityRequest`

`entity_id`, `canonical_name`, `entity_type`, `aliases`, `source_bindings`, `enabled`.

### `UpdateEntityRequest`

`revision`, `canonical_name`, `entity_type`, `aliases`, `source_bindings`, `enabled`.

`entity_id` is a path parameter and cannot be changed.

### `PublishEntityRegistryRequest`

`idempotency_key` is required. `expected_draft_revisions` is a required map from `entity_id` to positive revision; publishing fails rather than silently publishing a changed draft. `expected_active_release_id` is required and may be `null` only before the first publication; it provides compare-and-set protection for the active pointer.

### `ActivateEntityRegistryReleaseRequest`

`expected_active_release_id` is required and may be `null` only for the first activation. `reason` is required and audit-safe. The release ID is a path parameter.

## Implemented administrative HTTP surface

| Method | Path | Success | Failure semantics |
|---|---|---:|---|
| GET | `/api/admin/entity-registry` | 200 | 401 unauthenticated; 403 not administrator; 503 registry unavailable |
| GET | `/api/admin/entity-registry/entities` | 200 | 401, 403, 503 |
| GET | `/api/admin/entity-registry/binding-options` | 200 | 401, 403, 503 |
| GET | `/api/admin/entity-registry/binding-sources` | 200 | 401, 403, 503 |
| POST | `/api/admin/entity-registry/entities` | 201 | 401, 403, 409 duplicate entity, 422 invalid body, 503 |
| PATCH | `/api/admin/entity-registry/entities/{entity_id}` | 200 | 401, 403, 404 absent entity, 409 stale revision, 422 invalid body, 503 |
| POST | `/api/admin/entity-registry/validate` | 200 | 401, 403, 422 invalid body, 503 |
| POST | `/api/admin/entity-registry/publish` | 201 | 401, 403, 409 stale/no-change/idempotency conflict, 422 validation blocker, 503 |
| GET | `/api/admin/entity-registry/releases` | 200 | 401, 403, 503 |
| POST | `/api/admin/entity-registry/releases/{release_id}/activate` | 200 | 401, 403, 404 absent release, 409 pointer conflict, 422 invalid body, 503 |

The root response contains `runtime_state` (null before the first release) and
the deterministic publication `preview`. Publishing returns the immutable
`release`, the resulting `runtime_state`, and an `idempotent_replay` marker.

Batch 7/8 implement this HTTP surface and the existing `/admin/dictionaries`
management page. They do not attach a business database or invent a production logical
field catalog. The real Container approves only logical sources already enabled
in the governed runtime registry and denies every logical entity field until an
owner-approved catalog adapter is supplied. Administrators can safely maintain
drafts and inspect validation, while a draft containing an unapproved source or
field is blocked with HTTP 422 and cannot become active. HTTP contract tests use
an in-memory approved catalog solely to verify the generic publish/rollback
workflow.

## Cross-layer invariants

1. A QueryEnvelope binds one `source_binding_version`; registry resolution and ScopeGrant read that immutable snapshot, and any Execution node that requests entity filtering must compile from the same version before invoking a connector.
2. A draft can never change a request's entity result.
3. A resolved entity does not itself grant access; source/entity authorization and Execution allowlists remain mandatory.
4. Execution receives only approved logical bindings and may not translate client/model text into physical schema or SQL.
5. The generic Batch 6 compiler performs no business-database access. Enabling the registry does not by itself activate a sales or logistics connector.

## Batch 9 conformance boundary

The frozen catalogue is `tests/evaluation/entity_registry_frozen_eval_v1.jsonl`.
It binds nine safe scenarios to real pytest guards: unregistered entity,
draft-only invisibility, published resolution, authorization denial, logical
filter compilation, disabled-release rollback, grade-like unknown input,
direct answer, and feature-off rollback. The catalogue contains no customer
query, production entity mapping, physical field or connector configuration.

The acceptance chain ends at `GovernedEntityFilter`. The test-only approved
catalog uses synthetic identifiers and proves contract/version consistency; it
does not prove that a sales or logistics database accepts the filter. The real
Container uses a deny-all logical-field catalogue by default. The independently
gated `FF_V2_ENTITY_REGISTRY_SALES_CUSTOMER_BINDING_V1` slice may expose only
the already owner-approved `sales_lf_2024_2025` / `sales_customer` logical
pair; all other fields remain blocked until their semantics and connector-owned
parameterized support are approved.
