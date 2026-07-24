# EE-06 审查交接

日期：2026-07-22
状态：实现完成，等待 owner / Claude 复核；未进入 EE-07。

## 本批完成

1. 新增框架中立 `EvidenceIngressPort`、`EvidenceIngressContext v1` 和 `EvidenceProcessingResult v1`，将 Execution → Evidence 收口为一个类型化入口。
2. 新增 `EvidenceCandidate v1`，分别承载业务记录、指标观测、文档支持与上下文引用；保留 Batch/Tool/Node/Request/Plan/ScopeGrant/Runtime、Requirement、时间、Freshness、Provenance、策略证明 hash 和数据分类。
3. 新增不可变 Normalizer Registry，仅使用 `(payload family, schema version)` 分派四类 v1 payload。没有 tool name、provider、客户、数据库或框架条件分支。
4. `EvidenceAssembler` 现在只执行 Batch 重验、上下文绑定、状态分类和标准化。旧 `assemble(plan, PlanExecutionResult, dict)` 已移除，Evidence 不再依赖具体执行器 DTO。
5. 容器增加 `evidence_ingress`，并暂时保留指向同一实例的 `evidence_assembler` 兼容别名；当前权威回答链没有切换。

## 明确没有提前实现

- 没有 Evidence admission/拒绝 decision、正式 Audit 或 Freshness policy（EE-07）。
- 没有 dedup、conflict、coverage、Bundle revision（EE-08）。
- 没有 sufficiency、Delta replan 或执行—证据 orchestrator（EE-09）。
- 没有前端对比可视化、LangGraph 安装或客户生产库连接。
- 没有新增 `.env` 开关，因为本批没有启用新的权威运行路径。真实 rollout flag 仍留在 EE-11，并必须同步 `FeatureFlags`、`.env`、`.env.example` 与两份 YAML。

## 数据控制结论

- 入口只接受合同对象，不接收 query、history、session、memory、数据库、vector store、LLM、tool 或 executor。
- Batch 在边界重新进行 Pydantic 验证，request/plan/ScopeGrant/runtime/batch id/revision/hash 任一不一致即 fail closed。
- Normalizer 不再访问数据源、不修改输入 payload、不重算业务指标，也不读取第二次会话记忆。
- 文档 `Freshness=unknown` 原样保留，未按数据库 cutoff 提前删除，也未冒充 covered。
- `empty` 与失败类调用保留分类引用；EE-07 必须补正式逐项 Evidence decision/Audit，不能把当前分类当成最终治理结果。
- 候选内容指纹使用规范 JSON；相同内容可获得稳定 canonical identity，而不同 Tool Call/Requirement 仍有独立 candidate ID。EE-06 不据此去重。

## 复核重点

1. Evidence 目录和入口是否完全没有 `agent_tools`、`plan_executor`、DB/RAG infrastructure、客户 Adapter 或 LangGraph import。
2. Registry 是否只看 payload family/version，未来 MCP/Oracle/LangGraph 是否只需在边缘转换为现有合同。
3. `EvidenceCandidate` 是否完整保留授权、来源、数据版本、时间、warning/limitation 和 requirement 绑定，同时不暴露 SQL、连接或框架私有对象。
4. 候选证据是否明确没有 coverage/sufficiency 字段，避免 EE-06 越权代替 EE-07～09。
5. 删除旧 `assemble` 是否会影响现有权威链：当前代码检索未发现运行时调用，容器别名仍保留；旧 RAG/DB/Analytics 回答路径未切换。

## 验证命令

```powershell
.\apps\api\.venv\Scripts\python.exe -m pytest apps/api/app/tests/test_evidence_ingress_port_v1.py apps/api/app/tests/test_evidence_normalizer_registry_v1.py apps/api/app/tests/test_evidence_layer_isolation_v1.py apps/api/app/tests/test_evidence_assembler.py -q
.\apps\api\.venv\Scripts\python.exe -m ruff check apps/api/app/domain/evidence apps/api/app/application/evidence_assembler.py apps/api/app/application/container.py apps/api/app/tests/_evidence_ingress_fixtures.py apps/api/app/tests/test_evidence_ingress_port_v1.py apps/api/app/tests/test_evidence_normalizer_registry_v1.py apps/api/app/tests/test_evidence_layer_isolation_v1.py apps/api/app/tests/test_evidence_assembler.py
```

实际结果：

- EE-06 focused：`19 passed`。
- EE-05 调度边界 + EE-06 Evidence 入口联合门禁：`57 passed`。
- EE-01～EE-06 合同、授权、Adapter、Citation、调度与 Evidence 入口联合回归：`108 passed`。
- EE-01 冻结 catalogue 与真实行为守卫：`38 passed`。
- EE-06 相关 Ruff：`All checks passed`。
- 后端全量收集：`1181` 条；结果为 `1162 passed, 8 skipped, 11 failed`。
- 11 条失败与上一批记录的既有集合一致：10 条依赖缺失的 `apps/api/data/lf_ceshi_analytics.db`，1 条为未触及的 `test_reports_api.py::test_background_job_pending_to_succeeded_and_history` 后台任务状态失败；没有新增 EE-06 失败。
- 当前目录仍因既有权限不能写 `.pytest_cache`，pytest 产生 warning，不影响用例执行。

## 停止点

本次严格停止在 EE-06。EE-07（Evidence 接收门、Provenance 与 Freshness）未实施，等待复核确认。
