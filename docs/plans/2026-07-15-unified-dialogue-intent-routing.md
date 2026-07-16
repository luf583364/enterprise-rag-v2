# Unified Dialogue Intent Routing Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 为统一 `/dialogue` 入口增加规则优先、受约束 LLM 兜底的顶层能力路由，并建立可供数据飞轮使用的低开销 Trace。

**Architecture:** 新增独立 Workspace Intent Domain，不修改 Knowledge Router 和 Analytics Planner 的内部判定。旧请求继续按 `workspace_mode` 直通；新页面通过 `routing_preference` 使用 auto/manual 选择。P0 混合模式只生成可验证执行计划，随后按批准顺序接入现有两个引擎。

**Tech Stack:** Python 3.11、FastAPI、Pydantic v2、现有 Generator/Observability Sink；Vue 3、Pinia、TypeScript、Vitest。

---

> 当前工作区包含大量业主未提交修改。本计划不执行 `git add/commit`，所有重叠文件只做增量补丁。

### Task 1: 冻结顶层路由契约

**Files:**
- Modify: `apps/api/app/domain/workspace/models.py`
- Create: `apps/api/app/domain/workspace/intent_router.py`
- Test: `apps/api/app/tests/test_workspace_intent_router.py`

1. 先写失败测试：显式偏好不可覆盖、销售指标走 analytics、文档知识走 knowledge、明确双任务走 hybrid、歧义走 fallback/clarify。
2. 运行 `.venv/Scripts/python.exe -m pytest app/tests/test_workspace_intent_router.py -q`，确认失败。
3. 实现封闭 DTO：`WorkspaceRouteDecision`、`WorkspaceIntentCandidate`、`HybridExecutionPlan`。
4. 实现无副作用规则路由；规则只命中注册的强信号，不做 Query 改写。
5. 运行目标测试并确认通过。

### Task 2: 接入受约束 LLM 兜底

**Files:**
- Create: `apps/api/app/domain/workspace/semantic_fallback.py`
- Create: `apps/api/app/infrastructure/llm/workspace_intent.py`
- Modify: `apps/api/app/application/container.py`
- Modify: `apps/api/app/core/app_config.py`
- Modify: `apps/api/config/application.example.yaml`
- Test: `apps/api/app/tests/test_workspace_intent_fallback.py`

1. 写失败测试：额外字段、SQL、答案文本、未知路由、非法任务依赖全部拒绝。
2. 定义一次性 JSON 输出契约，使用 `extra="forbid"` 和封闭枚举。
3. 适配现有 Generator；只在规则返回 ambiguous 时调用，异常、超时、非法 JSON 一律降级 clarify。
4. 增加配置：enabled、model 继承、timeout、schema_version、rule_version；默认启用规则、LLM 可用时兜底。
5. 运行目标测试。

### Task 3: 建立 Workspace Route Trace

**Files:**
- Create: `apps/api/app/application/workspace_routing_service.py`
- Test: `apps/api/app/tests/test_workspace_routing_trace.py`

1. 写失败测试：每次决策记录 `workspace.route` Span；包含规则版本、最终路由、原因码、fallback、耗时，不包含原始 Query。
2. 使用现有 `SpanRecord` 和 `ObservabilitySink`，不扩展 SSE 契约、不创建第二套日志后端。
3. 脱敏 Query 通过现有 `QueryLogRecord` 记录为 `semantic_query_type=workspace_intent`，保留现有清洗器。
4. 日志异常必须被吞并并返回正常路由结果。
5. 运行目标测试。

### Task 4: 增加顶层路由 API，并保持旧请求逐字节兼容

**Files:**
- Create: `apps/api/app/api/workspace_routing.py`
- Create: `apps/api/app/schemas/workspace_routing.py`
- Modify: `apps/api/app/main.py`
- Test: `apps/api/app/tests/test_workspace_routing_api.py`

1. 写失败测试：`POST /api/workspace/route` 返回结构化决策；手动 knowledge/business 不调用 LLM；无权限遵循现有认证。
2. API 只返回计划，不执行引擎；生成 trace_id 供后续执行关联。
3. 旧 `/api/chat`、`ChatRequest.workspace_mode`、SSE 事件字段全部不改。
4. 运行路由 API 与现有 `test_chat_api.py`。

### Task 5: 统一前端选择器和执行入口

**Files:**
- Modify: `apps/web/src/components/dialogue/DialogueComposer.vue`
- Modify: `apps/web/src/views/DialogueView.vue`
- Modify: `apps/web/src/api/business.ts`
- Modify: `apps/web/src/stores/dialogue.ts`
- Modify: `packages/shared-types/src/chat.ts`
- Create: `packages/shared-types/src/workspace-routing.ts`
- Modify: `packages/shared-types/src/index.ts`
- Test: `apps/web/src/api/business.test.ts`
- Test: `apps/web/src/stores/dialogue.business.test.ts`

1. 写失败测试：默认 auto、手动选项不被覆盖、auto 先请求后端决策、knowledge/analytics 使用原管线。
2. 输入框增加轻量的“自动 / 经营数据 / 企业知识”选择器。
3. 删除前端顶层能力正则的决定权；正则只能保留为显示辅助，不能决定 API。
4. knowledge 继续使用原 `streamChat`；analytics 继续使用结构化 Analytics API。
5. hybrid 在 P0 显示受控执行状态；只有已生成合法 HybridExecutionPlan 才能进入双引擎编排。

### Task 6: 回归与门槛

1. 后端目标测试与 `test_chat_api.py`、`test_workspace_foundation.py`。
2. 前端 `vue-tsc`、相关 Vitest、ESLint。
3. `git diff --check`。
4. 记录规则路由耗时、日志增量耗时、LLM 是否只在歧义路径调用。
5. 不提交、不暂存，交给业主审查后再决定启用 auto。
