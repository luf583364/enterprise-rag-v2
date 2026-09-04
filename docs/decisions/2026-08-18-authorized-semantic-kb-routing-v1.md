# ADR：授权语义自动选库与跨库 Evidence 主链 v1

**Status:** Primary in the owner's local full-verification environment
**Date:** 2026-08-18
**Owning layers:** Query Routing / Execution / Evidence
**Extension point:** `AuthorizedScopeGrant -> ResourceSelectionPlan -> knowledge_search`

## Context

原有资源路由能够在授权目录中做确定性词法排序，但不能根据自然语言问题自动缩小到最相关的
1–3 个知识库；多库结果也缺少统一、与跨索引 raw score 无关的融合规则。新增能力必须继续使用
现有聊天主链、`ResourceSelectionPlan`、`EvidencePack`、Citation 和 SSE 合同，不能建立 Shadow、
Comparison、Canary 或第二条检索/引用管线。

本 ADR 只确认“功能代码可用”。它不代表真实第二知识库已经迁移，也不代表真实 Embedding/GLM
效果、生产流量、发布韧性或运维演练已经验收。

## Decision

采用以下唯一主链：

```text
QueryEnvelope / RoutePlan / AuthorizedScopeGrant
  -> request-pinned AuthorizedKnowledgeBaseCatalogSnapshot
  -> exact snapshot-bound ProfileIndex/ProfileVersion set + authorized KB allowlist
  -> safe approved-profile semantic recall (Top 1–3)
  -> zero: no_candidate / one: deterministic direct selection
     / multiple: one strict structured reranker call
  -> AuthorizedResourceSelector (the only ResourceSelectionPlan authority)
  -> bind AnswerService to selected SnapshotRef values
  -> bounded parallel retrieval (max 3)
  -> local-rank-only RRF (k=60)
  -> one EvidencePack -> the existing canonical Citation mapper
  -> the existing ResourceSelectionTrace and UI
```

### Profile semantic index

- `KnowledgeBaseProfileIndexBuilder -> FileSystemProfileIndexArtifactStore` remains the only publish
  authority.
- Only human-approved Profile fields are indexed: logical KB/profile IDs and hash, name, description,
  routing terms, business domains and entity types.
- Knowledge body, ACL detail, physical collection/backend reference, database URL and credentials are
  not Profile routing fields.
- Runtime search reopens only the immutable `profile_index_version_id` values pinned by the request
  snapshot. It validates every exact KB/ProfileVersion binding and requires all artifacts to match the
  configured embedding fingerprint before one query vector is generated and candidates are ranked.
- A candidate must match the request snapshot's exact
  `(kb_id, profile_index_version_id, profile_version_id)` binding. Different ProfileIndex version IDs are
  allowed only when all artifacts are in the same fingerprinted vector space; binding or fingerprint
  mismatch fails closed.

### Authorized selection

- `auto` and `all_authorized` use the current grant as the maximum candidate scope and select at most
  three KBs.
- `scoped` first intersects the explicit request with the current grant/catalog. That intersection is
  both the semantic-recall allowlist and the authoritative selector's eligible set; neither the model nor
  a retry may expand it.
- Semantic recall and reranking only produce ordered `AuthorizedResourceRankSeed` values. They cannot
  create a second plan or authorize a KB.
- The selector version is `authorized-resource-semantic-selector.v1`; its version, ordered candidates,
  scores and governed reason codes participate in the plan identity.
- Empty candidates produce typed `no_candidate`. Missing artifact/provider/model, malformed model JSON,
  duplicate or out-of-bounds KB IDs, and unapproved reason codes reject the whole selection; there is no
  hidden fallback to lexical routing while the semantic flag is on.

### Retrieval, Evidence and Citation

- Every selected KB consumes its exact request-pinned `SnapshotRef`; retrieval does not resolve a newer
  active Release.
- Pinned semantic requests have at most three KBs and use at most three workers. Completion timing never
  changes result order.
- Cross-KB fusion uses only the one-based rank within each KB with fixed `k=60`. Raw cosine, dense,
  sparse or provider rerank scores are not compared across indexes.
- Evidence identity includes KB, Release, content/index versions, document/revision, source kind,
  chunk/fact identity and content hash. Exact identifier rows already bounded by the per-KB retriever are
  protected from semantic quota truncation.
- Any selected pinned KB failure rejects the request before generation and Citation. Successful results
  produce one `EvidencePack` and reuse the existing canonical Citation projection; the frontend does not
  assemble citations again.

## Public contract and UI

No public event change is required. `ChatService` already selects and binds the authorized resource
service before document retrieval and projects the result through `ResourceSelectionTrace`.

The existing trace exposes only selected authorized logical resource IDs/names, selected/searched/hit/
failed status, bounded counts, selector version and safe reason codes. It does not expose hidden profile
candidates, Profile hashes, Release/artifact lineage, backend references, collection names, URLs, tokens
or customer body text. Existing Vue controls already default to “自动选择（推荐）”, retain scoped and
all-authorized modes, and render selected/searched/hit states by authorized resource name.

## Configuration and dependencies

- Feature flag: `FF_V2_KNOWLEDGE_BASE_SEMANTIC_ROUTING_V1`
- Typed setting: `knowledge_base_semantic_routing_v1`
- Code default, `.env.example` and example YAML: `false`
- Repository `.env` and local YAML audit mirror: `true`; `.env` is the runtime source of truth
- Required flags/services: authorized resource routing, KB Release pipeline, request snapshot pinning,
  ready shared semantic ProfileIndex, the configured embedding provider, and the dedicated structured
  KB reranker provider
- Configuration is fixed during Container construction; a change requires an API restart

When the semantic flag is `false`, Container does not construct the semantic selector/reranker and the
existing lexical `authorized-resource-selector.v1` behavior remains. Turning the flag off and restarting
is the documented compatibility rollback; no rollback drill is part of this development batch.

## Failure and data-access boundaries

- ScopeGrant, active source/KB bindings, request snapshot, exact profile version and Evidence lineage are
  mandatory controls and are not bypassed by the feature flag.
- Semantic selection reads only the immutable safe Profile artifact. It does not read knowledge body,
  a customer database, a vector collection catalog or conversation memory.
- The dedicated reranker receives only the effective query plus already-authorized safe Profile matches;
  its output cannot widen the candidate set.
- Retrieval remains the existing read-only knowledge-search capability. Analysis and Delivery do not
  query a backend directly.

## Verification scope

Verification uses synthetic approved Profile/Release/Snapshot fixtures, separate immutable ProfileIndex
artifacts with one shared embedding fingerprint, a fake structured reranker response and synthetic per-KB
Evidence. It proves snapshot-bound multi-index selection uses one query embedding, stays within authorization,
preserves flag-off full-target rollback, and traverses pinned retrieval, Evidence and Citation unchanged.

Deferred to a separate owner-approved plan: a second real KB migration, real Embedding/GLM calibration,
R1/R2/rollback drills, revocation/tombstone/emergency/timeout fault injection, Shadow/Comparison/Canary,
load tests, full frozen evaluation and production cutover.

## References

- `docs/api/knowledge_base_profile_routing_v1.md`
- `docs/api/resource_selection_plan_v1.md`
- `docs/plans/2026-08-18-kb-semantic-mainline-first.md`
- `docs/architecture/system_operating_guide.md`
