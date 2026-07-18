# 02 Analysis Planner 门禁报告

日期：2026-07-17
范围：AgentRun 的离线/特性开关保护的计划编译边界；未启用客户数据源。

## 已实现

- `AgentAnalysisPlanner` 只从 Batch 01 的已解析理解和已批准能力生成签字模板；缺少时间等必要槽位或权限不足时返回澄清，而不是猜测工具调用。
- `ExecutionPlanCompiler` 只会把 `ready` 计划编译成 `single` 或 `composite` DAG；每个节点仅能使用受限工具名和模板标识。
- `PlanValidator` 在执行前拒绝重复节点、调用预算不足、未批准来源绑定、依赖表不完整或与节点声明不一致、未知依赖、环依赖、未批准工具、未覆盖的证据需求，以及缺少依赖的报告节点。
- `ExecutionBudgetController` 使用锁保护调用预留；总调用数、分类调用上限、累计时限和取消状态都有明确、不可隐式重试的拒绝结果。控制器不记录 query、参数、结果或客户数据。
- `OperatingAnalysisService` 已将角色能力、已启用来源、实体/时间解析、主路由、签字模板、DAG 和 Validator 串为纯规划流程；任何不满足条件的请求均在工具调用前返回澄清。
- 容器已注册规划器、编译器和 `OperatingAnalysisService`；`FF_V2_AGENT_RUN_PLANNER` 默认关闭，尚未接到现有 Business/Knowledge/Report 实际执行链，因此现有 RAG、QueryLog、SSE 和 Smoke 分析路径不变。

## 验证

```text
pytest apps/api/app/tests/test_agent_analysis_planner.py \
       apps/api/app/tests/test_execution_plan_validator.py \
       apps/api/app/tests/test_execution_budget_controller.py \
       apps/api/app/tests/test_operating_analysis_service.py \
       apps/api/app/tests/test_agent_run_registry.py \
       apps/api/app/tests/test_conversation_context_tool.py \
       apps/api/app/tests/test_rag_context_adapter.py \
       apps/api/app/tests/test_chat_memory_compatibility.py \
       apps/api/app/tests/test_chat_memory_window_api.py \
       apps/api/app/tests/test_chat_api.py

32 passed
git diff --check
```

本机 Python 环境未安装 `ruff`，因此静态检查没有作为本次门禁依据。

## 未进入 live path 的事项

- 调度器、工具实际执行、Evidence Assembler/Verifier、Claim/Report 链路属于后续批次；当前报告模板节点仅是不可执行的计划描述。
- 客户生产数据源仍为 `draft`；本批未配置连接、schema、账号或任何客户真实数据。
- 执行器接线前，必须由后续门禁把实体/时间绑定、Catalog 许可和已验证快照的真实产物一并校验，不能仅以 `report_generate` 节点为准；当前已覆盖的来源绑定仍应由注册表提供允许集合。

## 回滚

保持或设置 `FF_V2_AGENT_RUN_PLANNER=false`。现阶段即使开关被设置，尚无 live executor 消费该编译器；既有路径仍可独立运行。
