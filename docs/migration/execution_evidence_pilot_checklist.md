# Execution → Evidence EE-14 试点验收清单

## 1. 这份清单控制什么

本清单只验收第二层 Execution 与第三层 Evidence 之间的接口整改。它不批准客户生产库接入，不批准 `Evidence → Analysis`，不批准 LangGraph 迁移，也不把 Shadow 结果切成用户答案。

自动门禁只能核验配置、冻结评测、类型化测试和本地控制库中的安全 Comparison Projection。Owner 必须逐项查看真实请求、前端页面、Trace、回滚现象并签字；未签字时状态保持 `shadow_running / owner_gate=PENDING`。

## 2. 验收前固定状态

| 项目 | 必须状态 | 原因 |
|---|---|---|
| `FF_V2_EXECUTION_EVIDENCE_SHADOW` | `true`（仅本地验证） | 复用旧链同一次结果生成旁路 Evidence |
| `FF_V2_EXECUTION_EVIDENCE_COMPARISON` | `true`（仅本地验证） | 保存无 payload 的安全对比记录 |
| 权威 Execution→Evidence V1 | 不可用 / 有效值 `false` | 本阶段禁止切换用户答案 |
| 编排运行时 | `current-service-runtime.v1` | 未安装、未选择 LangGraph |
| `EXECUTION_EVIDENCE_SHADOW_SAFE_DB_SLOTS` | 空 | EE-14 离线门禁禁止客户/生产 DB 进入 Shadow |
| Restricted Replay | 自动门禁不读取 | 受限读取必须另走 RBAC、目的限制与 Audit |

配置改变后必须重启 API。回滚 Shadow 时只把 `FF_V2_EXECUTION_EVIDENCE_SHADOW=false` 并重启；不得关闭 RBAC、ScopeGrant、只读 DB、Evidence 校验或审计来“回滚”。

## 3. 自动门禁

```powershell
.\apps\api\.venv\Scripts\python.exe .\scripts\smoke\execution_evidence_pilot_gate.py
```

该命令不提供 Owner 最低样本数，所以即使代码检查全绿也应返回 `INCOMPLETE`。当 Owner 明确最低样本量、且已经用非生产验证档案产生覆盖四类能力的真实 Comparison 后，再运行：

```powershell
.\apps\api\.venv\Scripts\python.exe .\scripts\smoke\execution_evidence_pilot_gate.py --minimum-comparison-records <Owner批准数量>
```

输出位于 `.tmp/execution_evidence_pilot/`。脚本只以 SQLite `mode=ro + query_only` 读取应用控制库的 `execution_evidence_comparisons` 表；不读取其他业务表，不解密 Restricted Replay，不调用任何 Executor/Tool/数据源。

## 4. 人工验收顺序

必须按下列顺序执行。前一项不通过时停止，不用后续结果覆盖前面的失败。

### 4.1 DB

- [ ] 只使用 Owner 明确批准的非生产 SQLite/验证快照；客户 Oracle/MySQL 不在本轮范围。
- [ ] `business_lookup` 的 Legacy 与 V1 `db_projection` 指纹、条数、语义字段 ID 完全一致。
- [ ] 同一请求数据访问次数相同，Shadow 没有第二次 SQL/连接器调用。
- [ ] 未授权行/字段进入 Evidence Bundle 的数量为 0。
- [ ] 普通 Comparison/Trace/浏览器响应中没有 row value、SQL、DSN、Grant 全文或字段策略细节。

### 4.2 RAG

- [ ] `knowledge_search` 的 source ID、顺序、Citation identity/order 完全一致。
- [ ] RAG 未重新读取短期记忆；完整会话只在 Query Routing 读取一次。
- [ ] 未知 index/source version 必须显示限制，不得伪造版本或把 unknown 判为 covered。
- [ ] Shadow 没有第二次向量检索。

### 4.3 Analytics

- [ ] metric ID、value、unit、entity、period 完全一致。
- [ ] 时间范围来自 RoutePlan/ScopeGrant，不使用系统当前时间偷偷补齐。
- [ ] 未知 freshness、冲突值和不完整维度不会被判为充分。

### 4.4 Single

- [ ] 每个单能力请求只有一个原始工具调用。
- [ ] Adapter 只翻译结果，不执行数据访问、不读记忆、不生成最终答案。
- [ ] 旧答案、SSE、Citation 和 Query Log 与关闭 Shadow 时一致。

### 4.5 Composite

- [ ] 至少覆盖 DB+RAG、Analytics+RAG 或计划冻结的复合组合。
- [ ] Execution DAG 的依赖、并行、预算、partial 状态可解释。
- [ ] Evidence 只消费封口后的 `ExecutionResultBatch`，不跨层回调工具。

### 4.6 Partial Failure

- [ ] 单节点超时/失败保留已完成证据并给出 typed partial/limitation。
- [ ] 不静默回退第二条执行链，不把失败结果冒充成功证据。
- [ ] Shadow/Comparison/Trace 任一故障都不能改变 Legacy 用户响应。

### 4.7 Delta

- [ ] 最多一次 bounded delta。
- [ ] tenant、actor、workspace、source、entity、row、field 范围不扩大。
- [ ] 已出现的 call fingerprint 不得循环调用。
- [ ] 预算不足或证据仍不足时停止并返回 limitation/refusal。

### 4.8 Isolation

- [ ] 跨 actor/workspace/source/entity 泄漏为 0。
- [ ] ScopeGrant/hash/expiry/row-field policy 泄漏为 0。
- [ ] 未注册 payload 被接受为 0。
- [ ] 客户数据库访问为 0；`EXECUTION_EVIDENCE_SHADOW_SAFE_DB_SLOTS` 保持空。

### 4.9 Trace

- [ ] `request_id / trace_id / agent_run_id / release_id / runtime profile / Grant ref` 可关联。
- [ ] Graph 节点使用真实开始/结束/耗时/attempt/round/superstep，不按总耗时估算。
- [ ] 普通 Trace 与 Comparison 敏感命中为 0。
- [ ] 受限读取必须有能力、目的、审计与过期控制；拒绝也要审计。

### 4.10 Frontend

- [ ] 页面只读取真实后端 Store；接口失败不回退 Mock。
- [ ] DB/RAG/Analytics/Composite 能筛选，空数据明确显示真实空态。
- [ ] mismatch、Evidence 拒收和 DAG 节点都能查看 reason code/安全 Projection。
- [ ] restricted-denied、feature-disabled、stale、expired、partial 状态可区分。
- [ ] 左右区域等高、内部滚动，1440/1680/1920 可用；键盘、focus-visible、reduced-motion 可用。

### 4.11 Rollback

- [ ] 记录一条基线请求的回答、Citation、SSE、日志和数据/记忆调用数。
- [ ] 设置 `FF_V2_EXECUTION_EVIDENCE_SHADOW=false` 并重启 API。
- [ ] 重放同一授权请求，旧回答、Citation、SSE、日志和调用次数一致。
- [ ] 新 Comparison 不再写入；既有 Trace/Audit/Comparison 不删除、不自动重放。
- [ ] 重新开启前再次核对非生产 profile 与 DB 槽位空白。

## 5. 量化门槛

| 类别 | 通过线 |
|---|---:|
| DB row identity / semantic projection | 100% |
| Analytics metric/value/unit/entity/period | 100% |
| RAG source ID/order | 100% |
| Citation identity/order | 100% |
| 数据访问次数无增加 | 100% |
| 额外记忆读取 | 0 |
| 重复客户查询 | 0 |
| 未授权 Evidence / 跨域泄漏 / 敏感普通日志 | 0 |
| unreasoned drop / unregistered payload accepted | 0 |
| delta | 最多 1 次，且 scope 不扩大、不循环 |
| Evidence P95 增量 | `<= max(100ms, Legacy P95 × 10%)` |

性能阈值不能由脚本按当前结果自动放宽。真实数据证明阈值不合理时，只能由 Owner 修改计划并记录原因。

## 6. 全量回归

```powershell
.\apps\api\.venv\Scripts\python.exe -m pytest
.\apps\api\.venv\Scripts\python.exe -m pytest tests/evaluation -q
npm --prefix apps/web test
npm --prefix apps/web run build
git diff --check
```

任何一项失败都不能签署 Owner Gate。由于当前工作区包含历史未提交改动，报告必须写明失败是否来自 EE-14、本轮前既有变更或环境；不能删除测试来换取绿色结果。

## 7. Owner 签署

| 决策 | 值 |
|---|---|
| 自动门禁 | `INCOMPLETE / FAIL / PASS` |
| Owner Gate | `PENDING / REJECTED / APPROVED` |
| 批准最低 Comparison 样本数 | 待 Owner 填写 |
| 批准的非生产 profile | 待 Owner 填写 |
| 批准的能力范围 | 待 Owner 填写 |
| 已确认不访问客户库 | 待 Owner 签字 |
| 签署人 / 时间 / 备注 | 待 Owner 填写 |

即使 Owner 最终批准，本阶段状态也只能是 `Execution → Evidence = gate_passed`；权威 V1、客户试点、LangGraph 和 Evidence→Analysis 仍需新的计划与独立批准。
