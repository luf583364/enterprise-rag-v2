# Experimentable RAG boundaries — limited, evaluatable pluggability

> Design intent for the future **data platform** (切模型 / 调参 / 测优劣). This is
> NOT an instruction to build a plugin framework now, and NOT a frozen interface
> spec. It marks **where** future swap points live and the **minimal I/O** each
> seam must preserve, so when P3 builds the first real implementation we already
> know the shape. **Interfaces are finalized only after the first real
> implementation exists** (avoid locking an abstraction we haven't validated).
>
> Governing rule (do not violate): **abstract a module only when there are ≥2
> real candidate implementations, or a near-term A/B is committed.** No `BaseXXX`
> for every Service "because it might be useful later". The pipeline orchestrator
> stays stable; experiment components are chosen by config; production may run
> only an evaluation-approved config version.

## Three tiers

### Tier 1 — stable business modules: do NOT pluginize
Upload security, knowledge-base management, auth, file status/lifecycle,
persistence, the SSE event protocol, the Trace base structure.

**Why no abstraction**: these encode product/safety invariants, not algorithmic
choices. There is no "alternative auth algorithm" to A/B. Over-abstracting them
adds indirection with zero experimental payoff and weakens the guarantees
(an upload-security "strategy" is an attack surface, not a knob). They change by
requirements, not by experiment. Keep them concrete and well-tested.

### Tier 2 — document-processing modules: limited replaceability
`DocumentParser`, `TablePreprocessor`, `TableToTextRenderer`, `Chunker`.

These already have a stable minimal contract (the `ParsedDocument`/`ParsedTable`
shape), so they are **swappable behind that contract** without inventing a
framework. Replaceability is realistic here (a different chunker, a Docling
parser later) but the swap point is the **existing data contract**, not a new
plugin base. Config selects the implementation; the contract is the boundary.

| Module | Min input | Min output | Config entry (future) | Replace when |
|---|---|---|---|---|
| DocumentParser | file path + content_type | `ParsedDocument(blocks, tables, context)` | `parser_router` by type | a new format / a better PDF/OCR engine lands |
| TablePreprocessor | `ParsedTable(raw_matrix, merged_ranges)` | `ParsedTable(headers, rows)` | — (one impl) | a different header/merge strategy is needed |
| TableToTextRenderer | preprocessed `ParsedTable` | text evidence chunks (+provenance) | `chunking_config` | a different table verbalization is A/B'd |
| Chunker | `ParsedDocument` | `VectorRecord[]` (+metadata) | `chunking_config` (size/overlap/strategy) | A/B chunk size/strategy |

### Tier 3 — experiment-core modules: explicitly replaceable
`Embedder`, `VectorStore/Retriever`, `Reranker`, `QueryRewriter` (later),
`Router` (later), `Generator/LLM Provider`, `PromptTemplate`.

These are where the data platform actually experiments. Each gets a thin
interface **once P3 builds the first real implementation** (not before).

| Module | 职责边界 | 最小输入 | 最小输出 | 可切换配置 | 不该它负责 | 初期是否真要抽象 | 何时加第二实现 |
|---|---|---|---|---|---|---|---|
| Embedder | 文本→向量 | `list[str]` | `list[vector]` | model, dim, batch, device, normalize | 检索/打分/存储 | **是**(云 vs 本地已是两候选) | P2/P3 接第一个真模型时 |
| VectorStore/Retriever | 存/取向量 + 结构化过滤 | query/records + `where` | `ScoredRecord[]` | backend(chroma/qdrant/memory), top_k, filter | embedding/rerank/作答 | **是**(memory→chroma→qdrant 三候选) | P2 接 chroma 时定接口 |
| Reranker | 重排候选 | query + texts | scores | model, top_n, shadow/live, threshold | 召回/生成 | 待 P3(只有 bge 一候选时先不抽) | 出现第二个 reranker 或 A/B 时 |
| Generator/LLM | prompt→文本(流式) | messages/prompt | token 流 | provider, model, temp, timeout, retry, fallback | 检索/路由/证据 | **是**(GLM+Ollama 已两候选) | P3 接 LLM 层时 |
| PromptTemplate | 组装 grounded prompt | evidence + query | prompt | template version | 调模型/检索 | 待 P3(版本化即可,不必接口化) | 多模板 A/B 时 |
| QueryRewriter | 追问→standalone | query + history | structured rewrite | strategy, model | 路由/检索 | 否(先用确定性规则) | 引入模型改写做 A/B 时 |
| Router | 域判定 | query + context | route + reason_codes | rules/model, flags | 各域内部 planner | 否(先确定性两阶段) | LoRA/模型路由 A/B 时 |

**Pattern**: orchestrator (`chat_service`/`ingestion_service`) stays stable and
depends on the interface; the concrete impl is injected from a config snapshot.
Production runs only an approved snapshot; experiments swap one variable at a time.

## Experiment / evaluation loop (design only — do NOT implement now)

```
Dataset Registry
  → Pipeline Config Snapshot
  → Experiment Runner
  → Retrieval / Generation Results
  → Metrics
  → Artifact / Trace
  → Compare Report
  → Approved Production Config
```

This loop **inherits V1's already-paid-for eval discipline** (codex.md / iron
laws #3, #4): the frozen eval set is immutable, A/B runs the *same* frozen eval,
new data entering `train` passes the isolation check (exact/normalized overlap +
Jaccard ≥ 0.8 = BLOCK), and only human-approved configs/labels are promoted.
The data platform must not become a way to overfit a moving eval.

### 1. Dataset minimal fields
`query`, `expected_answer / must_have_facts`, `expected_citations`,
`prohibited_facts`, `conversation_context`, `tags`. (This is a superset of the
existing `tests/evaluation/regression_cases_v2.jsonl` schema — reuse it.)

### 2. One experiment must record
`dataset_version`, `pipeline_config`, `embedding_model`, `chunking_config`,
`retrieval_config`, `reranker_config`, `llm_model`, `prompt_version`,
`code_version / git commit`, `latency`, `token/cost (future)`, `metrics`,
`per-case outputs`. (Provenance so a result is reproducible and comparable.)

### 3. Variables actually worth comparing first
`chunking`, `embedding`, `top_k`, `reranker`, `retrieval strategy`. (These move
retrieval quality the most; everything else is second-order.)

### 4. Out of scope now (do not build)
Automatic hyperparameter search; full grid sweeps; Kubeflow/Ray/MLflow; online
random production-model switching; LLM-judge as the *sole* arbiter (use it only
alongside deterministic must-have-facts / prohibited-facts assertions).

## When to add the abstraction (decision rule, restated)
For each Tier-3 module, add the interface at the moment its phase builds the
first real implementation AND (it has a second realistic candidate OR a
committed A/B). Until then it is a concrete function. This keeps the boundary
honest: we abstract what we are about to vary, not what we imagine varying.
