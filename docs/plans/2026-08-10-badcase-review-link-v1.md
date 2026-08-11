# BadCase Review Link v1 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 在不改五层主链和数据库表的前提下，把 BadCase 人工复核与同 request 的 Operation Snapshot、Comparison 和 Analysis Evaluation 收敛为可审计、可防覆盖、可回滚的管理闭环。

**Architecture:** 在现有 BadCase `metadata_json` 的固定键下保存版本化 `BadCaseReviewLinkV1`，由独立 Application Service 负责 legacy 白名单投影、动态关联和 revisioned terminal action。新 Admin API 使用真实管理员会话和 fail-closed 审计；旧 `/api/observability` 合同保持不变，前端通过专用 Feature Flag 渐进迁移。

**Tech Stack:** Python 3.11、Pydantic v2、FastAPI、SQLAlchemy/SQLite、Vue 3、TypeScript、Vitest、pytest。

---

## 执行规则

- 本计划只执行 Batch B；每次只做一个 Task，测试通过后停止并等待 Owner 继续指示。
- 不修改 `apps/web/trace-redesign-check.png` 或工作树中的 live-document 变更。
- 不新增数据库表/Alembic，不修改聊天、SSE、Citation 或五层运行时合同。
- Analysis Evaluation 是可选关联，不能成为基本 BadCase 复核的硬依赖。
- 不提交或推送，除非 Owner 另行要求；每个 Task 保持可独立审查。

### Task B1: 发布版本化复核关联合同

**Files:**

- Create: `apps/api/app/domain/observability/badcase_review_link.py`
- Create: `apps/api/app/tests/test_badcase_review_link_contract_v1.py`
- Create: `docs/api/badcase_review_link_v1.md`

**Step 1: 写失败合同测试**

覆盖：合同冻结/未知字段拒绝、现有 target module 闭集、review revision/timestamp、固定三类关联
顺序、available 与 artifact 闭包、安全 ID/hash/reason、governed/legacy/none 权威性、promoted
时间戳，以及模型不存在自由 metadata/SQL/Prompt/credential 字段。

Run:

```powershell
pytest apps/api/app/tests/test_badcase_review_link_contract_v1.py -q --basetemp=.pytest_cache/batchb-b1-red
```

Expected: FAIL，因为 `badcase_review_link.py` 尚不存在。

**Step 2: 实现最小纯领域合同**

定义：

```text
BadCaseReviewArtifactRefV1
BadCaseReviewAssociationV1
BadCaseReviewInputV1
BadCaseDispositionInputV1
BadCaseReviewLinkV1
BadCaseReviewCaseV1
```

复用 `ContractModel`，使用闭合 Literal、安全 ID/hash/reason、长度上限和 model validators；不
添加 store、API、配置或 UI。

**Step 3: 写 API 合同文档并运行测试**

```powershell
pytest apps/api/app/tests/test_badcase_review_link_contract_v1.py -q --basetemp=.pytest_cache/batchb-b1
```

Expected: PASS。

**Step 4: 运行相邻合同回归**

```powershell
pytest apps/api/app/tests/test_analysis_shadow_review_v1.py apps/api/app/tests/test_operation_snapshot_contract_v1.py apps/api/app/tests/test_gate_p2.py -q --basetemp=.pytest_cache/batchb-b1-adjacent
```

Expected: PASS。完成后停止，不进入 B2。

### Task B2: 实现 revisioned 存储和关联服务

**Files:**

- Create: `apps/api/app/application/badcase_review_link_service.py`
- Create: `apps/api/app/tests/test_badcase_review_link_service_v1.py`
- Create: `apps/api/app/tests/test_badcase_review_link_store_v1.py`
- Modify: `apps/api/app/domain/observability/badcase.py`
- Modify: `apps/api/app/infrastructure/persistence/sqlite_badcase.py`

**Step 1: 写失败服务/存储测试**

覆盖 legacy flat metadata 白名单投影、首次 revision=1、严格 +1 更新、stale revision 冲突、
reviewer/timestamp 绑定、SQLite 重启保持、终态 revision 检查、frozen eval 隔离门、可选关联
disabled/not_recorded/unavailable/mismatch，以及原始 metadata 不泄漏。

**Step 2: 实现固定 metadata 键和原子更新**

内存与 SQLite store 新增 get/save governed review 和受 revision 约束的 promote/reject 方法；SQLite
在单事务读取 status/revision 后更新，不改表。

**Step 3: 实现纯关联服务**

服务只依赖 BadCase store 和只读 Operation/Comparison/Evaluation reader；通过 request_id 动态
发现安全 artifact，不复制指标、judgement 或 payload。

**Step 4: 运行聚焦与相邻回归**

```powershell
pytest apps/api/app/tests/test_badcase_review_link_service_v1.py apps/api/app/tests/test_badcase_review_link_store_v1.py apps/api/app/tests/test_gate_p0.py apps/api/app/tests/test_gate_p2.py apps/api/app/tests/test_persistence_sqlite.py -q --basetemp=.pytest_cache/batchb-b2
```

Expected: PASS。完成后停止，不进入 B3。

### Task B3: 发布真实管理员 API、审计和 Feature Flag

**Files:**

- Modify: `apps/api/app/api/operations.py`
- Modify: `apps/api/app/application/container.py`
- Modify: `apps/api/app/core/config.py`
- Modify: `.env`
- Modify: `.env.example`
- Modify: `apps/api/config/application.local.yaml`
- Modify: `apps/api/config/application.example.yaml`
- Create: `apps/api/app/tests/test_badcase_review_link_api_v1.py`
- Create: `apps/api/app/tests/test_badcase_review_link_config_v1.py`

**Step 1: 写失败 API/配置测试**

覆盖 list/detail/review/promote/reject、匿名/普通用户/仅 API Key 拒绝、真实 reviewer 绑定、
audit fail-closed、404/409/503、默认关闭/本地开启/四处镜像和关闭回滚。

**Step 2: 新增 `FF_V2_BADCASE_REVIEW_LINK_V1`**

代码默认 `False`；根 `.env` 与 local YAML 为 `true`，示例配置为 `false`，每处有中文依赖、数据
边界和回滚说明。要求 UI、Observability 和 SQLite，不依赖 Analysis Review 开关。

**Step 3: 装配管理 API**

在 `/api/admin/operations/badcases` 下发布安全 DTO；复用 Batch A 真实管理员依赖，写前审计失败
则 503。旧 `/api/observability/badcases` 不变。

**Step 4: 运行 API/权限/配置回归**

```powershell
pytest apps/api/app/tests/test_badcase_review_link_api_v1.py apps/api/app/tests/test_badcase_review_link_config_v1.py apps/api/app/tests/test_auth.py apps/api/app/tests/test_operation_snapshot_api_v1.py apps/api/app/tests/test_gate_p2.py -q --basetemp=.pytest_cache/batchb-b3
```

Expected: PASS。完成后停止，不进入 B4。

### Task B4: 发布共享 TypeScript 合同和 session-only 客户端

**Files:**

- Create: `packages/shared-types/src/badcase-review-link.ts`
- Modify: `packages/shared-types/src/index.ts`
- Modify: `apps/web/src/modules/console/api/types.ts`
- Modify: `apps/web/src/modules/console/api/index.ts`
- Modify: `apps/web/src/modules/console/api/index.test.ts`

**Step 1: 写失败客户端测试**

覆盖 snake_case wire 合同、字段级 camelCase 映射、未知 metadata 丢弃、session-only 剥离 API
Key、409 revision、404/503 和三类 association 状态。

**Step 2: 实现共享合同和客户端**

前端只消费 allowlisted DTO；禁止把 legacy `metadata` 透传进新 Review model。

**Step 3: 运行 Vitest/typecheck/lint**

```powershell
Set-Location apps/web
npm test -- --run src/modules/console/api/index.test.ts
npx vue-tsc -b
npm run lint -- --max-warnings 0
```

Expected: PASS。完成后停止，不进入 B5。

### Task B5: 接入问题闭环和跨页面稳定跳转

**Files:**

- Modify: `apps/web/src/modules/console/pages/BadCasesPage.vue`
- Modify: `apps/web/src/modules/console/pages/BadCasesPage.test.ts`
- Modify: `apps/web/src/modules/console/pages/TracesPage.vue`
- Modify: `apps/web/src/modules/console/pages/TracesPage.test.ts`

**Step 1: 写失败页面测试**

覆盖 governed/legacy/disabled 状态、revision 冲突刷新、真实 reviewer、训练候选措辞、关联三态、
从 request_id 打开 Trace、从 comparison_id 打开既有比较/评测视图，以及新 API 不可用时显式
Legacy 回退。

**Step 2: 迁移页面读取/写入**

页面不再为新路径枚举任意 metadata；保存/提升/驳回使用 session-only admin API。旧路径只在新
开关关闭/503 时显式兼容，不能显示受治理 reviewer/revision。

**Step 3: 运行页面测试、构建和无障碍/安全检查**

```powershell
Set-Location apps/web
npm test -- --run src/modules/console/pages/BadCasesPage.test.ts src/modules/console/pages/TracesPage.test.ts
npm run build
npm run lint -- --max-warnings 0
```

Expected: PASS。完成后停止，不进入 B6。

### Task B6: Batch B 安全与兼容验收

**Files:**

- Modify: `docs/architecture/system_operating_guide.md`
- Modify: `docs/decisions/2026-08-10-operational-control-plane-v1.md`
- Create: `docs/migration/2026-08-10-badcase-review-link-v1-handoff.md`
- Update: `.planning/2026-08-10-operational-control-plane-v1/*`

**Step 1: 后端/前端定向回归**

运行 B1～B5 测试、BadCase P0/P2、Analysis Review、Operation Snapshot、身份权限、配置同步、
前端 API/BadCases/Traces 测试、typecheck、build 和 lint。

**Step 2: Evaluation 回归**

```powershell
pytest tests/evaluation -q --basetemp=.pytest_cache/batchb-evaluation
```

Expected: 不改变 frozen eval、答案、SSE 或 Citation。

**Step 3: 人工安全检查**

确认真实管理员身份、审计 fail-closed、revision 原子性、metadata 白名单、跨 request 拒绝、旧
API 兼容、Feature Flag 四处镜像，以及 SSE/Citation/依赖/Alembic 无修改。

**Step 4: 更新交接并停止**

记录接口、开关实际值、SQLite/Observability 前提、重启、回滚、测试和 Batch C/D 延期范围；
由 Owner 决定是否合并或进入 Batch C。
