# Attachment Full-Text Analysis v1

## Capability

- Capability ID: `attachment_full_text_analysis.v1`
- Owner: Execution, with governed Evidence/Analysis/Delivery hand-offs
- Input: original user query, authenticated actor/session binding, validated
  `attachment_refs`
- Data access: private temporary attachment store only
- Rollback: current bounded `chat-attachments.v1` direct-analysis path

Runtime status: `CURRENT_PRIMARY / CHAT_CUTOVER_COMPLETE` when
`FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1=true` and its prerequisite flags
are enabled. The production chain binds the private manifest/chunker, typed
Execution request/compiler/tool, atomic Evidence path, semantic Analysis
strategy/verifier, and semantic-aware Delivery through one primary facade.
Query Routing grants the attachment-only ScopeGrant before Execution; chat never
reads a bounded preview or invokes legacy ingress for this selected route.
The capability is an incremental extension of the one authoritative chain:
`Query Routing -> Execution -> Evidence -> Analysis -> Delivery`.

## Frozen adjacent-contract names

- Query Routing semantic Goal: `knowledge.attachment_full_text_analysis`
- Execution request/payload: `AttachmentFullTextExecutionRequestV1` and
  `AttachmentChunkFactsPayloadV1`
- Evidence content/source kind: `AttachmentChunkSupportContentV1` and
  `temporary_attachment`
- Analysis artifact: `AttachmentFullTextVerifiedAnalysisV1`
- Delivery artifacts: existing `DeliveryPlanV1` and `AnswerViewModelV1/V2`

These names are layer-owned contracts, not aliases for knowledge-base search.
The Goal is not a capability ID; RoutePlan contains no tool selection. A change
to one of these names or to two layer contracts requires owner review and an
ADR update.

## Query Routing and dynamic scope

When explicitly enabled and `attachment_refs` are present, Query Routing uses
the original user query and emits only
`knowledge.attachment_full_text_analysis`. The Evidence requirement carries the
opaque attachment refs as `temporary_attachment` subjects. Query Routing does
not read the attachment store or choose a tool.

Before producing a full grant, the temporary attachment scope resolver verifies
every ref against the authenticated actor and current conversation session. A
successful grant contains exactly `attachment_full_text_analysis.v1`, source
`temporary-chat-attachment-store-v1`, and the verified refs; KB IDs, document
IDs, business entities, row policies, and field policies are empty. Missing,
foreign-session, or malformed refs collapse to `SCOPE_NOT_AVAILABLE` without
resource-existence disclosure.

## Private chunk manifest

`AttachmentChunkManifestV1` contains safe identities and private text:

- `attachment_ref`, `file_name`, `content_hash`, `source_truncated`
- ordered chunks with `chunk_id`, `ordinal`, `text`, `content_hash`, token estimate
- source locator: page, heading path, sheet, table, row range, source span, or
  character range
- `total_chunks`

The persisted analysis manifest also retains parser name/version and exposes a
deterministic manifest ID/hash. The derived chunk manifest binds the manifest
hash, chunker version, target-token budget, segment ID, safe locator, ordinal,
and chunk content hash. Changing parser provenance, locator structure, chunker
configuration, or content therefore changes the derived binding.

Chunk identifiers and ordering are deterministic for the same extracted content,
parser version, and chunker version. Text is never returned by the upload API or
written to normal observability records.

## Execution request and plan binding

`AttachmentFullTextExecutionRequestV1` is a frozen, self-hashed server artifact.
It binds the Execution request ref, canonical RoutePlan hash, exact ScopeGrant
ref, runtime versions, original user query, temporary Evidence requirement IDs,
verified attachment refs, manifest-set hash, opaque owner/session binding hash,
chunker version, and fixed budgets. It contains neither attachment text nor the
raw conversation session ID.

The dedicated compiler accepts only one proceeding
`knowledge.attachment_full_text_analysis` Goal. Evidence subjects, requested
attachment scope, resolved manifest refs, and granted refs must match exactly.
It produces one `attachment_full_text_analysis` node with capability
`attachment_full_text_analysis.v1`, source
`temporary-chat-attachment-store-v1`, `max_calls=1`,
`max_parallel_nodes=1`, and `max_elapsed_ms=60000`. The compiler recomputes the
RoutePlan hash and uses the existing `bind_execution_plan` trust boundary;
callers cannot supply an arbitrary route hash.

The tool rechecks the bound route hash, execution-request hash shape, opaque
owner/session binding, manifest-set hash, parser/manifest provenance, chunker
version, token target, source, and exact node attachment refs. Each emitted
chunk fact has explicit `processed` status. The shared PlanExecutor owns timeout,
cancellation, call-budget, and scheduling enforcement.

The repository's native `ExecutionScopeBindingV2` is currently specific to
governed analytics and requires QuerySpec/DataProfile/row/field artifacts. This
attachment capability uses the existing generic typed Execution binding rather
than inventing analytics artifacts or a second executor.

## Evidence and verified Analysis

Every processed attachment chunk is normalized as one
`AttachmentChunkSupportContentV1`. Its Evidence identity retains the attachment,
segment, source-content, manifest-set, manifest, chunk-manifest, parser, chunker,
processing-status, locator, and content hashes. The default provenance policy
accepts only `temporary_attachment` lineage and verifies the manifest-set and
chunker versions. Uploaded content freshness is `not_applicable`; no semantic
document date is fabricated.

The payload closes `processed + failed + timed_out + unprocessed == total`.
Anything other than all-processed, or any truncated source, attaches a stable
limitation to every admitted chunk. The standard Evidence admission, conflict,
coverage, and sufficiency contracts then yield `covered`, `limited`, or missing
coverage without an attachment-only judge. The payload must cover every
authorized attachment subject exactly; a partial multi-file payload fails
normalization.

`knowledge.attachment_full_text_analysis` resolves to `document_analysis` and
its subject set is derived only from `temporary_attachment` requirements. The
standard handoff, `ClaimVerifierV2`, `VerifiedSnapshotBuilderV2`, and
`AnalysisOutputAdapterV1` are reused. The attachment semantic strategy presents
every governed chunk to a bounded map call, hierarchically reduces only
unverified drafts, and emits conclusion, finding, and action candidates bound to
original Evidence IDs. A separate semantic verifier independently checks every
finding, conclusion, and action against its referenced governed Evidence.
The existing premise-bound interpretation mode first requires all factual
premises to verify, then independently verifies the new candidate text; it is
not an exemption for facts or numbers embedded in an interpretation. Premise
support bounds the interpretation's Evidence IDs. Evidence-supported inferences
and recommendations need not be verbatim excerpts, but unsupported amounts,
deadlines, obligations, and other new factual assertions are refused. All calls
share the original verification deadline. Claims that do not fit that budget
fail closed instead of reducing verdict labels without source text.

Every Evidence item also receives a deterministic, bounded exact-excerpt
coverage sentinel. These internal facts keep the verified Snapshot closed over
the complete admitted bundle without copying full chunks into the Analysis
output budget. Delivery positively recognizes the semantic verifier reason,
hides exact coverage sentinels, and presents verified semantic claims in the
reading order `Conclusion -> Core findings -> Recommended actions`, omitting
sections without verified claims. The existing `overview` proposal role remains
a conclusion/inference; it does not also supply an independent file-description
claim. Delivery must not replace missing interpretations with the first
hash-sorted fact, or manufacture a file overview from filenames and boilerplate.
An existing summary plan labelled `File overview` remains readable, but projects
only its bound verified claim text. This presentation correction is documented in
`docs/decisions/2026-09-05-attachment-document-reading.md`; no DTO or SSE field
changes. Delivery suppresses only non-material unknown business as-of for static
uploads. Rejected candidates remain visible. A provider error, malformed/empty
verdict, or exhausted verification budget additionally carries
`ANALYSIS_SEMANTIC_VERIFICATION_INCOMPLETE`, separate from an evidence-supported
negative judgment. Content/source/verification loss yields a partial AnswerView
with visible limitations; missing freshness metadata alone does not mark a
complete answer partial. Old premise-only verification markers cannot authorize
a new Delivery plan. Delivery publishes citations only
for presented claims while still checking the complete Snapshot-to-catalog closure.
Unknown attachment verification profiles are refused. `AttachmentFullTextVerifiedAnalysisV1` continues to close the Analysis
input, candidate, verification, Snapshot, output, and attachment refs without
attachment-store access.

## Result

The planned `AttachmentFullTextAnalysisResultV1` is a Batch 5 Delivery-safe projection
of verified Analysis, not an Execution result. It carries:

- final answer text derived only from processed chunks
- processed, failed, and total chunk counts
- coverage ratio and `complete | limited | failed` status
- Evidence-owned citation identities and source locators
- bounded reason codes; no raw failed payloads

`coverage_ratio == 1` is allowed only when every manifest chunk was processed and
the upload source was not truncated. A limited result must produce a user-visible
limitation. A failed result produces no fabricated answer. Execution never
constructs final answer text or user-facing citations; Evidence makes the one
citation catalog and Delivery selects existing IDs.

## Compatibility

When the flag is off, requests use the existing per-file 20,000-character and
per-request 48,000-character context budgets. Disabling it preserves that path
byte-for-byte. Enabling it must not change upload DTOs,
QueryEnvelope fields, or the frozen SSE event vocabulary. The old path is only
flag-off rollback: no shadow/full-text double run, hidden preview fallback, KB
lineage fabrication, or ChatService/API/frontend citation construction is
permitted.
