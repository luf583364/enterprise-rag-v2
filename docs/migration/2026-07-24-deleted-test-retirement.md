# 2026-07-24 删除测试退役记录

## 结论

本轮基线收口确认保留工作区中已经手工删除的文件，不恢复旧测试：

- 删除总数：42。
- 测试文件：40。
- 已被新边界替代的生产文件：2。
- 当前代码、CI、脚本和测试配置中不存在对这些已删除测试文件名的有效引用。
- 历史计划、日报、学习记录中出现的旧文件名保留为历史事实，不再作为当前执行命令。

本记录只确认“文件退役”和“当前门禁发现范围”，不把已删除测试的历史断言自动视为仍然受覆盖。最终覆盖结论以本次完整 `pytest`、`tests/evaluation`、`vitest` 和构建结果为准。

## 当前替代覆盖

| 退役测试主题 | 当前主覆盖 |
| --- | --- |
| 会话记忆、上下文窗口、工作记忆 | `test_server_memory_primary.py`、`test_server_memory_shadow.py`、`test_chat_memory_compatibility.py`、`test_query_envelope_*.py` |
| 路由、澄清、工作区意图 | `test_route_plan_*.py`、`test_pending_route_state_v1.py`、`test_route_clarification_resume.py`、`test_workspace_intent_router.py`、路由冻结评测 |
| 执行计划、预算和工具结果 | `test_plan_executor.py`、`test_execution_plan_validator.py`、`test_execution_*_v1.py`、`test_tool_result_envelope_contract_v1.py` |
| Evidence 治理、充分性、引用 | `test_evidence_*_v1.py`、`test_citation_single_source_v1.py`、Execution→Evidence 冻结评测 |
| 分析、报告和交付 | `test_claim_verifier.py`、`test_delivery_planner.py`、`test_report_*.py`、`test_analytics_*.py` |
| 检索、产品范围和数据绑定 | `test_retrieval_*.py`、`test_authorized_scope_grant.py`、`test_execution_scope_binding_v1.py`、`test_db_catalog_policy.py` |
| 文档摄取、表格和 Markdown | `test_text_first_ingestion.py`、`test_markdown_structural_ingestion.py`、`test_table_presentation_v1.py`、`test_documents_api.py` |
| 可观测、Trace、Replay | `test_trace_lineage_v1.py`、`test_trace_data_safety.py`、`test_restricted_replay_*.py`、`test_execution_evidence_trace_v1.py` |
| 配置、发布开关和回滚 | `test_app_config.py`、`test_config_autofill.py`、`test_route_plan_rollback.py`、`test_execution_evidence_config_v1.py` |

## 生产文件退役

| 文件 | 当前替代边界 |
| --- | --- |
| `apps/api/app/domain/agent_run/clarification.py` | 澄清状态由 RoutePlan、`route_clarification_service` 和 pending-route store 共同承担；Execution 不再维护第二套澄清模型。 |
| `apps/web/src/modules/console/layout/ConsoleTopbar.vue` | 顶栏职责合并进 `ConsoleLayout.vue`，避免页面切换时出现第二套高度和滚动容器。 |

## 明确不宣称的内容

- 已删除的 V1 风格测试不会被当作 V2 当前架构的兼容承诺。
- `VerifiedSnapshotBuilder` 的旧单测退役不代表 Evidence→Analysis 新契约已经完成；该边界仍属于后续独立阶段。
- 手工浏览器冒烟、真实数据源覆盖和 Owner Gate 不由本记录代替。
