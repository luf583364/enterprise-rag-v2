# Application 模块归属

命名与新增文件规则见[根 AGENTS.md](../../../../AGENTS.md#文件命名目录归属与部署边界)。
源代码目录不定义新的运行层，仍遵守 Query Routing → Execution → Evidence → Analysis → Delivery。

| 目录 | 放什么 | 代表入口 |
| --- | --- | --- |
| `bootstrap/` | 唯一依赖装配 | `container.py` |
| `query_routing/` | QueryEnvelope、路由、澄清、受信任上下文解析 | `query_envelope_service.py`、`goal_routing_service.py` |
| `execution/` | 计划编译、共享 DAG 执行、受控工具与执行结果适配 | `plan_executor.py`、`agent_tools.py` |
| `evidence/` | 证据准入、组装、读取、引用身份 | `evidence_assembler.py` |
| `analysis/` | 已批准证据的分析、候选核验和核验结果 | `claim_verifier_v2.py`、`attachment_full_text_analysis.py` |
| `delivery/` | 已核验结果的确定性投影、呈现、导出与流传输 | `delivery_planner_v1.py`、`delivery_view_stream_v1.py` |
| `orchestration/` | 现有多阶段运行协调和显式兼容协调 | `current_five_layer_runtime.py`、`answer_service.py` |
| `access/` | 身份、角色、资源、网络与历史结果的访问控制 | `authorized_scope_service.py` |
| `knowledge_base/` | 知识库生命周期、版本、检索用例、ProfileIndex 管理 | `knowledge_base_operations_service.py` |
| `ingestion/` | 入库、索引重建/发布和状态对账 | `ingestion_service.py`、`index_rebuild_service.py` |
| `model_access/` | 模型目录、发布、用途与请求上下文 | `model_access_service.py`、`model_request_runtime.py` |
| `data_services/` | 业务数据目录、受控查询用例、实体与映射管理 | `data_service_hub_catalog.py`、`data_platform_runtime.py` |
| `conversation/` | 会话消息、附件、短期记忆、聊天入口与历史适配 | `chat_service.py`、`session_message_service.py` |
| `skills/` | 已有受管 Skill 的检查、目录、加载与生命周期 | `managed_skill_catalog_service.py` |
| `reporting/` | 报告定义、受控生产、计划、渲染与版本管理 | `report_schedule_worker.py`、`report_service.py` |
| `observability/` | 追踪、操作记录、回放、发布溯源与通知 | `runtime_snapshot_provider.py`、`release_service.py` |

按实际职责选择目录，不按文件前缀归组。例如 `office_workbook_planning.py` 属于路由准备，
`business_record_data_view_projector.py` 产出 Analysis data view，`answer_service.py` 是既有跨阶段协调。

跨组调用保留类型化边界；控制面检查不能因归组被删掉。
`orchestration/` 不是允许新增工具执行、证据推断或第二 Agent loop 的入口。
`knowledge_base/`、`reporting/` 等功能目录不赋予模块跨越运行层的权限。

公共 HTTP / CLI 入口保持原路径，内部模块使用完整 Python 导入，例如
`from app.application.bootstrap.container import get_container`。
测试继续放在 `app/tests/`，不因生产模块分组同时改变测试发现规则。
本批没有旧路径转发文件，也没有建立第二份实现。

存量迁移映射、验证与其它目录的后续安排见[本轮规划](../../../../docs/plans/2026-11-09-code-organization-plan.md)。
