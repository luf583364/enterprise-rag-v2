# V1 调用链（核验版）

> 来源：本会话对 V1（`E:/TraeWorkStation/AICustomerService/demo`）逐函数核验的结果，作为 V2 迁移的事实基线。
> 用途：V2 重写每条链路前，先对照这里确认"V1 实际怎么走、哪些行为不能在重构中丢"。文件名/行号是 V1 的，仅供迁移参考。

## 0. 一句话总图

```mermaid
flowchart TD
    A[App.vue sendMessage] --> B[chatStore.streamMessage → chatApi.streamChat / fetchStream 读 SSE]
    B -->|POST /api/chat stream=true| C[api_routes.chat_api → _chat_stream]
    C -->|内部 meta/delta/done/error ⇄ wire start/trace/citations/delta/done/error| D[main.process_query_stream]
    D --> E1[上下文消解 可提前短路成 clarify]
    E1 --> E2[input_handler.analyze_route 内部: 强规则→DB槽位→time_guard→LoRA shadow]
    E2 --> F{route}
    F -->|doc| G[_stream_doc_route → prepare_stream_request]
    G --> G1[结构化快路径 切块直推 不走LLM]
    G --> G2[LLM 路径 executor.stream_run → 结束后 backfill_stream_citations]
    F -->|chat| H[_stream_chat_route try_fast_reply/build_stream_prompt]
    F -->|db/hybrid/unknown| I[_stream_via_nonstream 跑非流式 整段当单个 delta]
    G1 --> J[done 带 meta]
    G2 --> J
    H --> J
    I --> J
    J -->|wire SSE| K[前端 MessageBubble 增量渲染 + 引用胶囊 + Trace]
    C -.finally 全路径必达.-> L[_emit_query_event → query_log → 观测台/飞轮]
```

## 1. 前端一次提问（ai-chat-vue）

1. `App.vue sendMessage()` — 建用户消息 + assistant 占位。
2. `collectChatHistory()` — 取本 session 历史，防串会话。
3. `chatStore.streamMessage()` → `chatApi.streamChat()` 发 `/api/chat`，`http.js fetchStream()` 读流。
4. 前端解析的 **wire 事件**：`start / trace / citations / delta / done / error`。
5. 渲染：`MessageBubble.vue`（正文 + Markdown 表格 + 结构化 table）、`CitationBadges.vue`（来源胶囊）、`EvidenceDrawer.vue`（来源详情）、`ThinkingTrace.vue`（处理过程）。

## 2. 后端 API 边界（api_routes.py）

- `chat_api()` 判断流式（`payload.stream` 或 `Accept: text/event-stream`）。**双入口** → 见风险 F5。
- `_chat_stream()` 是**唯一**做"内部事件 ⇄ wire 事件 + 安全白名单"翻译的地方：消费服务层 `meta`，经 `build_safe_trace` + `sanitize_citations` 拆成 `trace` / `citations` 事件先发，再透传 `delta`。
- `finally` 里 `_emit_query_event()` **全路径必达**（含异常/中断），写 `logs/query_log/`。

## 3. 服务主调度（main.py AICustomerService）

`process_query_stream()` 内部顺序：
1. `_resolve_knowledge_context()` 解析 kb/collection；**kb 无效 → 直接 yield `error: kb_invalid` 并 return**（提前短路①）。
2. `_resolve_context_for_request()` 上下文消解；**`need_clarification` → 直接 yield 澄清并 return，不进路由**（提前短路②）。
3. `input_handler.analyze_route()` —— 服务层**只调这一次**；强规则 → `routing_policy` DB 槽位 → `router_time_guard` → `router_lora` shadow 都在它**内部**。
4. 路由兜底：`analyze_route` 没给 route 时，**绑定了 collection → doc，否则 → chat**。
5. 按 route 进 `_stream_doc_route` / `_stream_chat_route` / `_stream_via_nonstream`。

## 4. Doc / RAG（_stream_doc_route）

1. `doc_qa.prepare_stream_request()` — `doc_retriever`：collection probe → deep retrieve → BGE rerank → `evidence_aggregator` → `evidence_prompt`。
2. **两条分叉**：
   - **结构化快路径**（产品清单等）：`_split_structured_stream_text` 切块**直推 delta，不走 LLM**，带 `structured_table` + `structured_citations`。
   - **LLM 路径**：无结构化答案且有 prompt → `executor.stream_run()` 逐 token yield delta。
3. **引用回填时机**：`backfill_stream_citations()` 在**整段流式结束后**执行（`[n]` 角标需完整文本定位）。
4. **空输出守卫**：累计 < `STREAM_MIN_OUTPUT_CHARS`（10 字符）→ `error: llm_empty` + fallback。
5. 无 prompt（没检索到）→ yield `fallback_answer`。

> 不变量：引用必须从 retrieval 一路活到 HTTP payload（含 Hybrid 合并）；内部全量 evidence 与对外字段由 `sanitize_citations` 白名单隔离。

## 5. DB 查询（_stream_via_nonstream，无 token 级流式）

`_process_query_internal` → `query_router.route_structured` → `db_qa.query`（slot 守卫 → `_parse_flexible_query` → `_execute_query` → `_format_table`）→ `response_builder` 合成 → 整段答案当单个 delta yield。

## 6. Chat（_stream_chat_route）

`chat_qa.try_fast_reply()`（固定话术）或 `build_stream_prompt()` → `conversation_memory` 会话记忆 → `executor.stream_run()` → `_record_session_turn()` 写 session。

## 7. Hybrid

`input_handler` 判 `hybrid` → `query_router.route_structured` hybrid 分支 → `hybrid_qa_service` 拆 doc/db 子问题 → 分别 `_build_doc_result` / `_build_db_result` → `response_builder` 合成。

## 8. 观测 / 数据飞轮

`_emit_query_event`（finally）→ `query_event_log` 写 `logs/query_log/` → `observability/service` 聚合生成 bad candidates → 前端 `BadCaseWorkbench` 人工审批 → `router_flywheel` pending → `Scripts/promote_router_pending_cases`（按 split 分 eval/train）→ `export_router_train_cases` → LoRA 训练 → 冻结 eval A/B。

## 9. V2 必须守住的不可退化点（对照风险登记）

- 两套事件词表在 API 边界翻译；V2 冻结为单一 SSE 契约（风险 F5）。
- Doc 结构化快路径是一种真实 route，V2 须显式建模（风险 F3）。
- 引用流式后回填属固有约束，V2 协议化为 `citations` 末事件（风险 F2）。
- 空输出 / kb 无效 / 澄清三条兜底必须保留（风险 F4）。
- 观测 `finally` 全路径必达，V2 升级为 span 级、中断留 partial（风险 H1）。
