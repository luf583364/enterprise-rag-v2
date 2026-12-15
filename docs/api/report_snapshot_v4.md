# ReportSnapshotV4

`ReportSnapshotV4` is the immutable contract for governed daily, weekly, and monthly report artifacts. It is an additive successor to `ReportSnapshotV3`; V2 and V3 readers and writers remain compatible.

## Ownership and status

The contract belongs to Delivery and freezes already verified upstream results. It does not retrieve data, execute tools or SQL, recalculate metrics, create citations, render files, persist records, or send notifications. Runtime wiring, storage, rendering, export, and transport remain separate rollout tasks.

Schema version: `report-snapshot.v4`.

## Required business identity

- `report_family` is the typed family `sales_standard_v1`, `logistics_standard_v1`, or `ad_hoc`.
- `report_profile_ref` binds the exact governed definition/profile revision and hash. In the first rollout this is the single profile-definition identity; the referenced Delivery plan binds the exact template/presentation closure used for rendering, so V4 does not duplicate a second template reference.
- `revision` and `supersedes` form one immutable version chain. Revision 1 has no predecessor; every later revision references the immediately preceding V4 revision of the same `report_snapshot_id`.
- `presentation_snapshot` freezes the Delivery-owned KPI display values, governed tables, verified narratives, and their existing Citation IDs. It is part of `content_hash`; it never contains a newly inferred metric or Citation.
- Frozen table cells allow only strings, integers, booleans, and null. Delivery serializes finite `Decimal`, `date`, and `datetime` values to stable strings before freezing; binary floating-point values are rejected.

## Period contract

`reporting_period` records a `day`, `week`, or `month` granularity and one of these modes:

- `completed`: a completed governed period.
- `current_to_date`: the primary half-open window ends exactly at `data_as_of`. The previous-period comparison starts at the prior natural period boundary and maps the same local wall-clock progress. If that boundary is missing or ambiguous because of DST, or the prior month is too short, resolution returns typed `REPORT_CURRENT_TO_DATE_COMPARISON_UNAVAILABLE` instead of shifting or widening the window.
- `exact`: an explicitly supplied half-open window.

Every window uses timezone-aware `start_at` and `end_at_exclusive` values. Comparison windows cannot overlap the primary window or one another. The effective timezone must match the reporting-period timezone.

## Frozen audit closure

V4 retains the V3 audit closure and makes the five-layer artifacts explicit:

- server-owned creator role and active `ScopeGrantRef`;
- exact `RequestRef` and `RuntimeLineageRefV1`;
- exact DataProfile refs and source-binding versions;
- metric and dimension definition versions;
- optional source ReportSnapshot refs;
- aligned exact refs, revisions, and hashes for `AnalysisOutput`, `VerifiedAnalysisSnapshot`, Evidence citation catalogs, and Delivery plans;
- `data_as_of`, limitations, quality, freeze time, and a canonical SHA-256 `content_hash`.
- the bounded `presentation_snapshot` produced from the same aligned Analysis/Citation/Delivery closure.

`quality` is `complete` or `limited`. A limited snapshot must state at least one typed `AnalysisLimitationV1`. Complete snapshots may retain informational limitations for audit history; the quality value therefore does not erase upstream limitation records.

## Validation and client projection

`GET /api/reports/export-jobs` includes `report_title` from the authorized frozen
version bound to each export. The report center and download names use its reporting
period and subject, including for historical snapshots. Downloads append the version
and format (for example, `2025年6月销售经营月报_r1.xlsx`). Legacy audit CSVs keep the
`_审计快照` suffix. Reading an existing export does not rewrite its bytes or storage path.

Unknown fields and mutation are forbidden. Deserialization recomputes the canonical payload hash and fails closed on tampering. It also rejects mismatched creator/request identity, inactive creator authorization, mismatched runtime DataProfile or source-binding closure, misaligned layer refs, duplicate refs or semantic definitions, invalid supersession, ambiguous windows, and inconsistent `data_as_of`.

The first projection validates the exact AnalysisOutput, VerifiedSnapshot, CitationCatalog, and DeliveryPlan closure and requires its projected presentation to equal `presentation_snapshot`. A recovery projection may then rebuild the same render model from the hash-validated V4 payload alone. Recovery does not recalculate values, resolve new evidence, or remap Citation identity.

`ReportSnapshotSummaryV4` is the allowlisted client projection for report-center metadata. It exposes family, revision, period, effective locale/timezone/currency, quality, limitation codes, `data_as_of`, and freeze time. It excludes actor, authorization, upstream refs, lineage hashes, and the internal content hash.
