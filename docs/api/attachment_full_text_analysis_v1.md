# Attachment Full-Text Analysis v1

## Verification v4: semantic judgment, recovery and delivery

The attachment verifier emits complete evidence-first unit decisions. The server
derives the verdict. A single legacy aggregate field is accepted only if it
agrees with all unit decisions; source closure and semantic rejection rules
still apply. Review receives a trusted verification date to distinguish source
dates from assertions about current status.

The full-text and targeted production paths use one bounded repair task for a
malformed, empty, incomplete, or truncated verification response. The repair
uses the same candidate, Evidence, visible-output limit and remaining task time,
and is measured separately as `verification_repair`. The prior public JSON
receipt can be sent back as explicitly untrusted data with exact validation
feedback; it never becomes evidence. Repair never extends the task deadline,
expands source scope, retries an authorization
failure, or replaces a content rejection with a technical one. After valid
semantic rejection the existing draft revision can correct candidate content.
Only verified content can reach Delivery or Excel.

An explicitly labeled “原文摘录” finding is verified locally only if its body
matches the entire text of its single selected admitted Evidence item byte for
byte and has no additional display fields. The claim must be a canonical fact
document and pass the same scope and expiry checks. This establishes what the
source says, not the real-world truth of the source. Partial matches, rewrites,
extra titles, other selected sources, interpretations and proposals require
the ordinary semantic path. A technical failure in that path cannot erase an
already verified quotation, and a quotation cannot turn a partial answer into
a complete one.

Per the owner's 2026-11-04 approval, governed verification uses effective
published model and purpose-binding input, output and timeout limits, without
an extra 4096, 512 or fixed-time ceiling. Real run 43 returned no content in the
forced thinking mode at either 30 seconds or the published 60 seconds; residual
semantic checks now use the existing non-thinking JSON transport. This choice
does not change model selection, model publication, permissions, public DTOs or
feature flags. It is pending live first-answer accuracy and latency validation.

Dependency-ready claims with exactly the same ordered Evidence IDs share the
source payload. Each candidate retains its own content, review roles, and
verdict. Jobs are split before dispatch when the complete input or minimum
complete output does not fit. Full-text keeps up to four concurrent jobs;
targeted verification remains serial. Each governed provider call, including
the existing single protocol repair, uses the published per-call timeout,
clipped by the actual remaining authorization scope (and any finite upstream
run deadline). It must not spend the first call's elapsed time a second time by
treating a purpose-binding transport timeout as a new shared job deadline.
For example, a 43-second malformed response under a 60-second binding does not
leave only 17 seconds for the repair unless the upstream task actually has only
17 seconds remaining. `ModelRequestRuntime.resolve` still governs each call;
no publication setting, attempt count, permission or cancellation is changed.
The legacy no-published-model path retains its configured shared verification
budgets. This follows actual body timeouts at the
old 30-second limit and repeated identical sources; it does not treat a
timeout as semantic rejection or infer that source duplication caused it.

The offline full-chain test exercises Evidence admission, protocol repair,
semantic rejection, scoped draft revision, re-verification, Delivery and actual
Excel output. It substitutes the two model boundaries, so it does not establish
semantic accuracy. The two real documents remain the independent acceptance
gate; historical v3 failures remain unchanged below.

### Protocol delivery repair (2026-11-05)

Single-claim, shared-source batch, and requirement-coverage requests now receive
their actual response DTO JSON schema on the initial request as well as the
existing repair. Schema bytes count against the same input limit during packing
and dispatch; no Evidence, review units or diagnostics are truncated to fit.
Enum reasons and array/object shapes come from that DTO, not duplicated examples.
Strict validation still rejects malformed positive receipts; sending a complete
schema is not proof that a model will comply or judge entailment correctly.

## Private source alignment v3 (2026-11-04 candidate)

The existing independent Analysis verification call now receives complete
server-selected review units with fixed IDs, display paths and exact character
offsets. Fields, items, children, headers, cells and audience remain covered;
delimiter-based segmentation does not claim atomic semantic decomposition.
Selected Evidence text is losslessly segmented into private `Q` excerpts with
offsets. These restore through the existing E-to-canonical mapping and never
create public citations, additional retrieval or another orchestration chain.

The private response contains `units` followed by aggregate `outcome`. Each unit
has its exact `id`, `verdict`, `reason` and selected `evidence` Q references.
IDs must cover the server list exactly once, including rejected candidates.
Every positive unit requires a real, nonempty selected excerpt. Rejections must
locate a specific `gap`; contradiction also requires a source excerpt. Advice
rejected for an embedded fact must identify an exact `fact_fragment` in that
unit. Gaps use the existing bounded public rejection summary, without exposing
reasoning. Aggregate results must agree with individual verdicts.

Facts, justified interpretations, presentation labels and new relevant proposals
remain distinct. A proposal or label cites its relevant topic/premise, without
requiring the new wording or frequency to already exist in the source. Preserved
table cells and facts embedded in advice retain factual verification. Positive
presentation reasons are restricted to title/header paths. Strict JSON parsing
rejects duplicate keys, nonfinite values and malformed responses. Bare verdicts,
v2 four-bit receipts and old `evidence_scope`/`evidence_ids` response shortcuts
cannot bypass v3. Historical decisions are not rewritten.

The server can reject a positive factual receipt when its single attested quote
contains a uniquely aligned clause and the rewrite drops or changes that
clause's explicit frequency. This uses separate anchors in the subject and
predicate and does not treat a marker in an unrelated clause as binding. It
does not prove arbitrary paraphrases, relationships, document origin or current
contract status. The failure is semantic and can use the existing draft repair.
A well-formed negative receipt retains each distinct diagnostic for repair,
including any qualification at its end. The existing completion budget bounds
the source response. Scope, required units, reason and positive evidence checks
still apply.

Public decision DTOs, candidate hashes, Evidence identities, permissions,
versions and group-level citation binding remain unchanged. Input/output limits
remain 8000/512 with the existing deadline and one verifier call. A minimum
complete-response precheck fails explicitly when impossible; actual responses
can still exceed the output budget. No units are silently dropped or retried in
a new model stage. This is an existing-contract repair with no new feature flag.

Quote existence and complete receipts do **not** prove entailment. The real v2
run 41 still admitted an unsupported relationship and rejected supported text.
v3 replaces that private protocol. Real run 42 still admitted an unsupported
pairing and incorrect historical/service-period assertions; malformed aggregate
keys and output truncation also removed otherwise reviewable content. **Real
semantic acceptance failed.** The independent instance is stopped and its grants
revoked. Current evidence and remaining acceptance are in the
[handoff](../reports/agent-comprehensive-20261102/integrated38-runtime-handoff.md).

## Superseded v2 receipts (2026-11-04; real run 41 failed)

The previous independent attachment verifier requested `checks` in the same existing
completion. The server enumerates `review_units` in a stable order from every
nonempty display field, outline item/child, table header and cell in a canonical
candidate. Unparsed content remains one complete raw unit. Units reference the
existing content by path; they do not duplicate or rewrite the candidate, become
Evidence, or create another retrieval or model stage.

Each unit requires a four-character receipt using `P` (pass), `F` (fail), or `U`
(uncertain): content support/advice acceptability, relationship associations,
qualifier strength, and authorized/source coverage. The original distinctions
between facts, inferences and supplementary advice apply throughout, including
embedded facts in advice and mixed tables. New proposed frequencies or completion
criteria do not require verbatim source endorsement.

Fresh positive verdicts require exactly one complete all-pass receipt per unit,
for both supplied-group and legacy-ID response shapes. Bare positive verdicts,
missing/extra/invalid receipts and contradictions fail closed; legacy IDs cannot
bypass this check. Negative responses retain their existing rejection summary
and revision path. Previously persisted verified claims and historical responses
are not rewritten or retrospectively declared invalid.

The public decision DTO, canonical claim/hash, Evidence identities, citations,
permissions and version checks remain unchanged. The 8000-token input, 512-token
output and existing time limits remain; over-budget coverage must fail explicitly,
not silently omit units or add another model call. An explicit receipt is not a
proof that a model's semantic judgement is correct, and a whole-body receipt does
not establish atomic-claim coverage. Actual improvement on the saved failures and
the independent synthetic notice still requires authorized real-model validation.

## Private Analysis map source groups (2026-10-26)

The proposer map prompt presents each continuous context group as one selectable
`G` source containing its original member texts and readable locations. Members
do not expose separately selectable `E` IDs. Ungrouped sources retain `E` IDs.
These are private prompt syntax, not new Evidence, citations, DTO fields or
executable capabilities. Only an explicitly selected group expands through the
current map's immutable membership mapping to original IDs. An unselected group
never appends references, and group context does not verify a claim.

The map's model-facing file table contains only private F IDs and display names;
raw attachment IDs remain internal file keys for authorization and same-name
file separation. For one trusted source with unchanged content and query,
re-upload identities do not alter the complete proposer prompt. Reduce keeps
private E references, while bounded repair consumes the untrusted candidate
response rather than introducing a new source table. This removes nonsemantic
identity variation; it neither promises stable model verdicts nor establishes
the cause of a historical semantic refusal.

Groups use trusted consecutive structural chunk ordinals within the same file,
source/manifest version and table/page/heading scope. A context group is bounded
by the actual current map input and the existing 256-reference limit. The parser's
`chunk_target_tokens` remains source metadata, not a second context-group cutoff;
complete map prompts still obey their original input budget. Unknown ordering keeps atomic references.
The prompt retains each member's original text and readable locators; internal
locator identity remains unchanged in governed Evidence and verification.

Each map owns its exact membership mapping. Group names derive from the stable
proposal-wide first-member E number and skip canonical-ID collisions. Unknown,
cross-map, hidden-member, duplicate and overlapping references are rejected; expansion is
validated against the existing 256-reference bound. Reduce and the independent
verifier restore references through the existing one-to-one E/canonical mapping.
The current verifier response is v3 above; the former supplied-group syntax is
retained below only as history.
The existing canonical spelling remains accepted only for presented ungrouped
singletons; both spellings of a hidden grouped member are rejected. Coverage
remains successful actual map input, not selected groups. A broad group cannot
authorize unsupported facts or audiences. All complete prompts still pass existing token/time/call budgets.
No parser/chunk manifest, targeted retrieval, feature flag or formal contract
changes are introduced by this private representation.

## Historical private verifier supplied-group verdict (2026-11-03)

Its private response syntax is superseded by v3 above. The canonical selected
group binding remains; the old response shape is no longer an admission path.

The same independent verification call judges the claim against its entire
actually supplied, already authorized Evidence group. Its requested private
response uses `evidence_scope: "supplied_group"` and no `evidence_ids`, alongside
the existing outcome vocabulary and optional negative `unsupported_summary`.
On a positive verdict, the server binds only the unique original canonical IDs
of the selected items supplied to that call. Other admitted bundle items are not
added. This is group-level support, not a claim that each member separately
supports every sentence. Citation identity remains Evidence-owned; attribution
may be broader than a verifier-selected minimal subset.

Legacy `evidence_ids` responses still follow the original strict per-reference
restore checks. The two private shapes are mutually exclusive by field presence,
including an empty ID array. Unknown/null scope, positive summary, legacy empty
positive support, and any unknown/altered legacy ID fail closed. A malformed ID
such as `6` is never repaired to `E6`, discarded, or sent through semantic-content
revision. Negative group verdicts retain the original semantic rejection summary
and review path. Formal SemanticVerificationDecisionV1, snapshot, citation,
permissions, scope/version checks, 8000 input/512 output budgets, time limits and
call counts remain unchanged. Full-text and targeted attachment callers share
this verifier; other verification providers are unaffected.

## Private canonical candidate content (2026-11-03)

For every statement kind, a known AttachmentDocumentContentV2 or
AttachmentRecordSetV1 candidate is represented once as `claim.content`, a direct
JSON object, only if its typed canonical `claim_text` exactly equals the original
candidate text. The private prompt then omits the encoded `claim.text` string and
the former recommendation-only duplicate `candidate_content`. Formal claim text,
hash, IDs, Evidence body and source binding do not change. Serializing the content
with the existing canonical formatting reconstructs the original text verbatim.

Unknown, malformed or noncanonical content (including duplicate keys or omitted
canonical fields) stays entirely in raw `claim.text`; no partial extraction or
normalization silently removes text. Recommendation coordinate partitions use
the same parsed object and retain their original semantics; `claim.content` does
not approve any field. Fact/inference and recommendation review rules, supplied-
group/legacy-ID output protocols, budgets, deadlines and call count are unchanged.
This is an input-representation experiment, not evidence that encoded JSON was
the sole cause of prior semantic false acceptance or rejection.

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

### Whole-column blank counts (2026-12-24)

An explicit single-table question that names the columns and requests blank
counts across all rows uses the existing full-text attachment path. The
single-goal V2 candidate can be resolved deterministically for this entire
operation. A field name alone cannot bound a row search. Additional filters,
cross-source operations and compound tasks do not qualify. The existing
full-text switch, actor/session checks, grants and budgets still apply.

The private projection can issue `attachment-table-manifest.v1` for one
untruncated CSV or XLSX matrix with no merged cells, no omitted rows and a
constant width. Splitting each projected row must restore the parser's trimmed
cells exactly, including empty edge cells. An explicitly delimited all-empty
record contributes one cell per column. An empty line without a recoverable
width cannot be certified. The persisted manifest hash binds the version.
Execution and Evidence propagate it through the existing
`manifest_schema_version` field.

The registered formula `table.blank_count.v1` requires a unique first-row
header, all named columns, and complete consecutive rows from a single table
and manifest. It counts empty and whitespace-only cells below the header.
Zeros, textual placeholders and saved formula expressions are populated.
One verified calculation binds the ordered column request and all row evidence
IDs, including the header. The verifier recomputes it on the frozen bundle.
Delivery accepts this formula only with verified calculation status, identical
text and the same evidence set. Missing proof, split rows or an exceeded
256-reference budget produce a limitation without guessed counts.

Existing `attachment-analysis-manifest.v1` files stay readable. They cannot
establish reversible cell boundaries for this calculation. Request a fresh
upload when the proof is absent. To roll back counting, retain both manifest
readers and revert the routing, calculation and delivery changes together.
Older binaries that understand only the original version require reprojection
from authorized originals before reusing new table manifests. Do not relabel a
manifest or reuse grants across versions. No upload, SSE or UI schema changes.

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

Processing coverage and semantic citation coverage are distinct. Each successful
map records its actual server-supplied input IDs, never model-declared coverage.
All admitted items must occur in successful map groups, and the final processed
set must equal the original bundle. A failed or omitted group cannot be filled
by exact-excerpt sentinels and reported as complete. Each map claim must cite
nonempty, unique IDs strictly within that group's scope, but its claims need not
collectively cite every input item: a title, table header or source without a
relevant supported conclusion need not become a displayed fact. No missing ID
is automatically attached to a claim. Reduce still preserves every support ID
already used by its input semantic claims, while carrying the independently
recorded processed-source set. Scope checks, exact Snapshot closure, independent
claim verification and all budgets remain mandatory. Full processing coverage
does not certify that every meaningful topic was correctly interpreted or fully
presented; that remains a separate content acceptance question.

The existing premise-bound interpretation mode first requires all factual
premises to verify, then independently verifies the new candidate text; it is
not an exemption for facts or numbers embedded in an interpretation. Premise
support bounds the interpretation's Evidence IDs. Evidence-supported inferences
and recommendations need not be verbatim excerpts, but unsupported amounts,
deadlines, obligations, and other new factual assertions are refused. All calls
share the original verification deadline. Claims that do not fit that budget
fail closed instead of reducing verdict labels without source text.

The attachment verifier's private model response adapter validates the original
reference list (at most 256 entries), ID types, verdict enum and strict keys
before resolving every entry against the selected claim's exact Evidence scope.
Repeated valid references, including alias/canonical spellings of the same ID,
then normalize to one canonical reference in the existing unique decision DTO.
Unknown references still fail the entire response, and an unsupported verdict
never becomes supported. This format normalization adds no source or support
weight and does not relax proposal duplicate/overlap checks or model budgets.

Verification presents selected full-text Evidence in original structural order
within each file when current chunk IDs provide unique trusted ordinals and
source/manifest versions agree. It reuses the proposer's ordinal predicate;
unknown, mixed-version, duplicate-order or retrieved inputs keep their existing
stable order. The one-to-one alias restoration contract, selected/formal
Evidence IDs, original content, Snapshot and citations remain unchanged.
Private aliases and the prompt's claim reference list are assigned in that
trusted selected-source order, before the model call and response restoration.
The verifier's file table exposes only private F IDs and display names; raw
attachment IDs remain internal keys, so same-name files still remain distinct.
For the same single trusted source, selected content and claim, re-upload IDs
therefore do not change prompt bytes or alias meaning. Unknown-order and
multi-file ordering retain their existing fallback; this does not promise
deterministic model verdicts or establish a cause for earlier semantic refusals.

Every Evidence item also receives a deterministic, bounded exact-excerpt
coverage sentinel. These internal facts keep the verified Snapshot closed over
the complete admitted bundle without copying full chunks into the Analysis
output budget. All interpretation candidates, including recommendations, bind each cited source to its
existing exact fact when that fact preserves the entire same-source Evidence
text; only sources without such complete facts use semantic-finding premises.
This avoids inheriting a finding's redundant source declarations that its
independent verifier later narrows. A truncated sentinel never grants support
to the remainder of that source. Both the exact premise and the interpretation
still pass the existing independent verifiers. This corrects the earlier local
finding-only recommendation binding: a finding may omit or narrow an identity
row without removing that complete original fact's support for another claim.
Advice and its audience are independently checked; exact facts do not approve
unsupported assertions. The generic premise contract, verifier, and budgets are
unchanged. See `attachment_document_template_v2.md` for the
current typed conclusion/overview slots and internal binding rules.

Delivery positively recognizes the semantic verifier reason,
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

## Candidate outline structure in semantic verification (2026-11-03)

For an exact canonical document candidate with nonempty `items`, the same private
verification request includes server-computed `candidate_structure`:
`top_level_item_count` and `child_counts_by_item`. These values count only the
submitted candidate arrays; they are not source-document topics, headings, rows
or completeness statistics. Examples, subsets and grouped steps must not be
treated as exhaustive source lists. The existing verifier is asked to check
explicit enumeration claims against the collection they actually describe and
to continue grounding claimed source totals in source Evidence.

Candidate text, hashes, Evidence selection, shared decisions, output schema,
call count and budgets remain unchanged. Raw/noncanonical content, records and
empty outlines do not gain inferred statistics. This input improvement is not a
deterministic natural-language count validator: a model may still misidentify a
count's referent or miss a contradiction. Local tests prove the projection and
scope boundaries, not correction of the actual integrated33 false approval.

## Request coverage and recovery (2026-11-04)

Model-proposed attachment candidates now require the request-coverage receipt
described in [Analysis verification](analysis_verification_v2.md#附件请求覆盖回执2026-11-04).
The existing coordinator carries that same immutable receipt into its verified
artifact. Candidate submission is not completion: substantive request coverage
is checked before claim verification, then recalculated after rejected claims
are removed. Generic inability remains incomplete. A source-bounded unknown
with specific information needed can satisfy a request for current status
without inventing a renewal, deadline or implementation fact.

The existing draft review additionally carries `missing_requirements`, optional
`coverage_document_indices`, and the currently admitted `allowed_source_refs`.
Only reported omissions authorize additional source-bound candidates; existing
verified documents are editable only at listed coverage coordinates. Rejected
records retain their existing exact row correction rules. Existing-table edits
cannot add rows/claims or rewrite original cells. Any needed reading returns
through the same registered Execution read and Evidence admission, restricted
to those sources. Revisions pass both original factual verification and request
coverage again within the existing revision/cancellation limits. A technical
coverage failure is never itself permission to invent content or expand scope.

Delivery checks that every required verified Claim is actually bound to a
summary, finding or table block. Citation-only or limitation-only mentions do
not count. A lost presentation returns `ATTACHMENT_DELIVERY_REQUIREMENT_NOT_PRESENTED`;
it does not ask the model to change correct facts to compensate for a projection
defect. Normal rejected content instead returns to the existing draft revision
loop before final publication. If that loop cannot finish, material limitations
keep the actual answer partial; a limitation alone cannot be a completed answer.

The reuse key includes the request-coverage contract version, so a new request
cannot reuse a pre-coverage answer as newly verified. Historical display is
unchanged. No public SSE, AnswerView, source permission or model release changes
are required. Coverage and semantic judgments remain model-dependent; local
scripted checks and old-response replay do not prove their real accuracy.

### Requirement/answer/revision seam repair (2026-11-05)

Current reviews emit the v2 coverage receipt described in Analysis verification.
An overall positive cannot override a missing object, operation, time, output or
retention-condition comparison. Completion witnesses are actual candidate text,
including a bounded unknown and its resolution information. Delivery checks
their text as well as existing IDs, retaining same-Claim paragraph splits and
per-finding identity. Old receipts remain readable; their version cannot satisfy
the current completed-turn reuse key.

Submission and revision additions share the existing authorized-unread source
check. Before any draft mutation, unread authorized sources return read_required;
foreign sources or fabricated chunk IDs remain denied. Rejected table rows can
request the existing bounded read of their original sources. Row correction then
rebinds that candidate to actually read chunks of those same sources, so a newly
read corrective passage reaches Analysis. Unchanged rows and other candidates
are retained. No additional tool, retrieval path, memory or citation map is added.
