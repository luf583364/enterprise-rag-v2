# ADR: Passive Analysis Shadow v1

## Status

Accepted for local Shadow verification. Primary cutover is not approved.

## Context

The repository already has a governed Evidence Bundle, sufficiency decision,
Evidence -> Analysis handoff, structural candidate strategy, Claim verification
and immutable v2 Snapshot. They were not connected to real captured results,
and their behavior could not be inspected from the operations console.

Designing an interface around individual failed questions would couple Analysis
to query wording, document formats or backend providers. It would also make a
future graph migration harder.

## Decision

1. Analysis accepts only `AnalysisInputV1`, which binds:
   - one sealed `GovernedEvidenceBundle`;
   - its `EvidenceSufficiencyDecision`;
   - one Routing-owned `AnalysisDirective`;
   - an Analysis budget and immutable lineage.
2. `EvidenceBundleReader` is a pure read facade over requirements, admitted
   items, coverage, conflicts, subjects and typed dimensions.
3. `AnalysisPassiveShadow` reuses the single EE-13 result. It does not invoke a
   source or model and cannot alter Legacy output.
4. The operations console exposes persisted Analysis stage projections and
   the verified Snapshot through an admin-only comparison API.
5. RoutePlan currently lacks a first-class AnalysisDirective. During Shadow,
   the resolver maps governed goal types to analysis kinds and inventories
   comparison dimensions only from admitted typed Evidence. It never parses
   the query. This fallback is visibly reason-coded and is not approved for
   primary cutover.

## Consequences

Positive:

- heterogeneous DB, analytics and document Evidence enter the same Analysis
  port;
- failures are attributable to Routing, Evidence, Analysis or budget;
- the owner can inspect real Shadow output before cutover;
- current services can become graph nodes without changing contracts.

Costs:

- one new SQLite comparison table and admin API;
- verified output has a bounded retention period;
- the current RoutePlan/AnalysisDirective gap remains and must be addressed
  before primary cutover;
- Delivery and dynamic output budgets are deliberately unchanged.

## Rollback

Set `FF_V2_ANALYSIS_SHADOW_V1=false` and restart the API. EE-13 and the Legacy
answer path remain unchanged. Historical Analysis Shadow records expire by
retention policy and are unavailable through the feature-guarded API.

