# Chat Attachment Full-Text Analysis Implementation Plan

## Goal and non-goal

Deliver `attachment_full_text_analysis.v1` as one governed extension of
`Query Routing -> Execution -> Evidence -> Analysis -> Delivery`. It analyzes
the complete stored manifest when possible and reports honest coverage when it
cannot.

This plan does **not** authorize a ChatService direct generator, a second
orchestration chain, a shadow/full-text double run, a KB/vector-index disguise,
or temporary citations assembled in chat/API/frontend code. The old bounded
attachment path is solely the flag-off rollback path.

## Frozen names and ownership

| Layer | Contract / responsibility | Reserved name |
| --- | --- | --- |
| Query Routing | semantic Goal only | `knowledge.attachment_full_text_analysis` |
| Execution | registered capability and bound plan/tool result | `attachment_full_text_analysis.v1` / `AttachmentFullTextExecutionRequestV1` / `AttachmentChunkFactsPayloadV1` |
| Evidence | attachment-specific normalized content, provenance, coverage, catalog | `AttachmentChunkSupportContentV1` / `temporary_attachment` |
| Analysis | Evidence-only verified analysis artifact | `AttachmentFullTextVerifiedAnalysisV1` |
| Delivery | deterministic chat presentation | existing `DeliveryPlanV1` and `AnswerViewModelV1/V2` |

The names are reserved by the ADR. A code change that renames one or changes
two layer contracts requires owner review and an ADR update.

## Current checkpoint (2026-09-03, Batch 4 complete)

The private manifest persistence, deterministic token-bounded chunker,
Execution payload/tool, atomic Evidence normalization/provenance/coverage,
semantic Goal, dynamic actor/session-bound scope authorizer, typed Execution
request/compiler, and verified Analysis closure are implemented. Exact chunk
facts now traverse the existing handoff, candidate, verifier, Snapshot, and
output contracts. Query Routing can be enabled explicitly in tests, but the
production `GoalRoutingService` constructor deliberately does not pass the new
routing switch or resolver yet. Therefore no chat request is cut over before
Delivery is complete. The current 20,000 per attachment / 48,000 per request
bounded preview remains the live compatibility path.

## Compatibility invariants

- Flag off preserves the existing upload DTOs, QueryEnvelope attachment refs,
  bounded prompt content, chat SSE event vocabulary/order, session persistence,
  logs, and data controls byte-for-byte for the same request.
- Flag on preserves request/trace/actor/workspace identity, grant-limited
  attachment refs, runtime data profile, release provenance, and the existing
  delivery-view SSE envelope.
- Private source text and intermediate summaries never enter public upload
  responses, ordinary traces, unrestricted artifacts, or client-generated
  citations.
- No execution may assert KB/document lineage, `knowledge_search`, or
  `DocumentSupportContent` for a temporary attachment.

## Ordered implementation batches

### Batch 1: Freeze contracts and rollout boundary

- Keep the ADR/API contract as the design source of truth; update
  `goal_registry`/RoutePlan contract tests only when the semantic Goal and
  `temporary_attachment` evidence kind are implemented.
- Add `FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1` default false to typed
  settings, root `.env`, `.env.example`, and both YAML mirrors, with the
  required Chinese purpose/dependency/rollback comments.
- The real guard selects the full five-layer runtime or the old path. It must
  not be a health-only or configuration-only flag.

### Batch 2: Query Routing and dynamic scope grant

- **Complete.** Make attachment requests produce the reserved semantic Goal, not
  `conversation.social_reply`.
- Keep original query text as the routing input; refs remain opaque.
- Add a server-side, actor/session-bound temporary attachment authorizer. It
  validates owned refs and creates the request-scoped grant; it must not depend
  on static KB source registration for dynamic `att_*` references.
- Reject absent/unowned refs without resource-existence disclosure. RoutePlan
  remains semantic and contains no capability/tool selection.

Implemented compatibility boundary: `GoalRoutingService` and
`AuthorizedScopeService` parameters default to disabled. Enabled contract tests
inject the private resolver explicitly; the production constructor remains
unchanged until the remaining main-chain batches are ready.

### Batch 3: V2 Execution capability and plan binding — complete

- Add a dedicated plan compiler/node for the reserved capability. Bind it to
  the RoutePlan hash and ScopeGrant before execution; node refs are an exact
  subset of the grant.
- Register a typed V2 tool that reads only the private, owned manifest after
  scope closure. It may produce per-chunk structured extraction/facts, but not
  a final answer, final citations, or Delivery DTO.
- Retain deterministic manifest/chunk IDs, parser/chunker version, hashes,
  safe locators, and per-chunk status. Enforce time/call/concurrency budgets.

Implementation note: this repository's generic `ExecutionPlan`,
`bind_execution_plan`, and `ExecutionResultBatch` contracts are the applicable
non-analytics control path and already close `attachment_refs`. The separately
named native `ExecutionScopeBindingV2` currently requires governed analytics
QuerySpec/DataProfile/row/field artifacts, so it is intentionally not reused or
fed fabricated artifacts for temporary attachments. The attachment compiler
uses one node, one call, one maximum parallel node, and a 60-second elapsed
budget through the existing PlanExecutor scheduler.

### Batch 4: Evidence and verified analysis — complete

- Add attachment-specific tool payload, source provenance policy, normalizer,
  and Evidence content rather than adapting it to KB document contracts.
- Feed the sealed result batch through the standard
  `EvidenceAssembler -> EvidenceAdmissionGate -> EvidenceSufficiencyJudge`
  sequence. Each processed chunk is atomic Evidence.
- Calculate coverage from the manifest: failed, timed-out, or unprocessed
  chunks become a limitation; a truncated source cannot be complete.
- Use the existing Evidence-to-Analysis handoff, claim verifier, verified
  snapshot builder, and output adapter only after they explicitly accept
  attachment Evidence. Analysis must never reopen the attachment store.

### Batch 5: Delivery and chat SSE adaptation

- Extend the Evidence-owned citation catalog with deterministic
  attachment/chunk locator projection; Delivery selects those catalog IDs while
  building the existing `AnswerViewModel`.
- Reuse the existing delivery-view collector/SSE boundary. Chat orchestration
  may invoke the single attachment primary-runtime facade after RoutePlan
  planning, then pass its AnswerView to that collector; it must not generate,
  summarize, or construct citations itself.
- If a new citation source type changes the wire union, update the backend
  schema, `packages/shared-types`, frontend event types/parser, and regression
  cases together. No temporary compatibility citation is allowed.

### Batch 6: Verification, enablement, and operation

- Test flag default-off/local-on, disabled byte-for-byte rollback, enabled
  single-path execution, ownership denial, scope subset closure, manifest
  determinism, complete/limited/truncated coverage, timeout, Evidence/catalog
  determinism, and no private text in normal trace/SSE payloads.
- Run affected backend/frontend contracts, regression cases, formatting, and
  `git diff --check`.
- Update the operating guide with live/disabled/failure behavior. Handoff must
  state flag value, prerequisites, restart, rollback, and tests run. Owner
  decides phase gate and traffic cutover.

## Failure and rollback rules

- Authorization, ownership, scope closure, provenance, hash/version, or
  Evidence-admission failures are fail-closed.
- Partial execution reports typed limitations and never uses preview injection
  as a hidden fallback. Budget exhaustion cannot widen scope.
- Flag-off rollback is the existing bounded attachment behavior for new
  requests; it neither deletes retained state nor runs a comparison execution.
