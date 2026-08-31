# Knowledge-base logical warehouse isolation v1

## Status

Accepted by the owner on 2026-08-28 through the request to repair the audited isolation defects.

## Context

Knowledge bases must behave as independent logical warehouses: a file lifecycle change in one KB must not mutate, publish, retrieve, profile, count, or delete data in another KB. The current release-v1 model already scopes immutable content, index, profile, and release objects by `kb_id`, but nine live KBs still use compatibility state. The legacy `kb_default` vector collection currently contains rows for six KBs, while the management UI combines ingestion jobs, candidate documents, and active-release documents. Profile suggestions identify their candidate content version, but the one-click publish request does not prove that the administrator reviewed that same candidate.

## Decision

1. A KB is one logical aggregate rooted at `kb_id`; physical database sharing is allowed only when ownership is stored in first-class columns and every KB operation is scoped and fail-closed.
2. Candidate review and publish use optimistic concurrency over both the KB active-release state and the exact candidate `(content_version_id, manifest_hash)`.
3. Management projections keep ingestion tasks, candidate content, and active release state separate. File rows are never synthesized into task rows.
4. SQLite vector identity becomes `(collection, kb_id, record_id)`. KB-filtered retrieval applies the KB predicate in SQL before scoring and then retains the existing metadata/lineage recheck.
5. Missing or contradictory KB provenance is rejected. Compatibility fallbacks may not assign the requested KB to an unowned record.
6. Derived-artifact cleanup is reference-aware and dry-run by default. It may delete only rows that are outside every current job/document/release binding and only after an explicit apply operation.
7. Migrated KBs continue to use immutable release collections. `kb_default` is a compatibility source only and cannot become the active artifact of a release-v1 KB.

## Consequences

### Positive

- A record ID collision between two KBs cannot overwrite the other KB's vector row.
- Stale profile confirmations fail before index build or activation.
- Management counts have an explicit lifecycle meaning.
- The database performs the first KB filter instead of relying solely on JSON metadata and caller discipline.

### Negative

- The vector table requires an Alembic rebuild migration.
- Existing integrations must include candidate identity in publish requests.
- Legacy derived rows require a controlled cleanup/migration window rather than an unscoped clear.

### Neutral

- ProfileIndex remains a shared routing artifact because it stores composite KB/profile membership and grants no permission.
- Separate physical databases remain an optional tenant/legal boundary, not the default unit for every KB.

## Failure and rollback

- Candidate mismatch returns `KNOWLEDGE_BASE_WORKFLOW_CONFLICT` without creating indexes, profiles, or releases.
- Vector migration downgrade restores the legacy key shape only when record IDs are unique across KBs; the upgrade checks this invariant before rebuilding the table.
- Cleanup remains dry-run unless explicitly applied. Active and retained release collections are never cleanup candidates.

## Alternatives considered

- **Application filters only:** rejected because one omitted `where` predicate has a multi-KB blast radius.
- **One physical database per KB:** rejected as unnecessary operational duplication for the current single-workspace product; reserved for stronger tenant or legal isolation.
- **Immediate deletion of all staging data:** rejected because candidate and retained release artifacts are rollback assets.

## References

- `docs/api/knowledge_base_release_snapshot_v1.md`
- `docs/architecture/system_operating_guide.md`
- `.planning/2026-08-28-kb-isolation-architecture-audit/findings.md`
