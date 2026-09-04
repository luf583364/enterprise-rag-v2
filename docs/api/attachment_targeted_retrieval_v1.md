# Attachment targeted retrieval v1 contract

## Status

Owner-approved implementation contract, 2026-09-03. This contract is additive
to, and must not reinterpret, `attachment_full_text_analysis_v1`.

## Boundary

`knowledge.attachment_targeted_question` is a Query Routing Goal for a
specific clause, heading, page, table/row, or bounded topic in the temporary
attachments selected by the user. Its Execution capability is
`attachment_targeted_retrieval.v1`; it is not a knowledge-base capability.

Only an exact `AuthorizedScopeGrant` may authorize the capability. The grant,
RoutePlan requirements, Analysis directive, and retrieval universe must name
the same ordered attachment-reference set. Actual retrieved chunks may be a
non-empty subset of that set and may never be outside it.

## Routing and rollback

- Explicit structural locator or bounded topic question: targeted Goal, only
  when `FF_V2_CHAT_ATTACHMENT_TARGETED_RETRIEVAL_V1=true` and the current
  full-text capability is enabled.
- Whole-document, composite, and ambiguous requests: the unchanged
  `knowledge.attachment_full_text_analysis` Goal.
- Targeted flag off with full-text on: every attachment request uses the
  current full-text primary.
- Both flags off: the pre-existing 20,000 character/file and 48,000
  character/request compatibility path.
- Targeted on with full-text off: startup refusal.

A targeted RoutePlan cannot be reinterpreted after the targeted switch is
turned off. It returns a terminal safe refusal and requires a fresh route.
Targeted timeout, provider failure, tampering, budget exhaustion, and no hit
never fall back to preview injection, legacy execution, KB retrieval, or the
full-text tool.

## Retrieval universe and index lineage

Each attachment has an actor/session-owned derived `retrieval_index.json` in
its existing private attachment directory. The index contains identities,
content hashes, structural locators, vectors, and metadata; it is never a KB
collection and never exposed through attachment DTOs. It is bound to the
attachment ref, actor/session ownership hash, manifest hash, chunk-manifest
hash, chunker version, embedding provider/model/version/dimension fingerprint,
and index schema version. Any mismatch, corruption, or expiry rebuilds the
single-attachment index.

For a multi-file query, Execution creates a non-persisted
`AttachmentRetrievalUniverseV1` over the exact ordered refs and their exact
index/manifest hashes. Its hash is carried through tool result and Evidence.
No combined or orphanable multi-file index is persisted. Deleting an
attachment/session deletes its index under the existing private-directory
lifecycle.

## Deterministic policy v1

1. Exact structural locator matches are protected before semantic reranking.
2. Lexical and semantic candidates are each capped at 32.
3. Rankings from the sealed universe are fused by reciprocal-rank fusion with
   `k=60` and stable tie breaking: match class, fused score, attachment order,
   chunk ordinal, chunk ID.
4. At most eight evidence chunks are selected before same-attachment adjacent
   context expansion; emitted context is capped at 12,000 estimated tokens.
5. Index construction is bounded to 512 chunks and bounded provider batches,
   calls, deadline, and cancellation under the Execution budget.

An exact structural match may avoid the embedding provider only if precisely
one complete structural block is present in the sealed manifest without
truncation, gaps, or unprocessed chunks. It records
`ATTACHMENT_TARGETED_EXACT_MATCH_SEMANTIC_NOT_REQUIRED`. All other semantic
provider failures fail closed.

## Evidence, Analysis, and Delivery

Execution emits the targeted-retrieval result family. Evidence normalizes it
only as `AttachmentRetrievedChunkSupportContentV1`; it must not deserialize as
`AttachmentChunkSupportContentV1` or claim whole-manifest coverage.

Analysis accepts only a `grounded_answer` directive, admitted targeted-hit
Evidence, and the sealed universe. Every claim cites admitted Evidence. Empty
or low-confidence hits become a typed non-deliverable result; “not found” is
not proof of an absent document fact.

Delivery uses the existing `AnswerView` and `CitationItem` identities and
always displays: “仅覆盖与问题相关的召回片段，不代表全文审查”。 It exposes no
vectors, scores, raw authorization details, unpresented chunks, or internal
index metadata.

## Integration boundary

The neutral attachment-primary dispatcher receives an already validated
RoutePlan and selects exactly one profile by Goal. `AttachmentFullTextPrimaryRuntime`
is unchanged. Chat receives only a minimal result: Delivery view model,
compatibility text, presented citations, safe lineage references, outcome, and
bounded reason codes. It does not receive Execution, Evidence, Analysis, raw
chunk, vector, or ranking unions.

The existing `LegacyChatIngressAdapter` remains the trusted QueryEnvelope
compatibility ingress. Streaming retains its single existing standalone-query
context event but cannot emit duplicate queries, attachment content, vectors,
ranks, or authorization details.
