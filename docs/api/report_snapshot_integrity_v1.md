# Report Snapshot Integrity v1

## 1. Purpose and boundary

This contract keeps immutable report reads fail-closed without allowing one invalid row to take down the report collection. It applies to report list, detail, preview, HTML preview, export creation, export status, and export download.

Integrity validation is a mandatory data-control boundary, not a feature-flagged capability. The validator never rewrites an existing snapshot, recomputes and persists a replacement hash, deletes a row, or silently treats an unknown payload as valid.

## 2. Authorization order

Every protected report route evaluates controls in this order:

1. Authenticate the session. Missing or invalid identity returns `401`.
2. Require `report.read` for list/detail/preview or `report.export` for export/status/download. Missing capability returns `403`.
3. Read payload-free metadata and enforce ownership/resource scope. A caller outside the scope receives `403` without learning whether the payload is valid.
4. Resolve existence. An authorized lookup of an unknown identifier returns `404`.
5. Load and validate immutable content. An authorized lookup of an invalid snapshot returns the safe `409` contract below.

The list route applies ownership filtering to payload-free metadata before it parses snapshot content. Only callers with `system.audit.read` receive the controlled invalid-row count.

## 3. Read classifications

The storage adapter emits one typed result per row:

- `VALID_CURRENT`: validates against the current snapshot model and its canonical hash.
- `VALID_HISTORICAL`: matches an explicit, read-only historical model and the canonical hash used when it was frozen.
- `INVALID`: retained in storage but excluded from ordinary list results and blocked from all read/export surfaces.

Internal reason codes are limited to:

- `LEGACY_SCHEMA_MISCLASSIFIED`
- `CANONICALIZATION_VERSION_DRIFT`
- `SERIALIZATION_MISMATCH`
- `IMMUTABLE_FIELD_MUTATED`
- `PAYLOAD_CORRUPTED`
- `UNKNOWN_INTEGRITY_FAILURE`

These reason codes are audit/operator data. They are not returned to ordinary clients.

## 4. Historical V3 compatibility

The first `report-snapshot.v3` writer embedded an authorization reference without `authorization_revision` and `authorization_revalidate_at`. Those snapshots remain valid only when all of the following hold:

- the row schema is exactly `report-snapshot.v3`;
- the row identifier, payload identifier, row hash, and payload hash agree;
- the raw stored payload reproduces its canonical hash without injecting current defaults;
- the payload matches the exact historical authorization shape and all other V3 semantic validation succeeds.

The historical model is read-only. New writes always use the current V3 model. Unknown or near-match shapes are not routed through the historical validator.

Historical nested `answer-view-model.v2` payloads may predate the optional
`report_summary` field. Their serializer preserves that omission only when the
field was absent and its value is `None`; it does not insert a new null into the
frozen hash input. Explicit null and non-null summaries remain hash-significant.
The current writer explicitly supplies this field and retains its existing hash.
Raw stored hash checks, all nested semantic checks, and reference closure remain
mandatory. Unknown fields, injected nulls, removed explicit nulls, or modified
child values cannot use this compatibility rule to bypass validation.

## 5. Canonical hash rules

Canonical hashing uses the shared canonical JSON implementation:

- UTF-8 and `ensure_ascii=false`;
- object keys sorted; insignificant JSON whitespace removed;
- null values retained;
- Pydantic JSON representations used for date/time and decimal values;
- array order retained and therefore hash-significant;
- `schema_version` and `content_hash` excluded from the V3 hashed payload.

For a persisted V3 row, validation first checks the raw stored payload hash. Current or historical Pydantic validation then verifies the corresponding semantic contract. This prevents model defaults from changing the meaning of an older immutable payload.

## 6. HTTP behavior

`GET /api/reports` remains a JSON array and returns `200` when at least one authorized row is invalid. Valid current and valid historical snapshots are returned; invalid snapshots are excluded.

For callers with `system.audit.read`, the response may include:

```http
X-Report-Integrity-Failure-Count: 2
```

The header is omitted for ordinary users.

An authorized direct read or export of an invalid snapshot returns:

```json
{
  "detail": {
    "code": "REPORT_SNAPSHOT_INTEGRITY_FAILED",
    "message": "报告完整性校验失败，当前不可查看或导出"
  }
}
```

The status is `409 Conflict`. The response must not include the payload, stored/recomputed hashes, filesystem paths, database details, stack traces, or internal reason code.

## 7. Audit and isolation

An invalid snapshot emits the audit event `report_snapshot_integrity_failed`. The event records the report identifier, validator version, actor identifier, and controlled reason code. It never records report content or hashes.

Events are deduplicated by `report_snapshot_id + validator_version`, using a deterministic request identifier and the existing outbox. Repeated list/detail requests do not create an audit storm.

Isolation is logical and read-time: the invalid row remains immutable in the report table, does not appear as a normal report, and cannot be previewed or exported. No quarantine copy or destructive migration is performed.

## 8. Operator diagnosis and recovery

Diagnosis must use a read-only database connection and report only redacted metadata: schema bucket, classification counts, safe reason code, and at most short hash prefixes when explicitly needed. Report bodies must not be printed.

Recovery is a separate, owner-approved operation:

1. back up the database;
2. identify the original writer/schema/canonicalization rule from source history;
3. add an explicit historical reader when the original immutable payload is provably valid; or
4. regenerate a new report snapshot through the normal governed pipeline when the payload is actually damaged.

Existing rows and hashes are never repaired in place. The current implementation needs no Alembic `0036` revision because existing metadata, payload, and outbox columns are sufficient.

## 9. Rollback

Code rollback removes the list isolation and historical reader only after confirming no historical V3 rows depend on them. Database rollback is not required because this change performs no schema migration and no data mutation.
