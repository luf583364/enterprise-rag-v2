# EE-03 重新审计交接

日期：2026-07-22
状态：EE-03 补齐完成，等待 owner / Claude 复核；本轮未进入 EE-04。

## 本次复审范围

只复审以下边界：

```text
QueryEnvelope / RoutePlan
→ AuthorizedScopeGrant
→ scope-bound ExecutionPlan
→ ExecutionControlContext
→ Tool 调用前授权 Gate
```

未修改 Evidence 内部治理、Analysis、客户数据库接口或主链切换。

## 回审发现的原缺口

1. 工具调用只判断 `node_id` 是否存在；同 ID 替换工具、能力或资源定义仍可能绕过原计划。
2. Context 建立后，ExecutionPlan 内部可变 list/dict 若被修改，调用前没有重新核对 canonical hash。
3. 运行时选中的 KB/实体只与 Grant 比较，没有同时与节点声明的更小范围比较；同一 Grant 内存在横向切换风险。
4. Grant 只在 Batch 开始检查一次；长复合任务的后续节点可能在 Grant 过期后继续访问数据。
5. 已绑定计划可以被另一份 Grant 覆盖，没有强制创建新计划 revision。
6. 用户未指定知识资源时，授权服务给出空 KB/document 集，造成“知识能力已授权但无法合法执行”。
7. document/attachment 已进入 QueryEnvelope 和 Grant，但 Execution 边界没有完整携带；当前 RAG 也不能真正执行文档过滤。
8. retry/delta 没有强制新 grant ID，签发时间也可以倒退。
9. 调用者持有的 Registry 嵌套 set/dict 可在授权服务创建后被修改，影响后续请求授权。

## 本次补齐

### 1. 绑定时 fail closed

- `ExecutionScopeBinding` 新增 attachment refs，并对全部授权集合执行排序去重、非空 ID 和 immutable 检查。
- Binding 同时保存 RequestRef、RoutePlan ref、ScopeGrant ref、RuntimeRef、actor/role/workspace 和行列策略引用。
- request/trace、actor、workspace、capability registry、data profile version、source binding version 不一致时拒绝绑定。
- `validate_execution_plan_structure()` 成为 PlanValidator 与授权绑定共享的唯一结构检查：节点唯一、shape、DAG、依赖、EvidenceRequirement 与 cycle 一致。
- 计划第一次绑定后不可换 Grant；相同绑定允许幂等返回。非法或越权计划在绑定阶段即返回安全拒绝。

### 2. 每次调用前 fail closed

- 重新计算 ExecutionPlan canonical hash，发现 Context 创建后的嵌套对象篡改即拒绝。
- 节点必须和计划中的完整节点对象一致，不再只比较 node ID。
- 每个节点调用前使用运行时 clock 重新检查 Grant expiry。
- source/entity/KB/document/attachment 先检查 Grant，再检查节点或计划声明的更窄范围。
- PlanExecutor 在调用任何 Tool 前执行上述 Gate；拒绝结果进入正式 Batch，connector/service 不会被调用。

### 3. 知识资源默认与文档过滤

- 用户没有指定 KB/document/attachment 时，使用“角色具有 knowledge capability + enabled knowledge registry”限定的服务器默认集合。
- 用户显式指定资源时仍只取注册表交集；未知资源只产生通用 limitation，不泄漏资源是否存在。
- 当前 KnowledgeSearch connector 只有 KB 参数，不能落实 document/attachment 过滤。只要调用要求这些过滤，检索前返回 `DOCUMENT_FILTER_NOT_ENFORCED`；不允许退化为检索整个 KB。

### 4. Retry / Delta 授权不扩张

- 新 Grant 必须使用新 `grant_id`，并通过 `parent_grant_hash` 引用上一版。
- `issued_at` 不得倒退，`expires_at` 不得延长，scope outcome 不得改善。
- goal/capability/source/entity/KB/document/attachment/行列策略只能保持或缩小。

### 5. Registry 快照

`AuthorizedScopeService` 在构造时深拷贝 Registry。调用者之后误改原始嵌套集合，不会静默改变服务正在使用的授权快照。

## 数据控制结论

- actor/workspace/Grant/plan/capability/source/entity/KB/document/attachment mismatch 均可在 connector/service 调用前 fail closed。
- role 字符串仍不能代替 ScopeGrant；行列策略引用继续随 Binding 与 PolicyProof 传递。
- 没有保存原始 query、数据库 rows、文档全文、SQL、连接信息、凭据或完整 ScopeGrant 到普通 Trace。
- 没有连接客户生产库、没有新表、没有安装 LangGraph、没有第二套记忆读取。
- document/attachment 过滤当前是“明确拒绝”，不是“已实现过滤”；客户试点 Adapter 必须提供真实过滤能力后才能解除该拒绝。

## 配置、启动与回滚

- 本批没有新增 `.env` 开关。授权、expiry、计划完整性与资源范围属于不可绕过的数据控制，AGENTS.md 明确禁止用 feature flag 绕过。
- `.env`、`.env.example`、两份 YAML 无需增加镜像项。
- 若要在运行中的本地后端验证代码，需要重启 API 进程加载新代码；前端无需重启。
- 当前权威回答链尚未切换，因此回滚不涉及客户数据。任何移除本批授权守卫的回滚都必须由 owner 审核，不能作为普通功能开关。

## 已知边界与后续复核点

1. 当前业务/RAG Service 接口还没有统一暴露“实际 connector source ID”；客户 Adapter 接入时必须把实际 source 与 `ToolExecutionContext.source_ids` 对齐，不能只相信计划声明。
2. `RuntimeRef.policy_snapshot_version` 的服务器生成与 ScopeGrant 交叉绑定尚未进入当前 QueryEnvelope/Grant 合同；现阶段通过版本化 row/field policy refs 保留治理来源。若客户试点要求独立 policy snapshot 签名，需要单独 ADR，不能在 EE-03 静默增加跨层字段。
3. document/attachment 过滤尚未实现，已经 fail closed；不能把本批描述成“支持单文档检索”。
4. Trace 的完整可视化与 Comparison Store 属于 EE-10～EE-12，本批只保证安全错误码进入正式 ToolResult/Batch。

## 建议 Claude / owner 重点复核

1. 同 ID 伪造节点和 Context 建立后篡改计划是否完全被挡住。
2. 运行时资源是否必须同时属于 Grant 与节点范围；节点未声明范围时是否允许使用 Grant 内资源。
3. 未指定知识资源时采用服务器注册表默认集合是否符合当前产品交互。
4. 文档过滤未实现时选择 fail closed 是否符合客户试点的数据隔离要求。
5. retry/delta 新 grant ID、parent hash、签发时间和全集合不扩张规则是否满足审计。
6. policy snapshot 独立签名是否应在客户试点前作为新的 owner Gate。

## 验证命令与结果

```powershell
.\apps\api\.venv\Scripts\python.exe -m pytest apps/api/app/tests/test_execution_scope_binding_v1.py apps/api/app/tests/test_execution_control_context_v1.py apps/api/app/tests/test_authorized_scope_grant.py apps/api/app/tests/test_execution_plan_validator.py apps/api/app/tests/test_plan_executor.py apps/api/app/tests/test_agent_tools.py apps/api/app/tests/test_current_orchestration_runtime.py -q
.\apps\api\.venv\Scripts\python.exe .\scripts\quality\run_execution_evidence_baseline.py
.\apps\api\.venv\Scripts\python.exe -m ruff check apps/api/app/application/execution_control_context.py apps/api/app/application/authorized_scope_service.py apps/api/app/application/agent_tools.py apps/api/app/application/plan_executor.py apps/api/app/domain/agent_run/execution_plan.py apps/api/app/domain/agent_run/plan_validator.py apps/api/app/domain/query_routing/scope_grant.py apps/api/app/tests/_execution_control_fixtures.py apps/api/app/tests/test_execution_scope_binding_v1.py apps/api/app/tests/test_execution_control_context_v1.py apps/api/app/tests/test_authorized_scope_grant.py
```

- EE-03 授权贯通与当前执行兼容路径：`55 passed`。
- QueryEnvelope / RoutePlan / Goal Routing / chat ingress 兼容回归：`80 passed`。
- EE-01 冻结 catalogue 与行为守卫：`38 passed`。
- EE-01～EE-05 合同、授权、Adapter、Citation、调度联合回归：`94 passed`。
- EE-03 相关 Ruff：`All checks passed`。
- 全量后端收集 `1145` 条：`1126 passed, 8 skipped, 11 failed`。失败集合与 EE-02 复审前后相同：10 条由缺失 `apps/api/data/lf_ceshi_analytics.db` 引起，1 条为既有 report background job 状态失败；没有新增 EE-03 失败。
- pytest 仍因既有目录权限无法写 `.pytest_cache`，产生 warning，但不影响用例执行。

## 停止点

本轮严格停止在 EE-03。EE-04 类型化 RAG/DB/Analytics Adapter 未重新审计，等待 owner / Claude 复核。
