# ADR: typed safe Trace lineage v1

Status: accepted for QR-04.

## Decision

Trace is a cross-cutting control-plane capability shared by the four-layer
runtime. It attaches at the `ObservabilitySink.record_span` extension point;
layers emit typed safe projections and never call a provider-specific logger.
There is one parent-child chain per request, using the same request/trace ID
carried by SSE and downstream adapters.

The ordered stage registry includes future contract stages, but runtime code
writes a stage only after the corresponding operation actually happens. This
prevents QR-04 from fabricating QueryEnvelope, authorization, RoutePlan shadow,
Execution, Evidence, or Analysis success before those boundaries are live.

## Data boundary

Ordinary Trace stores identifiers and bounded aggregates only. The writer
accepts `LineageProjection`, Pydantic forbids extra fields, and `SpanRecord`
revalidates lineage attributes so direct construction cannot bypass the
boundary. Trace does not read another data source, store a replay payload, or
expand actor/source/entity/row/field permissions.

## Rollout

- Runtime switch: `FF_V2_TRACE_LINEAGE` (typed default `false`).
- Dependency: `FF_V2_OBSERVABILITY=true` and a configured sink.
- Local verification intent: `true`; example/deployment-safe default: `false`.
- Rollback: set the switch to `false` and restart the API. Existing legacy
  spans, logs, SSE events, citations and data controls remain active.

## Consequences

The chain can reconstruct the order and failure parent of all currently
executed stages without retaining answer-adjacent payloads. Later modules add
their own real stages through the same recorder. Restricted Replay (QR-05) and
external Trace Export (P11) remain separate because they require independent
retention, authorization, encryption and secret-management gates.

Contract: `docs/api/trace_lineage_v1.md`.
