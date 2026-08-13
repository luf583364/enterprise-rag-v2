# Governed report narratives v1

## Status

Accepted for owner verification behind a default-off runtime flag.

## Context

The formal report renderer supports optional prose beside charts and tables, but the
first visual fixture supplied that prose through an untyped
`source_snapshot.report_narratives` dictionary. Production Delivery flattened verified
Summary and Key Findings into one string, so the visual capability was not available on
the real `Analysis -> Delivery -> ReportSnapshot` path. Allowing the renderer or Delivery
to write new prose would violate Claim verification and create a second source of truth.

## Decision

Add `ReportNarrativeSnapshotV1` at the Delivery-to-report boundary. The projection copies
existing `SummaryBlockV1` and `FindingItemV1` text verbatim and preserves Claim, Citation,
Evidence, a Claim-text hash, and optional Data View IDs. Delivery assigns only a semantic report placement;
it does not summarize, calculate, infer, or call a model. The renderer reads the typed
snapshot and never reads free-form narrative metadata.

The capability is guarded by `FF_V2_GOVERNED_REPORT_NARRATIVES_V1`, requires
`FF_V2_DELIVERY_VIEW_MODEL_V1`, and is enabled only in the local verification profile.
The safe example profile remains off. Disabling the flag restores the prior flat
`ReportSnapshot.narrative` projection while preserving historical typed snapshots.

## Consequences

- Verified prose can fill report pages without creating unverified claims.
- A dimension narrative requires an exact Data View binding; ambiguous findings remain
  in the executive section.
- Report snapshot content hashes now include the typed narrative list when non-empty.
- SQLite stores the typed list in `narratives_snapshot_json`; migration downgrade removes
  only that optional column.
- `FindingItemV1` now carries its exact Evidence IDs so Claim-to-Citation-to-Evidence
  closure can be validated before the report projection. This additive field is mirrored
  in shared types; the `answer_view` SSE event name and envelope stay unchanged.
- A future AnalysisOutput/Delivery/AnswerView v2 may promote richer semantic narrative
  roles without breaking this boundary.
- A report-request Analysis Directive switches the existing Delivery projection to the
  artifact surface. The chat endpoint consumes that typed Answer View and persists one
  ReportSnapshot through `ReportService.save_from_answer_view`; ordinary chat remains on
  the chat surface and does not create a report.
- The user-facing Answer View remains `pending` while the immutable snapshot is saved.
  Only a successful save promotes it to `ready`, replaces its reference with the real
  report ID/hash, and enables formats backed by their runtime flags. Persistence failure
  degrades the report artifact and records an audit event without discarding the text
  answer.
- Repeated delivery of the same deterministic report ID is idempotent only when its
  content hash is identical; an ID collision with different content fails closed.
- `ReportDeliveryFinalizerV1` owns persistence and the terminal Answer View transition;
  the API transport only invokes it. Delivery observability records the exact terminal
  ViewModel hash returned by the consumer, not the provisional pending hash.

## Alternatives considered

- Store arbitrary text in `source_snapshot`: rejected because it is untyped and duplicates
  Claim/Citation identity.
- Add layout placement to Analysis Claims: rejected because Analysis must remain
  presentation-neutral.
- Publish simultaneous AnalysisOutput, DeliveryPlan, AnswerView, and SSE v2 contracts:
  deferred because it is too broad for the requested verification batch.
