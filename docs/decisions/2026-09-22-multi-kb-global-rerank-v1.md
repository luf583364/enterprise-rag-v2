# Multi-KB Global Rerank v1

Status: implemented behind rollback controls; owner quality/performance acceptance pending.

## Decision

The authorized multi-knowledge-base Execution path may use this single chain:

`request-scoped embedding -> per-KB raw Hybrid recall -> RRF(k=60) -> evidence-identity dedup -> one batch rerank -> CoverageSelector -> EvidencePack`.

The feature does not create another top-level pipeline. `AuthorizedResourceRoutingService`
still selects only resources inside the verified `ScopeGrant`; `AnswerService` remains the
Execution coordinator; `RetrievalPlanner` retains the existing table-fact/vector Hybrid
algorithm; Evidence, Analysis, Delivery, Citation and SSE contracts are unchanged.

## Typed profile and rollout

`RetrievalProfile` owns three bounded values:

- `rerank_strategy`: `per_resource` or `global`;
- `per_resource_recall_top_k`: default 20;
- `global_rerank_top_n`: default 30.

`FF_V2_GLOBAL_KB_RERANK_V1` is an additional runtime gate and requires
`FF_V2_AUTHORIZED_RESOURCE_ROUTING`. The feature runs globally only when both the flag is
enabled and the profile strategy is `global`. Disabling either control restores the retained
per-resource rerank path without code rollback. The public `retrieve(top_k=...)` experiment
interface remains per-resource and compatible.

## Request context and model calls

An immutable `RetrievalRequestContext` is created before KB workers start. It contains only
the normalized query binding, one optional precomputed vector, its release-safe embedding
fingerprint and aggregate timing. SQLite and in-memory vector stores consume this prepared
vector through additive methods; legacy `query(text)` remains supported. No request vector is
persisted or placed in process-global mutable state.

Raw recall never calls the reranker. The global candidate list is bounded through the existing
RRF implementation, whose `RRF_K` remains 60, and the existing evidence identity. Exact
identifier matches and complete table facts retain their pre-existing safety precedence and may
expand a nominal model budget. The selected global input is passed to one `rerank_candidates`
batch. The local CrossEncoder trace records lock queue wait separately from model inference.

## Authorization, lineage and failure rules

- Snapshot artifacts and Release lineage are resolved separately for every KB.
- Access is revalidated before backend recall, before RRF/model input, before any bounded
  table-start recovery read, and again before the final Evidence handoff when such a read may
  have occurred.
- Global table-context identity includes KB, file and table, preventing cross-KB collisions.
- Coverage and identifier completeness run after global rerank. Only their output builds the
  final `EvidencePack`.
- A partial operational failure keeps only already-authorized successful targets and retains the
  existing generic limitation. Authorization, lineage or evidence-integrity failures remain
  fail-closed.

## Trace and evaluation

The internal Evidence trace records embedding calls/latency, per-resource candidate and
dense/lexical/Hybrid latency, rerank strategy/invocations/queue/inference, RRF, dedup, Coverage
and total retrieval latency. `chat.retrieval` receives sanitized aggregate attributes only; no
query text, KB identifier, raw row or provider payload is added.

The frozen evaluation catalogue remains immutable. The pure Phase 7 comparator consumes
separately recorded observations and computes Recall@10, MRR, nDCG@10, Evidence Coverage,
Source Coverage, Citation Accuracy, Answer Correctness, retrieval/request P50/P95 and
CrossEncoder calls/request. It rejects unlabelled observations rather than fabricating values.

## Rollback

Set `FF_V2_GLOBAL_KB_RERANK_V1=false` and restart the API, or set
`retrieval.multi_kb_profile.rerank_strategy=per_resource` and restart. Neither rollback changes
indexes, ScopeGrant, Release bindings, citations, stored Evidence or SSE.

## 2026-10-14：问题预算与 Profile 衔接修复

已有 QueryPolicy 时，Profile 是部署上限，不再覆盖问题预算。每库召回取
`min(policy.candidate_k, profile.per_resource_recall_top_k)`；每个检索 Goal 的全局重排
取 `min(policy.rerank_top_n, profile.global_rerank_top_n)`；上下文仍由原 CoverageSelector
按该问题预算选择。没有 QueryPolicy 的旧调用方保留 Profile；显式 `retrieve(top_k=...)`
保留兼容路径。所有 raw result 必须携带同一份问题预算。

当前 single_fact 的 15/8/4 在四库下是最多 4×15 条普通召回候选、全局 8 条重排候选、
默认 4 条上下文，不是四库各重排 8 条。介绍/比较/表格等仍使用自己的策略，不统一成
15/8/4。RRF 保留现有来源覆盖和空库额度回填；编号/完整表格保护沿既有 ADR 可扩大
名义候选预算，`retrieval.result.protected_budget_expanded` 明确记录此情况。

这些是每库和每 Goal 的名义预算。请求级调用/时间上限仍由现有 Execution 执行，
查询日志累计真实候选及重排用量；不能把一个 Goal 的预算声称为请求总预算。
现有合同没有全请求候选数硬上限。增加这类硬上限、跨 Goal 分配或保护冲突的新拒绝
语义需单列合同评审，本修复不隐式实现。

复用 `FF_V2_GLOBAL_KB_RERANK_V1`，不新增运行时能力或配置。关闭后仍使用原逐库路径。
验证和未完成的真实验收记录见 `docs/reports/2026-10-14-simple-fact-budget.md`。
