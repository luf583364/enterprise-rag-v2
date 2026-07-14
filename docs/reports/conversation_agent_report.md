# ConversationQueryAgent + ConversationHistoryExecutor 阶段报告

## 开工状态原始记录

```text
warning: unable to access 'C:\Users\19161/.config/git/ignore': Permission denied
warning: unable to access 'C:\Users\19161/.config/git/ignore': Permission denied
## main...origin/main [ahead 2]
 M apps/api/app/api/admin.py
 M apps/api/app/api/documents.py
 M apps/api/app/application/container.py
 M apps/api/app/application/ingestion_service.py
 M apps/api/app/domain/retrieval/chunker.py
 M apps/api/app/domain/retrieval/planner.py
 M apps/api/app/infrastructure/vector/base.py
 M apps/api/app/infrastructure/vector/memory_store.py
 M apps/api/app/infrastructure/vector/sqlite_store.py
 M apps/api/app/tests/test_admin.py
 M apps/api/app/tests/test_ingestion.py
 M apps/api/app/tests/test_persistence_sqlite.py
 M apps/api/app/tests/test_retrieval_answer.py
 M apps/api/app/tests/test_retrieval_infra.py
 M apps/web/src/api/analytics.ts
 M apps/web/src/api/chat.ts
 M apps/web/src/components/CitationBadges.vue
 M apps/web/src/components/MessageBubble.vue
 M apps/web/src/components/dialogue/DialogueComposer.vue
 M apps/web/src/stores/chat.ts
 M apps/web/src/stores/dialogue.ts
 M apps/web/src/views/DialogueView.vue
 M apps/web/src/views/KnowledgeView.test.ts
 M apps/web/src/views/KnowledgeView.vue
 M docs/learning/engineering-memory.md
 M packages/shared-types/src/index.ts
?? apps/web/e2e/frontend_validation_manual.mjs
?? apps/web/src/api/business.test.ts
?? apps/web/src/api/business.ts
?? apps/web/src/components/CitationBadges.test.ts
?? apps/web/src/components/business/AnalysisContextPanel.vue
?? apps/web/src/components/business/BusinessMessageRenderer.test.ts
?? apps/web/src/components/business/BusinessMessageRenderer.vue
?? apps/web/src/components/business/BusinessStatusCard.vue
?? apps/web/src/stores/dialogue.business.test.ts
?? apps/web/src/views/DialogueView.test.ts
?? docs/decisions/conversation_agent_plan.md
?? docs/learning/daily/2026-07-13.md
?? docs/reports/business-workspace/frontend_validation_report.md
?? docs/reports/business-workspace/lf_ceshi_reconciliation_and_analytics.md
?? docs/reports/business-workspace/or_order_descriptive_analytics_audit.md
?? docs/reports/business-workspace/screenshots/frontend-validation/
?? packages/shared-types/src/business.ts
?? scripts/audit_or_order_readonly.py
?? scripts/reconcile_lu_lf_test_tables.py
```

上述向量去重组、business.* 组和其他既有改动均未覆盖、回退或 stage。本工单未执行 `git add`、
`git commit`、`git push`。

## 审计确认的真实调用链

改造前的真实链路是：`POST /api/chat` → `run_chat_stream` →
`select_memory_window(request.history, 5)` → `select_working_memory` →
`resolve_context(message, working_memory)` → 残余 `new_question` 可调用一次
`LlmQueryRewriter.rewrite` → `extract_slots(standalone_query)` →
`classify_query` → `decide_route` → doc/db/hybrid/chat 执行链。

根因与计划审计一致：对话元问题不被 resolver/rewriter/router 归类，且普通 chat 生成只看到 5 轮
窗口，早期问题会滑出。前端上传的 `request.history` 不含当前消息；本批仍在 Executor 端保留尾部
等值排除作为防御。

改造后的链路是：

1. 保留全量 `request.history`，同时继续生成既有 5 轮窗口和 working memory。
2. `ConversationQueryAgent.plan(message, full_history, recent_memory, resolver_memory)` 先执行有效
   DB slot 护栏，再执行 history-recall/既有 resolver 规则；resolver 继续使用 working-memory
   选择结果，残余 LLM 判定使用既有 5 轮 recent memory，最多调用一次 glm-4-flash，产出严格
   `QueryPlan`。
3. `memory_read` 由 `ConversationHistoryExecutor` 对全量历史做纯 Python 定位，绕过 slots、
   classifier、Router、LLM 回答和检索。
4. `clarify` 同样绕过 Router；`pass_through/rewrite` 只以
   `plan.effective_query or plan.raw_query` 作为 slots、分类、Router 和后续执行链的权威输入。
5. 本批 Router 仍是原 `decide_route`；没有加载或调用 LoRA。

## 新增组件与文件职责

- `domain/context/query_plan.py`：`QueryPlan` / `MemoryTarget` 契约、组合校验和高置信
  history-recall 正则。规则命中 confidence 恒为 1.0。
- `domain/context/agent.py`：受约束 Planner；映射既有 resolver 结果，执行 DB 护栏、一次结构化
  LLM 判定、远距历史最多 6 turn 的词元重叠选择和 §9 降级矩阵。
- `domain/context/history_executor.py`：first/previous/ordinal/latest_matching × role 的确定性定位、
  当前消息防御排除、原文引用和助手 800 字截断。
- `domain/context/rewriter.py`：保留旧二分类接口/解析兼容，同时增加单次完整 QueryPlan 提示词和
  严格解析。真实 glm-4-flash 验证后补充了完整合法 JSON 示例，解决结构化输出不稳定。
- `application/chat_service.py`：接入 Agent 的三向分发、单一 router_query、history-recall SSE、
  RouteEvent flags 和 span attributes；既有 `_generate_reply` 与各 doc/db/hybrid 执行链未改。
- `test_query_plan.py`、`test_conversation_agent.py`、`test_history_executor.py`、
  `test_conversation_flow.py`：覆盖 §13 A/B/C 和黄金场景。

冻结文件 `schemas/events.py`、`domain/routing/router.py`、`resolver.py`、`window.py`、
`working_memory.py` 均未修改；未增加 QueryLog 列或数据库迁移。

## 黄金场景前后对比与证据

| # | 改造前 | 改造后与证据 |
|---|---|---|
| 1 | “它有哪些主要功能”可能丢失产品主体 | 一次判官改写为独立查询，`test_recent_followup_rewrite_is_the_single_router_query` 断言 Context、Router、AnswerService 收到同一 effective_query |
| 2 | 20 轮后首问滑出 5 轮窗口 | `test_history_recall_uses_full_history_and_skips_router_and_retrieval` 从全量历史返回问题 0；retrieval 全零、citations 空 |
| 3 | 远距“最开始问的那个产品”可能被当普通 doc 查询 | `test_distant_followup_uses_full_scope_plan_and_effective_query` 断言 full scope 改写后再路由，最多选择 6 个相关 turn |
| 4 | “上个问题”可能回显当前消息 | `test_previous_question_defensively_excludes_current_message` 与 Executor 单测均断言尾部等值当前消息不命中 |
| 5 | 多候选“它呢？”可能盲改写或 doc 化 | `test_ambiguous_pronoun_clarifies_without_router_or_citations` 断言 clarify、router_required=false、无 retrieval/citations |
| 6 | 三个截图元问题均落 doc 并产生伪引用 | 真实服务 request IDs `5c3488e2-...`、`a25b3b69-...`、`8cebdb15-...` 均返回 chat/history 模式、原文引用、零检索命中、空 citations |

真实服务三连败复测响应摘要：

- `5c3488e2-684b-4a8f-8a11-55080ba59a51`：“我最开始问的是哪家公司的产品” →
  `你当时问的是：“产品A是哪家公司开发的”`。
- `a25b3b69-7f74-41d9-bf98-a6204dc18000`：“你还记得我第一个问题吗” →
  `你当时问的是：“产品A是哪家公司开发的”`。
- `8cebdb15-5a54-45a5-bbba-c7d2fc88c004`：“上个问题我问了什么” →
  `你当时问的是：“它有哪些主要功能”`。

三个响应的事件序列均为
`start → context(follow_up,true) → route(chat,CHAT_HISTORY_RECALL) → retrieval(0/0/0) → answer_delta → citations([]) → done`。
首条 trace 的 `chat.context` 明确记录 `history_scope=full`、`rule_hit=history_recall_first_user`、
`llm_called=false`、`selected_turn_indices=0`；`chat.route` 记录
`execution_mode=conversation_history`、`retrieval_skipped=true`、`router_required=false`。

## 真实服务兼容性验证

在 `127.0.0.1:18080` 启动真实 FastAPI/Container，`/readyz` 返回六个 V2 flags 全开。复测结果：

- 上下文继承：request `b4a91061-1332-4c2a-a3db-47a26a0f406f`，
  “在建产能有多少”被一次 glm-4-flash 判官改写为“日本东丽在建产能有多少”，Context 为
  follow_up，随后走 doc。trace：`llm_called=true`、confidence `0.950`、
  `selected_turn_indices=0,1`、Router 收到 effective_query。
- 订单号：request `d311e95a-31a6-4975-be5e-c95e82223456`，带历史元问题干扰仍以原文
  `RD1731801090025` 走 db，reason=`DB_ORDER_ID_FOUND`。本机 Oracle Listener 不可达，响应准确
  报连接层失败；路由护栏本身通过。
- 完整新问题：request `f3aa61ff-7908-4607-b747-ec5050721a0e`，
  “东华能源的退货政策是什么”保持原文、inherits=false、route=doc、router_required=true。
  判官给出不合法组合时严格校验拒绝并按 §9 回退，未 clarify 化。
- KB `kb1` 本地无命中文档，因此两个 doc 请求最终为“未在知识库中找到相关信息”；这不影响本工单
  对 Context/Router 输入和降级路径的验收。

## 测试与 Gate

- 阶段一：
  `apps/api/.venv/Scripts/python.exe -m pytest ...test_history_executor.py ...test_conversation_flow.py ...test_chat_service.py -q`
  → 28 passed。
- 阶段二定向回归：resolver/rewriter/window/working-memory/chat + 新测试 → 80 passed。
- 阶段三扩展定向回归：五类 relation、A/B/C/D 对应用例 → 91 passed；最终专项复测
  query-plan/agent/flow/rewriter → 28 passed。
- 全量：在 `apps/api` 执行 `.venv/Scripts/python.exe -m pytest` →
  **524 passed, 0 failed, 0 errors, 8 skipped, 2 warnings, 23.92s**。
  warnings 为 Starlette `httpx` 兼容弃用提示和沙箱下 pytest cache 目录权限提示，不是测试失败。
- `ruff check .` → All checks passed。
- 本批 9 文件 `ruff format --check` → 9 files already formatted。
- `git diff --check` → 无输出，0 个空白错误。

关键测试包括：

- `test_executor_selects_first_previous_and_ordinal_by_role`
- `test_history_recall_uses_full_history_and_skips_router_and_retrieval`
- `test_agent_llm_failure_keeps_complete_question_but_clarifies_pronoun_and_db_slot_wins`
- `test_structured_parser_accepts_all_relation_types`
- `test_recent_followup_rewrite_is_the_single_router_query`
- `test_history_recall_observability_attributes_are_persistable_scalars`
- 既有 `test_chat_stream_db_intent_without_slot_refuses_without_querying`（确认 DB intent 无 slot 行为未漂移）

## 未解决风险与技术债

- `ChatTurn` 仍无稳定 turn ID；当前以有序列表索引观测，服务端 SessionTurnRepository 落地后需迁移。
- LoRA Router 尚未接入，必须作为独立后续批次按 shadow → 报告 → 业主决定 override 的顺序实施。
- `request.history` 仍由客户端上传；服务端历史 source-of-truth 待迁移，当前仅做尾部等值防御排除。
- glm-4-flash 的严格 JSON 遵循存在波动；已用完整 JSON 示例提升稳定性，并以严格校验 + §9 降级
  保证安全。完整新问题真实验证中出现过不合法组合，已被拒绝并正确回退 doc。
- 真实 context 判官调用本次约 4.6–6.5 秒，仍高于理想的交互预算；后续应在不改变一次调用约束的
  前提下评估 provider 延迟、缓存与超时配置。
- 手工环境的 Oracle Listener 不可达、测试 KB 无文档命中，故本报告只确认本工单负责的规划、路由、
  SSE、引用和降级行为，不宣称外部数据源可用。

本批到此停止，等待 Claude 独立复核和精确 stage/commit。
