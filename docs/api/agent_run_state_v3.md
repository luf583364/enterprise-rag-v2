# AgentRun State V3

Status: implemented domain contract; not wired to runtime traffic.

## Schemas

Current V4 compatibility (2026-10-20): `AgentRunStateV4` reuses this reducer and
accepts original `query-envelope.v3` and `structured-data-query-envelope.v1`
references in addition to v1. `AgentRunStateV3` remains v1-only. All request
hash, scope and runtime lineage checks still apply; no network context is
removed or rehashed as v1. See
`../decisions/2026-10-20-inline-analytics-network-v3-compatibility.md`.

```text
agent-run-state.v3
agent-run-state-patch.v3
```

V3 preserves the single macro lifecycle:

```text
Query Routing -> Execution -> Evidence -> Analysis -> Delivery
```

It does not define another scheduler. Execution capabilities continue to use
the existing `PlanExecutor` micro-DAG when the future runtime adapter is wired.

## Safe checkpoint shape

`AgentRunStateV3` stores control data and immutable references only:

```text
state_id / agent_run_id / revision / parent_revision_ref
lifecycle / next_action / budget_state / control_state
request_ref
query_envelope_ref
context_packet_ref?
route_plan_ref?
pending_route_state_ref?
analysis_directive_decision_ref?
analysis_directive_ref?
execution_plan_ref?
execution_input_ref?
execution_control_context_ref?
scope_grant_ref?
runtime_lineage_ref
knowledge_base_snapshot_ref?
execution_batch_refs[]
evidence_bundle_ref?
citation_catalog_ref?
delta_requirement_ref?
analysis_input_ref?
analysis_output_ref?
delivery_plan_ref?
answer_view_ref?
report_snapshot_ref?
persisted_delivery_ref?
emission_ref?
reason_codes[] / safe_errors[] / created_at / updated_at
```

All fields ending in `_ref` that identify a full artifact use
`VersionedArtifactRefV1`. `request_ref` and `scope_grant_ref` remain bounded
value-object references. Runtime provenance is exactly one
`RuntimeLineageRefV1`; V3 has no legacy `RuntimeRef`.

## Required closure by stage

| Stage | Required references |
|---|---|
| created/routing | Request, QueryEnvelope, RuntimeLineage |
| route_ready | ContextPacket, RoutePlan, ScopeGrant, Directive decision and Directive |
| executing and later | ExecutionPlan, GovernedMonthlySalesExecutionInputV1, ExecutionControlContextV2 |
| execution_ready and later | at least one ExecutionResultBatchV2 |
| Evidence decision and later | GovernedEvidenceBundleV2 and EvidenceCitationCatalogV2 |
| Analysis start and later | AnalysisInputV2 |
| Analysis complete and later | AnalysisOutputEnvelopeV2 |
| Delivery complete and later | DeliveryPlanV2, AnswerViewModelV2, and ReportSnapshotV2 |
| persisted and later | persisted Delivery artifact |
| completed | emission artifact |

Clarification remains a Routing terminal and requires ContextPacket and
RoutePlan only. Refused, cancelled, and failed terminals preserve the safe
references already produced but do not fabricate later-layer artifacts.

## Patch rules

`AgentRunStatePatchV3` is revision-bound and artifact-first:

```text
produce -> artifact store put -> validated VersionedArtifactRefV1 -> patch
```

- revisions increase by exactly one;
- the parent ref identifies the immediately previous `agent-run-state.v3`;
- identical idempotency replay is a no-op, conflicting replay fails;
- Query Routing alone writes Directive sidecar refs;
- Execution alone writes the ExecutionPlan, governed Execution input, and
  Execution control context refs;
- Evidence alone writes the Citation Catalog ref;
- Delivery alone writes the Report Snapshot ref;
- budgets and authorization never expand;
- cancellation cannot be cleared;
- only one bounded Delta may advance ExecutionPlan, governed Execution input,
  Execution control context, Evidence Bundle, and Citation Catalog by one
  immutable revision; the three Execution refs advance together;
- artifact schema version cannot change during a revision advance.

## Compatibility and current limitations

V2 and V3 are separate parsers. No V2 state is silently upgraded, and no V3
state is projected into V2. The future runtime adapter must use the same macro
dispatch loop; this contract does not authorize a second orchestrator.

The current in-memory Artifact Resolver is neither durable nor large enough
for the measured 120-month analytics artifacts. V3 therefore does not claim
restart recovery or production cutover readiness. Container, ChatService,
feature flags, configuration mirrors, SSE, and frontend contracts are outside
this batch.
