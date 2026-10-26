# ADR: Chat Attachment Full-Text Analysis v1

## Status

Accepted for staged implementation by owner direction on 2026-09-01. The final
production cutover was authorized on 2026-09-03. Current runtime status is
`CURRENT_PRIMARY / CHAT_CUTOVER_COMPLETE` when
`FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1=true`.

## Context

`chat-attachments.v1` stores at most 200,000 extracted characters but injects
at most 20,000 characters per attachment and 48,000 per request into ordinary
chat. That bounded-preview path is safe, but cannot truthfully claim complete
document coverage. Raising the prompt limit would retain the same attention,
cost, provenance, and partial-failure problems.

## Decision

`attachment_full_text_analysis.v1` is one incremental capability on the
existing, authoritative runtime chain:

```text
Query Routing -> Execution -> Evidence -> Analysis -> Delivery
```

It is not a second chat orchestration chain, a `ChatService` helper, a shadow
run, or an alternate RAG pipeline. The existing bounded attachment path is
used **only** when the runtime feature flag is off; it is not a parallel
comparison path, fallback after a successful full-text run, or a source of
full-text claims.

The runtime slice is guarded by
`FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1`, default `false`. It may be
published only together with a real five-layer boundary, all mandatory config
mirrors, and enabled/disabled/rollback tests. A configuration-only flag is
forbidden. The switch must never bypass authentication, actor/session
ownership, ScopeGrant, capability allowlists, execution budgets, Evidence
admission, claim verification, or audit.

### Frozen five-layer responsibilities

1. **Query Routing** consumes only the original user query and requested opaque
   attachment references. It emits the semantic Goal and an authorized,
   request-scoped scope grant; it neither reads text nor chooses a tool.
2. **Execution** resolves only actor/session-owned manifest references after
   the scope closure is checked. It chunks and performs bounded per-chunk work,
   returning typed tool results with processed/failed/total counts and source
   locators. It does not write a final response or a user-facing citation.
3. **Evidence** normalizes each processed chunk into an atomic governed item,
   admits it, retains attachment provenance, calculates coverage against the
   manifest, and makes the single citation catalog. It does not call the
   attachment store or an LLM/tool.
4. **Analysis** consumes only the Evidence bundle and sufficiency decision. It
   verifies claims, preserves limitations, and produces a verified analysis
   output. It cannot read the private attachment or request an unbounded retry.
5. **Delivery** consumes the verified output and Evidence-owned citation IDs to
   build an `AnswerViewModel`; the API republishes that view through the
   existing chat SSE delivery boundary. Delivery cannot make or repair claims,
   numbers, scope, or citations.

### Explicit prohibitions

- `ChatService`, API handlers, upload services, and frontend code must not
  call a generator/map-reduce helper to produce the attachment answer.
- No layer may construct a temporary `CitationItem`, derive a citation from
  answer text, or map citations a second time. Citation identity is created
  once from governed Evidence and selected by Delivery.
- A temporary attachment must not be represented as `knowledge_search`, a
  knowledge-base document, a vector-index result, or a durable KB ingestion
  artifact. In particular it must not invent a KB ID or KB lineage merely to
  reuse `DocumentSupportContent`.
- No shadow/full-text double execution is permitted. Test fixtures may compare
  results offline; production requests execute exactly one selected path.
- A limited or failed full-text execution must not silently inject the
  20,000-character preview and continue as if the full document were covered.

### Execution binding selection

The attachment capability uses the repository's generic typed `ExecutionPlan`,
`bind_execution_plan`, `ExecutionControlContext`, and `PlanExecutor` boundary.
That boundary already supports exact `attachment_refs`, capability/source scope,
RoutePlan hashes, ScopeGrant hashes, timeout, cancellation, and call budgets.

The separately named `ExecutionScopeBindingV2` remains governed-analytics
specific: it requires analytics QuerySpec, DataProfile, SourceBindingV2, and
typed row/field policy artifacts. Temporary attachments must not fabricate those
artifacts merely to enter that envelope. Generalizing the native V2 binding for
all Execution capabilities is a separate cross-contract decision, not part of
this incremental slice.

### Owner-approved contract names

The following names are the owner-approved naming reservation for the runtime
slice. Implementations must use these names or obtain a new owner-approved ADR;
they must not reuse a KB contract under an alias.

| Boundary | Name | Owner |
| --- | --- | --- |
| Query Routing semantic Goal | `knowledge.attachment_full_text_analysis` | Query Routing |
| Execution capability | `attachment_full_text_analysis.v1` | Execution |
| Execution request/result payload family | `AttachmentFullTextExecutionRequestV1`, `AttachmentChunkFactsPayloadV1` | Execution |
| Evidence content/provenance family | `AttachmentChunkSupportContentV1`, `temporary_attachment` | Evidence |
| Analysis artifact | `AttachmentFullTextVerifiedAnalysisV1` | Analysis |
| Delivery artifact | existing `DeliveryPlanV1` and `AnswerViewModelV1/V2` | Delivery |

The semantic Goal is not a capability ID. The RoutePlan carries the Goal,
evidence requirement, and ScopeGrant reference only; Execution independently
selects the registered capability and binds its plan to that grant.

## Required control and failure semantics

- The scope authorizer must prove every requested attachment belongs to the
  authenticated actor and conversation/session before adding it to the grant.
  A static KB registry intersection alone is not an authorization mechanism
  for dynamic temporary attachments.
- The Execution node's `attachment_refs` must be a subset of the bound grant;
  retries and bounded delta work may preserve or narrow it, never broaden it.
- The manifest's ordered content/chunk hashes, parser/chunker version, and safe
  locators are provenance. Private text and intermediate summaries stay out of
  ordinary traces, public upload DTOs, and unrestricted artifacts.
- Every manifest chunk is either processed into Evidence or reported as a
  bounded failure. `coverage_ratio == 1` requires every chunk to be processed
  and `source_truncated == false`. Any timeout, failed chunk, or truncated
  upload yields typed `limited`/`failed`, never a complete result.
- Ownership, scope, policy, provenance, contract hash/version, or Evidence
  admission failure fails closed. Budget exhaustion yields an explicit limited
  or refusal outcome; it cannot broaden scope or switch to preview text.

## Compatibility invariants

When `FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1=false`:

1. The existing `FF_V2_CHAT_ATTACHMENTS_V1` upload and bounded direct-chat
   path remain authoritative and byte-for-byte compatible for the same input.
2. Per-file 20,000-character and per-request 48,000-character context budgets
   remain unchanged.
3. Upload/request DTOs, QueryEnvelope field names, existing SSE event
   vocabulary/order, session persistence, logs, and data controls are
   unchanged.

When the flag is true, the selected full-text path still preserves the same
request/trace/actor/workspace identity, authorized attachment set, release and
runtime-profile provenance, and existing SSE delivery envelope. A new
wire-level citation source type is a contract change and must update the
backend schema, `packages/shared-types`, frontend event types/parser, and
regression cases in the same change; it may not be smuggled through `chunk` or
an invented KB identity.

## Implementation gate

Before enabling the flag, the owner reviews and accepts the concrete adjacent
contracts, including the dynamic attachment scope authorizer, V2 execution plan
compiler/tool registration, Evidence normalizer and provenance policy,
Evidence-to-Analysis support, deterministic catalog projection, and delivery
view behavior. The implementation must include default-off/local-on config
tests, ownership denial, scope closure, complete/limited/truncated coverage,
timeout, catalog determinism, no-text-in-trace, enabled path, and flag-off
rollback tests.

### Batch 5 implementation status (2026-09-03)

The Evidence-owned public Citation catalog now projects native
`AttachmentChunkSupportContentV1` as `source_type=temporary_attachment`, using
the existing `file_id` locator slot for `attachment_ref`. The governed
AnswerView citation union and frontend parser/label are updated together; the
legacy `CitationsEvent` item shape remains unchanged. The request-scoped path
does not persist attachment previews in the durable server Citation catalog.

Deterministic Delivery now has an attachment exact-excerpt profile and a
closed, IO-free coordinator. It presents verified excerpts, limitations, and
citations without synthesizing a summary or changing Claim text. This is a
contract and regression seam, not production chat cutover.

The current Analysis implementation proves exact excerpt-to-Evidence closure
but does not yet produce governed semantic file overview, core findings, or
action recommendations. Until a semantic Analysis provider and semantic
verifier exist, production GoalRouting/chat wiring remains deliberately
unbound even when the local environment flag is `true`; otherwise the system
would misrepresent source excerpts as the requested analysis. The existing
20,000/48,000-character bounded attachment path remains the live rollback and
compatibility behavior.

### Batch 6 semantic Analysis status (2026-09-03)

The attachment-only Analysis strategy now covers every governed Evidence item
with bounded map/reduce proposal calls and emits typed overview, finding, and
action candidates. Proposal output remains unverified. A separate semantic
verifier must see the candidate and all Evidence it cites in one bounded prompt;
oversized, malformed, unsupported, provider-failed, or scope-mismatched claims
fail closed. It never combines verdict labels without the source Evidence.

Verified Snapshots retain one bounded exact-excerpt coverage sentinel per
Evidence item so the full admitted bundle remains auditable without duplicating
whole chunks into the output budget. Semantic-aware Delivery hides those
internal sentinels, positively recognizes the approved semantic verifier reason,
and presents only verified semantic claims and their citations. Unknown Claim
profiles are refused. The standard exact-excerpt strategy remains unchanged as
the deterministic compatibility seam.

### Processing versus semantic citation coverage clarification (2026-10-26)

The real XLSX request `291000f0-d253-4718-b4b3-40347120e34f` returned a model
proposal but was rejected with
`ATTACHMENT_SEMANTIC_PROPOSAL_EVIDENCE_COVERAGE_INCOMPLETE`. Its raw candidate
was not saved, so the omitted IDs and their contents are not known. The confirmed
implementation issue is that map validation equated the union of semantic
citations with the complete processed source set, a stronger requirement than
the processing and Snapshot closure contracts above.

Map now permits a supported semantic subset, while recording coverage only from
actual inputs of successful calls. Every original Evidence item must still be
processed and receive its independently verified exact-excerpt sentinel. Failed
or omitted map groups cannot count as complete; fabricated, cross-group,
duplicate and out-of-scope IDs remain rejected. Reduce preserves the complete
support set of its existing input claims; it does not invent citations for
sources that were processed but not used in those claims. No DTO, authorization,
model purpose, deadline or output budget changes. This does not certify semantic
content completeness from source processing alone.

The owner-authorized correction replaces non-frozen unit expectations for
mandatory map citation coverage; it does not alter frozen evaluation data.
Deterministic red/green evidence is recorded in
`docs/reports/attachment-preauth-20261025/coverage-semantics-red.xml` and
`coverage-semantics-green.xml`. Real user content acceptance remains separate.

### Production cutover status (2026-09-03)

The enabled production constructor now supplies the attachment Goal and private
scope resolver to Query Routing, registers the existing attachment Execution
tool, and composes exactly one `Execution -> Evidence -> Analysis -> Delivery`
facade. The facade derives its request-bound runtime reference only from the
already frozen QueryEnvelope and creates the Evidence admission policy for that
same runtime reference; container startup does not fabricate a request snapshot.

For a flagged request with attachment refs, `/api/chat` retains refs in the
QueryEnvelope but does not construct the 20,000/48,000-character preview or
call legacy ingress adaptation. ChatService executes the facade only after an
exact proceeding attachment Goal and ScopeGrant. It republishes the
Delivery-owned compatibility text and existing `AnswerView` via the current SSE
events. Primary absence, scope/Evidence/Analysis/Delivery failure, or budget
failure is terminal and never falls back to the preview path. Turning the flag
off restores the prior preview call order and bytes for new requests.

## Alternatives considered

- Increasing the prompt limit: lower implementation effort, but no reliable
  coverage or provenance.
- Head/tail or relevance sampling: useful for preview and targeted questions,
  but invalid for full summaries and reviews.
- Reusing knowledge-base ingestion: changes temporary chat data into durable
  governed knowledge and violates the attachment lifecycle.
- A ChatService map/reduce branch or parallel shadow run: rejected because it
  bypasses the five-layer chain and creates duplicate answer/citation truth.

## Rollback

After the runtime slice is released, set
`FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1=false` and restart the API. This
selects the unchanged bounded `chat-attachments.v1` path for new requests. It
does not delete manifests, mutate Evidence, or replay a second execution.

## References

- `docs/api/attachment_full_text_analysis_v1.md`
- `docs/api/chat_attachments_v1.md`
- `docs/api/route_plan_v1.md`
- `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`
