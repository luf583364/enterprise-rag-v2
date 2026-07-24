# EE-09 审查交接

日期：2026-07-22
状态：实现完成，等待 owner / Claude 复核；未进入 EE-10。

## 本批完成

1. 新增版本化 `EvidenceGain`、`SufficiencyEvaluationContext` 与 `EvidenceSufficiencyDecision`，固定四种 outcome 和 NextAction 映射。
2. Sufficiency Judge 对 Bundle/request/plan/ScopeGrant/runtime/hash/expiry/classification 做 fail-closed 复核；治理不一致返回 `refused`，不伪装成澄清或补查。
3. 新增 `EvidenceRequirementDelta v1`：只描述证据缺口、旧尝试、安全 fingerprint、剩余预算与 expiry；拒绝未知字段，不携带 SQL、工具、Provider 或物理源参数。
4. 新增 `DeltaReplanner.plan_delta()`：只从父计划选择覆盖全部 unresolved requirements 的最小子图；已成功依赖必须以 fingerprint/result hash 证明后复用。
5. `PlanValidator.validate_delta()` 再次验证计划 lineage、范围、预算、capability、节点治理字段、依赖证明和禁止重复 fingerprint。
6. 新增框架中立 `ExecutionEvidenceOrchestrator`：执行首次 Batch、Evidence admission/Bundle、Sufficiency；必要时最多执行一次 Delta，并以 EvidenceGain 决定充分或带限制停止。
7. 修正 EE-08 Bundle 的跨轮语义：新 revision 累积父 Bundle 已治理证据与当前 admission，重新计算 dedup/conflict/coverage；旧 revision 不修改，首次证据不会在 Delta 后丢失。
8. 保留旧 `SufficiencyScope/SufficiencyDecision/DeltaReplan` 兼容入口，当前权威旧链行为未切换。

## 关键 Gate 结果

- 充分证据：`sufficient -> continue_to_analysis`。
- 缺失证据且有预算：`delta_required -> request_bounded_delta`。
- request/Scope/hash/runtime 不一致：`refused`，不进入 Delta。
- Delta 合同不存在 tool/capability/SQL/provider/physical-source 指令，额外字段校验失败。
- Delta 只能保留或缩小 ScopeGrant、资源范围、capability 和预算。
- 成功依赖有证明时不重跑；确定性 empty fingerprint 不重跑。
- 多个 unresolved requirement 必须全部有最小节点，否则停止，不允许部分补证冒充 ready。
- 最多两轮 Execution；第二轮无 EvidenceGain 立即停止，不存在第三轮。
- 初始 delta_required 与随后 stopped/refused 均保留在运行结果，便于后续 Trace。

## 验证命令与当前结果

```powershell
cd apps/api
.\.venv\Scripts\python.exe -m pytest `
  app\tests\test_evidence_sufficiency_v1.py `
  app\tests\test_delta_requirement_contract_v1.py `
  app\tests\test_delta_replan_scope_v1.py `
  app\tests\test_execution_evidence_orchestrator_v1.py `
  app\tests\test_evidence_sufficiency.py `
  app\tests\test_delta_replanner.py `
  app\tests\test_execution_plan_validator.py `
  app\tests\test_evidence_bundle_revision_v1.py `
  app\tests\test_evidence_deduplication_v1.py `
  app\tests\test_evidence_conflicts_v1.py `
  app\tests\test_evidence_coverage_v1.py -q -p no:cacheprovider
```

结果：`36 passed`。

```powershell
.\.venv\Scripts\python.exe -m ruff check `
  app\application\execution_evidence_orchestrator.py `
  app\domain\agent_run\sufficiency.py `
  app\domain\agent_run\delta_replanner.py `
  app\domain\agent_run\plan_validator.py `
  app\domain\agent_run\evidence.py `
  app\tests\test_evidence_sufficiency_v1.py `
  app\tests\test_delta_requirement_contract_v1.py `
  app\tests\test_delta_replan_scope_v1.py `
  app\tests\test_execution_evidence_orchestrator_v1.py
```

结果：`All checks passed`。

全后端与 evaluation 联合回归：`1139 tests collected`，运行到 `100%` 且进程返回 `0`；仅保留项目既有 skip 与一条 `httpx/starlette` 弃用警告，没有 EE-09 新失败。

## 开关与重启

EE-09 仍是未接入权威主链的合同/编排 seam，没有新增 `.env` 开关，也没有改变当前流量路径；因此本批代码存在但不会自行接管聊天请求。真实 rollout 开关按批准计划留在 EE-11，届时必须同步：

```text
FeatureFlags + 根 .env（中文注释、local=true）
+ .env.example（false）
+ application.local.yaml
+ application.example.yaml
+ enabled/disabled/rollback tests
```

当前代码加载需重启 API；但未有调用方接线时，重启也不会改变旧 RAG、DB、SSE、Citation、会话或日志行为。

## 建议重点复核

1. `EvidenceRequirementDelta` 是否完全保持 Evidence 语义中立，没有泄漏执行选择。
2. `call_fingerprint` 的组成是否足以禁止同授权同输入的确定性重复调用。
3. preserved dependency 证明是否严格，是否存在删除真实依赖或跨计划复用的可能。
4. 累积 Bundle revision 是否只允许同 request/Grant/runtime/plan lineage，且旧 revision 永不改变。
5. 第二轮无增益、预算不足、目标 fingerprint 已终止和 scope mismatch 是否都确定性停止/拒绝。
6. `ExecutionEvidenceOrchestrator` 是否只依赖 Runtime 协议，未引入 LangGraph/current-service 类型耦合。

## 明确未做

- 未进入 EE-10：没有写真实 Trace、Restricted Replay 或审计存储。
- 未进入 EE-11/12：没有 Shadow Comparison、前端能力对比可视化、权威切换或 rollout flag。
- 未生成 Claim、最终回答、图表或报表；Evidence → Analysis 边界不在本批。
- 未安装 LangGraph、未连接客户生产库、未新增第二次记忆读取。
- 未提交 Git；等待 owner / Claude 复核。

## 已知共享工作区事实

工作区仍包含本批之前的其他修改和 39 个与 EE-09 无关的后端测试文件删除。EE-09 没有删除、恢复或覆盖这些文件；复核时应按 EE-09 文件清单与 diff 隔离判断。

## 停止点

本轮严格停止在 EE-09。owner / Claude 复核通过后，才进入 EE-10 Trace/Audit/Restricted Replay 接线。
