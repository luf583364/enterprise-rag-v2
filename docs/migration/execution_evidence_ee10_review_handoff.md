# EE-10 审查交接

日期：2026-07-22
状态：实现完成，等待 owner / Claude 复核；未进入 EE-11。

## 本批完成

1. 新增 `ExecutionEvidenceSpanProjection v1`，普通 Trace 只允许节点类型、执行模式、round/superstep/attempt、ref/hash、安全 reason、count 和 budget。
2. 扩展 `SpanRecord.linked_parent_span_ids`，支持复合 DAG 多父依赖；原 Query Routing 线性 lineage 明确禁止 linked parents。
3. 新增 `ExecutionEvidenceTraceRecorder`：从真实 ToolResult execution metrics、Batch 时间和 Application 调用边界记录 Span，sink 写失败不改变业务结果。
4. 新增 `OrchestrationGraphView v1`：保存真实节点、内部 control/dependency edges、轮次窗口、模式和后端计算的 critical path。
5. Retry、Resume、bounded Delta 使用不同 execution mode；Delta 目标节点可链接上一轮已成功且经 EE-09 证明复用的依赖 Span。
6. `ExecutionEvidenceOrchestrator` 可选接入 Trace recorder，记录 Plan validation、capability、Batch、normalization、admission、coverage、sufficiency、delta planning 与 analysis handoff；未传 recorder 时原行为不变。
7. Restricted Replay 升级到 schema v4，新增可选 `execution_evidence_control`：计划/Grant/runtime refs、授权资源 ID 投影、Batch/Bundle/Decision/Delta/Graph refs/hash。
8. Replay v4 在加密前按 visible-field policy 投影；未明确授权就移除 execution/evidence control。受限读继续强制 capability、purpose、AES-GCM、TTL 和 Audit-before-disclosure。

## 数据控制结论

普通 Trace 与 Graph 没有以下字段：

```text
raw query / history / customer rows / field values / SQL
document full text / provider / connector config / DSN / credentials
complete ScopeGrant / arbitrary metadata
```

完整授权资源 ID 只允许进入加密 Restricted Replay，不能进入 `spans.jsonl`。Replay 合同同样没有 rows、SQL、全文或 Provider metadata 字段。

## Gate 结果

- 真实时间：使用 ToolResult/Batch 时间或围绕真实调用的单调时钟，不按总耗时估算。
- 完整父子关系：复合 DAG 多父边、跨轮 Delta 复用依赖边均可回溯。
- Retry/Resume/Delta：Graph Round 明确区分四种 execution mode。
- 敏感扫描：普通 Trace 对测试业务记录、source/entity/columns/value 0 命中。
- sink 故障：Trace sink 抛错时，执行仍完成并得到相同 Sufficiency 结果。
- Restricted Replay：无授权不投影；缺 capability、key、篡改、过期、audit 故障继续 fail closed。

## 验证结果

EE-10 + EE-09 + 原 Trace/Replay 联合：`70 passed`。

Ruff：`All checks passed`。

Execution/Evidence 冻结 Gate：`38 passed`。

后端 + `tests/evaluation` 全量回归：收集 `1156` 项，完整运行到 `100%`，退出码 `0`；只有既有的 FastAPI/TestClient deprecation warning。

EE-10 文件 `git diff --check`：通过。

## 开关与重启

EE-10 复用已有（当前根 `.env` 均为 `true`）：

```text
FF_V2_OBSERVABILITY=true
FF_V2_TRACE_LINEAGE=true
FF_V2_RESTRICTED_REPLAY=true
```

Restricted Replay 的启用前提是根 `.env` 中存在有效 `REPLAY_ENCRYPTION_KEY`；交接文档不记录或复制密钥内容。这些开关已按项目标准存在于根 `.env`、`.env.example` 和 local/example YAML，example 安全默认值均为 `false`；EE-10 没有创建伪开关，也没有切换聊天权威链。

配置或代码变更后需要重启 API。回滚时将 `FF_V2_TRACE_LINEAGE=false`、`FF_V2_RESTRICTED_REPLAY=false`（如需关闭整个观测面，再将 `FF_V2_OBSERVABILITY=false`）后重启；旧回答、Citation、SSE、会话和原日志路径保持可用。关闭开关不能绕过 RBAC、ScopeGrant、数据源绑定或 Evidence 验证。

## 建议重点复核

1. 普通 Span Projection 是否足够闭合，是否仍可能通过 ref/reason 注入业务自由文本。
2. 多父依赖与 Delta 跨轮 dependency edge 是否完整且没有伪造执行。
3. critical path 是否只使用真实节点 duration，未做比例估算。
4. Trace sink 异常是否完全不能传播到 Execution/Evidence 结果。
5. Replay v4 的授权投影是否在加密前执行，普通 Store/Trace 是否完全不含授权资源集合。
6. restricted read 是否仍满足 capability + purpose + audit-before-disclosure。

## 明确未做

- 未进入 EE-11：没有 Comparison Engine、Comparison Store、管理 API 或新 feature flags。
- 未进入 EE-12：没有前端 DAG/对比工作台。
- 未进入 EE-13：没有接入权威聊天 Shadow，也没有重复访问客户数据源。
- 未安装 LangGraph、未连接客户生产库、未增加第二次记忆读取。
- 未提交 Git；等待 owner / Claude 复核。

## 已知共享工作区事实

工作区仍有本批之前的其他修改和 39 个与 EE-10 无关的后端测试文件删除。EE-10 没有删除、恢复或覆盖这些文件；复核应按本交接列出的文件和测试隔离判断。

## 停止点

本轮严格停止在 EE-10。复核通过后才进入 EE-11 Comparison Engine、Store 与管理 API。
