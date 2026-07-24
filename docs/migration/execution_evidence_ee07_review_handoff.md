# EE-07 审查交接

日期：2026-07-22
状态：实现完成，等待 owner / Claude 复核；未进入 EE-08。

## 本批完成

1. 新增 `EvidenceAdmissionGate`，只消费 EE-06 `EvidenceProcessingResult v1`，不访问数据库、向量库、LLM、工具、Executor 或会话记忆。
2. 新增版本化 Provenance Policy/Assessment，验证 source kind、release、runtime data profile、snapshot/index version 与检索时间。
3. 新增 candidate-kind-specific Freshness Policy/Assessment，显式区分 known、stale、unknown、not applicable 和未来时间。
4. 新增 `EvidenceAdmissionDecision`、`EvidenceAdmissionAuditRecord` 与 `GovernedEvidenceItem v1`；每个候选项有且仅有一个 decision 和 payload-free Audit。
5. 补强 `EvidenceProcessingResult v1`，保留 request/plan/ScopeGrant/runtime 引用，使无候选的 empty/failed/denied 调用仍保留治理上下文。
6. 增加数据分类 Gate：internal/confidential 按政策上限处理；restricted 内联候选固定拒绝并要求受限路径。

## 关键行为

- 合法 RAG 文档 `Freshness=unknown` 不会按数据库 cutoff 丢弃，而是 `accepted_with_limitation`，带 `FRESHNESS_UNKNOWN_NOT_COVERED`。
- DB 事实和指标 `Freshness=unknown` 默认拒绝，不用当前时间或 0 冒充。
- 最大数据年龄只有政策显式配置才生效；当前默认不发明客户 SLA。
- release/data profile/source kind/version/future retrieval 不匹配均拒绝。
- policy snapshot 不匹配、ScopeGrant 在 admission 时过期、分类超过上限或 restricted 普通路径均拒绝并生成 Audit。
- Audit 不包含 candidate content、业务字段值、SQL、文档全文、数据库连接或完整 ScopeGrant。
- empty/failed/denied 没有候选内容时不伪造 Evidence decision；Tool Call 引用继续保留，由 Execution Trace/Audit 负责其执行状态。

## 明确没有提前实现

- 没有去重、冲突判断、coverage、Bundle revision（EE-08）。
- 没有 sufficiency、Delta replan 或 orchestrator（EE-09）。
- 没有 LangGraph 安装、前端对比可视化或客户生产库连接。
- 没有新增 `.env` 开关，因为当前权威链没有接入 Admission Gate；正式 rollout 仍在 EE-11 按四份配置镜像标准实施。

## 复核重点

1. 每个候选是否严格一一对应 decision/Audit，拒绝是否可追溯且 Audit 无业务 payload。
2. 文档 unknown 是否只保留为 limitation、没有 coverage 字段；DB/指标 unknown 是否明确拒绝。
3. Provenance 是否绑定 release/data profile/source version，未来 MCP/Oracle/LangGraph 是否仍只需输出标准合同。
4. restricted 数据是否无法通过普通 Evidence item 进入下游。
5. Evidence 领域是否继续没有 Executor、Tool、客户 Adapter、DB/vector/LLM/Memory 依赖。

## 验证命令

```powershell
.\apps\api\.venv\Scripts\python.exe -m pytest apps/api/app/tests/test_evidence_ingestion_policy_v1.py apps/api/app/tests/test_evidence_provenance_v1.py apps/api/app/tests/test_evidence_freshness_v1.py apps/api/app/tests/test_evidence_data_classification_v1.py apps/api/app/tests/test_evidence_ingress_port_v1.py apps/api/app/tests/test_evidence_normalizer_registry_v1.py apps/api/app/tests/test_evidence_layer_isolation_v1.py apps/api/app/tests/test_evidence_assembler.py -q
.\apps\api\.venv\Scripts\python.exe -m ruff check apps/api/app/domain/evidence apps/api/app/domain/agent_run/evidence.py apps/api/app/application/evidence_assembler.py
```

当前验证结果：

- EE-07 focused：`36 passed`。
- EE-01～07 合同、授权、Adapter、Citation、调度与 Evidence 联合回归：`125 passed`。
- EE-01 冻结 catalogue 与真实行为守卫：`38 passed`。
- EE-07 相关 Ruff：`All checks passed`。
- 当前工作区后端全量收集：`995` 条；结果为 `976 passed, 8 skipped, 11 failed`。
- 11 条失败仍是既有集合：10 条依赖缺失的 `apps/api/data/lf_ceshi_analytics.db`，1 条为未触及的 report background job 状态失败；没有新增 EE-07 失败。
- 但该全量结果不能与 EE-06 的 `1181` 条收集等价比较：执行 EE-07 期间，工作区出现了 39 个与本批无关的既有后端测试文件删除，导致当前少收集 186 条测试。EE-07 没有删除或恢复这些文件；需由 owner/并行工作负责人确认该删除是否有意。
- 当前目录仍因既有权限不能写 `.pytest_cache`，pytest warning 不影响已执行用例。

## 停止点

本次严格停止在 EE-07。EE-08（Dedup、Conflict、Coverage 与 Bundle Revision）未实施，等待复核确认。
