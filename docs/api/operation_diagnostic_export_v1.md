# Operation Diagnostic Export V1

Owner approval: integrated execution plan §20.3, 2026-10-22. This extends the existing control-plane export
endpoint, not the runtime layers or P11 trace platform. Existing badcases/queries/audit exports retain their contracts.

`POST /api/admin/exports` accepts this one additional shape:

```json
{"kind":"operation_snapshot","fmt":"json","requestId":"request-identifier"}
```

Exactly one request ID and JSON format are required; no extra fields, batch size, free text or destination.
Requires an active interactive session with existing `system.audit.read` and a trusted Origin.
A deployment key cannot replace the session. Missing request returns 404; permission failure 403;
disabled/unavailable/mandatory audit failure returns 503. No file is returned if its audit cannot be committed.

The existing `OperationSnapshotService.detail` supplies the authoritative typed snapshot. A separate explicit
projection outputs `schema_version=operation-diagnostic-export.v1` and only:

- `request_id`, `trace_id`, `generated_at`, `overall_status`;
- runtime `release_id`, `configuration_version`, `capability_registry_version`, `data_profile_version`,
  `source_binding_version`, `policy_snapshot_version`, `index_versions`;
- five stages: `layer`, `status`, nullable `duration_ms`, typed `reason_codes`, existing numeric metrics
  (`name`, nullable `value`, `unit`);
- availability: `source_kind`, `status`, `reason_codes`.

Unknown fields and nested attributes are never serialized wholesale. No artifact references, source identities,
resource names/paths, query, answer, prompt, Evidence body, attachment text or secret is exported.
Missing measurements remain null/not_recorded; no estimated zero, token count, cost or performance claim is added.

The JSON response uses a fixed `operation-diagnostic.json` attachment filename and `Cache-Control: no-store`,
`Vary: Cookie`. It is generated on demand without a server export file or an external upload. Audit contains
actor/request/time/outcome and the export schema version, following existing account-audit retention.

`FF_V2_OPERATION_SNAPSHOT_EXPORT_V1`: code/example false; current local `.env` and local YAML true.
Requires existing admin UI/API, OperationSnapshot service and durable identity audit. API reload loads the flag.
Rollback: flag-off and reload; the original diagnosis view and legacy exports continue. No new table is required
for export itself, but the same source version requires the current control-plane schema revision.

Consumers: existing Traces page and console API helper. Canonical Python projection:
`domain/observability/operation_diagnostic_export.py`; TypeScript: `packages/shared-types/src/operation-snapshot.ts`.
Tests: `test_operation_diagnostic_export_v1.py`, existing OperationSnapshot tests, TracesPage tests and real isolated
browser download. Full request capture or broad diagnostic bundles are outside this approval.
