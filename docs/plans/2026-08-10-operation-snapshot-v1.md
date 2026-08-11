# Operation Snapshot v1 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 在不修改五层主链和 SSE 的情况下，为管理员提供一次请求的五层 payload-free 运营快照，并让现有请求诊断页优先消费该快照。

**Architecture:** 新增独立的 Observability 领域合同和只读 Application Service，以 Query Log 为请求锚点，聚合现有 Span、Evidence 与安全 Shadow/Comparison 投影。新 Admin API 使用 `require_admin`；前端只渲染后端快照，并为旧请求保留 Legacy QueryLog 回退。

**Tech Stack:** Python 3.11、Pydantic v2、FastAPI、Vue 3、TypeScript、Vitest、pytest。

---

## 执行规则

- 本计划只执行 Batch A；BadCase 关联和能力目录另写后续计划。
- 每次只执行一个 Task，完成测试后报告，再进入下一个 Task。
- 不修改 `apps/web/trace-redesign-check.png`。
- 不新增 Feature Flag、数据库表、Alembic、SSE event 或运行时依赖。
- 不提交或推送，除非 Owner 另行要求；每个 Task 保持可独立审查。

### Task 1: 发布 Operation Snapshot 纯领域合同

**Files:**

- Create: `apps/api/app/domain/observability/operation_snapshot.py`
- Create: `apps/api/app/tests/test_operation_snapshot_contract_v1.py`
- Reference: `docs/api/operation_snapshot_v1.md`

**Step 1: 写失败合同测试**

覆盖：固定五层顺序、未知字段拒绝、Shadow 权威性、`authority=none` 无 Artifact、非法
metric/reason/hash 拒绝，以及响应模型不存在 query/sql/prompt/metadata 字段。

Run:

```powershell
pytest apps/api/app/tests/test_operation_snapshot_contract_v1.py -q
```

Expected: FAIL，因为 `operation_snapshot.py` 尚不存在。

**Step 2: 实现最小合同**

定义常量和 `ContractModel` 子类：

```text
RuntimeVersionProjectionV1
SafeArtifactRefV1
SafeMetricV1
OperationStageV1
AvailabilityV1
AuditSummaryV1
OperationSnapshotV1
```

使用 Literal/枚举、`extra=forbid`、model validator 和字段长度/格式上限；禁止自由
metadata。

**Step 3: 运行合同测试**

Expected: PASS。

**Step 4: 运行相邻合同回归**

```powershell
pytest apps/api/app/tests/test_execution_graph_view_v1.py apps/api/app/tests/test_trace_data_safety.py -q
```

Expected: PASS。

### Task 2: 实现只读聚合服务

**Files:**

- Create: `apps/api/app/application/operation_snapshot_service.py`
- Create: `apps/api/app/tests/test_operation_snapshot_service_v1.py`
- Reference: `apps/api/app/domain/observability/execution_evidence_trace.py`
- Reference: `apps/api/app/domain/observability/analysis_shadow.py`
- Reference: `apps/api/app/domain/observability/delivery_shadow.py`

**Step 1: 写失败服务测试**

使用 fake readers/stores 覆盖：

- 未知 Query Log 抛 `OperationSnapshotNotFound`；
- 仅 QueryLog 产生 `legacy_only`；
- 真实 allowlisted spans 产生 Primary Execution/Evidence；
- Shadow 只能产生 `shadow_only`；
- 缐少可选 store 产生 `partial`；
- fake runtime tools 的调用次数始终为 0；
- 恶意 span attribute 中的 SQL、Prompt、客户行不会进入模型。

Run:

```powershell
pytest apps/api/app/tests/test_operation_snapshot_service_v1.py -q
```

Expected: FAIL，因为 service 尚不存在。

**Step 2: 实现 Reader Protocol 和确定性投影**

服务构造器只接受 Query/Audit/Span/Evidence/Comparison/Shadow reader。使用固定映射表将
已知 span name 转为 layer、status 和 metric；未知 span/attribute 只影响安全 availability
reason，不回显内容。

**Step 3: 运行服务测试**

Expected: PASS。

**Step 4: 运行相邻 Trace/Evidence 测试**

```powershell
pytest apps/api/app/tests/test_execution_evidence_trace_v1.py apps/api/app/tests/test_gate_p7.py -q
```

Expected: PASS。

### Task 3: 发布管理员详情 API

**Files:**

- Create: `apps/api/app/api/operations.py`
- Create: `apps/api/app/tests/test_operation_snapshot_api_v1.py`
- Modify: `apps/api/app/application/container.py`
- Modify: `apps/api/app/main.py`

**Step 1: 写失败 API 测试**

覆盖：admin 成功、匿名拒绝、普通登录用户拒绝、普通 API Key 不能替代 admin、未知请求安全
404、UI/Observability 关闭、可选数据缺失返回部分快照。

Run:

```powershell
pytest apps/api/app/tests/test_operation_snapshot_api_v1.py -q
```

Expected: FAIL/404，因为 router 尚未注册。

**Step 2: 实现依赖和 router**

```text
prefix=/api/admin/operations
dependencies=FF_V2_UI + FF_V2_OBSERVABILITY + require_admin
GET /requests/{request_id}
```

Container 只装配读取服务；不得注入 AnswerService、DB Tool、LLM、Analysis Runner 或
Delivery emitter。

**Step 3: 运行 API 测试**

Expected: PASS。

**Step 4: 运行权限与配置回归**

```powershell
pytest apps/api/app/tests/test_auth.py apps/api/app/tests/test_gate_p2.py apps/api/app/tests/test_gate_p7.py -q
```

Expected: PASS。

### Task 4: 发布共享 TypeScript 合同和客户端

**Files:**

- Create: `packages/shared-types/src/operation-snapshot.ts`
- Modify: `packages/shared-types/src/index.ts`
- Modify: `apps/web/src/modules/console/api/index.ts`
- Modify: `apps/web/src/modules/console/api/types.ts`
- Modify: `apps/web/src/modules/console/api/index.test.ts`

**Step 1: 写失败客户端测试**

验证请求路径、管理员凭证行为、404/403/feature-disabled 映射和 camelCase DTO。

Run:

```powershell
Set-Location apps/web
npm test -- --run src/modules/console/api/index.test.ts
```

Expected: FAIL，因为 `getOperationSnapshot` 尚不存在。

**Step 2: 实现共享类型和 API 函数**

TypeScript 类型必须逐字段镜像后端合同，不使用 `Record<string, unknown>` 承载阶段载荷。

**Step 3: 运行 shared-types 与客户端测试**

```powershell
Set-Location apps/web
npm test -- --run src/modules/console/api/index.test.ts
```

Expected: PASS。

### Task 5: 请求诊断页消费真实五层快照

**Files:**

- Create: `apps/web/src/modules/console/components/operations/OperationStageRail.vue`
- Create: `apps/web/src/modules/console/components/operations/OperationSnapshotPanel.vue`
- Create: `apps/web/src/modules/console/components/operations/OperationStageRail.test.ts`
- Create: `apps/web/src/modules/console/components/operations/OperationSnapshotPanel.test.ts`
- Modify: `apps/web/src/modules/console/pages/TracesPage.vue`
- Modify: `apps/web/src/modules/console/pages/TracesPage.test.ts`

**Step 1: 写失败组件/页面测试**

覆盖固定五层顺序、Primary/Shadow/Legacy 标签、部分数据状态、未知 metric 不渲染、选中请求
加载快照、新接口不可用时 Legacy 回退。

**Step 2: 实现最小组件**

组件只渲染 typed props，不读取 QueryLog、Evidence 或 Span API。`TracesPage` 负责请求快照并
选择新视图/Legacy 回退，不从命中数伪造新五层状态。

**Step 3: 运行定向 Vitest**

```powershell
Set-Location apps/web
npm test -- --run src/modules/console/components/operations/OperationStageRail.test.ts src/modules/console/components/operations/OperationSnapshotPanel.test.ts src/modules/console/pages/TracesPage.test.ts
```

Expected: PASS。

**Step 4: Typecheck 和 lint**

```powershell
Set-Location apps/web
npm run typecheck
npm run lint -- --max-warnings 0
```

Expected: PASS。

### Task 6: Batch A 安全与兼容验收

**Files:**

- Modify: `docs/architecture/system_operating_guide.md`
- Create: `docs/migration/2026-08-10-operation-snapshot-v1-handoff.md`
- Update: `.planning/2026-08-10-operational-control-plane-v1/*`

**Step 1: 后端定向回归**

```powershell
pytest apps/api/app/tests/test_operation_snapshot_contract_v1.py apps/api/app/tests/test_operation_snapshot_service_v1.py apps/api/app/tests/test_operation_snapshot_api_v1.py apps/api/app/tests/test_execution_graph_view_v1.py apps/api/app/tests/test_trace_data_safety.py apps/api/app/tests/test_gate_p7.py -q
```

**Step 2: 前端定向回归**

```powershell
Set-Location apps/web
npm test -- --run src/modules/console/api/index.test.ts src/modules/console/components/operations/OperationStageRail.test.ts src/modules/console/components/operations/OperationSnapshotPanel.test.ts src/modules/console/pages/TracesPage.test.ts
npm run typecheck
npm run lint -- --max-warnings 0
```

**Step 3: 受影响 evaluation 回归**

```powershell
pytest tests/evaluation -q
```

Expected: 不因 Admin 只读投影改变现有答案、SSE、Citation 或评测结果。

**Step 4: 安全人工检查**

- 搜索新响应合同和 fixtures，不存在 SQL、Prompt、凭证、客户行或自由 metadata；
- 确认 router 使用 `require_admin`；
- 确认 service 构造器没有运行时工具；
- 确认 `.env*` 和 YAML 无新增开关；
- 确认 `apps/api/app/schemas/events.py`、SSE parser 和前端事件类型无修改。

**Step 5: 更新交接**

记录接口、依赖开关、权限、重启要求、回滚方法、已运行测试和未进入本批的 Batch B/C/D。
