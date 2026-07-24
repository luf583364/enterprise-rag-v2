# ADR: Publish AnalysisDirective v1 as an adjacent Routing artifact

## Status

Accepted for passive Shadow rollout; no main-path Analysis or Delivery cutover.

## Context

AN-04 proved that the Analysis layer can consume a governed Evidence Bundle,
but its temporary resolver still derives the analysis kind from RoutePlan
goals and inventories comparison dimensions from admitted Evidence. That is
useful for Shadow diagnosis but is not an acceptable authoritative
Routing-to-Analysis boundary.

`RoutePlan v1` is already a frozen compatibility contract. Adding an optional
Directive field to it would change hashes and serialized payloads even when
the new capability is disabled. The future orchestration runtime may use
LangGraph, but domain contracts must remain independent of any graph state or
checkpoint implementation.

## Requirements

- Preserve RoutePlan v1 and all existing Legacy/SSE behavior.
- Publish typed analysis kind, subjects, time, dimension policy and output
  shape from Routing.
- Do not let Evidence or Analysis reinterpret the natural-language request.
- Permit broad comparison requests such as “compare their performance
  indicators” without inventing product-specific dimension lists.
- Retain deterministic hashing, bounded payloads, rollback and safe
  observability.
- Add no data-source call, model call or second memory read.

## Decision

Routing publishes two adjacent artifacts:

1. `AnalysisDirectiveDecision v1`, a safe outcome carrying a ref/hash when
   ready.
2. `AnalysisDirective v1`, the complete request-local semantic artifact.

RoutePlan v1 remains unchanged. `RoutePlanningResult` carries the adjacent
artifacts only when `FF_V2_ANALYSIS_DIRECTIVE_V1=true`.

For comparison requests:

- Routing freezes the requested subjects.
- Explicit governed dimension IDs remain explicit.
- A request for general/common indicators uses the governed
  `shared_available` selector.
- Analysis resolves that selector only against admitted typed Evidence and
  takes the intersection across requested subjects.

A formal `clarify` or `rejected` decision never enters the legacy fallback.
Fallback is reserved for rollback/older Routing output and is labelled
`legacy_fallback` in the administrator comparison.

Future graph runtimes checkpoint `analysis-directive-state.v1`, not the full
Directive. The complete artifact stays behind the request-local artifact
boundary.

## Consequences

### Positive

- Routing becomes the source of truth for analysis intent.
- Evidence remains the source of truth for factual coverage.
- Broad comparison requests work without case-specific dimension rules.
- RoutePlan v1 hashes and rollback behavior remain stable.
- The contracts can be wrapped as graph nodes without importing LangGraph.
- Frontend diagnostics can distinguish Routing, Evidence and Analysis defects.

### Negative

- The runtime temporarily carries both RoutePlan and an adjacent Directive
  artifact.
- Older RoutePlan producers require the labelled compatibility fallback.
- Current entity resolution must produce at least two governed subject refs
  before a formal comparison Directive can be ready.
- `shared_available` can produce no dimensions when subject coverage is
  asymmetric; this is surfaced, not silently repaired.

### Neutral

- This batch does not make the new Analysis authoritative.
- Dynamic tokens, continuation and table/report delivery remain Delivery work.
- The existing SQLite Shadow record gains backward-compatible diagnostic
  fields but no new raw data.

## Failure and rollback

- Directive decision/artifact mismatch: fail the Shadow directive stage.
- Missing comparison subjects: typed `clarify` decision.
- No shared typed dimension: Analysis returns unsupported/limited.
- Shadow exception: store a generic safe error without provider details.
- Rollback: set `FF_V2_ANALYSIS_DIRECTIVE_V1=false` and restart the API.
  RoutePlan/Legacy output is unchanged and AN-04 resumes fallback.

## Non-functional considerations

- Deterministic: equal RoutePlan inputs produce equal Directive IDs/hashes.
- Performance: pure in-memory composition; no I/O.
- Security: no data access and no ScopeGrant expansion.
- Observability: safe ref/hash/count projection and administrator-only detail.
- Maintainability: framework-neutral Pydantic/TypeScript contracts with
  compatibility tests.

## Alternatives considered

### Add the Directive directly to RoutePlan v1

Rejected because it changes the frozen serialized contract and hashes.

### Let Analysis infer intent from Evidence

Rejected because retrieved data would redefine the user request and hide
Routing defects.

### Require an explicit list of dimensions for every comparison

Rejected because common business questions legitimately request all shared
indicators. The governed selector expresses this without special cases.

### Store the full Directive in graph state

Rejected because it couples contracts to an orchestration framework and risks
persisting request text and semantic identifiers in checkpoints.

## References

- `docs/api/analysis_directive_v1.md`
- `docs/api/route_plan_v1.md`
- `docs/api/analysis_input_v1.md`
- `docs/architecture/current_runtime_architecture_2026-07-24.md`

