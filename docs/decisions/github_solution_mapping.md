# Reference projects, technique mapping & fix packages

> Mirrored from the authoritative source — Obsidian `V2版本_2.md` §参考项目与借鉴点 /
> §可执行修复建议 / §自动化提示词清单. That file stays the audit/problem-statistics
> source of truth; this doc is the in-repo copy so Codex and Claude Code (which only
> see this git repo) have it without filesystem access to the Obsidian vault.
> Principle: borrow **ideas and data structures**, not whole stacks. Each fix
> package below is already wired into a phase in
> [execution_plan.md](../migration/execution_plan.md) — this doc explains *why*
> that phase is shaped the way it is, not a second execution plan.

## Priority reference repositories

| Repo | Why it's relevant | What to borrow | What NOT to copy |
|---|---|---|---|
| [`infiniflow/ragflow`](https://github.com/infiniflow/ragflow) | Already ships dataset / parse-intervention / deep document understanding / cited QA as one product | File state machine, parse-intervention entry point, knowledge-set/chat decoupling, "parse quality first" | Its full agent platform and deployment footprint |
| [`Cinnamon/kotaemon`](https://github.com/Cinnamon/kotaemon) | Document-QA product shape close to ours | Citation preview, relevance score, PDF highlight, low-relevance warning, multi-doc table support | Its full multimodal roadmap |
| [`open-webui/open-webui`](https://github.com/open-webui/open-webui) | Mature chat UI / KB entry / model-integration thinking | Left-center-right layout, KB attached to chat, workspace-style IA | Its citation chain has repeated mis-mapping issues in upstream GitHub issues — do **not** copy that implementation |
| [`Mintplex-Labs/anything-llm`](https://github.com/Mintplex-Labs/anything-llm) | Clear resource boundaries: workspace / docs / vector store / settings | Workspace mental model, reset/rebuild entry points for files & vector stores | Its multi-user/plugin complexity |
| [`run-llama/llama_index`](https://github.com/run-llama/llama_index) | Data-framework thinking fits a backend rebuild | connector / index / retriever / reranker / query-engine layering | Don't re-bind the whole business orchestrator back into a framework black box |
| [`langfuse/langfuse`](https://github.com/langfuse/langfuse) | Production-grade LLM observability benchmark | request/span/trace structure, retrieval+generation unified observability, offline-eval entry point | No need to integrate the full platform in V2's early phases |
| [`vercel/ai`](https://github.com/vercel/ai) / `vercel/chatbot` | Mature chat UX, clean event-stream thinking | Chat UI state machine, message-stream UX, framework-agnostic streaming-UI hook pattern | Don't port to Next.js — borrow the interaction pattern only |

**Frontend takeaway**: three columns, right column collapsed by default (KB/sessions left, conversation center, sources+trace right, expand on click) — `open-webui` / `anything-llm` / `vercel/chatbot` all keep the main chat view restrained and push knowledge/sources/config into drawers or sidebars.

**Backend takeaway**: "parse before prompt-patch" (RAGFlow, LlamaIndex) — get complex documents/tables clean at ingestion; the answer stage should *constrain* evidence, not *repair* it.

## GitHub solution mapping (by problem class → concrete technique → fix package)

| Problem class | Recommended project / lib | Concrete technique | Fix package | Phase |
|---|---|---|---|---|
| **D — table-fact contamination** (highest priority) | [docling-project/docling](https://github.com/docling-project/docling), [infiniflow/ragflow](https://github.com/infiniflow/ragflow), [Unstructured-IO/unstructured](https://github.com/Unstructured-IO/unstructured) | Docling's **TableFormer** emits cell-structured tables (not flattened text) → derive row-level facts `{company, product_model, spec, table_id, page, row_text, source_span}`; "company → model" queries hit this structured index first, vector recall is fallback-only. RAGFlow's "intervene at parse time, decouple template from chunk" confirms: fix tables at ingestion, not by patching rows/columns at answer time. PDF edge cases: whitelist into Unstructured `hi_res`. | 四 | P2 |
| **A — routing convergence** | [aurelio-labs/semantic-router](https://github.com/aurelio-labs/semantic-router) | The "deterministic routing layer" pattern: embedding/rule-based domain decision first, then per-domain planner; route result carries `reason_codes`. Maps to our two-stage router (domain decision → in-domain planner), multiple guards no longer each mutate `route` directly. LoRA stays shadow-only, gated by feature flag. | 三 | P1 |
| **B — context resolution** | [run-llama/llama_index](https://github.com/run-llama/llama_index) | Condense-Question / Contextual-Retrieval pattern, **plus the field-drift guard we already validated in V1**: complete questions are never rewritten; only follow-up/pronoun/verification/correction questions are rewritten, and original slot words (delivery/customer/price) and category words (PP/grade) must survive the rewrite. Output structured `dialogue_act + standalone_query + entities`, never a free string. | 二 | P1 |
| **E — DB strict DTO** | [Mintplex-Labs/anything-llm](https://github.com/Mintplex-Labs/anything-llm) (resource/contract boundary) + SQLAlchemy/Pydantic | Three layers `intent_to_slots → sql_executor → db_result_dto`; DTO carries `columns/rows/missing_fields/warnings/query_meta`; a missing field returns `missing_fields=[...]` directly — `response_builder` is **forbidden** from guessing it. Duplicate rows handled by a primary-key dedupe step. | 五 | P3 |
| **F — SSE protocol freeze** | [sysid/sse-starlette](https://github.com/sysid/sse-starlette), [vercel/ai](https://github.com/vercel/ai) | Standard `EventSourceResponse` chunks; frontend dispatches by **event type**, never by guessing from body text (mirrors the Vercel AI SDK data-stream protocol). Freeze `start/context/route/retrieval/citations/answer_delta/warning/error/done`; `answer_delta` carries text only, `citations` is a terminal-ish event, no `answer_delta` after `error`. | 六 | P1 |
| **C — retrieval layering** | [qdrant/qdrant](https://github.com/qdrant/qdrant) | Payload-indexed exact filter on `kb_id/file_id/chunk_type` + hybrid query; **structured filter outranks pure vector** — exactly what Table Fact Index hit / vector fallback needs. Keep Chroma in dev, abstract a `VectorStore` interface so prod can swap to Qdrant. | 四 | P2 |
| **Citation single source (I/F)** | [Cinnamon/kotaemon](https://github.com/Cinnamon/kotaemon) | Citation preview + relevance score + PDF highlight + **low-relevance warning** as one package; `CitationBadges`/`EvidenceDrawer`/detail drawer all read the **same `CitationItem[]`**, no per-component re-mapping. Open WebUI's citation-mismatch issues are the negative proof: citations must come from a single source, never UI-side patched. | 七 | P4 |
| **H — span-level observability** | [langfuse/langfuse](https://github.com/langfuse/langfuse), [traceloop/openllmetry](https://github.com/traceloop/openllmetry) | request→span→trace model: retrieval, embedding, generation, agent actions each get a span; aborts keep a partial span. Even without adopting the platform, align with OTel GenAI semantic conventions; `schema_version + request_id` thread front-to-back. | 八 | P4 |
| **Regression gate / eval** | [explodinggradients/ragas](https://github.com/explodinggradients/ragas), [promptfoo/promptfoo](https://github.com/promptfoo/promptfoo), [confident-ai/deepeval](https://github.com/confident-ai/deepeval) | Table-driven `query → expected_route → expected_facts → forbidden_facts` cases (pytest parametrize / promptfoo assertions); faithfulness/context-precision guard "model must not fabricate facts". Carries forward the existing frozen-eval + `check_eval_train_isolation` anti-leak discipline (iron law #3). | 八 | P4 |

## Fix packages — condensed reference

Each package's target / steps / risk / automatable / regression-cases are detailed in the
Obsidian source; condensed pointers (phase mapping per `execution_plan.md`):

| # | Title | One-line target | Phase | Automatable |
|---|---|---|---|---|
| 一 | Freeze V1, establish V2 boundary | Isolate the running V1 from the in-progress V2 — directories, deps, logs, scripts | P0 | High (Claude Code/Codex) |
| 二 | Extract Context Resolution | Stop implicit rewriting; output structured `dialogue_act/standalone_query/entities/...` | P1 | High (Claude Code) |
| 三 | Converge routing to two stages | Replace stacked patches with domain-decision → per-domain-planner + `reason_codes` | P1 | Medium-high (Codex cleans rules, human sets priority) |
| 四 | Rebuild doc processing: Table Fact Index | Split chunk vs. table-fact production; structured hit first, vector fallback | P2 | Medium (Claude Code scaffolds, human reviews extraction strategy) |
| 五 | DB query → strict DTO | Three-layer DB pipeline; `missing_fields` instead of guessing | P3 | High (Codex) |
| 六 | Freeze SSE event protocol | Backend emits stable events; frontend renders by event type | P1 | High (Claude Code backend, Codex frontend) |
| 七 | Citations → single source of truth | One `CitationItem` model feeds every UI surface | P4 | Medium-high (Codex components, human confirms UI fields) |
| 八 | Observability + bad-case + train-data versioning | `schema_version` + span-level query event schema | P4 | High (Claude Code schema, Codex dashboard/aggregation) |

## Deep-audit prompt templates (reference)

These are the original Claude-Code/Codex audit-prompt templates from the Obsidian
plan. Most of their *output* already landed directly as
[`v1_call_chain.md`](../architecture/v1_call_chain.md) and
[`v1_risk_register.md`](../migration/v1_risk_register.md) (prompts 1–5, 9, 10 were
satisfied by reading the real V1 source instead of running the prompt verbatim).
Kept here as reusable templates for any **follow-up deep audit** Codex or Claude
Code needs to re-run against V1 during P1–P4 (paths corrected to the real V2 root,
`E:/TraeWorkStation/enterprise-rag-v2/`, not the placeholder `E:/AIProjects/...`
used in the original draft).

#### Prompt 1 — main dispatch chain audit
```text
目标：审计 V1 主调度链，找出 main.py 中所有横跨多层职责的函数与副作用，并生成可拆分方案。
输入文件：E:/TraeWorkStation/AICustomerService/demo/main.py, api_routes.py, input_handler.py
期望输出：1) 调用图 2) 每个函数的输入/输出/副作用 3) V2 拆分建议 4) 风险等级
校验标准：必须列出 process_query_stream、_resolve_context_for_request、_stream_doc_route 等入口
失败回退：若无法静态分析完整调用图，请先输出 import/调用索引和待人工确认点。
```

#### Prompt 2 — context rewrite / follow-up audit
```text
目标：审计 V1 的上下文改写与追问消解，识别所有可能导致意图漂移的逻辑。
输入文件：E:/TraeWorkStation/AICustomerService/demo/main.py, conversation_memory.py, chat_qa.py，若存在 rewrite 相关模块也一并扫描
期望输出：坏味道清单、追问类型表、建议的 ContextResolution DTO 与状态机
校验标准：必须覆盖 follow_up、verify_previous_answer、clarify 三类
失败回退：若未找到显式 rewrite 模块，请按调用点与 prompt 组装代码逆向推断。
```

#### Prompt 3 — routing chain audit
```text
目标：审计路由链，列出 analyze_route、routing_policy、router_time_guard、router_lora_policy、intent_router 的覆盖关系与冲突点。
输入文件：E:/TraeWorkStation/AICustomerService/demo/input_handler.py, routing_policy.py, router_time_guard.py, router_lora_policy.py, intent_router.py
期望输出：路由优先级表、冲突矩阵、V2 两阶段路由设计、可删除逻辑清单
校验标准：必须明确线上实际 route 与 shadow route 的边界
失败回退：若某模块未被主链调用，请注明"疑似遗留/影子逻辑"。
```

#### Prompt 4 — document retrieval chain refactor
```text
目标：重构文档检索链，识别 collection probe、deep retrieve、rerank、evidence aggregation 的职责边界，并输出 V2 接口定义。
输入文件：E:/TraeWorkStation/AICustomerService/demo/doc_retriever.py, doc_qa.py, doc_qa_service.py, evidence_aggregator.py, answer_composer.py
期望输出：检索分层图、Evidence DTO、Citation DTO、TableFactIndex 设计
校验标准：必须解释"新创碳谷型号串企业"的可能成因
失败回退：若无法确认表格污染源，请先输出所有表格相关代码路径。
```

#### Prompt 5 — DB query chain audit
```text
目标：审计 DB 查询链，定位字段映射、重复行、空字段猜测的根因，并生成 V2 DBResultDTO。
输入文件：E:/TraeWorkStation/AICustomerService/demo/db_qa.py, response_builder.py, query_router.py
期望输出：slot 提取表、SQL 生成路径、DTO 设计、重复行治理方案、缺字段降级策略
校验标准：必须覆盖订单号 RD0792504250068 的复现与修复
失败回退：若无法复现真实 SQL，请输出模拟 fixture 与待人工确认字段映射。
```

#### Prompt 6 — SSE protocol freeze
```text
目标：冻结 SSE 事件协议并改造前后端 parser/emitter。
输入文件：E:/TraeWorkStation/AICustomerService/demo/api_routes.py, main.py（V1 前端如仍需参考：原 ai-chat-vue 仓的 chatApi.js/http.js）
期望输出：事件协议文档、后端 emitter 修改建议、前端 parser 状态机、异常处理策略
校验标准：必须定义 start/context/route/retrieval/citations/answer_delta/error/done（V2 已于 P0 出口冻结为 answer_delta，见 events.py）
失败回退：若现有协议无法兼容，请先生成一层兼容适配器。
```

#### Prompt 7 — frontend message-model unification
```text
目标：统一前端消息模型，拆分 MessageBubble、CitationBadges、EvidenceDrawer、ThinkingTrace 的数据依赖。
输入文件：原 ai-chat-vue 仓 src/components/chat/MessageBubble.vue, CitationBadges.vue, EvidenceDrawer.vue, ThinkingTrace.vue（V2 对应件在 apps/web/src/components）
期望输出：统一 MessageDTO / CitationDTO / TraceDTO、组件职责表、最小改造补丁
校验标准：必须消除一个组件同时解析多种后端 payload 的情况
失败回退：若改动过大，请先引入 adapter 层。
```

#### Prompt 8 — observability & bad-case versioning
```text
目标：为 V2 生成观测与坏例版本化方案，并兼容导入 V1 日志/案例。
输入文件：E:/TraeWorkStation/AICustomerService/demo/query_event_schema.py, query_event_log.py, observability/service.py, router_flywheel.py, query_flywheel.py
期望输出：v2 schema、迁移脚本、字段映射表、丢弃字段清单
校验标准：必须含 request_id、schema_version、route、reason_codes、citations
失败回退：若旧数据不完整，请把不可迁移字段单独列出。
```

#### Prompt 9 — test skeleton generation
```text
目标：在 V2 根目录生成完整测试骨架，并根据已知坏例创建回归 fixture。
输入文件：E:/TraeWorkStation/enterprise-rag-v2/，参考 V1 的坏例说明与路径清单
期望输出：pytest 结构、前端 e2e 结构、fixtures、至少30条测试占位
校验标准：测试需覆盖改写、路由、表格解析、DB 映射、SSE、观测日志
失败回退：若源数据不足，请生成合成 fixture 并标注需人工替换项。
（状态：已完成 — tests/evaluation/regression_cases_v2.jsonl，41 条挂 guards 到风险 id）
```

#### Prompt 10 — V1→V2 migration script plan
```text
目标：输出 V1→V2 迁移脚本方案，只迁原始文档、MySQL schema/数据、坏例与配置模板，不迁旧向量库与临时日志。
输入文件：E:/TraeWorkStation/AICustomerService/demo/data/, logs/, knowledge_registry.db，若路径不存在请标未指定
期望输出：迁移清单、脚本步骤、校验脚本、回滚方案
校验标准：必须区分"直接迁移""重建索引""不迁移"
失败回退：若某目录未指定，请生成占位脚本和待确认路径列表。
（状态：占位脚本见 scripts/migration/、scripts/rebuild/ — 内容在 P2/P5 落地）
```
