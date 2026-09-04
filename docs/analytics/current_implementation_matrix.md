# 销售、物流分析与报表当前实现矩阵（DA-0）

审计日期：2026-08-21  
审计基线：`580091e`（`v0.3.0`）及当前运行配置  
审计性质：只读代码、配置、定向测试与 Oracle 连接探测；未执行 DDL/DML，未修改源数据。

## 1. 结论摘要

当前仓库已经具备五层运行合同、受管 Query Catalog、Oracle/MySQL executor、Evidence 闭包、Verified Analysis、受控 Delivery，以及 ReportSnapshot/ReportRenderModel/四格式导出的主要基础。它们不应重建。

但是，当前“经营分析可用路径”和“正式五层合同”尚未完全收口为同一条真实 Oracle 业务分析链：

- Query Routing、Execution/Evidence、Analysis、Delivery 的 typed v1/v2 合同已存在，本地相关开关已启用；
- `BusinessService` 仍直接读取本地 SQLite `validation_snapshot`，内部生成 `StructuredAnalysisResult`；
- 三类 business Goal 虽已进入主用 Query Routing，但 `chat_service.run_chat_stream` 仍通过 `LegacyExecutionIntentAdapter` 落到 business 路径，并记录 `LEGACY_ADAPTED`；
- `DbService` 已通过统一 Query Catalog + RoutingSqlExecutor 访问启用的 Oracle slot，但它负责受管业务 lookup，不等于描述性分析 Oracle Primary；
- 生产 Metric/Dimension 与 SalesSourceBinding 明确处于 `pending_owner_confirmation`/`draft`；
- 正式 Delivery 已能从 Verified Analysis 规划表格、图表、限制和引用，受治理报告叙事已在本地完整验证环境切为主用；
- 报表快照、渲染模型与 HTML/PDF/XLSX/CSV 已存在，DA-8 应扩展分析投影而不是重建导出系统。

因此，本阶段应复用现有五层 extension points，把真实 Oracle 的规范实体与已批准语义接入 Execution；不能把现有 SQLite 宽表代码直接换 DSN，也不能再建第二套业务查询/证据/报表框架。

## 2. 当前运行配置事实

| 项目 | 当前事实 | 状态 |
|---|---|---|
| 五层基础开关 | `agent_run_planner/executor/evidence_bundle/evidence_judge/verified_snapshot/agent_run_delivery/route_plan_v1/analysis_directive_v1/delivery_view_model_v1=true` | `CURRENT_PRIMARY`（框架能力） |
| 受管 DB | `FF_V2_DB=true`；`sales_db`、`express_db` 为 enabled Oracle slots | `CURRENT_PRIMARY`（DbService lookup） |
| 经营分析数据源 | `analytics.database_path=apps/api/data/lf_ceshi_analytics.db`；`source_profile=validation_snapshot` | `CURRENT_PRIMARY`（现有经营分析） |
| Oracle 经营分析 | 未装配进 `BusinessService` 的 analytics query builder | `IMPLEMENTED_DISABLED` |
| 报告叙事 | `governed_report_narratives_v1=true` | `CURRENT_PRIMARY`（已核验 AnswerView/ReportSnapshot 投影） |
| PDF | `report_pdf=true` | `CURRENT_PRIMARY`（现有报告导出） |
| compact/relative time | `compact_date_range_v1=true`、`relative_time_v1=true` | `CURRENT_PRIMARY` |

“CURRENT_PRIMARY”只表示该能力在其声明的边界内当前生效，不表示销售/物流完整五层 Oracle 主链已经完成。

## 3. 业务分析与五层主链矩阵

| 能力 | 真实文件::类::方法 | 当前状态 | 是否复用 | 修改 Batch |
|---|---|---|---|---|
| Goal taxonomy | `apps/api/app/domain/query_routing/intent_taxonomy.py`::intent/goal mapping | `CURRENT_PRIMARY` | 是 | DA-5/DA-8 仅补受控业务槽位 |
| Goal 构建与路由 | `apps/api/app/application/goal_routing_service.py`::`GoalRoutingService` | `CURRENT_PRIMARY` | 是 | DA-5 |
| AnalysisDirective | `apps/api/app/application/analysis_directive_service.py`::`AnalysisDirectiveService.build` | `CURRENT_PRIMARY`（typed artifact） | 是 | DA-5/DA-6/DA-8 |
| 五层宏运行时 | `apps/api/app/application/current_five_layer_runtime.py`::`CurrentFiveLayerRuntime.run` | `CURRENT_PRIMARY`（框架） | 是 | DA-5 只注册业务节点/能力 |
| Execution plan/runtime | `apps/api/app/application/plan_executor.py`::`PlanExecutor`；`orchestration_runtime.py` | `CURRENT_PRIMARY`（工具执行基础） | 是 | DA-3/DA-5 |
| 描述性分析聊天入口 | `apps/api/app/application/chat_service.py`::`run_chat_stream` → `BusinessService.stream` | `LEGACY_COMPATIBILITY`（明确 `LEGACY_ADAPTED`） | 仅保留兼容投影 | DA-5 |
| 描述性分析工具 | `apps/api/app/application/agent_tools.py`::`DescriptiveAnalyticsTool` | `IMPLEMENTED_DISABLED`（五层组件存在但聊天 business 未调用） | 有条件复用 adapter | DA-5 |
| 经营分析规划 | `apps/api/app/domain/analytics/planner.py`::`AnalyticsPlanner.decide`/`validate_plan_contract` | `CURRENT_PRIMARY`（validation snapshot） | 是 | DA-4/DA-5 |
| 经营分析查询 | `apps/api/app/domain/analytics/query_builder.py`::`build_analytics_query` | `LEGACY_COMPATIBILITY`（固定 SQLite 宽表与 `sales_smoke` slot） | 只复用安全校验思路 | DA-2/DA-3/DA-5 |
| 经营分析服务 | `apps/api/app/application/business_service.py`::`BusinessService.analyze` | `CURRENT_PRIMARY`（当前产品路径）但架构上为 `LEGACY_COMPATIBILITY` | 仅复用解析/投影，替换内部数据访问 | DA-5 |
| Execution→Evidence | `apps/api/app/application/execution_evidence_orchestrator.py`::`ExecutionEvidenceOrchestrator.run` | `CURRENT_PRIMARY`（框架/已接文档链）；经营分析未完全接入 | 是 | DA-5/DA-7 |
| Evidence ingress | `apps/api/app/application/evidence_assembler.py`::`EvidenceAssembler`；`domain/evidence/*` | `CURRENT_PRIMARY`（统一证据边界） | 是 | DA-5/DA-7 |
| Analysis handoff | `apps/api/app/application/analysis_handoff_service.py`::`AnalysisHandoffService` | `CURRENT_PRIMARY`（typed boundary） | 是 | DA-5/DA-6/DA-7 |
| 结构性 Analysis | `apps/api/app/application/structural_analysis_strategy.py`::`StructuralAnalysisStrategy.propose` | `CURRENT_PRIMARY`（事实/比较基础）；贡献等算子未实现 | 是 | DA-6/DA-7 |
| Verified snapshot | `apps/api/app/application/verified_snapshot_builder_v2.py`::`VerifiedSnapshotBuilderV2` | `CURRENT_PRIMARY`（正式合同） | 是 | DA-5/DA-6/DA-7 |
| Delivery plan | `apps/api/app/application/delivery_planner_v1.py`::`DeterministicDeliveryPlannerV1.plan` | `CURRENT_PRIMARY`（表/图/限制/引用）；报告 runtime 可降级 | 是 | DA-5/DA-8 |
| AnswerView | `apps/api/app/application/answer_view_projector_v1.py`::`DeterministicAnswerViewProjectorV1.project` | `CURRENT_PRIMARY`（正式视图） | 是 | DA-5/DA-8 |
| 旧能力投影 | `apps/api/app/application/legacy_capability_projector.py`::`LegacyCapabilityProjector` | `LEGACY_COMPATIBILITY` | 仅保留回滚/兼容期 | DA-5 |
| 自然语言报告 Goal | `BusinessCapabilityRouter.resolve` → `BusinessService.stream` | `IMPLEMENTED_DISABLED`（当前返回 `capability_not_ready`） | 复用 Goal，改执行落点 | DA-8/ADR |

## 4. 数据源与执行器矩阵

| 数据源/执行器 | 真实文件::类::方法 | 当前状态 | 说明 | 修改 Batch |
|---|---|---|---|---|
| SQLite validation snapshot | `business_service.py`::`BusinessService`；`analytics/query_builder.py` | `CURRENT_PRIMARY`（经营分析） | 本地冻结快照，非 Oracle 实时直连 | DA-2/DA-5 rollback 保留 |
| Oracle executor | `infrastructure/db/oracle_executor.py`::`OracleSqlExecutor.execute` | `CURRENT_PRIMARY`（DbService）；`IMPLEMENTED_DISABLED`（analytics） | thick driver 双库已实际连通；adapter 未显式设置只读事务/取消 | DA-3 |
| Oracle routing factory | `infrastructure/db/factory.py`::`build_sql_executor` | `CURRENT_PRIMARY` | 按 enabled/complete slot 注册 | DA-3 复用 |
| MySQL executor | `infrastructure/db/mysql_executor.py`::`MySqlSqlExecutor.execute` | `IMPLEMENTED_DISABLED` | 实现存在，本地销售/物流不是 MySQL slot | 本阶段不改 |
| InMemory executor | `domain/db/executor.py`::`InMemorySqlExecutor` | `TEST_ONLY` | `app_env=test` 固定使用 | DA-3/DA-5 测试复用 |
| Query Catalog | `domain/db/catalog.py`::`QueryCatalog`/`build_query_catalog` | `CURRENT_PRIMARY` | 启动期拒绝非 SELECT、多语句、未声明参数/字段；支持角色过滤 | DA-3 扩展 Query ID |
| DbService | `application/db_service.py`::`DbService.query` | `CURRENT_PRIMARY`（lookup） | 受管参数化查询，不负责描述性统计 | DA-3/DA-5 复用 execution port |

### Oracle 连接探测

2026-08-21 只读 probe 结果：

| 域 | Schema | Service | Driver | Transaction |
|---|---|---|---|---|
| 销售 | `DISSUSER` | `diss2` | thick | read-only |
| 物流 | `EXPUSER` | `dheexp` | thick | read-only |

探测脚本先执行 `SET TRANSACTION READ ONLY`，结束时 rollback；未执行任何 DDL/DML。该结果只证明连接与当前 Schema，不证明目标表、字段语义或指标口径。

## 5. 指标、维度与治理注册矩阵

| 能力 | 真实文件::类::方法 | 当前状态 | 是否复用 | 修改 Batch |
|---|---|---|---|---|
| Metric Registry | `domain/analytics/metric_registry.py`::`METRIC_REGISTRY`/`metric_by_id` | smoke 指标 ready；Oracle 候选 `pending_owner_confirmation` | 是，扩合同 | DA-4 |
| Dimension Registry | `domain/analytics/dimension_registry.py`::`DIMENSION_REGISTRY`/`dimension_by_id` | smoke/time ready；Oracle 候选待确认 | 是，扩合同 | DA-4 |
| SalesSourceBinding | `domain/analytics/source_binding.py`::`SalesSourceBinding` | `draft`，owner confirmation fail-closed | 是，推广为规范多实体 binding | DA-2/DA-3 |
| Entity Registry | `domain/entity_registry/models.py`；`application/entity_registry_service.py` | `CURRENT_PRIMARY`（控制面已启用）但本地实体集为空、字段默认 deny-all | 是 | DA-3/DA-4 |
| Query Catalog policy | `domain/db/catalog.py`；`domain/db/policy.py` | `CURRENT_PRIMARY` | 是 | DA-3 |
| Row policy | `QueryCatalogItem.row_filters` + `EntityExecutionFilterCompiler` | `CURRENT_PRIMARY`（DbService）；旧 analytics 未编译 Grant policy | 是 | DA-3/DA-5 |
| Field policy | `QueryCatalogItem.role_fields/sensitive_fields` + result policy | `CURRENT_PRIMARY`（DbService）；旧 analytics 仍用 `_ROLE_METRICS/_ROLE_DIMENSIONS` | 是 | DA-3/DA-5 |
| ScopeGrant | `domain/agent_run/scope_grant.py` 与 validator/runtime | `CURRENT_PRIMARY` | 是，禁止复用 KnowledgeBase grant | DA-3/DA-5 |
| Data profile/cutoff | `business_service.py`::`resolve_source_reference_date`；`RuntimeSnapshotProvider.freeze` | `CURRENT_PRIMARY`（validation snapshot provenance hash）；没有独立 DataProfile 模型/注册表 | 扩展 | DA-3 |

当前 registry 不能直接发布真实销售/物流指标：默认销售金额字段、计入状态、数量单位、客户角色、日期用途、运价与订单—运单关系均未形成 owner-confirmed 合同。

## 6. 报表与 Delivery 矩阵

| 能力 | 真实文件::类::方法 | 当前状态 | 是否复用 | 修改 Batch |
|---|---|---|---|---|
| VerifiedAnalysisSnapshotV2 | `domain/agent_run/claims.py` | `CURRENT_PRIMARY` | 是 | DA-5～DA-8 |
| ReportSnapshot | `domain/reporting/snapshot.py`::`ReportSnapshot` | `CURRENT_PRIMARY` | 是 | DA-8 |
| V1 snapshot projector | `application/report_delivery_snapshot_v1.py`::`ReportDeliverySnapshotProjectorV1.project` | `CURRENT_PRIMARY`（纯投影） | 是 | DA-8 |
| ReportService | `application/report_service.py`::`ReportService` | 混合：旧 generate 为 compatibility；freeze/verified snapshot 可复用 | 有条件复用 | DA-8 |
| ReportRenderModel | `application/report_render_model_builder.py`::`ReportRenderModelBuilder.build` | `CURRENT_PRIMARY` | 是 | DA-8 |
| Governed narratives | `application/governed_report_narrative_projector_v1.py`（由开关控制） | `CURRENT_PRIMARY`（已核验投影边界） | 是 | DA-8 |
| HTML | `domain/reporting/markdown_renderer.py`/`infrastructure/reporting/html_renderer.py` | `CURRENT_PRIMARY` | 是 | DA-8 |
| PDF | `infrastructure/reporting/pdf_renderer.py` + report API | `CURRENT_PRIMARY` | 是 | DA-8/DA-9 健康检查 |
| XLSX | report API/render adapter | `CURRENT_PRIMARY` | 是 | DA-8 |
| CSV | `domain/reporting/csv_writer.py`::`render_csv` | `CURRENT_PRIMARY` | 是 | DA-8 |
| 四格式 export | `application/report_delivery_export_v1.py`::`ReportDeliveryExportServiceV1` | `CURRENT_PRIMARY` | 是 | DA-8 |
| 下载权限/审计 | `application/report_access_policy.py` + report API | `CURRENT_PRIMARY` | 是 | DA-8/DA-9 |

DA-8 必须选择纯投影链：`VerifiedAnalysisSnapshotV2 → AnswerView/ReportSnapshot → ReportRenderModel → exports`。旧 `ReportService.generate` 中可能触发 analytics plan executor 的路径只能保留为 compatibility，不能成为新报告入口。

## 7. 前端消费者矩阵

| 能力 | 真实文件 | 当前状态 | 修改 Batch |
|---|---|---|---|
| 经营分析消息 | `apps/web/src/components/business/BusinessMessageRenderer.vue` | `CURRENT_PRIMARY`（旧业务 payload） | DA-5 |
| 来源/截止/限制 | `apps/web/src/components/business/AnalysisContextPanel.vue` | `CURRENT_PRIMARY`（validation snapshot 标识） | DA-5 |
| 经营分析 store | `apps/web/src/stores/dialogue.business.test.ts` 及 dialogue store | `CURRENT_PRIMARY`；当前文件有其他会话未提交修改 | DA-5，需重叠保护 |
| AnswerView 渲染 | `dialogue.ts` answer_view handler；`MessageBubble` → `AnswerViewRenderer` | `CURRENT_PRIMARY`（document）；business 后端未发 AnswerView | DA-5/DA-8 复用 |
| 报告预览/下载 | report 页面/API 组件 | `CURRENT_PRIMARY` | DA-8 |

前端不得从自然语言正文猜测图表类型；图表必须来自 Delivery 的 typed view/ChartSpec。

## 8. 可复用项与必须升级项

### 直接复用

- RoutePlan、AnalysisDirective、ExecutionPlan、ToolResultEnvelope、GovernedEvidenceBundle、AnalysisInput、VerifiedAnalysisSnapshotV2、DeliveryPlan/AnswerView；
- Query Catalog、RoutingSqlExecutor、ScopeGrant、Entity Registry、row/field/sensitive policies；
- Evidence admission/sufficiency/有限 Delta、claim verification、citation catalog；
- ReportSnapshot、ReportRenderModel、HTML/PDF/XLSX/CSV、下载权限、审计、内容哈希。

### 必须升级

- 把混合订单头金额和商品字段的 `CanonicalSalesRecord` 拆为订单头、订单明细、运单和桥接四种粒度；
- 用当前 Oracle Schema 事实建立只读、受控、参数化业务查询模板；
- 由 owner-confirmed 语义发布 Metric/Dimension/Entity/DataProfile；
- 让经营分析 Execution 直接产生受治理 ToolResult/Evidence，停止扩大 BusinessService 的内部 SQLite 宽表路径；
- 将结构比较、贡献、拖累、结构占比、新增/流失、价量组合、履约算子放在正式 Analysis 边界；
- 让三类报告只消费同一 Verified Analysis/ReportSnapshot，不重新查询或计算。

## 9. 工作区边界

审计开始时工作区已有其他会话的大量未提交修改。本阶段潜在重叠包括：

- `apps/api/app/application/container.py`
- `packages/shared-types/src/index.ts`
- `apps/web/src/stores/dialogue.business.test.ts`
- `docs/architecture/system_operating_guide.md`

后续 Batch 必须保留这些现有 diff，并使用精确 pathspec 提交；不得提交或覆盖 `docs/learning/*`。

## 10. DA-0 最小验证

运行以下 8 个定向测试文件：

```text
test_analysis_directive_v1.py
test_execution_evidence_orchestrator_v1.py
test_analysis_handoff_service_v2.py
test_delivery_planner_v1.py
test_five_layer_runtime.py
test_business_analytics_service.py
test_report_delivery_snapshot_v1.py
test_report_delivery_export_v1.py
```

结果：`54 passed`。另有 Starlette deprecation 与 pytest cache 写权限警告，不影响测试结果。

## 11. 下一步门禁

DA-1 必须先基于当前 Oracle Schema 自动发现真实目标表并证明四种粒度。历史 `LF_CESHI` 与 `OR_ORDER` 审计只能作为候选证据，不能代替当前发现，也不能从字段名自动发布业务语义。
