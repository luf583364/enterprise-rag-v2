# Business Workspace 前端垂直验证报告

日期：2026-07-14
范围：仅完成 `/dialogue` Business Workspace 前端垂直验证版；不启用生产销售数据源，不修改后端分析契约。

## 1. 开始前工作区状态

以下为本任务开始时记录的 `git status` 原始输出。既有未提交改动未回退、未覆盖、未 stage：

```text
warning: unable to access 'C:\Users\19161/.config/git/ignore': Permission denied
warning: unable to access 'C:\Users\19161/.config/git/ignore': Permission denied
On branch main
Your branch is ahead of 'origin/main' by 1 commit.
  (use "git push" to publish your local commits)

Changes not staged for commit:
  (use "git add <file>..." to update what will be committed)
  (use "git restore <file>..." to discard changes in working directory)
	modified:   apps/api/app/api/admin.py
	modified:   apps/api/app/api/documents.py
	modified:   apps/api/app/application/container.py
	modified:   apps/api/app/application/ingestion_service.py
	modified:   apps/api/app/domain/retrieval/chunker.py
	modified:   apps/api/app/domain/retrieval/planner.py
	modified:   apps/api/app/infrastructure/vector/base.py
	modified:   apps/api/app/infrastructure/vector/memory_store.py
	modified:   apps/api/app/infrastructure/vector/sqlite_store.py
	modified:   apps/api/app/tests/test_admin.py
	modified:   apps/api/app/tests/test_ingestion.py
	modified:   apps/api/app/tests/test_persistence_sqlite.py
	modified:   apps/api/app/tests/test_retrieval_answer.py
	modified:   apps/api/app/tests/test_retrieval_infra.py
	modified:   apps/web/src/api/analytics.ts
	modified:   apps/web/src/api/chat.ts
	modified:   apps/web/src/components/MessageBubble.vue
	modified:   apps/web/src/stores/chat.ts
	modified:   apps/web/src/stores/dialogue.ts
	modified:   apps/web/src/views/DialogueView.vue
	modified:   apps/web/src/views/KnowledgeView.test.ts
	modified:   apps/web/src/views/KnowledgeView.vue
	modified:   packages/shared-types/src/index.ts

Untracked files:
  (use "git add <file>..." to include in what will be committed)
	apps/web/src/api/business.test.ts
	apps/web/src/api/business.ts
	apps/web/src/components/business/AnalysisContextPanel.vue
	apps/web/src/components/business/BusinessMessageRenderer.test.ts
	apps/web/src/components/business/BusinessMessageRenderer.vue
	apps/web/src/components/business/BusinessStatusCard.vue
	apps/web/src/stores/dialogue.business.test.ts
	apps/web/src/views/DialogueView.test.ts
	packages/shared-types/src/business.ts

no changes added to commit (use "git add" and/or "git commit -a")
```

## 2. 完成结果

### 2.1 交互与布局

- `/dialogue` 改为 query-first 工作区，不预设固定经营看板。
- 保留现有视觉规范与设计 token，组合复用 `SessionRail`、`ChatContainer`、`MessageBubble`、`DialogueComposer`、`MetricCard`、`ChartPanel`、`DynamicResultTable`。
- 空状态明确展示当前 `source_profile=smoke`、数据新鲜度与“非真实业务数据”告警。
- 桌面端采用“会话栏 / 动态结果 / 本次分析上下文”结构；中等宽度隐藏上下文栏；窄屏隐藏会话栏并修正输入区提示与操作按钮的纵向排布。
- 导出按钮保持入口占位，点击提示“即将支持”，未连接真实下载。

### 2.2 动态结果

前端不解析 narrative 提取数字，展示完全依据结构化响应：

- KPI：使用 `MetricCard`。
- 趋势、排名、分布：使用 `ChartPanel`。
- 明细与订单精确查询：使用 `DynamicResultTable`。
- 金额、数量、占比镜像字段保持字符串；仅做展示格式化，没有 `parseFloat` 后求和或二次计算。
- 右侧上下文从后端 decision/result 映射：能力、分析类型、指标、维度、周期、比较、Top N、数据源、数据截止、有效行数、执行状态。

### 2.3 请求编排

| 输入类型 | 请求路径 | 结果 |
|---|---|---|
| 销售指标、趋势、排名、分布、因果问题 | `POST /api/business/analytics` | 结构化分析结果 |
| 精确订单号（SM/RD） | `POST /api/chat`，`workspace_mode=business` | SSE 文本/表格事件聚合 |
| 报告请求 | `POST /api/chat`，`workspace_mode=business` | 当前返回 `capability_not_ready` |
| 分析路由判为普通对话或澄清 | `POST /api/chat`，`workspace_mode=business` | 复用现有 SSE 消息流 |

没有新增或修改 SSE 事件契约。

### 2.4 状态与诊断

已落实并有渲染测试：

- `success`
- `no_data`
- `capability_not_ready`
- `source_binding_not_ready`
- `permission_denied`
- `source_unavailable`
- `failed`

开发环境可展开原始响应，显示 request_id、endpoint、HTTP、耗时和错误码。展开数据会过滤 SQL、secret、password、token、API key，并只暴露 filter 的键；生产构建中该面板不渲染。业务消息仅保存在各自会话 store 中，没有另建 localStorage 业务缓存。

## 3. 类型契约

`packages/shared-types/src/business.ts` 新增：

- `BusinessCapability`
- `BusinessExecutionStatus`
- `BusinessMessagePayload`
- `BusinessLookupResult`
- `BusinessSourceMetadata`
- `BusinessRequestDiagnostics`
- `BusinessAnalysisContext`

分析结果继续逐字段复用 `packages/shared-types/src/analytics.ts` 的 `BusinessAnalyticsResponse`、`StructuredAnalysisResult` 和 `ChartPayload`，没有建立第二份不一致类型。

## 4. 自动化验证

### 4.1 前端 Gate

| 命令 | 结果 |
|---|---|
| `npx vue-tsc --noEmit` | 通过 |
| `npx eslint . --ext .ts,.vue` | 通过，0 error / 0 warning |
| `npx vitest run` | 23 files、83 tests 全部通过 |
| `npm run build` | 通过；仅有既存的 Vite 500 kB chunk size 提示 |
| `git diff --check` | 通过 |

专项测试覆盖：

- API 编排 6 项；
- Business 消息渲染和全部状态 13 项；
- 对话 store 会话隔离/状态流 2 项；
- `/dialogue` 页面组合 1 项；
- 复用组件与既有页面回归包含在完整 83 项测试中。

### 4.2 后端回归

本轮前端改动后未再修改后端。与其配套的当前工作区后端完整结果为：

```text
503 passed, 8 skipped, 2 warnings in 18.82s
```

## 5. 真实后端手工验证

验证环境：Vite 开发服务 + 当前 FastAPI 服务 + Batch 2 Smoke SQLite。所有问题均通过浏览器真实操作提交，未注入 mock 数据。机器可读证据见 [manual-evidence.json](./screenshots/frontend-validation/manual-evidence.json)。

| 场景 | 问题 | endpoint | request_id | 状态 | 对拍结果 |
|---|---|---|---|---|---|
| KPI | 2025年12月销售额是多少？ | `/api/business/analytics` | 后端响应头未返回 | success | `¥33,775.89` |
| 趋势 | 查看最近12个月销售额趋势 | `/api/business/analytics` | 后端响应头未返回 | success | 含 `2025-01 / 27887.51` |
| 排名 | 销售额最高的10个客户 | `/api/business/analytics` | 后端响应头未返回 | success | `C010 / 35087.18` |
| 分布 | 查看各区域销售占比 | `/api/business/analytics` | 后端响应头未返回 | success | `East / 11726.80 / 34.72` |
| 精确查询 | 查一下订单 SM2024010001 | `/api/chat` | `4a4dc332-b0c5-4b33-9631-a4a47adce18e` | success | 1 条订单表格 |
| 因果边界 | 为什么销售额下降？ | `/api/business/analytics` | 后端响应头未返回 | success | 命中“不对变化原因作因果判断”固定话术 |
| 无数据 | 查一下订单 RD1731801090025 | `/api/chat` | `76f6bd27-d861-416c-a68d-3aba1374328f` | no_data | 未误报为权限问题 |
| 未开放能力 | 生成销售月报 | `/api/chat` | `0ccee309-9eb4-4d52-9371-223703b420b6` | capability_not_ready | 优雅降级 |
| 跨单位拒绝 | 全部销售数量是多少？ | `/api/business/analytics` | 后端响应头未返回 | source_unavailable | 未做无换算表跨单位聚合 |

`source_binding_not_ready` 和 `permission_denied` 当前没有可安全触发的真实账号/生产绑定场景，已由组件与 API 自动化测试覆盖，没有用 mock 冒充手工真数据。分析 REST 路径没有返回 `X-Request-ID`，前端如实显示“后端未返回”；没有伪造 request_id。

## 6. 截图证据

### 空状态

![Business Workspace 空状态](./screenshots/frontend-validation/dialogue-empty.png)

### KPI、图表和表格

![Business Workspace 分析结果](./screenshots/frontend-validation/dialogue-analytics.png)

### 订单精确查询

![Business Workspace 订单查询](./screenshots/frontend-validation/dialogue-lookup.png)

### 无数据、能力未开放与数据源不可用

![Business Workspace 状态呈现](./screenshots/frontend-validation/dialogue-errors.png)

### 移动端

![Business Workspace 移动端](./screenshots/frontend-validation/dialogue-mobile.png)

## 7. 既有页面回归

- 浏览器真实访问 `/qa`，确认 `.chat-page` 正常挂载。
- `/dialogue` 会话栏继续使用既有 Sessions store，消息按 session_id 隔离。
- `/knowledge` 未作为本任务实现范围改写；其既有测试包含在完整前端 Gate 中并通过。
- 当前工作区原有 `KnowledgeView.vue` 等未提交改动被保留，未回退、未 stage。

## 8. 已知边界

1. 当前分析数据来自固定 Smoke Dataset，不代表真实业务数据。
2. 生产 `OR_ORDER` / Oracle 绑定尚未通过 Batch 2 的生产启用 Gate，因此本次没有读取 2020 年生产订单。需要 Owner/DBA 完成字段映射、权限、脱敏、只读连接和回归 Gate 后再做独立生产绑定批次。
3. `report_generation` 在本前端路径仍按后端现有 warning 显示“能力尚未开放”；Batch 5 Report Service 是独立 REST 服务，本任务没有计划外接入。
4. REST 分析接口当前缺少 request_id 响应头；前端已保留诊断位置并如实标记。
5. 导出仅为“即将支持”入口。

## 9. 验收结论

- [x] Query-first，不使用固定经营看板
- [x] 复用既有会话、消息、指标、图表、表格组件
- [x] 数据来自真实后端 Smoke 计算结果
- [x] Decimal 字符串不参与前端浮点计算
- [x] Smoke 数据显著告警
- [x] 成功、空结果、未开放、未绑定、无权限、数据源不可用、失败状态均可呈现
- [x] 开发诊断面板经过敏感字段过滤，生产不展示
- [x] 会话隔离，无新增业务 localStorage 缓存
- [x] 桌面与移动端截图留证
- [x] 前端完整 Gate 与后端回归通过
- [x] 未执行 git add / commit / push

本前端垂直验证任务完成，等待 Claude/Owner 复核。
