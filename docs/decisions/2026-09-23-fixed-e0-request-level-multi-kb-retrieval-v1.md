# ADR: Fixed E0 request-level multi-KB retrieval V1

- Status: **Accepted by owner on 2026-09-23; local global path approved for direct implementation on 2026-09-23**
- Date: 2026-09-23
- Owner: enterprise-rag-v2 human owner
- Contract: [Knowledge Skill request-level multi-KB retrieval V1](../api/knowledge_skill_multi_kb_retrieval_v1.md)

## Context

The authorized cloud-answer path is `Query Routing → Execution → Evidence → Analysis → Delivery`. Current Fixed E0 compilation creates one `knowledge_search` Execution node per selected KB; its Tool calls per-KB `RetrievalService.retrieve`, then Evidence fuses the KB candidates. By contrast, request-scoped embedding and `Hybrid → RRF(k=60) → dedup → Global CrossEncoder → Coverage` already exist in RetrievalService/compatibility `AnswerService`, but the formal Fixed E0 path does not invoke that strategy boundary. The [Phase 7 report](../reports/2026-09-22-multi-kb-retrieval-phase7-ab-acceptance.md) therefore has no valid online Global A/B; one ~49-second answer and ten `pdf`-only frozen labels cannot justify a default change.

The accepted [selected-scope decision](2026-09-08-knowledge-skill-selected-scope-v1.md) requires exact authorized scope, pinned Releases, one governed Evidence path and whole-request failure on any selected KB failure. The older [Global rerank decision](2026-09-22-multi-kb-global-rerank-v1.md) permits a partial operational result in its compatibility path. The owner has explicitly chosen **whole-request refusal for the new official Fixed E0 path only**. This decision does not rewrite that older compatibility policy or change partial-answer product semantics elsewhere.

## Decision

1. Extend the existing `knowledge_search` Execution capability, behind one new default-off connection flag `FF_V2_SKILL_MULTI_KB_RETRIEVAL_V1`. For an eligible multi-KB `KnowledgeSkillCompileRequestV2`, compile one hash-sealed request-level node and execute it through the existing PlanExecutor. Reuse `KnowledgeSkillScopeV1` for route-ordered source/KB/snapshot binding and `DocumentExcerptsPayload.v1`/`ToolResultEnvelopeV1` for output. Keep legacy one-node single-KB and per-KB-node plans intact. The flag is connection-only; existing `FF_V2_GLOBAL_KB_RERANK_V1` and `RetrievalProfile.rerank_strategy` remain the sole strategy controls.
2. Seal the exact internal V1 ranking-stage literal in the node's existing `inputs`: `evidence_fusion` for `per_resource`, `retrieval_finalized` for `global`. Strictly validate the literal and PlanRef at compiler, Tool and Evidence seams. No second payload family or orchestrator. Never infer finalization from node count. The Tool rejects configured-strategy drift from the sealed Plan.
3. For G1 `per_resource`, reuse request-scoped query context and each KB's existing `retrieve`, but **do not pre-merge** in Execution; the already-governed Evidence `fuse_knowledge_candidates` remains the only cross-KB RRF. For G2 `global`, reuse per-KB `retrieve_raw` plus `finalize_multi_kb` for existing RRF/dedup/one batch CrossEncoder/Coverage, then skip only Evidence's duplicate fusion. Both stages still undergo Evidence normalization, provenance, admission, sufficiency and citation governance; Analysis and Delivery remain unchanged. No Tool calls `AnswerService`.
4. Require exact selected source/KB pair equality and each KB's pinned snapshot before reads, before model input, at Evidence ingress and at Delivery as applicable. Validate every excerpt's own source and Release/index lineage; multi-KB packs have no authoritative pack-wide index version. An empty successful search proves every selected KB was attempted. Any failed selected KB, timeout, cancellation, revocation, incomplete pack or lineage mismatch refuses the whole official request before Evidence admission. The existing manifest wall-clock budget controls the single invocation and its child reads; no new retries or widened document scope.
5. The owner subsequently approved direct local implementation of the global path without a Gold/A/B gate. Preserve the old path as a no-code rollback. Diagnose the first real question with browser-visible first/full-answer time and separate backend stage spans; a single sample is not a P50/P95 or quality claim.

The [contract](../api/knowledge_skill_multi_kb_retrieval_v1.md) is authoritative for exact fields, status handling and rollback. This ADR approves **no runtime activation by itself**.

## Alternatives considered

| Alternative | Decision |
| --- | --- |
| Call `AnswerService` from the knowledge Tool | Rejected: it would import an answer-level orchestrator into Execution and retain its separate partial-result policy. |
| Keep one node per KB and share only the embedding | Rejected as the final architecture: it cannot deliver one request-level Global CrossEncoder without a second coordinator and would preserve the serial bottleneck. Retained as flag-off rollback and G1 comparator. |
| Pre-merge `per_resource` results in Execution and fuse again in Evidence | Rejected: it performs RRF twice, weakens G1 parity and adds avoidable work. |
| Introduce a new multi-KB result DTO/configuration switch | Deferred: existing sealed node inputs and typed excerpt/result envelopes suffice if strict parsing and exact scope checks pass tests. If they do not, return for owner review rather than silently extending contracts. |

## Consequences and risk controls

- The compiler, Tool context, result adapter, PlanExecutor provenance and Evidence ingress need small coordinated changes at one declared extension point. In particular, the existing single-KB Tool context and pack-wide index validation cannot simply be reused for a multi-KB result; the generic PlanValidator need not become a plural-scope authority. The legacy branch must remain unchanged and testable.
- Source IDs can repeat across distinct KBs; equality is over selected `(source_id, kb_id)` pairs, not an assumed one-to-one map. Route order is separate from sorted node scope fields. A mismatch, unknown ranking stage or revoked Release fails closed.
- The one Tool invocation lowers scheduler call count but does not reduce the number of authorized KB reads. Child reads share the existing timeout/cancellation and may be parallel only within that bound. Trace distinguishes wall time from summed per-KB time and CrossEncoder queue wait from inference.
- 2026-09-23 owner override: implement the simpler global path directly and diagnose one real question, without a Gold/A/B cutover gate. The A/B-only private scope/candidate record and read route are removed; standard payload-free Span/SSE, query log and audit remain. A single timing sample must not be presented as P95 or quality proof.
- The connection flag follows the repository configuration standard in `FeatureFlags`, `.env`, `.env.example`, and both YAML mirrors. Local `.env` enables the connection and existing global strategy; safe examples remain off. Turning the connection flag off restores the old Fixed E0 per-KB-node path without code rollback. The existing public `retrieve(top_k=...)`, Hybrid weights, RRF constant, Coverage and citation mapping stay unchanged.
- Safety/source identity remains exact and any critical BadCase regression is unacceptable. Formal ranking/quality comparisons and P95 require a separately approved data set and sufficient samples; they are not inferred from the one-request smoke test.

## Review checklist

- [x] Owner confirmed the Task 1 contract and subsequently approved local-on direct global implementation on 2026-09-23. The one-node extension point, whole-request refusal, lineage, Evidence/Coverage/Citation boundaries and rollback path remain in force.
