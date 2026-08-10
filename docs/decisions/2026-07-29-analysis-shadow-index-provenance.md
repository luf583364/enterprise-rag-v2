# ADR: Analysis Shadow Index Provenance Binding

## Status

Accepted and verified on the owner-approved `xlsx` pilot. Rebuild, activation
and any later production-KB rollout remain separate Owner Gates.

## Context

`knowledge_search` returned citation-capable `EvidencePack` objects, but EE-13
always emitted `SourceProvenance.index_version=None`. The default Evidence
Provenance Policy correctly rejects `document_support` without an immutable
index version, so real retrieval results produced empty governed Bundles and
Analysis Shadow could not create Claims.

## Decision

1. Retrieval resolves one request-local `RetrievalIndexBinding` containing the
   exact collection and active index ID before querying the vector store.
2. `RetrievalPlanner` writes that active index ID to the request-local
   `EvidencePack`; EE-13 carries the same value through its canonical projection
   into `SourceProvenance.index_version`.
3. A KB without an active index version continues to query the Legacy
   `kb_default` collection for the current answer path, but its governed
   Evidence remains unversioned and is rejected.
4. Neither `legacy`, `kb_default`, a release ID, current time nor a derived
   collection guess may substitute for a real active index ID.
5. Shadow still consumes the same already-authorized result and must not read
   the index registry or repeat retrieval.

## Failure and rollback

Embedding fingerprint mismatch fails before retrieval as before. Missing active
version fails closed only at governed Evidence admission and does not change the
Legacy answer, Citation or SSE.

Runtime rollback remains `FF_V2_EXECUTION_EVIDENCE_SHADOW=false` plus API
restart. Code rollback removes the request-local binding propagation; it must
not weaken the Provenance Policy. Activating or retiring an index version is a
separate data-plane operation and is not performed by this change.

Index rebuild failures are recorded as immutable `failed` versions. A failed
rebuild restores the source ingestion-job state instead of making an already
published source file appear failed. Failed versions cannot be activated.

## Owner-approved pilot

On 2026-07-29 the owner explicitly approved sending the `xlsx` pilot's 91 text
chunks to the configured Zhipu `embedding-3` API, rebuilding the index, and
activating it.

- The first restricted-network attempt is retained as `xlsx-v1` with
  `status=failed` and zero chunks.
- The successful build is `xlsx-v2`, collection `kb_xlsx_v2`, with 91 chunks
  and fingerprint `zhipu:embedding-3`.
- `xlsx-v2` was activated only after its ready-state, record count and sample
  query hits were verified.
- Live request `47f1d012-d009-4ed9-9f2e-2bd0894af831` resolved the request-local
  binding to collection `kb_xlsx_v2` and index version `xlsx-v2`.
- Governed Evidence accepted 4 items, rejected 0, and recorded zero data-control
  blocks.
- Analysis Shadow produced `shadow_verified_with_limitations`, 4 verified
  claims, 0 rejected claims and a Verified Analysis Snapshot.
- The limitations are expected: document freshness/data-as-of is not exposed
  and the delta budget is unavailable. They are not index-provenance failures.

Historical blocked comparisons remain immutable. The admin summary therefore
shows one new limited result alongside the pre-fix blocked records; old records
are not rewritten to make the pilot appear greener.
