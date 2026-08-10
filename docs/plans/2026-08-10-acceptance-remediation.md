# 工程验收阻断项彻底修复 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 修复 2026-08-10 工程验收发现的鉴权 Smoke、真实授权资源验收、前端质量债和 Git 交付边界，使当前批次具备可审查、可回滚、可重新验收的交付状态。

**Architecture:** 保持当前 `Query Routing -> Execution -> Evidence -> Analysis -> Delivery` 边界和 Document RAG Primary 决策，不重新启用 Shadow，也不在本批引入 LangGraph。发布 Smoke 通过登录接口获取 HttpOnly 会话 Cookie；授权资源场景用真实 selector/catalog/service 合同做跨用户验收；前端仅做机械格式修复和按需加载，不改变业务 DTO。

**Tech Stack:** Python 3.11+、urllib/cookiejar、pytest、FastAPI、Vue 3、TypeScript、Vite、Vitest、ESLint、Git。

**完成状态（2026-08-10）：** 已实施并通过自动化门禁；最终结果见
`docs/migration/2026-08-10-acceptance-remediation-handoff.md`。

---

### Task 1: 建立安全修复分支和验收基线

**Files:**
- Create: `docs/plans/2026-08-10-acceptance-remediation.md`
- Preserve: 当前所有 `apps/`、`packages/`、`scripts/`、`tests/`、`docs/` 工作区改动

**Steps:**

1. 从当前 `main@0f64acf` 创建 `codex/acceptance-remediation-20260810`，保留未提交工作区。
2. 只提交本设计文档，形成修复方案基线。
3. 审核所有未跟踪文件；生成截图不进入生产提交，源码、测试和交接文档纳入后续 checkpoint。
4. 将此前已通过完整门禁的 7 月 31 日工作区整理为一个可回滚 checkpoint 提交。

**Test:** `git status --short --branch` 必须显示修复分支，且每次提交仅包含声明范围。

### Task 2: 让发布 Smoke 支持强制鉴权

**Files:**
- Modify: `scripts/maintenance/smoke_test.py`
- Create: `apps/api/app/tests/test_release_smoke_script.py`

**Steps:**

1. 先写失败测试：假 HTTP 服务要求 `/api/auth/login` 设置 Cookie，两个 `/api/chat` 请求必须携带 Cookie。
2. 测试缺失凭据时 fail closed，错误信息不得包含密码。
3. 在 Smoke 中使用 `CookieJar + HTTPCookieProcessor` 建立请求会话。
4. 先检查 `/healthz`，再向 `/api/auth/login` 提交用户名/密码，并验证登录响应具有用户对象且 Cookie 已建立。
5. 为 JSON 与 SSE 各创建一个隔离会话，读取 memory capability，并在 Primary 模式携带 revision 与幂等关联 ID。
6. 非流式与 SSE 请求复用同一个 opener；Citation 白名单校验保持不变。
7. CLI 仅从 `SMOKE_USERNAME` 和 `SMOKE_PASSWORD` 读取凭据；密码不出现在命令行、日志或异常文本中。

**Test:**

```text
pytest app/tests/test_release_smoke_script.py -q
```

Expected: 登录一次，认证后的 JSON/SSE/Citation 测试通过；缺失/错误凭据按安全错误失败。

### Task 3: 固化授权资源路由验收矩阵

**Files:**
- Modify: `apps/api/app/tests/test_authorized_resource_routing_service.py`
- Modify: `apps/api/app/tests/test_multi_resource_evidence_merge.py`
- Modify: `apps/api/app/tests/test_authorized_resource_routing_config.py`
- Update: `docs/migration/2026-07-30-authorized-resource-routing-primary-handoff.md`

**Steps:**

1. 使用两个独立 actor 的 ScopeGrant 和真实资源目录，证明用户 A 永远看不到用户 B 私有 KB。
2. 验证 `auto`、`scoped` 和 `all_authorized` 三种模式，全部授权 fanout 不超过 10。
3. 验证单 KB 失败仍返回其余 Evidence 并留下失败状态；全部失败时返回受控空/拒绝结果。
4. 验证关闭 `FF_V2_AUTHORIZED_RESOURCE_ROUTING` 时仍走旧单 KB 兼容路径，且 RBAC/ScopeGrant 不被绕过。
5. 将可自动化步骤和仍需视觉检查的步骤在交接文档中分开，避免把人工 UI 验收伪装成自动化通过。

**Test:**

```text
pytest app/tests/test_authorized_resource_routing_service.py \
  app/tests/test_multi_resource_evidence_merge.py \
  app/tests/test_authorized_resource_routing_config.py -q
```

### Task 4: 清理前端告警并降低初始包体

**Files:**
- Modify: `apps/web/src/components/MessageBubble.vue`
- Modify: `apps/web/src/components/business/AnalysisMessageCard.vue`
- Modify mechanically: ESLint 报告的 Vue 文件
- Test: existing frontend Vitest suite

**Steps:**

1. 将业务消息渲染器改为 `defineAsyncComponent`，普通文档对话不再预加载经营分析组件。
2. `ChartPanel` 挂载后才从 ECharts 官方模块入口并行加载 charts/components/features/renderers；加载失败显示受控状态。
3. 运行 ESLint `--fix` 只处理可机械修复的格式 warning。
4. 运行测试和生产构建，记录初始主 chunk 和懒加载 chart chunk 大小；不通过提高 warning 阈值掩盖问题。

**Test:**

```text
npm test
npm run lint -- --max-warnings 0
npm run build
```

Expected: 229+ 测试通过、0 warning、初始主 chunk 小于 500 kB；如果 ECharts 懒加载 chunk 较大，必须确认不属于首屏加载。

### Task 5: 本机认证运行 Smoke 与全量门禁

**Files:**
- Runtime-only: `.planning/2026-08-10-acceptance-remediation/runtime-smoke/`

**Steps:**

1. 使用隔离 SQLite 数据库创建一次性管理员，不修改现有 `data/app.db`。
2. 用相同隔离环境启动 API，运行修复后的登录、JSON、SSE、Citation Smoke。
3. 停止 API，并保留不含凭据的验收结果；临时数据库不加入 Git。
4. 运行 API 全量 pytest、Evaluation、Ruff、Vitest、ESLint、Vite build 和 `git diff --check`。
5. 运行 EE Pilot Gate；Shadow 关闭应保持 `SKIP/INCOMPLETE`，不得伪造成 Primary 失败或 Owner 通过。

### Task 6: 收口提交并重新验收

**Files:**
- Update: `docs/migration/2026-08-10-acceptance-remediation-handoff.md`

**Steps:**

1. 写明开关状态、认证 Smoke 方法、运行结果、已知 LangGraph-ready 边界和回滚方式。
2. 审核 `git diff --check`、未跟踪文件和暂存范围。
3. 按“既有功能 checkpoint / 验收修复”形成独立提交，不把临时数据库、日志或截图加入 Git。
4. 只有所有自动化门禁绿且工作区干净，才允许合并回 `main`；否则保留分支并报告阻断项。
