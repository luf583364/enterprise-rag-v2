# 03 Plan Executor 与 Evidence Bundle 门禁报告

日期：2026-07-18
范围：已验证计划的调度、受控工具结果与 Evidence Bundle；未接入最终回答、Claim 或客户生产库。

## 已实现

- `PlanExecutor` 只接收 02 已验证的 `ExecutionPlan`；无依赖节点可并发，依赖节点仅在前置 `ok/empty` 后执行。失败、超时、取消、调用上限或不可用依赖均生成受控 Envelope，不会隐式重试或绕过预算。
- 四个工具 adapter 均复用既有服务边界：描述性分析走 `BusinessService.analyze`，业务查询走 `DbService.query`，知识检索走 `RetrievalService.retrieve`；没有自由 SQL、表列、连接串或工具参数入口。
- `report_generate` 固定拒绝，错误码为 `REPORT_REQUIRES_VERIFIED_SNAPSHOT`；本阶段绝不读取源库或生成报告。
- `ToolResultEnvelope` 关联 `agent_run_id` 与 `context_packet_id`，并记录来源版本、权限范围、实体/期间和 `data_as_of`；工具不会生成最终用户回答。
- `EvidenceAssembler` 将 `fact_payload` 与 `knowledge_excerpt` 分型，验证来源版本、权限范围、实体、期间和时效，并为内容计算 hash。任一条件不满足即排除，绝不拼接不同实体/期间的数据事实。
- 容器已注册 `PlanExecutor` 与 `EvidenceAssembler`，但尚未接入聊天回答链，既有 RAG、SSE、QueryLog 和独立业务服务路径保持不变。

## 已知且故意保留的限制

现有检索 `EvidencePack` 没有权威文档 `data_as_of` 元数据。`KnowledgeSearchTool` 因此如实返回 `data_as_of=None`，而 Evidence Assembler 会排除该结果。直到知识库摄入链提供经治理的文档版本/生效时间前，文档不能作为“时效已验证”的 Bundle evidence；这是一项数据控制措施，不是降级兜底。

## 开关

运行时实际配置 `.env`：

```text
FF_V2_EXECUTOR=true
FF_V2_EVIDENCE_BUNDLE=true
```

`.env.example` 与 `application.example.yaml` 均保持 `false`；`application.local.yaml` 作为本机验证镜像设为 `true`。当前开关仅启用内部组件，未改变用户请求的 live path。

## 验证

```text
pytest --basetemp .pytest-03-gate \
  apps/api/app/tests/test_plan_executor.py \
  apps/api/app/tests/test_agent_tools.py \
  apps/api/app/tests/test_evidence_assembler.py \
  apps/api/app/tests/test_execution_budget_controller.py \
  apps/api/app/tests/test_operating_analysis_service.py \
  apps/api/app/tests/test_agent_run_registry.py \
  apps/api/app/tests/test_chat_memory_compatibility.py \
  apps/api/app/tests/test_chat_memory_window_api.py \
  apps/api/app/tests/test_chat_api.py

32 passed
git diff --check
```

## 回滚

设置 `FF_V2_EXECUTOR=false` 和 `FF_V2_EVIDENCE_BUNDLE=false`，重启 API 进程。由于本阶段未连接 live chat path，关闭后不影响既有功能或已存在的日志、会话和审计数据。
