# Query Routing 客户试点前检查表

> 适用范围：QR-01～QR-12，只验证 Query Routing 及其到现有 Execution 的兼容接缝。
> 本检查表不授权连接客户数据库。客户连接必须在 owner 书面批准后，通过独立的
> Customer Data Adapter/RuntimeDataProfile 计划实施。
> QR-01～QR-12 的逐项操作、预期结果和开关组合见
> [完整验证计划](../plans/2026-07-21-query-routing-qr01-qr12-verification-plan.md)。

## 当前结论（2026-07-22）

- QR-09～QR-11：实现、复核整改和定向回归完成。
- QR-12：离线门禁已加固；Backend 为 1050 collected / 1042 passed / 8 skipped /
  0 failed，Frontend 为 138 passed，生产构建通过。
- 客户数据库访问：未发生。
- RoutePlan Shadow 连续样本：当前缺失，因此比较阈值不能签字。
- 真实性能、逐步重启回滚和环境连接审计：仍待隔离 Smoke 证据。
- Owner Gate：待审。当前状态不是“客户试点已批准”。

## 一、自动门禁

在仓库根运行，且不要启动指向客户数据源的 API：

```powershell
& .\apps\api\.venv\Scripts\python.exe scripts\smoke\query_routing_pilot_gate.py
# owner 明确样本量后才可增加：--minimum-comparison-records <正整数>
& .\apps\api\.venv\Scripts\python.exe -m pytest
npm --prefix apps/web test
npm --prefix apps/web run build
```

离线门禁报告写入 `.tmp/query_routing_pilot/`。脚本检查完整配置名称/布尔值/重复项/中文
注释、冻结 hash、本地验证快照结构和安全 comparison JSONL；SQLite 快照只以只读模式
读取表名与计数，不读取业务行，也不读取 DSN、密钥或 Replay 明文。退出码 `0` 表示
自动项通过，`1` 表示失败，`2` 表示缺少 Shadow 样本等必要证据而尚不完整；`2` 不能
作为客户试点通过处理。

必须归档：

- Backend/Frontend/冻结评测的命令、通过数和时间；
- Alembic `upgrade → downgrade 0015 → upgrade head` 的隔离 SQLite 结果；
- 配置同步与中文注释检查；
- comparison outcome/reason 聚合（不得包含用户原文）；
- 性能 p50/p95、故障演练和回滚演练记录。

## 二、数据控制人工审查

- [ ] Goal Registry 只表达客户无关目标/证据/阻塞槽位，不含工具、SQL、物理表或客户名。
- [ ] 角色能力白名单符合试点角色，未知角色全拒绝。
- [ ] source/entity binding 只启用试点允许范围，生产绑定在批准前保持 draft/disabled。
- [ ] row/field policy refs 与客户字段口径逐项核对；只读和非 root 约束有独立验证。
- [ ] requested resources 只能缩小 Grant，partial 不泄露隐藏资源是否存在。
- [ ] `clarify/reject`、Grant 过期/篡改、未知复合 Goal 均为零工具调用。
- [ ] 普通 Trace/比较日志没有 query/history/SQL/DSN/token/customer row；Replay 为 AES-GCM
  密文，读取先授权、后解密，并且成功/拒绝都写审计。

## 三、Shadow 与性能门

- [ ] 在隔离 Smoke profile 连续采集 owner 指定数量的 RoutePlan comparison。
- [ ] 知识 QA、订单、业务分析、复合目标、社交、记忆承接、澄清、partial、deny、模型
  失败均覆盖；样本不得直接复制到训练集。
- [ ] mismatch/degraded 按 reason code 和 trace 复核，系统性问题先进入 bad-case/frozen eval，
  不加 query 特判。
- [ ] 记录单次顶层记忆、语义理解、ScopeGrant、RoutePlan 构建的 p50/p95；LLM 超时和
  fallback 单独统计，不能用离线假模型耗时冒充真实模型耗时。
- [ ] owner 明确填写可接受阈值并签字；代码中不预设业务阈值。

## 四、故障与回滚演练

- [ ] LLM timeout/坏 JSON：只有高置信确定性订单槽可 proceed，其余 clarify。
- [ ] Replay 不可用：按策略 fail closed，不能保存明文；关闭 Replay 不影响回答。
- [ ] session revision 冲突、registry/release 缺失、scope deny：均在工具前终止并可追 trace。
- [ ] comparison store 不可写：Shadow degraded，但旧答案、引用、SSE 和日志不变。
- [ ] 主 RoutePlan 构建/Grant 校验失败：主路径 fail closed，不回落到未授权旧执行。

反向回滚顺序：

1. `FF_V2_ROUTE_PLAN_V1=false`：旧 Router 恢复权威；
2. `FF_V2_ROUTE_PLAN_SHADOW=false`、`FF_V2_PENDING_ROUTE_STATE=false`；
3. `FF_V2_AUTHORIZED_SCOPE_GRANT=false`、`FF_V2_GOAL_ROUTING_V1=false`；
4. `FF_V2_QUERY_ENVELOPE_V1=false`；
5. `FF_V2_SERVER_SESSION_MEMORY=false`（仅在已验证客户端旧历史仍可用后执行）。

每步修改根 `.env` 后重启 API，并验证同一组旧 RAG、citations、SSE、日志用例。既有
Pending/Replay/审计数据不得删除，任何回滚都不能关闭 RBAC、数据策略、只读约束或审计。

## 五、Owner 签字区

| 审查项 | 结论 | 复核人/日期 | 证据引用 |
|---|---|---|---|
| Goal/业务语义 | 待审 |  |  |
| 角色能力与 source/entity/row/field policy | 待审 |  |  |
| Shadow 阈值与差异样本 | 待审 |  |  |
| RAG/citation/SSE/log 不退化 | 待审 |  |  |
| Trace/Replay 数据安全 | 待审 |  |  |
| 完整回滚演练 | 待审 |  |  |
| 允许进入客户数据 Adapter 计划 | 待审 |  |  |
