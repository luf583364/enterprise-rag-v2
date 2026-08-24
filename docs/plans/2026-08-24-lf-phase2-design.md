# LF Phase 2 frozen-contract design

## Scope

Phase 2 extends the approved LF vertical slice without publishing another
runtime contract. `QuerySpecV2`, `GovernedAnalyticsExecutionInputV2`,
`AgentRunStateV4`, `VerifiedAnalysisSnapshotV3`, and `AnswerViewModelV2` remain
the only runtime contracts used by this path.

The batch contains only:

1. an exact comparison of one approved metric across exactly two complete
   natural months;
2. a fixed sales monthly report;
3. a fixed sales/logistics side-by-side report;
4. HTML, PDF, XLSX, and CSV projections from one frozen analysis result; and
5. a safe ordinary-user projection of limitations and citations.

DA-9, delivery effects, a new Outbox, a new State, a second orchestrator, new
Evidence/Citation pipelines, arbitrary report sections, fulfillment ratios,
and sales/logistics quantity gaps are outside this batch.

## Comparison

Execution continues to run one catalogued monthly query over one bounded
two-month interval. The existing V2 Evidence and fact verification paths must
produce exactly two present monthly observations for the same metric,
definition, QuerySpec, source/profile/binding, status policy, dimension,
timezone, unit, and data watermark.

Analysis derives two existing `CalculationLineageV3` registered-formula
entries inside the same `VerifiedAnalysisSnapshotV3`:

- `period_absolute_change = current - baseline`;
- `period_percent_change = (current - baseline) / baseline * 100`.

All values are `Decimal`. The stored percentage is quantized to four decimal
places with `ROUND_HALF_UP`; Delivery formats ordinary display to two decimal
places. A zero baseline makes percentage change undefined: absolute change is
retained and the snapshot/output carries a safe limitation. No contribution,
TopN, structure, price-volume, or causal calculation is permitted.

## Reports and exports

`ReportSnapshotV3` is a Delivery/report freeze contract, not a new runtime
pipeline. It binds one exact `VerifiedAnalysisSnapshotV3` and freezes the
reporting period, creator role provenance, Metric/Dimension/DataProfile and
SourceBinding versions, `data_as_of`, and limitations.

Only two server-selected report shapes are allowed:

- fixed sales month: sales order count, sales amount total, actual payable,
  plus monthly trend;
- fixed sales/logistics side-by-side: the three sales metrics alongside
  shipment count and outbound tonnes.

One deterministic builder projects the frozen snapshot into the existing
`ReportRenderModel`; the existing HTML/PDF/XLSX/CSV renderers consume that same
model. Renderers cannot query data, invent sections, or alter numeric lineage.
No new persistence or external-send effect is introduced.

## Safe presentation

Ordinary-user Delivery components show stable business labels and safe
messages. They do not print limitation codes, reason codes, citation IDs,
Evidence IDs, source-label keys, table IDs, hashes, or query lineage. Existing
administrator Trace surfaces retain the technical lineage unchanged.

## Rollback and acceptance

The existing `FF_V2_SALES_LOGISTICS_ANALYTICS_V1` remains the runtime rollback
boundary. Turning it off preserves the previous compatibility path. Acceptance
requires deterministic unit/contract tests, renderer equality against one
snapshot/render hash, frontend safe-presentation tests, and existing focused
regressions. DA-9 is deliberately not run in this batch.
