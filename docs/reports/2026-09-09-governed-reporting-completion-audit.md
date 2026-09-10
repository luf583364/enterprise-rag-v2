# 2026-09-09 统一受治理报表完成审计

## 审计口径

本记录逐项核对
[`2026-09-08-unified-governed-reporting.md`](../plans/2026-09-08-unified-governed-reporting.md)
的 Task 1–21。初次审计为只读；后续将真实验收发现的预算与 Delivery 展示缺陷、修复和复验结果
持续写回本记录。当前状态必须结合最后一次源代码修正判断，不能只引用较早的全量通过数。

“存在源码或测试文件”只证明实现面存在，不单独等同于功能通过。以下状态使用三类证据：

- **实现证据**：生产代码、版本化合同、迁移或真实配置边界；
- **行为证据**：断言具体行为的测试、真实数据对账、持久化产物、长运行 smoke；
- **运行证据**：最终 `.pt-f4-0909.xml` 为 `4369 collected / 4361 passed / 8 skipped / 0 failed/errors`，耗时 `1917.89s`。Root 独立核对 JUnit、1104 个源文件 hash 与根配置，冻结后均未改变；较早运行只作历史基线。

## 当前结论与阻断项

1. Task 1 的统一 ADR 已由 Owner 接受。Task 2–19 均有对应生产实现和行为级定向证据；Task 13、19
   的技术门禁完成并不等于已批准目标用户 rollout 或扩大用户范围。
2. Task 20 已有共享五层链、调度、Delivery 和四格式的代码/测试。此前本审计将旧 EP 提案的待审批事项
   错用于 LF 验收源，现予纠正：`docs/analytics/sales_logistics_business_semantics_p0.md` §1.1 的
   Owner 决策 `DA-LF-2024-2025-2026-08-24` 已批准 LF 来源、运单折叠、状态集合、非 1900 日期规则
   及精确 Profile/Binding/DQ refs，当前 LF closure 使用相同引用。旧 EP 提案仍为 `Proposed`，
   不影响已批准 LF 切片的隔离本地验收；物流运行开关仍为 `false`，真实流量放量仍待 Owner。
3. 真实 Oracle day/week/month 对账同时覆盖销售和物流。预算及 Delivery 缺陷修复后，最后 renderer
   `2.4.1` 已重新生成两个 family 的月报四格式，并通过完整表闭包、PDF 页数和逐页视觉检查。
   销售 45 节点/15.074s、12 表/45 行、10 页；物流 30 节点/18.403s、8 表/30 行、8 页。
   原始 Claim/hash/refs 保持冻结，根配置、真实账号权限和正式服务未变化；产物不冒充 HTTP E2E。
4. 2026-09-09 先确认唯一 Alembic head 为 `20260909_0042`、默认 `data/app.db` 位于
   `20260908_0037`，随后已完成一致性备份、副本升级演练和默认库实际升级。58 个原有表在演练和实际
   升级前后逐行 hash/计数一致，只新增 9 个报表表，`PRAGMA quick_check=ok`，当前
   `alembic current=20260909_0042 (head)`，启动 schema guard 通过。API 尚未重启，worker 未启动，
   真实账号权限未改变。
5. 预算及 Delivery 展示修正后的最终后端全量已通过：`4361 passed / 8 skipped / 0 failed/errors`，
   耗时 `1917.89s`（31:57），139 条既有 SQLite 弃用警告。最终完整 evaluation 为
   `145 passed / 31 skipped in 89.70s`；前端 `108 files / 551 tests passed`，build 通过，
   lint `0 errors / 9 warnings`。Ruff check/format（1101 个文件）通过；状态为
   `TECHNICAL_GATE_GREEN / PENDING_OWNER_ROLLOUT`。
6. 最终 merge/cutover、目标用户 rollout、Phase 2 扩大用户范围仍保留给 Owner。正式 EP 数据源的
   未决事项与本批 LF 验收隔离，不得混用来源、结果或批准范围。

## 配置、迁移与运行前置

| 项目 | 当前事实 | 证据 |
|---|---|---|
| 标准报表 | `FF_V2_GOVERNED_STANDARD_REPORTS_V1=true`（本地）；代码默认和 example 为 `false` | `.env:120`、`.env.example:155`、`apps/api/app/core/config.py:140`、两份 YAML mirror、`test_governed_reporting_config.py` |
| 物流报表 | `FF_V2_GOVERNED_LOGISTICS_REPORTS_V1=false`，依赖标准报表和现有 sales/logistics analytics | `.env:122`、`.env.example:157`、`apps/api/app/core/config.py:144,409-414` |
| 周期计划 | `FF_V2_GOVERNED_REPORT_SCHEDULES_V1=true`（本地），依赖标准报表 | `.env:124`、`.env.example:159`、`apps/api/app/core/config.py:147,404-407` |
| 唯一迁移链 | `0037 -> 0038 -> 0039 -> 0040 -> 0041 -> 0042` | `apps/api/alembic/versions/20260908_0038_report_snapshot_v4_lifecycle.py` 至 `20260909_0042_report_snapshot_request_links.py`；`alembic heads`=`20260909_0042` |
| 默认 DB | 已从 `20260908_0037` 备份、演练并实际升级到 `20260909_0042 (head)`；58 个原有表逐行一致，只新增 9 个报表表，quick_check 和启动 schema guard 通过 | `docs/reports/2026-09-09-governed-reporting-local-migration.md`、本地记录 `apps/api/.pt-local-migration-0909.json` |
| 重启/回滚 | API 尚未重启、worker 未启动、真实权限未改变。服务放量前仍须重启。standard-off 恢复固定销售月报 V3/legacy 只读；schedules-off 停止新调度并保留历史；logistics-off 拒绝物流 family、不影响销售 | `docs/architecture/system_operating_guide.md`、`docs/migration/v1_v2_capability_ledger.md`、配置依赖测试 |

## Task 1 — 写入并接受跨层 ADR

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | `docs/decisions/2026-09-08-unified-governed-reporting-v1.md` 分别声明 Query Routing、Execution、Evidence、Analysis、Delivery 及控制面边界；operating guide/ledger 已有运行状态段。 | 已证实 |
| 2 | ADR 的按需链明确包含 QueryEnvelope、RoutePlan/sidecar/ScopeGrant、Execution、Evidence、Analysis、Delivery、V4。 | 已证实 |
| 3 | ADR 独立描述 `ReportScheduleRevision -> deterministic invocation -> Query Routing -> same five-layer flow`。 | 已证实 |
| 4 | ADR 将 worker 限定为 timing/lease/readiness/submission；`report_schedule_coordinator.py` 和 `report_schedule_worker.py` 没有 SQL/分析/渲染职责。 | 已证实 |
| 5 | ADR 有 fail-closed、limited、幂等、supersession、audit、rollback、legacy 章节；后续 Task 10、15–17 有对应实现。 | 已证实 |
| 6 | ADR 明确 V4 additive，V3 的 `month` 验证未放宽；`test_report_snapshot_contract_v4.py` 与 V3 reader 回归覆盖并存。 | 已证实 |
| 7 | ADR 顶部状态为 `ACCEPTED — Owner 于 2026-09-08 接受`；接受不等于 cutover。 | Owner gate 已通过 |

**Task 状态：已完成。**

## Task 2 — 请求、授权 artifact、周期与 V4 合同

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | `request_plan_v1.py`、`query_envelope.py`、`route_plan.py`、`scope_grant.py`；`test_standard_sidecar_binds_exact_request_route_goal_and_profile`、`test_request_union_is_discriminated_and_each_branch_is_complete`。 | 已证实 |
| 2 | `test_sidecar_forbids_cross_layer_fields` 和 `test_standard_request_forbids_execution_and_delivery_fields` 逐项拒绝 disposition/DAG/grant copy/tool/SQL/template/metrics/nodes。 | 已证实 |
| 3 | QueryEnvelope/RoutePlan/AuthorizedScopeGrant V2 文档与代码为 additive；`test_query_envelope_v2_adds_one_exact_historical_analysis_ref`、`test_v1_scope_grant_shape_remains_unchanged`。 | 已证实 |
| 4 | `historical_analysis.py` 冻结 output + Verified Analysis + CitationCatalog + Directive/Request refs 和完整 hash；`test_store_is_owner_scoped_and_verifies_output_and_closure_hashes`、`test_ad_hoc_sidecar_requires_the_v2_authorization_chain`。 | 已证实 |
| 5 | `test_standard_request_rejects_non_profile_ref_and_invalid_period_or_timezone` 验证非空、有 hash 的 profile ref。 | 已证实 |
| 6 | `snapshot_v4.py` 的 window validator；`test_v4_rejects_overlapping_or_unequal_current_to_date_comparisons`、client-safe public projection 测试。 | 已证实 |
| 7 | `packages/shared-types/src/reporting.ts`/`index.ts` 是匹配 union；前端 `vue-tsc` build 已通过，旧 V1/V2/V3 reader 仍有后端回归。 | 已证实 |

**Task 状态：实现及合同定向证据完成；最终后端全量通过。**

## Task 3 — 报表 slots 与 Query trust boundary

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | `understanding.py`/`rewriter.py` 只暴露 untrusted kind/family/period/mode/ref；`test_prompt_includes_only_untrusted_report_candidates_in_complete_shape` 和禁止 `report_template`/授权/执行字段测试。 | 已证实 |
| 2 | `goal_routing_service.py`、`historical_analysis_access.py` 实施 report_scope blocker、当前身份/`report.generate` 重验、exact V2 grant；`test_model_report_candidates_cannot_materialize_governed_report_scope`、`test_routing_rechecks_persisted_identity_and_generate_capability`。 | 已证实 |
| 3 | `test_client_report_preference_alone_cannot_switch_route_plan_to_report`、`test_route_plan_v2_fails_closed_on_delivery_or_report_goal_mismatch` 固定 report Goal 与 delivery mode 不变量。 | 已证实 |
| 4 | `ChatIngressRequestV2` 与 `packages/shared-types/src/chat.ts` 只接收 exact historical ref；`DialogueView.vue`/`ExportsPage.vue` 使用 server list 选择；`test_chat_ingress_has_no_export_format_field` 保证格式留在 Report Center。 | 已证实 |
| 5 | `query_understanding_cases_v1.jsonl` 和 `test_report_candidate_coverage_is_frozen_and_never_grants_authorization` 覆盖 completed/current-to-date/exact/ambiguous/ad hoc/scope broadening；完整 evaluation `145 passed / 31 skipped`，31 项均为旧 phase/SSE gate，非本报表用例。 | 已证实 |
| 6 | `test_report_scope_resumes_through_the_generic_clarification_mode`、`test_explicit_sales_report_scope_resumes_without_generic_mode` 验证 route/resume；实现复用现有会话历史，没有 report-only memory store。 | 已证实 |

**Task 状态：已完成。历史 Analysis 额外由 0041 durable store 承载，request-level resolver 没有冒充历史存储。**

## Task 4 — 同步 flags 与 rollback

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | `FeatureFlags` 三个 reporting 字段均默认 `False`；标准/调度/物流依赖在 `config.py:384-414` fail closed。 | 已证实 |
| 2 | 根 `.env`、`.env.example`、`application.local.yaml`、`application.example.yaml` 的每个开关上方均有中文用途/依赖/边界/回滚说明。 | 已证实 |
| 3 | 本地 standard/schedules=`true`、logistics=`false`；所有 example=`false`。 | 已证实 |
| 4 | `Container` 在 chat/runtime boundary 注入 standard flag；`test_flag_off_preserves_the_legacy_business_path`、`test_flag_on_runs_the_governed_primary_without_legacy_fallback`。 | 已证实 |
| 5 | `test_governed_reporting_config.py` 覆盖同步/default-off/local-on/dependency/rollback；最终后端全量通过，配置用例未失败。 | 已证实 |

**Task 状态：已完成；默认 DB 已升到 0042，服务放量前仍须重启。**

## Task 5 — 确定性周期语义

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | `test_previous_completed_periods_are_half_open_in_shanghai` 表驱动覆盖 day/week/month。 | 已证实 |
| 2 | `report_period_policy.py` 使用 aware datetime、周一起始；`test_weeks_are_monday_based_across_year_boundaries`。 | 已证实 |
| 3 | 当前期从上一自然周期起点映射相同本地已过时长；`test_current_to_date_maps_local_progress_from_prior_natural_period_start`。短月或 DST 边界不能精确映射时 typed unavailable，而不是主窗口前相邻等长区间。 | 已证实 |
| 4 | `test_explicit_exact_day_week_and_month_use_natural_boundaries`。 | 已证实 |
| 5 | `period_resolver.py` 保留旧六周期入口；`test_legacy_six_period_api_remains_inclusive_and_unchanged`。 | 已证实 |
| 6 | month/year end、leap day、DST、组织与服务器不同时区分别由 `test_report_period_policy.py` 的专门用例覆盖。 | 已证实 |

**Task 状态：已完成。**

## Task 6 — Query Routing 解析标准与 ad hoc 请求

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | `report_request_resolver.py` 取代新链固定月报选择；`goal_routing_service.py` 仅在 Phase 1 flag on 时调用。 | 已证实 |
| 2 | resolver 产出 family/granularity/mode/timezone/profile/kind；comparison/trend 只在 compiler 中生成；`test_governed_standard_month_report_resolves_exact_period_and_builds_sidecar`。 | 已证实 |
| 3 | `test_governed_standard_sales_report_defaults_to_previous_completed_period`。 | 已证实 |
| 4 | 0041 `historical_analysis_artifacts` 保存完整 closure；list/get/routing 做 current∩frozen；`test_ad_hoc_coordinator_uses_historical_closure_without_execution`、`test_routing_rechecks_persisted_identity_and_generate_capability`。 | 已证实 |
| 5 | `route_clarification_service.py` 保留 request/trace/actor/scope；clarification resume 两项测试及 `test_governed_generic_report_request_clarifies_only_report_scope`。 | 已证实 |
| 6 | `test_governed_standard_report_never_silently_coerces_unsupported_scope` 验证物流/成本/客户/产品/区域/季度/半年/年度不会进入 sales V1。 | 已证实 |

**Task 状态：已完成。**

## Task 7 — 销售 profile 编译到既有 Execution

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | `standard_sales_report_plan_compiler.py`；`test_compiler_emits_one_closed_node_six_metric_requirements_and_catalog_budget` 与标准协调器 composite control 测试覆盖 day/week/month 三 KPI DAG。 | 已证实 |
| 2 | window role 和 aware datetime 绑定进入注册依赖；`test_lf_catalog_reuses_the_same_readonly_sql_with_aware_datetime_bounds`、`test_datetime_parameter_requires_an_exact_aware_instant_and_matching_schema`；policy 对不可精确映射返回 unavailable。 | 已证实 |
| 3 | `PlanExecutor.execute_v2` 注入并核对 request/trace/actor/grant/profile/release；`test_execute_v2_injects_exact_frozen_input_lineage_and_cancellation`。 | 已证实 |
| 4 | `compile_ad_hoc_report_no_execution`；`test_ad_hoc_report_returns_exact_no_execution_handoff`。 | 已证实 |
| 5 | `test_execute_v2_rejects_missing_mutable_or_tampered_node_inputs_before_tool` 和 reordered/unplanned/duplicate/scope/period mismatch 测试。 | 已证实 |
| 6 | `GovernedStandardReportCoordinator` 提交数据节点给现有 `PlanExecutor`，Delivery 冻结 V4；`test_ready_run_passes_routing_then_existing_five_layer_runtime` 和 `test_primary_failure_is_terminal_and_never_falls_back`。 | 已证实 |

**Task 状态：已完成。**

## Task 8 — 三种销售 profile 的 Evidence 与 Analysis

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | `governed_sales_evidence_pipeline.py` 固定三个 core KPI；`test_standard_profiles_preserve_exact_roles_core_kpis_and_citations`。 | 已证实 |
| 2 | current/comparison/trend role 与 citation identity 共用一个 pipeline；上述测试及 V4 closure 测试核对 ref。 | 已证实 |
| 3 | `governed_sales_analysis.py` 只基于 Evidence 计算；`test_standard_report_analysis_sums_only_primary_and_previous_roles` 防止 trend 混入，AnalysisOutput 合同区分 facts/calculations/inferences/suggestions/limitations。 | 已证实 |
| 4 | `test_missing_optional_month_sections_are_typed_limited`、`test_standard_analysis_preserves_exact_omitted_sections_as_limitations`。 | 已证实 |
| 5 | missing core/source conflict/provenance/citation mismatch 由 `test_standard_evidence_fails_closed_for_missing_core_kpi_or_source_version` 及 pipeline tamper 测试拒绝。 | 已证实 |
| 6 | `test_analysis_module_has_no_oracle_or_execution_tool_dependency` 静态证明 Analysis 不导入 Oracle/Execution tool。 | 已证实 |

**Task 状态：已完成。**

## Task 9 — 冻结 V4 并复用受治理 renderer

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | `report_snapshot_v4_projection.py` 只接受 exact Analysis/Verified/Citation closure；`test_v4_projection_uses_only_exact_verified_closure_and_all_three_kpis`，且要求 limitation 等于唯一 `merge_analysis_limitations(outputs)`。 | 已证实 |
| 2 | `template_registry.py`/`report_render_model_builder.py` 复用 `sales_analysis_v1` 和 analysis-first block；renderer 测试按已验证块投影。 | 已证实 |
| 3 | V4 inline summary 与 artifact 包含三个 KPI、period/comparison/data_as_of/limitations；`test_v4_sales_report_renders_all_three_snapshot_kpis_inline` 和前端 `AnswerViewRenderer` 三 KPI 用例。 | 已证实 |
| 4 | `ReportSnapshotV4ExportService` 一次投影并持久 canonical HTML；`test_v4_export_projects_once_and_preserves_snapshot_and_render_hashes`、`test_v4_preview_uses_durable_html_and_legacy_center_rows_are_read_only`。 | 已证实 |
| 5 | V4 格式只允许 HTML/PDF/XLSX/CSV；`test_chat_ingress_has_no_export_format_field` 和前端四格式测试均没有 Markdown。 | 已证实 |
| 6 | snapshot/render/template hashes 由 V4 export 与完整性测试逐次核对；销售真实四格式 `manifest.json` 记录共同 snapshot/render identity。 | 已证实 |

**Task 状态：已完成。标准销售/物流共用投影已修复并通过聚焦；最终真实四格式证据见 Task 20/21。**

## Task 10 — V4 持久化、幂等、版本、supersession、archive

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | 迁移实际线性使用 `20260908_0038`，其后顺延 0039–0042；本次 `alembic heads` 只有 0042。 | 已证实 |
| 2 | `sqlite_report_store.py` 保存 canonical V4 payload 和 HTML hash；`test_every_v4_read_revalidates_payload_and_html_hash`。 | 已证实 |
| 3 | `report_version_service.py` 用 definition/profile 或 ad hoc ref、period、scope/profile/release/as-of/upstream/template/renderer 建 series/idempotency；同 facts 跨 request 复用测试覆盖 request association。 | 已证实 |
| 4 | `test_exact_provenance_retry_reuses_revision_and_runtime_metadata_is_external`、`test_authoritative_change_creates_next_immutable_revision_and_supersedes`。 | 已证实 |
| 5 | store/schema/API/render union 均含 V4；`test_v4_detail_and_list_use_the_versioned_api_union`。 | 已证实 |
| 6 | `test_v4_export_projects_once...` 和 chat SSE 的 `test_report_view_is_promoted_only_after_snapshot_is_persisted` 证明 ready 前 durable；legacy/V3 只读，archive 为可逆 metadata。 | 已证实 |
| 7 | `test_report_snapshot_v4_migration_upgrade_downgrade_and_indexes`、`test_report_snapshot_v4_migration_refuses_lossy_downgrade`、`test_report_integrity_isolation.py`。 | 已证实 |

**Task 状态：实现和本地默认 DB 迁移均完成；服务尚未重启。**

## Task 11 — 普通 chat 与执行进度

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | `governed_analytics_chat_primary.py`/`Container` 选择一个 report-level coordinator；`test_flag_on_runs_the_governed_primary_without_legacy_fallback`。 | 已证实 |
| 2 | 标准链为一次 DAG→Evidence/Analysis→Delivery；ad hoc 为 typed no_execution；协调器和历史闭包测试分别覆盖。 | 已证实 |
| 3 | `test_report_view_is_promoted_only_after_snapshot_is_persisted` 验证 V4+HTML durable 后才 ready。 | 已证实 |
| 4 | 复用既有 `task_progress`，没有新增 SSE contract；`test_flag_on_streams_monotonic_progress_for_the_governed_primary`、前端 store 的 duplicate/old/foreign/terminal 过滤测试。 | 已证实 |
| 5 | 后端 inline summary 和前端 `renders every governed report KPI...` 覆盖三个 KPI 与 limitation。 | 已证实 |
| 6 | 0042 原子 actor/request→V4 ref；`test_cross_request_inline_requires_exact_typed_snapshot_association`、`reportExport.test.ts` 的 request-id recovery。 | 已证实 |
| 7 | `test_flag_off_preserves_the_legacy_business_path`。 | 已证实 |

**Task 状态：已完成。**

## Task 12 — Report Center 核心

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | `reports.py::_report_center_page` 和 schema 提供 pagination/family/granularity/mode/range/status/owner/archive/free-text/sort；`test_report_center_groups_v4_history_filters_and_archives`。 | 已证实 |
| 2 | `_report_group_key` 与 version DTO 返回 latest + immutable history；同一 API 测试核对。 | 已证实 |
| 3 | export artifact list/status/download 为持久 job；`test_v4_exports_recover_from_persisted_jobs_after_refresh` 和前端 polling/recovery 测试。 | 已证实 |
| 4 | `ExportsPage.vue`/`ReportPreviewDrawer.vue` 支持 preview、四格式、archive、limitations、data_as_of、history、legacy marker；对应三个前端测试。 | 已证实 |
| 5 | `ExportsPage.vue` 将创建动作带 exact historical ref 预填到 chat，不调用 legacy `/generate`；`shows governed metadata, history and archive while creation stays in chat`。 | 已证实 |
| 6 | `ReportArtifactScopeAuthorizer` 对 list/detail/preview/export/download/archive 逐次 current revalidate；`test_v4_scope_is_revalidated_for_list_detail_preview_export_and_archive`。legacy/V3 creator/admin compatibility 有独立测试。 | 已证实 |
| 7 | V4 frozen presentation 首次核对 exact closure，HTML durable；XLSX/CSV recovery 从 content-hashed presentation；projection/export/integrity 测试覆盖。 | 已证实 |

**Task 状态：已完成。**

## Task 13 — 真实数据核对与 Phase 1 定向门禁

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | `standard_sales_report_cases_v1.jsonl` + `test_standard_sales_report_gate.py` 覆盖 day/week/month/current-to-date/limited/conflict/auth/retry/rollback；ad hoc 由历史闭包测试补足。 | 已证实 |
| 2 | `scripts/reporting/verify_standard_sales_reports.py` 只读对比主/比较窗口并记录 source/profile/release；销售三周期均 `all_match=true`，record hash `d5d250...b0d0`。 | 已证实 |
| 3 | `governed-standard-sales-real-2025-12-01` 保存同一 V4 的 HTML/PDF/XLSX/CSV；manifest `e3b6be...be3`，全部主 KPI 一致；8 页 PDF 已做封面/核心页视觉检查。 | 已证实（销售） |
| 4 | `test_report_integrity_isolation.py`、`test_report_access_and_preview.py` 覆盖组织/actor/权限/各 surface；source/profile scope 由 execution/historical current∩frozen 测试覆盖。 | 已证实 |
| 5 | 计划执行记录的 combined focused gate 是 `115 passed`；完整 evaluation 是 `145 passed / 31 skipped`；本阶段未借定向门禁提前声称全仓通过。 | 已证实 |
| 6 | operating guide、capability ledger 与最终测试记录已记录 flags、前置、restart、rollback、legacy 与已知限制。 | 已证实；计划 Task 21 旧 execution record 曾滞后，最终测试记录为较新事实源 |
| 7 | 未执行目标用户 rollout；Owner 尚未给出该 rollout gate。 | 按计划停止 / Owner gate 待定 |

**Task 状态：销售技术门禁完成；目标用户 rollout 仍需 Owner。**

## Task 14 — 调度、就绪、run 与 delivery 合同

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | `definition_v1.py`/文档；`test_only_published_definition_is_schedulable`、exact profile/template version 测试。 | 已证实 |
| 2 | `schedule_v1.py` 冻结 org/owner/definition/timezone/local time/deadline/retry/revision/status/latest-only；contract tests 验证 due period。 | 已证实 |
| 3 | schedule/run/quality enum 由 Pydantic literal 固定并在 API DTO 直接返回。 | 已证实 |
| 4 | `delivery_record_v1.py` 将 generated/quality/delivery/open 分开；三个 delivery contract 测试覆盖 invalid combinations。 | 已证实 |
| 5 | `test_run_freezes_owner_recipients_settings_and_generated_snapshot`。 | 已证实 |
| 6 | `test_active_schedule_requires_preview_confirmation_for_exact_versions`。 | 已证实 |
| 7 | `test_recurrence_is_typed_instead_of_raw_cron`。 | 已证实 |

**Task 状态：已完成。**

## Task 15 — 调度能力与 durable control plane

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | schedule flag 默认 false、四处 mirror，同 standard dependency；`Container:1786-1902` 在 coordinator/API boundary 真实接线。 | 已证实 |
| 2 | `capabilities.py`、shared TS、identity TS 包含 `report.schedule.manage`/`report.template.manage`；`test_builtin_roles_map_only_to_registered_capabilities`。没有把新能力隐式加入现有角色，正式 role mapping 留给 Owner。 | 已证实 / Owner mapping 刻意未做 |
| 3 | 实际迁移线性使用 0039，0040 补 audit correlation，后续 0041/0042；当前唯一 head 0042。 | 已证实 |
| 4 | `sqlite_report_schedule_store.py` 与 0039 建 definition/revision/schedule/revision/run/delivery 唯一约束；migration/store tests。 | 已证实 |
| 5 | V1 只保存 internal actor IDs，不保存 email/Feishu binding；delivery contract 和表模型可核对。 | 已证实 |
| 6 | store compare-and-swap、nominal unique、lease；`test_schedule_compare_and_swap_allows_only_one_competing_revision`、`test_nominal_run_and_worker_lease_are_deduplicated`。 | 已证实 |
| 7 | management/delivery/retention/suspension 通过 durable audit store；`test_delivery_dedup_and_audit_actions`、retention audit 测试、permission-loss suspension 测试。 | 已证实 |

**Task 状态：实现和默认 DB 迁移完成；Owner role mapping 未批准且没有被代码擅自授予，服务/worker 未启动。**

## Task 16 — 同一运行时上的 schedule coordinator

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | `ReportScheduleCoordinator` 注入 clock，store lease + heartbeat；duplicate/running lease 测试。 | 已证实 |
| 2 | `scheduled_report_production.py` 的 current authorization resolver 使用真实 IdentityStore/effective capability/scope registry；`test_permission_loss_suspends_before_readiness_or_runtime`。 | 已证实 |
| 3 | `_suspend` 保存 typed run/schedule outcome 和 audit；permission loss 测试断言 readiness/runtime 未调用。 | 已证实 |
| 4 | `report_data_readiness.py` 是注册 port；ready/not-ready/failure/deadline 测试，不从 coordinator 读原始表。 | 已证实 |
| 5 | scheduled routing 生成 server-owned request identity 并调用共享 `GovernedStandardReportCoordinator`；`test_scheduled_runtime_adapter_calls_the_shared_report_coordinator`。 | 已证实 |
| 6 | `test_restart_recovers_waiting_run_and_duplicate_worker_observes_lease`、latest-only backfill 测试；5 分钟 smoke 跨 stop/restart 复用同一 persisted run。 | 已证实 |
| 7 | cancel/timeout/duplicate/partial failure/restart/flag-off 均有 coordinator/evaluation 用例；smoke 的 cancel/core evidence failure 均无 delivery/snapshot。 | 已证实 |

**Task 状态：已完成。长运行 smoke 使用真实 worker/coordinator/SQLite/migration，但 auth/routing/readiness/runtime/delivery 是显式 fixture，不冒充生产 E2E。**

## Task 17 — 站内投递、纠正版与 retention

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | `ReportInAppDeliveryService.deliver_generated` 只在 snapshot + canonical HTML durable 后按 recipient revision 建记录；`test_delivery_requires_exact_durable_canonical_html`。 | 已证实 |
| 2 | effect projector 只输出 name/period/data_as_of/status/limitations/internal link；`test_delivery_is_per_recipient_minimal_and_open_reauthorizes`。 | 已证实 |
| 3 | deliver/open 两次 current auth；denied recipient 单独 skipped/failed；一个基础设施失败不终止 batch 的测试。 | 已证实 |
| 4 | 通知文案在 Delivery effect projector；`test_correction_uses_original_recipients_and_deduplicates_revision` 保留历史并按 recipient+revision 去重。 | 已证实 |
| 5 | `test_organization_retention_archives_then_explicitly_audits_purge`、wrong-org/permission/early purge 和 audit-write rollback 测试。 | 已证实 |
| 6 | 当前实现只有 in-app actor/link，无外部 channel binding 或外发 adapter；没有外部投递 flag 被打开。该项是 Phase 4 的刻意 defer，并非缺失的 V1 投递测试。 | 已证实为安全缺省 |

**Task 状态：已完成。**

## Task 18 — Report Center 的计划与通知管理

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | `report_schedules.py` 暴露 list/create/preview/activate/pause/resume/edit/template-upgrade/recipient-revision/runs/retry-latest/archive；API immutable edit 测试。 | 已证实 |
| 2 | `test_schedule_api_requires_preview_and_persists_immutable_edits` 及 cross-template/cross-family preview rejection；响应携带 pinned template/scope。 | 已证实 |
| 3 | `ReportSchedulesPage.vue` 消费 server-projected schedule/run/quality/delivery/export 状态；`recovers server-projected...` 测试，没有前端拼跨对象状态。 | 已证实 |
| 4 | notification API/UI 支持 list/unread/secure open/opened timestamp；前端 `does not add a read acknowledgement workflow`。 | 已证实 |
| 5 | report export durable polling、schedule run history reload 与页面初始化 API 调用分别有前端/后端测试。 | 已证实 |
| 6 | API 每个 route 使用 `require_report_schedule_manage`；UI 无 capability 隐藏；`test_schedule_api_denies_actor_without_manage_capability`。 | 已证实 |

**Task 状态：已完成。**

## Task 19 — 周期报表门禁

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | `test_completed_periods_use_injected_clock_and_same_coordinator` 参数化 completed day/week/month。 | 已证实 |
| 2 | recurring gate 分别覆盖 not-ready→ready、deadline、restart、duplicate lease、latest-only、owner/grant loss、recipient revision、template retirement、flag rollback。 | 已证实 |
| 3 | `test_limited_snapshot_auto_delivers_but_core_failure_does_not`；smoke 的 core evidence failure delivery calls=0、无 snapshot。 | 已证实 |
| 4 | `test_correction_notifies_current_original_recipient_and_open_reauthorizes`。 | 已证实 |
| 5 | recurring focused gate 计入 combined `115 passed`；`run_report_schedule_worker_smoke.py` 真实跑 `300.016s`，总 `312.406s`，双 worker/restart 后同一 generated run revision 3，runtime fixture 仅调用一次。JSON hash `bc91a7...97a7`。 | 已证实 |
| 6 | 未扩大到 targeted users 之外；Owner 尚未批准 broadening。 | 按计划停止 / Owner gate 待定 |

**Task 状态：技术门禁完成；扩大用户范围仍需 Owner。**

## Task 20 — 同合同发布独立物流 family

LF 授权核对（纠正本审计此前的源混淆）：发布的 SourceBinding 中
`owner_confirmed=true`、`owner_decision_ref=DA-LF-2024-2025-2026-08-24`；来源为
`EXPUSER.LF_CESHI`，`source_shipment_id=EXPRESS_NUM`、吨数为 `TRANSPORT_TONNE`、
归期为 `LEAVE_OUT_DATE`、状态为 `STATE_NAME`。这些映射不同于旧 EP 提案，不能互换。
Profile hash `e6487bb980e568223602b5bf281f97621aa2728ec8b9b24f5272bcfdb50e4c67`、
Binding hash `9475db28fa2fdaf6a4a6ec8522d3c64955b24aa6e869a2fc3da65f075005481a` 和
DQ hash `238323bded0d9902800f24c2a5f03c17464efa31d50ae90dd27b2b1370c2ddfa`
与 P0 §1.1、实际 registry 及 `lf_runtime_closure.py` 一致。

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | 旧 EP 提案已与统一报表合同衔接；本批 LF 数据源的 mapping/状态/非 1900 日期/Profile/Binding/DQ refs 已由 P0 §1.1 的 `DA-LF-2024-2025-2026-08-24` 批准，`lf_runtime_closure.py` 引用完全一致。EP 未决事项不能覆盖或扩大 LF 批准。 | LF 验收语义已批准；流量放量待 Owner |
| 2 | `standard_logistics_report_plan_compiler.py`/template registry 注册 `logistics_standard_v1`，仅 shipment_count + delivery_quantity_total/tonne；无 sales join；compiler/catalog 测试验证。 | 实现已证实，正式启用待 Owner |
| 3 | shared `GovernedStandardReportCoordinator` 按 family 选择小型 compiler/Evidence wrapper，复用 period policy、schedule、V4、renderer、Report Center；`test_real_coordinator_completes_logistics_five_layer_chain_into_v4` 和 scheduled family 测试。 | 实现已证实，正式启用待 Owner |
| 4 | logistics flag 默认/本地/example 均 false，依赖 standard + analytics；`test_shared_coordinator_rejects_logistics_off_and_selects_logistics_on`。真实 Oracle day/week/month 主/比较窗口对账 hash `8112f6...64ea`。 | 安全边界已证实；Owner gate 待定 |
| 5 | isolation/failure/limited/schedule/delivery/export/rollback 有 compiler、Evidence、Analysis、coordinator、delivery 和 recurring gate 测试；修复后的 logistics Analysis + V4 projection 聚焦 `8 passed in 95.61s`。最终真实 LF 月报 30 节点/18.403s，8 表/30 行/60 单元格四格式比较通过；PDF 8 逻辑页=8 物理页，全部页面及核心/长趋势页视觉正常，manifest `3a0cbb52...5da5`，见物流 README。 | 本地真实四格式技术验收完成 |

**Task 状态：`LOCAL_ACCEPTANCE_GREEN / PENDING_OWNER_ROLLOUT`。已批准 LF 切片的本地真实技术验收完成；正式物流开关保持 false，启用和放量由 Owner 决定。**

## Task 21 — 最终集成与 cutover 门禁

| 步骤 | 具体证据 | 判定 |
|---:|---|---|
| 1 | 最后冻结版本 `4369 collected / 4361 passed / 8 skipped / 0 failed/errors`，`1917.89s`，JUnit `apps/api/.pt-f4-0909.xml`；已独立核对 XML 和全部 1104 源文件 hash 未变。前轮中止与基线只留在测试历史。 | 技术门禁通过 |
| 2 | `npm test`=`108 files / 551 tests passed`；production build 通过；lint=`0 errors / 9 warnings`。 | 已证实 |
| 3 | 最后冻结版本完整 `tests/evaluation`=`145 passed / 31 skipped in 89.70s`，JUnit `.pt-evaluation-final2fix-0909.xml`；combined sales/recurring/query-understanding/logistics focused gate=`115 passed`。skip 审计显示 31 项为旧 phase/SSE gate，不是本轮 reporting 必验项。 | 已证实 |
| 4 | 销售、物流真实 day/week/month 对账均一致；最后 renderer 2.4.1 的两类月报四格式、完整表闭包、页数及逐页视觉均通过。最终 hashes/命令见两个 family README。 | 已证实 |
| 5 | `2026-09-09-governed-reporting-test-run.md` 记录最终全量结果/skip；本文件记录 flags、head、已完成的 0037→0042 迁移、restart、rollback。 | 已证实 |
| 6 | Owner 尚未决定 final merge/cutover；真实账号的能力映射、目标用户放量及服务重启未执行。 | **Owner gate 待定** |

**Task 状态：`TECHNICAL_GATE_GREEN / PENDING_OWNER_ROLLOUT`。** 最后后端全量、真实四格式/视觉、evaluation 和静态门禁均通过；前端全量/build/lint 已通过且之后未修改前端。当前计划范围内可自主完成的实现和技术验证均完成。正式角色映射、用户放量、服务重启及 merge/cutover 按用户指示暂不执行。

## Skip 与证据边界

- 最终后端 8 个 skip：2 个 Windows symlink 权限、3 个 P11 placeholder、1 个 slow nightly
  120-month capacity、1 个缺 `pdfplumber`、1 个 RapidOCR 表头证据不足。它们不是本计划 day/week/month
  V4 必验项。120-month 功能边界已有未跳过测试覆盖：120 months/720 Decimal facts、rectangular output、
  pipeline closure 和 >120 months refusal；被跳过的是可选 nightly size/budget gate。
- evaluation 的 31 个 skip 全部来自旧 phase-gated `test_regression_v2.py`（P2/P3/P4/SSE04），标准销售、
  recurring、Query Understanding reporting 和物流聚焦 gate 本身没有 skip。
- 真实销售四格式脚本使用生产 `OracleSqlExecutor`、现有 PlanExecutor/Evidence/Analysis/Delivery/V4/renderers，
  未使用 fake production adapter；但 auth/request 是受控验收输入，SQLite 是临时库，因此它不单独证明完整
  HTTP/current-identity E2E。
- Task 19 smoke 使用真实 worker/coordinator/store/migration，其他 ports 是显式 fixture；它证明租约、恢复和
  durable state，不证明真实账号、生产 Oracle 或外部流量。

## 最终可执行清单

1. 最终后端全量和所有本地技术门禁已完成并归档；保留修正前基线及中止轮次的真实记录。
2. 默认 SQLite 的备份、演练、0037→0042 实际升级和 schema guard 已完成；在 Owner 放量门禁后重启
   API，并做启动/健康 smoke。此前不要启动 worker 或改变真实账号权限。
3. 本批 LF 物流语义与精确 refs 已有批准，隔离本地真实 HTML/PDF/XLSX/CSV 验收已完成。
   根 `.env` 的物流开关继续保持关闭；正式服务启用仍等待 Owner 放量决定，禁止混入 EP 来源。
4. 由 Owner 明确决定目标用户 rollout、周期计划 broadening、最终 merge/cutover。任何一个 gate 未通过时，
   保持对应 flag off 或回滚到文档规定的兼容路径。
