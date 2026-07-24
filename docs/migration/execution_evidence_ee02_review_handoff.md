# EE-02 重新审计交接

日期：2026-07-22
状态：EE-02 补齐完成，等待 owner / Claude 复核；本轮未进入 EE-03/EE-04。

## 回审发现的原缺口

按 EE-05 的运行、审计和失败闭合标准回看，原 EE-02 只能证明“有一组 DTO”，还不能充分证明它们可作为真实层间合同：

1. `AgentRunState` 的生命周期和下一动作过于粗，缺少紧邻父 revision、来源节点、patch hash、真正的幂等冲突检测及终态保护。
2. Patch 没有完整约束预算不能扩大、消耗不能回退、round/superstep 不能回退、取消不能清除、Evidence 引用不能覆盖。
3. `ExecutionResultBatch` 缺少 revision/parent、正式 status、依赖摘要、预算摘要、失败摘要和内容摘要，`partial` 只是一个容易被手填的布尔值。
4. ToolResult 缺少 `skipped`、limitations 和执行时间/重试/超时/取消指标；PolicyProof 与 SourceProvenance 的字段不足以支持真实审计。
5. Payload 虽有类型，但没有强制“描述条数等于实际内容条数”，也未完整拒绝重复 ID、未声明列和非有限浮点值。
6. 兼容投影在拿不到行过滤/字段脱敏数量时写死为 0，会把“未知”错误表达成“确认没有过滤”。
7. 入口校验仍以旧 `partial` 为核心，无法防止 in-process `model_copy(update=...)` 绕过 Pydantic 后篡改 Batch 摘要。

## 本次补齐

### 1. AgentRunState v1

- 冻结 13 个生命周期和 10 个框架中立 NextAction，不引入 LangGraph 类型。
- State 只保存 request/plan/grant/runtime/batch/evidence/checkpoint 的安全引用，以及预算、控制和错误引用；不保存客户 payload。
- revision 1 与后续 parent ref 严格区分，父引用必须是同一 State 的紧邻上一版。
- Patch 必须携带 `expected_revision`、`source_node`、`idempotency_key`、有时区的更新时间；同键同 hash 重放不增 revision，同键不同 hash 拒绝。
- 执行 Batch/Error 只能追加；Evidence Bundle 不能替换；终态不能继续修改。
- 预算上限只能保持或缩小，消耗只能增加；round/superstep 只能前进；取消不能撤销。
- execution/evidence/terminal 生命周期增加必要 artifact、取消原因、错误引用和 next-action 一致性检查。

### 2. ToolResultEnvelope v1

- 状态补齐 `skipped`，并增加 `ExecutionMetrics`、warning/limitation、安全错误。
- PolicyProof 绑定 grant ID/version/hash、capability、授权 source/entity、行列策略、输出分类和策略版本。
- SourceProvenance 绑定 source/release/snapshot/index/document、connector、data profile/version 和有时区的 retrieved_at。
- 过滤/脱敏计数允许 `null=未测量`；只要 decision 为 filtered 且存在未知计数，就必须输出 `POLICY_FILTER_COUNTS_UNAVAILABLE`。
- 成功/空结果必须有 provenance；source/entity/capability 必须位于 PolicyProof 授权集合。
- Payload discriminator、内容 hash、item count、存储模式和结果状态必须一致；`none` 使用唯一空载荷 hash。
- 重复 requirement/source/entity/KB/document、重复记录/指标/摘录 ID、未声明列、NaN/Infinity 和未知字段全部拒绝。

### 3. ExecutionResultBatch v1

- 增加 revision/parent、execution mode、正式 status、dependency/budget/failure/content summaries。
- Batch status 和 failure/content summary 均由 ToolResult 唯一推导，不能由调用者另填一套结果。
- request/plan/grant/runtime/round/superstep、tool call、node 和幂等键逐项交叉校验。
- `ExecutionResultValidator` 在可信入口重新执行完整 Pydantic 校验，能发现绕过构造器的 in-process 篡改；replay 仍核对同一请求、计划、授权和运行时。

### 4. 当前 Service 兼容投影

- `PlanExecutor` 仍只调用一次现有 Tool；同一 legacy 结果被转换为正式 typed Batch，不重查数据库、不重读记忆、不重算指标。
- 旧执行器拿不到过滤统计时保存 `null + limitation`，不再伪造 0。
- 继续保留 legacy 安全投影接口，当前回答链未切换；EvidenceIngressPort 仍属于后续 EE-06。

## 数据控制结论

- 未连接客户生产库，未增加客户表，未保存 SQL、连接信息、原始异常、完整 ScopeGrant、数据库 rows 或文档全文。
- State/普通 Trace 只需要 ref/hash/count；受限载荷必须使用 `restricted_ref`，不能进入普通状态。
- retry、delta、resume 的合同字段已具备，但授权只能保持或缩小；任何跨 request/plan/grant/runtime 混装均 fail closed。
- 没有增加第二套短期记忆；`conversation_context.v1` 只允许引用顶层已生成的 Context Packet。
- 没有安装 LangGraph。未来 LangGraph/MCP/Oracle/RAG Adapter 必须输出同一合同，不能让 Evidence 读取提供方私有结构。

## 配置、启动与回滚

- 本批没有新增 `.env` 开关：EE-02 是中立合同加严，不是新主链或可独立启用的运行时能力。
- `.env`、`.env.example`、两份 YAML 均无需修改；前后端无需为配置重启。
- 当前权威回答链没有切换。代码回滚点是 State/Result 合同、当前 Service 的正式投影和相应测试/文档，不涉及客户数据回滚。

## 验证结果

```powershell
.\apps\api\.venv\Scripts\python.exe -m pytest apps/api/app/tests/test_agent_run_state_contract_v1.py apps/api/app/tests/test_execution_result_contract_v1.py apps/api/app/tests/test_tool_result_envelope_contract_v1.py apps/api/app/tests/test_execution_result_validator_v1.py apps/api/app/tests/test_plan_executor.py apps/api/app/tests/test_current_orchestration_runtime.py -q
.\apps\api\.venv\Scripts\python.exe .\scripts\quality\run_execution_evidence_baseline.py
.\apps\api\.venv\Scripts\python.exe -m ruff check apps/api/app/domain/agent_run/state.py apps/api/app/domain/agent_run/execution_result.py apps/api/app/application/agent_tools.py apps/api/app/application/plan_executor.py apps/api/app/application/execution_result_validator.py apps/api/app/tests/test_agent_run_state_contract_v1.py apps/api/app/tests/test_execution_result_contract_v1.py apps/api/app/tests/test_tool_result_envelope_contract_v1.py apps/api/app/tests/test_execution_result_validator_v1.py
```

- EE-02 合同 + 当前执行兼容路径：`41 passed`。
- EE-01 冻结 catalogue 与全部行为守卫：`38 passed`。
- EE-01～EE-05 联合回归：`64 passed`。
- EE-02 相关 Ruff：`All checks passed`。
- 全量后端收集 `1130` 条：`1111 passed, 8 skipped, 11 failed`。失败集合与复审前基线一致：10 条由缺失 `apps/api/data/lf_ceshi_analytics.db` 引起，1 条为既有 report background job 状态失败；没有新增 EE-02 失败。
- pytest 仍因既有目录权限无法写 `.pytest_cache`，产生 warning，但不影响用例执行。

## 建议 Claude / owner 重点复核

1. 生命周期到 NextAction 的终态约束是否符合后续 EE-06/分析层语义。
2. filtered 但计数未知时采用 `null + limitation`，是否满足客户现场审计要求；客户 Adapter 后续应提供真实计数。
3. `PayloadDescriptor` 的 inline/restricted/none 三种存储语义及空载荷 hash 是否足够稳定。
4. Batch status 与四类摘要是否覆盖 composite partial、全部 denied、全部 cancelled 和 mixed failure。
5. State 是否只含安全引用，没有形成第二套记忆、客户 payload 仓库或框架私有状态。
6. 未来迁移 LangGraph 时是否只需实现 State/Result Adapter，而无需修改 Evidence 内部合同。

## 停止点

本轮严格停止在 EE-02。没有继续修改 EE-03、EE-04，也没有开始 EE-06；等待 owner / Claude 复核。
