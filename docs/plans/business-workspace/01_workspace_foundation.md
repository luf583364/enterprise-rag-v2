# Batch 1：Workspace Foundation

> 依赖：无（可在 Batch 0 计划文档合入后立即开始）。
> 阻塞下游：Batch 2-7 全部依赖本批的 `workspace_mode` 契约。
> 总纲见 [`00_master_plan.md`](00_master_plan.md) §5-9、§23。

## 1. 任务目标

引入 `workspace_mode` 概念（`knowledge` | `business`）作为前后端唯一的工作区分发信号，新增
Workspace Dispatcher 骨架，但**不改变任何现有业务行为**——现有 `/qa`、`/dialogue` 请求在不带
`workspace_mode` 字段时必须默认落到 `"knowledge"`，走原有 `chat_service.run_chat_stream` 全部
分支，零回归。本批只交付"可以分发"的骨架，Business Workspace 内部的能力（分析/报表/导出）留给
Batch 3、5、6。

## 2. 背景

当前后端 `POST /api/chat`（[`apps/api/app/api/chat.py:22`](../../../apps/api/app/api/chat.py)）
只靠 `kb_id` 和前端页面区分 `/qa` 与 `/dialogue`，`ChatRequest`
（[`schemas/chat.py:15-21`](../../../apps/api/app/schemas/chat.py)）没有 workspace 概念；
`SessionType`（[`apps/web/src/types/sessions.ts:13`](../../../apps/web/src/types/sessions.ts)）
只有 `"dialogue"|"qa"` 两个值。全仓对 `workspace|business_unit|tenant` 的 grep 结果为 0（`workspace`
仅作为 CSS 变量名出现，如 `--workspace-sidebar-w`，属布局命名非领域概念）。详见主计划 §5、§6、§9。

## 3. 当前代码位置

- 后端入口：[`apps/api/app/api/chat.py`](../../../apps/api/app/api/chat.py)
- 编排逻辑：[`apps/api/app/application/chat_service.py:133`](../../../apps/api/app/application/chat_service.py)
  `run_chat_stream`
- 请求/响应 schema：[`apps/api/app/schemas/chat.py`](../../../apps/api/app/schemas/chat.py)
- 容器装配：[`apps/api/app/application/container.py:83`](../../../apps/api/app/application/container.py)
- 前端路由：[`apps/web/src/router/index.ts:9-27`](../../../apps/web/src/router/index.ts)
- 前端请求类型：`packages/shared-types/src/chat.ts`
- 前端 store：[`apps/web/src/stores/chat.ts`](../../../apps/web/src/stores/chat.ts)、
  [`apps/web/src/stores/dialogue.ts`](../../../apps/web/src/stores/dialogue.ts)、
  [`apps/web/src/stores/sessions.ts`](../../../apps/web/src/stores/sessions.ts)

## 4. 冻结契约

```python
# apps/api/app/domain/workspace/models.py（新文件）
from typing import Literal
WorkspaceMode = Literal["knowledge", "business"]
```

- `ChatRequest.workspace_mode: WorkspaceMode = "knowledge"`（新增字段，**必须有默认值**）。
- SSE 事件契约（`schemas/events.py`，**FROZEN 2026-06-26**）本批**不得修改**——`workspace_mode`
  不进 SSE 事件流，只作为请求入参和会话元数据。
- `SessionRow`/`MessageRow`（`infrastructure/persistence/tables.py:136,149`）可以新增
  `workspace_mode` 列（迁移新增，不改现有列），但**默认值必须回填为 `"knowledge"`**，保证历史数据
  兼容。
- `Container`（`container.py:83`）新增的任何 Business Workspace 相关服务占位，本批**只声明接口/
  空实现桩**（例如 `BusinessCapabilityRouter` 返回 `general_chat` 兜底话术），不接入真实分析逻辑。

## 5. 允许修改文件

- `apps/api/app/domain/workspace/`（新目录）
- `apps/api/app/schemas/chat.py`（新增 `workspace_mode` 字段，不删改现有字段）
- `apps/api/app/application/chat_service.py`（在入口处新增一个 `if workspace_mode == "business"`
  分支，指向新建的 `apps/api/app/application/business_service.py` 骨架；`knowledge` 分支必须是
  对现有代码路径的**零改动直通**）
- `apps/api/app/application/business_service.py`（新文件，骨架：接收请求，路由到
  `general_chat`/`clarify` 兜底话术，返回符合现有 SSE 事件契约的最小事件序列）
- `apps/api/app/application/container.py`（新增 Business 服务的装配，插入到现有 `db_service`
  之后，不改变现有装配顺序）
- `apps/api/app/infrastructure/persistence/tables.py` + 对应 Alembic 迁移（新增 `workspace_mode`
  列）
- `packages/shared-types/src/chat.ts`、`apps/web/src/types/events.ts`（如需要镜像新字段）
- `apps/web/src/router/index.ts`（新增顶层路由占位，如 `/business`，指向一个最小占位页）
- `apps/web/src/stores/chat.ts`、`dialogue.ts`、`sessions.ts`（新增 `workspace_mode` 传参，默认值
  `"knowledge"`）
- 新建 `apps/web/src/views/BusinessView.vue`（最小占位页，输入框 + 兜底话术展示，不做分析/图表）
- 对应测试文件

## 6. 禁止修改文件

- `apps/api/app/schemas/events.py`（SSE 事件契约，FROZEN）
- `apps/api/app/domain/context/`、`domain/retrieval/`、`domain/generation/`、`domain/query/`、
  `domain/routing/` 下任何现有文件的**现有逻辑**（可以被新分支调用，但内部实现不得改）
- `apps/api/app/domain/db/`（P9 治理栈，本批不涉及）
- `apps/web/src/views/ChatView.vue`、`DialogueView.vue`、`KnowledgeView.vue` 的现有渲染逻辑
  （只允许因 store 新增字段导致的最小必要改动，不得重构布局）
- 当前脏工作区涉及的文件（`apps/api/app/api/admin.py`、`documents.py`、
  `application/container.py` 的现有部分、`ingestion_service.py`、`domain/retrieval/planner.py`、
  `infrastructure/vector/*`、`apps/web/src/views/KnowledgeView.vue`）——这些属于另一个并发任务的
  未提交改动，Codex 执行本批前必须先 `git status` 确认这些文件的状态，若仍是未提交的 `M`，**不得
  基于它们做假设，也不得覆盖或丢弃这些改动**；如果 `container.py` 编辑产生冲突，以合并而非覆盖的
  方式处理，并在阶段报告里明确说明如何处理了这个冲突。

## 7. 实现要求

1. `workspace_mode` 默认值链路：前端 store 不传时，Pydantic 默认值生效；`chat_service.py` 顶层
   `if request.workspace_mode == "business"` 判断，`else` 分支必须是当前代码的**原样调用**
   （不是复制一份，是同一个函数调用路径）。
2. `BusinessCapabilityRouter` 骨架：本批只实现 `general_chat`（走现有 Generator，无检索）和
   `clarify`（返回固定澄清话术）两个能力，其余三个能力（`business_lookup`/
   `descriptive_analytics`/`report_generation`）返回明确的"该能力尚未开放"提示事件（走
   `WarningEvent`，`code="capability_not_ready"`），**不是 `NotImplementedError`**——用户可见的
   优雅降级，不是异常。
3. 前端 `BusinessView.vue`：最小可用页面（输入框 + SSE 消费 + 消息气泡），可直接复用
   `ChatContainer.vue`/`MessageBubble.vue` 渲染逻辑，不新造消息展示组件。
4. Session 持久化：`workspace_mode` 写入 `SessionRow`，用于后续按工作区筛选会话列表（本批不要求
   实现筛选 UI，只要求字段落库）。

## 8. 测试要求

后端（`apps/api/.venv/Scripts/python.exe` 环境）：
- 新增 `apps/api/app/tests/test_workspace_foundation.py`：
  - 不带 `workspace_mode` 的请求 → 行为与改动前完全一致（可用现有测试用例的请求体直接复用断言）。
  - `workspace_mode="knowledge"` 显式传入 → 同上。
  - `workspace_mode="business"` + `business_lookup`/`descriptive_analytics`/`report_generation`
    问题 → 收到 `capability_not_ready` warning 事件 + 兜底话术，SSE 事件序列仍符合
    `start → ... → done` 契约。
  - `workspace_mode="business"` + 闲聊问题 → 走 `general_chat`，正常收到 `answer_delta`。
- 全量 `pytest -q`：必须保持 0 failed/error（当前基线，见主计划 §2）。
- `ruff format --check` + `ruff check`：全绿。
- `git diff --check`：无空白错误。

前端：
- `vue-tsc` 全绿。
- `eslint` 全绿。
- 新增/更新 `apps/web/src/stores/chat.test.ts`、`dialogue.sessions.test.ts` 等覆盖
  `workspace_mode` 默认传参。
- `vitest` 全绿。
- `npm run build` 成功。

## 9. 手工验证

1. 启动服务，分别在 `/qa`、`/dialogue` 页面各跑一次真实提问，确认回答内容、SSE 事件、citation
   展示与本批改动前**逐字节一致**（用改动前后各截一次流量或 trace 对比）。
2. 访问新 `/business` 占位页，输入闲聊问题，确认能收到回答；输入"帮我算一下上月销售额"类问题，
   确认收到明确的"该能力尚未开放"提示而不是报错或空白。
3. 检查数据库 `chat_sessions` 表，确认新会话的 `workspace_mode` 列正确写入。

## 10. Gate

全部满足才能进入 Batch 2：
- [ ] 后端全量测试 0 failed/error，ruff 全绿
- [ ] 前端 vue-tsc/eslint/vitest/build 全绿
- [ ] 手工验证 3 项全部通过
- [ ] Knowledge Workspace（`/qa`/`/dialogue`/`/knowledge`）零回归（Claude 复核时重点比对）
- [ ] 脏工作区里那 13 个无关文件未被本批提交污染（`git diff --stat` 确认提交范围）

## 11. 阶段报告格式

写入 `docs/reports/business-workspace/batch1_report.md`，至少包含：改动文件清单（区分"本批新增"
和"因契约新增字段而触碰的既有文件"）、测试结果截图/日志摘要、手工验证 3 项的实际截图或 trace
片段、遇到的与并发脏工作区的冲突处理说明（如有）、遗留问题。

## 12. 提交纪律

Codex 完成实现后**不得** `git add`/`commit`/`push`，完成后停止并等待 Claude 复核。Claude 复核
通过后，按 §6 禁止清单和并发脏工作区处理原则，精确 `git add` 本批相关文件后提交，commit message
需注明"不包含无关的并发改动"。

## 13. Codex 执行提示词

> 业主把下方代码块整段复制给 Codex 即可开工。前置条件：本计划已获业主批准（2026-07-13）。

```text
# Codex 任务书：Business Workspace Batch 1 — Workspace Foundation

你是 enterprise-rag-v2 仓库的实施工程师。本次只做 Batch 1，做完即停，等 Claude 复核——
不要开始任何其他批次，不要顺手做计划外的"改进"。

## 第一步（必做，动手前）
1. 通读 docs/plans/business-workspace/00_master_plan.md（总纲，重点 §5-§9、§23、§29）。
2. 通读 docs/plans/business-workspace/01_workspace_foundation.md——本批唯一实施依据，
   允许/禁止文件清单（§5/§6）、冻结契约（§4）、实现要求（§7）、测试（§8）、Gate（§10）全在里面。
3. 若仓库根有 AGENTS.md，通读其铁律。
4. 运行 git status，把输出原样记进阶段报告开头。当前工作区有十几个与本任务无关的未提交改动
   （向量库去重相关，含 container.py、KnowledgeView.vue 等）：这些文件的现有改动不得覆盖、
   不得回退、不得 stage；本批必须编辑 container.py 时只做增量插入，并在报告中说明合并方式。

## 硬性纪律（违反任一条 = 本批直接判失败）
- 只改工单 §5 允许清单内的文件；§6 禁止清单绝对不碰。
- 禁止 git add / git commit / git push。
- 后端测试一律用 apps/api/.venv/Scripts/python.exe -m pytest（系统 python 缺依赖）。
- apps/api/app/schemas/events.py 的 SSE 契约 FROZEN，一个字段都不能动；workspace_mode
  不进 SSE 事件流。
- ChatRequest.workspace_mode 默认值必须是 "knowledge"：不带该字段的老请求行为逐字节不变；
  knowledge 分支必须是对现有 run_chat_stream 路径的同一函数调用直通，不许复制出第二份管线。
- business 模式下未开放能力（business_lookup/descriptive_analytics/report_generation）用
  WarningEvent code="capability_not_ready" 优雅降级；禁止 NotImplementedError、禁止 500。
- SessionRow/MessageRow 新增 workspace_mode 列需 Alembic 迁移 + 历史数据默认回填 "knowledge"。
- 前端 BusinessView.vue 复用 ChatContainer/MessageBubble，不新造消息渲染组件。
- 卡壳规则：同一问题 3 次尝试未过 → 写 docs/reports/BLOCKERS.md（现象/已试/怀疑根因）→ 停下
  等 Claude。禁止为过门弱化断言、伪造数据、把 mock 当真数据。

## Gate（全绿才算完成，自检结果逐项写进报告）
- cd apps/api && .venv/Scripts/python -m pytest 全绿（0 failed / 0 error）
- ruff format --check . && ruff check . 零告警
- cd apps/web && npx vue-tsc --noEmit && npx eslint . --ext .ts,.vue && npx vitest run
  && npm run build 全绿
- git diff --check 无空白错误
- 工单 §9 手工验证 3 项完成并留证（curl/截图/trace 片段），§10 清单逐项勾选

## 交付物
1. 代码 + 测试（工单 §7/§8）。
2. docs/reports/business-workspace/batch1_report.md（格式按工单 §11）。
3. 停止，等待 Claude 复核。
```
