# Knowledge-base baseline eligibility (2026-08-16)

This report is the read-only Batch 4C audit of the local SQLite knowledge-base
state. It records eligibility; it does not authorize a write and it does not
claim that any existing knowledge base has a complete Release v1.

## Global result

- The original read-only audit used migration head `20260815_0025`. The current
  repository head is `20260816_0026`; the Batch 2 pilot restored the approved
  0025 backup into an isolated profile and upgraded only that clone to 0026.
- Eight registered knowledge bases remain `migration_state=legacy`, with
  `row_version=0`, no active Release pointer, and no versioned content,
  revision, profile, Release, or activation-event rows.
- No legacy vector collection has the required ContentVersion, Revision,
  manifest, and artifact-hash lineage. The two legacy index rows for `xlsx`
  are therefore not importable as DocumentIndexVersion v1.
- All 379 legacy TableFact rows lack a version binding and must be rebuilt.
- No knowledge base has a human-approved ProfileVersion.

Consequently, no existing knowledge base is eligible for a complete baseline
Release or activation. Four are eligible only for a content-baseline plan;
indexes, TableFacts, approved profiles, the shared ProfileIndex, and the Release
must still be built and validated by the normal Batch 3 path before activation.

## Per-knowledge-base decision

| Knowledge base | Content evidence | Decision |
| --- | --- | --- |
| `PP` | 14 ready/enabled jobs; 14 raw files; every actual SHA-256 equals the recorded hash | Content-baseline candidate only; rebuild indexes and obtain profile approval |
| `xlsx` | 1/1 ready raw file and hash match; isolated 0026 clone baseline plan `004a24d1bf0f2232274f77e8adb06109ddb4120b60e2dd7b5261152146258665` passed 16 checks and was approved | Baseline replay, approved ProfileVersion, rebuilt candidate indexes, single-member ProfileIndex, ready Release, Owner-approved CAS activation, and post-restart Validator passed in isolation; active Release v1, row version 1; the legacy active index was not imported |
| `xls和xlsx` | 1/1 ready raw file and hash match | Content-baseline candidate only; rebuild indexes and obtain profile approval |
| `知识库` | 15/15 ready raw files and hash matches | Content-baseline candidate only; rebuild indexes and obtain profile approval |
| `kb1` | One of two ready jobs has no provable raw/hash pair; legacy vector/TableFact membership also disagrees with the job set | Blocked; do not omit the unprovable document or guess its history |
| `pdf` | Job/raw/hash drift, one failed job, two missing recorded hashes, and 12 unregistered raw files | Blocked; requires an owner-reviewed disposition plan |
| `smoke` | Deleted and empty | Do not import |
| `word` | Deleted and empty | Do not import |

## Safe operating rule

Baseline processing is deliberately split into `validate` and `apply`:

1. `validate` is read-only and produces a canonical plan plus `plan_hash`.
2. A human reviews that exact plan.
3. `apply` requires both the plan and the expected hash, revalidates the current
   KB row, exact job set, raw SHA-256 values, and absence of partial v1 lineage,
   then imports only Document, Revision 1, and ContentVersion 1.
4. The active Release pointer, KB row version, migration state, legacy vectors,
   legacy TableFacts, profiles, Releases, and activation events remain unchanged.

There is no bulk `--all` write mode. A failed validation or drift check is a
hard stop for that whole knowledge base, not permission to import a partial
manifest.

After an exact plan has already committed, a repeat apply is an idempotent
readback: the service verifies the frozen ContentVersion, Documents, and
Revisions and returns the original result. This does not require mutable legacy
raw files to remain unchanged forever and does not treat later, normal derived
index/profile lineage as a baseline conflict.

## 2026-08-17 xlsx pilot checkpoint

The first real-content pilot completed its approved baseline apply and
idempotent replay, an Owner-approved ProfileVersion, rebuilt immutable
document/table-fact candidates, an exact single-member ProfileIndex, and a
ready candidate Release whose Validator result is `valid`. The Owner then
approved its first CAS activation. After an API restart, the Validator again
returned `valid`, the KB authority row was `release_v1` with row version 1, and
exactly one ActivationEvent existed. Its clone is at Alembic 0026 with
`integrity_check=ok`, zero foreign-key violations, an exact 107-file restore
match, and an unchanged default-database hash. Batch 2 is complete; Batch 3
request-pinning and rollback acceptance have not started. The full
logical-ID/hash record and Owner gates are in
`docs/reports/2026-08-17-xlsx-kb-release-pilot.md`.
