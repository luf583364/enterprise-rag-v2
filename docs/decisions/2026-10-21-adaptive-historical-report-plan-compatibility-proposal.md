# Batch6：自适应历史分析转报告的最小 Plan 兼容提案

- 日期：2026-10-21
- 状态：负责人于 2026-10-21 明确选择“暂缓报告兼容，保留当前拒绝”；本提案不实施
- 所属：Dynamic Analysis Agent V1 现有 Batch6，不另设 Batch
- 前置：Batch5 的来源、Evidence、Analysis 与下游有限版本兼容门禁完成
- 需求：用户已确认的“同一份已验证分析可用于简短聊天与正式报告”，保留原聊天展示

负责人决定优先于下述拟议内容：保留现有 direct 转报告拒绝，继续其他已授权批次。
下文仅保留复现、设计和未来审阅依据，未获本轮实施许可；不能将该功能标记完成。

## 1. 实际问题与完成标准

用户先询问销售总额，获得简短回答，随后要求“把这个分析生成报告”。当前历史分析已经保留完整
Output、Snapshot、DataView、Findings 和 Citation，但简短聊天 Plan 没有选择 findings，报告直接
沿用这个 Plan，因而不能生成合法的非空报告叙事。

完成标准：无需重新查询、重新分析或模型补写事实，从同一份已授权历史分析确定性生成报告专用
Plan；生成、持久化后读取、预览、导出、版本恢复均可用；当前权限撤销仍能阻止访问；原聊天
Plan、AnswerView、数值、来源与限制不变。

本提案只扩展既有 Delivery 展示选择及历史报告 Plan 的精确闭包校验，不修改指标口径、Evidence、
计算内核、原 ScopeGrant、SSE 或前端合同。不能通过放宽报告非空限制或提高预算来换取通过。

## 2. 已核对的源码与真实红例

以下源码行号是 2026-10-21 核对时的位置，实施时以类、方法为准。

| 位置 | 真实行为及影响 |
|---|---|
| `apps/api/app/application/governed_sales_delivery.py:327` `_project_sections()`，约 `340/366/383` | `requested_output_shapes=("answer",)` 产生 concise chat；summary 不绑定 calculation finding 的 claim ID，`key_findings` 仅在 composed chat 且非 concise 时选入 |
| `apps/api/app/application/report_snapshot_v4_projection.py:343` `_narratives()` | Output 有 findings 时，只消费 Plan sections 显式选择的 claim IDs；不能改成任取 Inventory 全部 claims |
| `apps/api/app/domain/reporting/snapshot_v4.py:213` `ReportPresentationSnapshotV4` | narratives 与 citation_ids 均至少一项；当前空叙事准确拒绝 |
| `apps/api/app/application/governed_ad_hoc_report_coordinator.py:90` `generate()`，约 `117/138/189/202` | 直接取 `artifact.delivery_plan`，用于 presentation、报告 refs 和首次 render build，没有独立报告 Plan |
| `apps/api/app/application/current_historical_analysis_scope.py:197` `HistoricalAnalysisReportArtifactScopeRevalidator.is_currently_authorized()`，约 `239` | 当前读取权限闭包要求 `snapshot.delivery_plan_refs[index]` 精确等于历史 artifact 中的旧 Plan ref；新报告 Plan 若只改生成入口，保存后仍会被此处拒绝 |

已有复现：`apps/api/app/tests/test_adaptive_report_plan.py::test_direct_adaptive_analysis_can_become_a_report_without_new_analysis`。
它使用 `_report(output_shapes=("answer",))`，底层为合法的合成多来源分析、真实 Analysis/Delivery
投影和既有 ReportSnapshotV4 合同；并非真实业务数据或真实模型验收。

证据：`logs/dynamic-analysis-b5/adaptive-report-baseline-red.xml`，**1 项测试、1 failure、0 error、
0 skip，15.511 秒**。异常为 `ReportPresentationSnapshotV4` 的 narratives、citation_ids 空集合
违反最小长度。该测试目前只复现投影失败，尚不能代表完整历史报告存取链路已完成。

新 Plan 在当前读取权限复验处不匹配，是上述精确源码比较得到的静态结论；本提案没有声称已为
尚未实现的新分支取得运行红、绿成绩。实施时必须增加真实 coordinator 与保存后权限入口的用例。

## 3. 为什么无需新增 Plan 存储

V4 已把最终展示内容冻结在 `presentation_snapshot` 并与 canonical HTML 一起持久化。

- `application/report_service.py:324` `save_snapshot_v4()` 调用
  `ReportVersionService.persist_generated()`；后者在 `application/report_version_service.py:81`
  重验并冻结整个 V4，保留 presentation 和 refs，不从历史 artifact 解析 Plan。
- `infrastructure/persistence/sqlite_report_store.py:345` `save_snapshot_v4()` 原子保存完整
  `snapshot_payload_json`、canonical HTML、内容 hash 与渲染身份；`:944` `_to_v4_snapshot()`
  重验 payload、hash 与 HTML。
- `application/report_snapshot_v4_projection.py:94` `build()` 仅首次闭包验证时需要对应
  Output/Catalog/Plan；`:121` `restore()` 只从已验证的冻结 V4 恢复内容。
- `application/report_render_service.py:52` `preview()` 在未提供 upstream artifacts 的 V4
  分支调用 `restore_v4()`；`:112` 后者调用上述冻结恢复。
- `application/report_snapshot_v4_export.py:65` `render_frozen()` 同样只使用冻结恢复。
- **真实 API 路径**：`api/reports.py:1062` `preview_report_html()` 在约 `1082` 使用
  `restore_v4()`；`:1513` `_queue_v4_export()` 在约 `1525` 使用冻结恢复；`:1580`
  `_run_v4_export()` 在约 `1593` 从持久化版本恢复。HTML/PDF 消费持久化 canonical HTML，
  XLSX/CSV 消费冻结 render model，不回取聊天 Plan。
- 上述 API 在 `api/reports.py:1390` `_load_authorized_report()` 中先经过
  `ReportArtifactScopeAuthorizer.require_current_scope()`。容器直接装配历史报告 revalidator，
  或由 `scheduled_report_production.py` 的 `CurrentReportArtifactScopeRevalidator` 将 ad_hoc
  转交该 revalidator；因此 §2 的旧 Plan 精确比较确实是用户访问路径上的阻断。

结论：展示恢复无需单独持久化新 Plan；**权限闭包仍需验证新 Plan 的精确身份**。应从原已授权
历史 artifact 和冻结报告中的确定输入重建同一个派生 Plan，不能删除 Plan ref 比较，也不能把
“报告能冻结恢复”误写成“当前访问已经获准”。

## 4. 请求批准的最小实施范围

仅修改以下三个既有生产文件，并在现有新测试 `test_adaptive_report_plan.py` 中补齐验证；不新增
DTO、字段、数据库表、Plan 存储、依赖、功能开关、协调器或第二套报表系统。

### 4.1 现有 Delivery 的确定性报告 Plan

文件：`apps/api/app/application/governed_sales_delivery.py`。

1. 在原 `_project_sections()` 中对 `report_preview` 显式选择已有 verified finding IDs。
   concise chat 与 overview chat 条件保持不变，不修改原 Directive 的 output shapes。
2. 报告布局复用原 metric-grid 分组与验证后的 DataView；汇总 metric-set 已由指标区消费，
   不再每个汇总值重复生成表格或图表；基础月度表、趋势、限制、依据保留。只做展示去重，
   不重新计算，也不在报告投影中生成新的分析语言。
3. 在同一文件提供一个纯报告 Plan 工厂，复用 `DeliveryContentInventoryV2.from_sources()`、
   原投影与 `DeliveryPlanV2.create()`，不复制整个 coordinator。该工厂对 Output、Catalog、
   原 Plan 深度重验，核对原 Plan 的 Output ref/hash、request lineage 与完整 Inventory。
4. 仅创建既有 `DeliveryRequestV1` 的 `report_preview/view_model/detailed` 请求，使用其正常
   默认 **50 rows、16 blocks**。超预算明确拒绝，不能动态增额；原 Table 行数限制及降级语义保留。
5. 工厂不读取时钟、数据库、模型或全局状态。所有身份输入可从原 artifact 和冻结报告恢复：
   原 Output/Catalog/source Plan、冻结报告 request ref、`frozen_at` 与 effective locale/timezone。
   locale/timezone 必须与原 Plan 一致；新 Plan.created_at 是当前报告的真实冻结时间，不能倒填。
   Plan ID/hash 使用稳定的报告投影身份，保证相同输入重建相同 ref；不得引入随机或未冻结的输入。
6. 新 Plan 仍引用原 Output、Snapshot、Evidence、Calculation、DataView、Finding 与 Citation IDs。
   不改旧 artifact，不用 `model_construct` 绕过深验，不接受任意组件、未知形状或外来 refs。

即时 `DeliveryPlanRequestV2` 在 `domain/agent_run/delivery_v2.py` 的 validator 中要求原 Output
ScopeGrant 在 requested_at 有效；`GovernedSalesDeliveryCoordinator.deliver()` 又会立即冻结
ReportSnapshotV2 并要求原 grant 有效。**这些即时合同及拒绝必须原样保留。** 历史报告的纯展示
重投影不调用它们、不替换原 grant、不伪造时间；当前历史授权仍只由原报告路径作出。

### 4.2 历史转报告入口复用同一结果

文件：`apps/api/app/application/governed_ad_hoc_report_coordinator.py`，`generate()`。

原当前 V2 grant 有效期、owner/exact-ref 读取、query-rule 复验、`compile_ad_hoc_report_no_execution()`、
locale/timezone 检查全部保留；通过这些现有门禁后，使用 §4.1 工厂创建报告 Plan。

`build_report_presentation_v4()`、`ReportSnapshotV4.freeze(delivery_plan_refs=...)` 和首次
`ReportSnapshotV4RenderModelBuilder.build(delivery_plans=...)` 统一使用该报告 Plan。
报告 request 与 creator provenance 继续绑定当前请求、当前授权；事实仍引用原分析结果。

`artifact.delivery_plan`、历史存储记录、原聊天 Plan 和 `_answer_view()` 继续使用原聊天结果。
不重查业务数据、不重新运行 Analysis、不重写原 Findings；保存前和交付前的当前规则复验保留。

### 4.3 当前报告访问的有限派生 Plan 闭包

文件：`apps/api/app/application/current_historical_analysis_scope.py`，
`HistoricalAnalysisReportArtifactScopeRevalidator.is_currently_authorized()`。

原 `HistoricalAnalysisAccessService.require_exact()` 及其当前 identity/capability、部门、来源、
实体、row/field scope 和 query-rule 检查保持。原 Output/Snapshot/Catalog/runtime/profile/binding
精确比较也保持。只对 Plan 的对应关系新增以下封闭分支：

| 报告中的 Plan ref | 判定 |
|---|---|
| 精确等于原历史 artifact.delivery_plan ref | 原分支不变；旧报告不用重签、不重新 hash |
| 不等于旧 Plan ref，且报告属于 ad_hoc | 用**同一个** §4.1 纯工厂，以原 artifact + 报告冻结 request/frozen_at/effective settings 重建；必须精确匹配新 Plan ref，并以该 Plan 验证冻结 presentation 的完整闭包 |
| 未知 Plan、任意合法但不对应的 Plan、重建失败或 presentation 不匹配 | 拒绝；不得按 actor、相同金额或相同 Output ref 单独放行 |

新分支须重验冻结报告；可复用原 `ReportSnapshotV4RenderModelBuilder.build()` 的 exact
Output/Catalog/Plan/presentation 检查，不另写第二套业务数值判断。异常按原 fail-closed 语义拒绝。
重建使用 `snapshot.frozen_at`，而非访问时的当前时间；每次访问的当前权限照常独立复验。

这个兼容只证明“此报告 Plan 确定地展示同一份已授权历史结果”，不使原过期 grant 重新有效，
不扩大当前用户的数据范围，也不把 frozen refs 当作当前授权凭据。

## 5. 最小正反验收（待实施）

以下均为需要新增或复验的检查，不是已取得的测试成绩；合成 fixture 不代表真实模型、生产数据或
真实账号验收。保留现有红例，不改冻结评测、旧业务断言或阈值。

| # | 输入与验证路径 | 必须观察到的结果 |
|---|---|---|
| 1 | answer-only 的合法 adaptive Output → 真实历史存储 → `GovernedAdHocReportCoordinator.generate()` → 报告存储 | 至少一条有真实原 Claim/Citation 绑定的叙事；新 Plan 为 report_preview；同一 Output/Snapshot/Catalog refs；原聊天 Plan/hash/Answer 不变；为查询、Analysis 入口设置调用即失败的替身，证明没有重查重算 |
| 2 | 原分析 grant 已过期，当前历史报告 grant 有效且权限复验通过 | 真实历史报告生成和保存后访问成功；新 Plan 时间是当前报告 frozen_at；原 grant 原样保留；原即时 `DeliveryPlanRequestV2` / coordinator 的过期拒绝仍通过 |
| 3 | 保存后重新从持久化 V4 读取，走真实 `ReportArtifactScopeAuthorizer` / 历史 revalidator | 新 Plan 在同一工厂重建后精确匹配；冻结 presentation 闭包相等；原旧 Plan-ref 报告仍通过原分支，不需迁移 |
| 4 | 当前 grant 过期、缺失授权 Output ref、owner 不符、来源/规则撤销；保存前或交付前撤权 | 各自沿原门禁拒绝；保存前撤销不存报告；保存后撤销不交付/不允许再访问；不得仅凭旧 artifact 或派生 ref 放行 |
| 5 | 交换两个各自合法的 Catalog/Output/source Plan；`model_copy` 改 hash、Inventory 或 request；改冻结报告的新 Plan ref/时间/locale/timezone | 深验或对应关系拒绝；同值的其他来源也不能混用；不能取原 Plan fallback 掩盖新 ref 失败 |
| 6 | 将冻结 narrative/KPI/table 值或 Citation 改后重新构造合法 hash；或用另一个合法派生 Plan ref | 重建与 presentation 闭包比对仍拒绝；不能仅通过 Snapshot 自身 hash 就授权 |
| 7 | 全年 adaptive 汇总的报告布局；正常默认预算以及明确较小的测试预算 | 默认 50 rows/16 blocks 内完成展示，不把汇总 DataView 重复铺成数十区块；小预算仍明确拒绝/沿原行数降级，不改变预算或计算结果；direct/overview 原聊天布局回归保持 |
| 8 | 持久化版本恢复、`ReportRenderService.preview()`、真实 API 预览/导出 job 的冻结路径及 `render_frozen()` | 不需要另存/回取新 Plan；HTML/XLSX/CSV 内容与冻结数值/叙事/来源/限制一致；PDF 可用已有 PDF port 替身验证输入一致，不能计为真实 PDF 环境验收；跨 request 的原版本/幂等测试保持 |

定向回归复用 `test_historical_analysis_artifacts.py`、`test_ad_hoc_query_rule_access.py`、
`test_governed_sales_delivery.py`、`test_report_snapshot_v4_projection.py`、
`test_report_version_service.py` 和已有报告访问/预览/导出模块。测试用短 TEMP/TMP/独立 basetemp，
跟到进程终态；不访问真实模型、业务库或账号。不因本提案运行整库性能评测。

## 6. 安全回退与交付限制

修改前逐文件备份当前字节，保留其他窗口全部改动。回退只撤回本提案的精确三文件 diff 与对应
新测试改动；不整库 restore/reset、不删除历史 artifact/冻结报告、不改原 grant、不重建索引。

没有新增开关；沿用既有报告入口与权限门禁。若需紧急停止新派生报告路径，可回退 coordinator
对纯工厂的调用，恢复原聊天 Plan 的报告行为；direct 转报告会恢复当前明确拒绝，不伪造成功。
**已有新派生 Plan 报告仍应保留 §4.3 的只读兼容校验**，否则回退旧精确比较会使其当前访问失败；
完整撤回该读兼容前必须由负责人决定这些报告的可见性，不能悄删数据或放宽权限。

派生 Plan 的确定性重建是该有限兼容的长期约束：后续改报告选择算法时，要保留本次生成规则的
兼容或另行批准迁移，不能让旧报告因布局代码变化而失去精确闭包。当前不为此预建版本框架。

本提案不授权生产发布、重载服务、扩大数据外发、修改模型用途或任何索引操作。技术门禁通过后
仍须准确区分本地合成验证与真实业务验收。

## 7. 本次一次确认的精确内容

请求批准在**现有 Batch6** 内实施 §4 的三处有限兼容：允许同一已授权历史分析确定性派生一个
报告展示 Plan，并在当前报告访问时通过同一工厂、精确 Plan ref 与冻结 presentation 闭包重验。
旧精确 Plan-ref 分支不变；当前权限、owner、rule、预算、no_execution 和原即时 grant 拒绝不变。

原因：这改变了历史报告与 Plan ref 的已批准对应关系，属于需要明确审查的合同兼容扩展。
负责人确认前仅保留本提案、源码证据和已有 direct 红例，不实施生产修补，不把静态判断当成
新分支已通过的运行证据。
