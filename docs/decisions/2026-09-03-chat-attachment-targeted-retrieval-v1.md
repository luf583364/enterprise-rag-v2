# ADR: private targeted retrieval for chat attachments

## Decision

Add `knowledge.attachment_targeted_question` and
`attachment_targeted_retrieval.v1` as a feature-flagged five-layer extension.
It is selected only by Query Routing and runs only through the normal
Execution, Evidence, Analysis, and Delivery boundaries.

## Context

The current full-text attachment path safely analyzes all chunks but is not an
efficient answer path for a precise clause or table question in a large file.
The prior 20K preview compatibility path is not an acceptable workaround for
such requests because it can omit relevant text.

## Consequences

- One attachment directory owns one version-bound private derived index; a
  request uses a non-persisted, exact-set retrieval universe.
- Targeted retrieval is additive. The full-text Goal, capability, payload,
  Evidence contract, Analysis artifact, and primary runtime stay unchanged.
- The scoped targeted Evidence family makes partial retrieval explicit and
  prevents a top-K result being presented as a document review.
- Failure is typed and terminal. There is no full-text, preview, legacy, or KB
  fallback after a targeted Goal has been validated.
- The feature switch is default-off in code and templates. Local enablement
  requires the full-text primary, DeliveryView, ScopeGrant, QueryEnvelope,
  RoutePlan, server memory, SQLite, and embedding-provider fingerprint.

## Rejected alternatives

1. Send the complete temporary attachment in every answer prompt: exceeds
   model limits and creates unstable results for large files.
2. Reuse the knowledge-base vector collection: violates temporary attachment
   ownership, retention, and source isolation.
3. Put retrieval in ChatService/API: bypasses the approved five-layer chain
   and creates an unreviewable second orchestration path.
4. Return the full-text result if target retrieval has no hit: masks a target
   failure and changes the meaning of the validated RoutePlan.

## Verification

Completion requires exact-scope/isolation, index-fingerprint, hybrid ranking,
Evidence/claim/citation closure, no-fallback, streaming privacy, full-text
non-regression, isolated evaluation, rollback, and configuration tests.
