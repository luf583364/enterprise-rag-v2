# Knowledge Runtime Health Console Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 将“知识库运行状态”修复为权限一致、任务导向、对普通用户不可见的“知识库运行健康”管理页面。

**Architecture:** 后端把运行健康接口从 API-key-only 控制台 router 拆到独立 router，并复用正式 `system.runtime.read` Capability，同时保留 deployment API-key 兼容入口。前端导航使用同一 Capability，浏览器请求显式 session-only；页面只做受控的显示分组，不重新计算后端健康状态或修改 DTO。

**Tech Stack:** FastAPI、Pydantic v2、Vue 3、TypeScript、Pinia、Vitest、pytest

---

## 设计规格

### 1. 目标用户与约束

- 普通知识使用者只使用“可访问知识库”，不进入运行控制台。
- 平台管理员/运行人员持有 `system.runtime.read` 后查看知识库、文档和索引健康。
- `knowledge.kb.manage` 只控制“新建知识库/导入文档”，不能替代运行读取权限。
- 后端 `KnowledgeBaseRuntimeSnapshot` 继续是状态真值；前端不推断检索资格。

### 2. 信息架构与阅读顺序

1. 标题、快照刷新和有权限的管理操作。
2. 总数、可检索、处理中、需处理四项摘要。
3. 知识库列表：健康状态、可检索文档、处理中、需处理、更新时间。
4. 选中知识库：负责人、健康说明、文档覆盖和建议关注项。
5. 文档列表、索引版本。
6. 原始 Chunk、集合、模型与存储信息放入原生折叠“技术详情”。

### 3. 页面状态与组件

- Loading：`role=status`，文案说明正在读取后端快照。
- Empty：说明注册表为空，不展示演示数据。
- Permission denied：不提供“重新加载”，提供“返回知识库”。
- Error：提供“重试”。
- Ready：复用 `ConsolePageHeader`、`StatusBadge`、`AppSelect` 和现有 console tokens。
- 状态显示分组：`可检索 / 处理中 / 部分可检索 / 待处理`，必须同时有文字和语义色。

### 4. 响应式与无障碍

- ≥1400px：四列 KPI、左侧列表 + 右侧详情。
- <1400px：两列 KPI、列表与详情上下排列。
- <900px：摘要和技术详情单列；分页允许横向滚动。
- 所有搜索框具备可访问名称；选中知识库使用 `aria-pressed`；权限/错误使用 `role=alert`；原生 `details/summary` 支持键盘。

## 实施任务

### Task 1: 冻结权限契约

**Files:**
- Modify: `apps/api/app/tests/test_knowledge_base_runtime_console.py`
- Modify: `apps/web/src/modules/console/nav.test.ts`
- Modify: `apps/web/src/modules/console/pages/KnowledgeBasesPage.test.ts`

**Steps:**
1. 写失败测试：导航必须要求 `system.runtime.read`；页面必须分离 permission/error 并按管理 Capability 显示操作。
2. 写失败测试：运行健康 API 必须挂载独立 capability dependency，同时 API key 兼容测试保持通过。
3. 运行聚焦测试，确认实现前失败。

### Task 2: 修复后端授权边界

**Files:**
- Modify: `apps/api/app/api/console.py`
- Modify: `apps/api/app/main.py`
- Modify: `apps/api/app/domain/authorization/capabilities.py`

**Steps:**
1. 新建同前缀 `runtime_router`，只承载 runtime snapshot。
2. 使用 `require_capability("system.runtime.read")`，保留 API-key seam。
3. 从旧 API-key-only router 移走 runtime route，避免双重注册。
4. 运行后端聚焦测试。

### Task 3: 重构前端导航与呈现

**Files:**
- Modify: `apps/web/src/navigation/registry.ts`
- Modify: `apps/web/src/modules/console/api/index.ts`
- Modify: `apps/web/src/modules/console/pages/KnowledgeBasesPage.vue`

**Steps:**
1. 菜单改名并使用 `system.runtime.read`。
2. runtime API 使用 session-only。
3. 新建/导入按 `knowledge.kb.manage` 显示。
4. 将原始 health 映射为四个显示组；筛选使用显示组。
5. 简化主卡片，技术字段移入折叠区，删除无数据占位段和伪功能页签。
6. 运行 Vitest、TypeScript build 和 ESLint。

### Task 4: 文档与验收

**Files:**
- Modify: `docs/api/knowledge_base_runtime_snapshot_v1.md`
- Modify: `docs/architecture/system_operating_guide.md`

**Steps:**
1. 记录 capability、session/API-key兼容边界和页面显示分组。
2. 运行后端全量 pytest、前端全量 vitest 和 production build。
3. 核对 viewer 导航无入口、admin 运行健康可加载、深链接 403 文案与服务故障重试状态。

> 当前工作树含用户未完成改动；本轮不自动 commit，也不修改无关文件。

## 实施结果（2026-08-31）

- 后端运行态路由已独立绑定 `system.runtime.read`，最终应用只注册一个 GET 路由；
  无凭据 401、viewer Session 403、admin Session 200、deployment API key 兼容均有回归。
- 导航、浏览器 Session-only 请求、`knowledge.kb.manage` 操作按钮和四组健康显示已落地。
- 页面已区分 loading、empty、permission-denied、error；技术字段折叠，筛选与详情同步，
  覆盖率直接使用后端 `retrievable` 真值。
- 前端全量：91 个文件、394 项测试通过；生产构建通过；ESLint 0 error（现有登录页
  8 条 warning 未在本轮修改）。
- 本次相关后端：19 项通过。隔离系统 Temp 后，正式 API 测试段无失败；
  `tests/evaluation` 仍有既有阻塞：根测试夹具把枚举型
  `resource_authorization_runtime_mode` 写为 `false`，并且 Pilot Gate 与当前本地开关组合
  不匹配。该问题与本轮知识库运行健康改动无因果关系，未扩大范围修改。
