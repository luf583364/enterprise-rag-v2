# Selection-aware Query Routing design

## Problem

The current RoutePlan cutover may classify document questions as business
operations before retrieval. Product grades such as `GQ3522` are interpreted as
database identifiers, while a generic word such as “分析” can be interpreted as
descriptive business analytics. This can override an explicit knowledge
workspace and selected knowledge base even though matching governed evidence is
already indexed.

## Decision

Add a replaceable policy seam inside the Query Routing layer. The policy emits
only a bounded routing constraint: keep semantic routing, honor an explicit
knowledge selection, or preserve a protected deterministic business identifier.
It does not select a tool, database, retriever, goal capability, or execution
plan.

The default policy applies this precedence:

1. Conversation-memory actions remain conversation actions.
2. Deterministic order, waybill, and explicitly phrased driver identifiers keep
   the governed business escape required by the existing routing invariants.
3. An explicit `knowledge` preference, or `auto` with explicitly requested
   knowledge resources, constrains business-only semantic candidates to the
   registered knowledge-question goal.
4. `auto` without requested knowledge resources leaves semantic routing
   unconstrained.

Product grades and model numbers are deliberately not protected business
identifiers because they are valid document subjects as well as possible
database keys. This is a classification boundary, not a product-specific
exception.

## Extension and rollback

`RoutingPreferencePolicy` is injected into `GoalRoutingService`. A future
automatic partition selector can replace this strategy without changing
RoutePlan, downstream capabilities, SSE events, or authorization. The existing
`FF_V2_ROUTE_PLAN_V1=false` rollback remains unchanged because this is a bug fix
inside the already flagged Query Routing capability, not a new runtime
capability.

## Acceptance tests

- Explicit knowledge selection keeps `GQ3522` performance questions on the
  knowledge goal, including model-failure fallback.
- Explicit knowledge selection overrides a business-analysis semantic candidate
  for a document table-title question.
- Protected order identifiers continue to escape to governed business lookup.
- `auto` without requested knowledge resources preserves semantic routing.
- The policy is tested independently from execution and evidence components.
