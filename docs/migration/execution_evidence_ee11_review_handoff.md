# EE-11 审查交接

日期：2026-07-22
状态：实现完成，等待 owner / Claude 复核；未进入 EE-12。

## 本批完成

1. 新增 `execution-evidence-comparison.v1` 闭合合同，只允许 Request/Grant/Runtime/source snapshot ref/hash、状态、计数、耗时、安全 semantic ID 和治理统计。
2. 新增确定性 Comparison Engine，区分 `match`、`expected_governance_delta`、`mismatch`、`incomplete`、`comparison_error`。
3. Request/Grant/Profile/release/source snapshot 不同统一标记 `not_comparable`，不制造虚假 mismatch。
4. 新增 SQLite `ExecutionEvidenceComparisonStore`：幂等 append、真实 list/get/graph/aggregate、服务端分页和 bounded TTL purge。
5. 新增 Alembic `20260722_0018`，已确认实施前 head 是 `20260722_0017`。
6. 新增管理员 API：summary/list/detail/graph/restricted-view/purge；无 Store 或关闭开关时 fail closed，无 Mock fallback。
7. restricted-view 只返回 `ExecutionEvidenceReplayControl`，复用现有 AES-GCM、用途校验、TTL、完整性和 audit-before-disclosure。
8. `record_best_effort` 隔离 Store/Engine 故障，为 EE-13 Shadow 接线提供“不影响旧答案”的边界。

## 数据控制

普通 Comparison Store 和 API 没有以下字段：

```text
raw query / history / rows / scalar business values / SQL
document full text / prompt / provider metadata / DSN / credentials
complete ScopeGrant / arbitrary metadata
```

Store 位于应用 SQLite 控制库，不写客户业务库。Comparison Engine 不访问数据库、向量库、模型、客户 API 或会话记忆。完整授权 ID 仅可通过加密 Restricted Replay 读取，且每次读取先落审计再披露。

## 开关与参数

根 `.env` 当前：

```text
FF_V2_EXECUTION_EVIDENCE_COMPARISON=true
EXECUTION_EVIDENCE_COMPARISON_RETENTION_DAYS=30
```

依赖：`PERSISTENCE_BACKEND=sqlite`、`FF_V2_OBSERVABILITY=true`、`FF_V2_TRACE_LINEAGE=true`。restricted-view 另依赖 `FF_V2_RESTRICTED_REPLAY=true` 和有效 `REPLAY_ENCRYPTION_KEY`。

修改配置或代码后需重启 API。回滚时将 `FF_V2_EXECUTION_EVIDENCE_COMPARISON=false` 后重启；API 和未来写入边界立即停止，旧聊天、Execution、Evidence、Citation、SSE、日志及既有记录不变。关闭开关不删除数据、不重放请求、不改变数据源或授权。

## 验证结果

- EE-11 定向合同/Store/API/TTL/配置：`25 passed`（含普通记录语义 ID/能力 ID 禁止自由文本的安全回归）。
- EE-11 + Replay/Trace/Orchestrator/Container 联合：`100 passed`。
- Execution/Evidence 冻结 Gate：`38 passed`。
- 后端 + `tests/evaluation` 全量：收集 `1181` 项，运行至 `100%`，退出码 `0`。
- 新增迁移 roundtrip 以及 3 个既有 head 断言：通过；本地应用控制库当前 `20260722_0018 (head)`。
- Ruff、compileall、`git diff --check`：通过。
- 普通 Comparison DTO + ORM 字段扫描：`FORBIDDEN_FIELD_HITS=[]`。
- 唯一 warning 是既有 FastAPI/TestClient deprecation warning；冻结脚本另有无权限写 `.pytest_cache` warning，不影响退出码。

## 建议重点复核

1. 普通 DTO/SQLite JSON 是否仍可能携带原始客户值或 Provider metadata。
2. `not_comparable` 是否覆盖 Grant/Profile/release/source snapshot 差异，且没有误计 mismatch。
3. 数据访问次数、记忆读取次数与结果指纹 mismatch 是否被独立展示。
4. 过期记录是否在 purge 前已经不可读，purge 是否有明确上限。
5. restricted-view 是否只返回 control，Audit 故障时是否绝不披露。
6. 关闭开关是否在访问 Store 前返回 503，且聊天不受影响。

## 明确未做

- 未进入 EE-12：没有修改前端、共享前端类型或图表。
- 未进入 EE-13：没有接入聊天 Shadow，没有新增数据访问，也没有创建未接线的 Shadow/V1 开关。
- 未安装 LangGraph、未连接客户生产库、未实现 Evidence → Analysis。
- 未提交 Git；等待 owner / Claude 复核。

## 停止点

本轮严格停止在 EE-11。复核通过后才进入 EE-12 前端能力对比工作台。
