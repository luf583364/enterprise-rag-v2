# ADR：销售对话与报表交付规则接入现有五层主链

日期：2026-10-19。状态：**ACCEPTED，负责人已明确回复“同意按该 ADR 实施”**。Q1–Q19产品规则及本 ADR 的跨层增量均已审查；按下述边界实施并优先复用。

依据：[需求收口](../plans/2026-10-19-sales-conversation-report-rules.md)、[五层 ADR](2026-07-26-five-layer-runtime-delivery-boundary-v1.md)、[现有受管报表](2026-09-08-unified-governed-reporting-v1.md)、[数据服务](2026-10-19-enterprise-data-service-boundary-v1.md)。

## 1. 已有机制与确证缺口

- `DeliverableSpec.response_mode` 已有 `answer_only / inline_analysis / report_only / analysis_and_report`；QueryEnvelope已有answer/analysis/report；不得增加第二组同义模式。
- `delivery.report_request`、ReportRequestPlanV1、标准报告编译器、PlanExecutor、Evidence/Analysis验证、V4快照、渲染器、历史分析转报告与受权by-request恢复均已有。
- 当前标准报告仅自然日／周／月；结构化LF入口另限2024–2025完整月，不能混为同一限制。
- 当前聊天等待标准报告完整生成后才返回AnswerView；当前dialogue store未接入已有报告恢复，刷新不能据此宣称已支持。
- 当前report断线续跑是进程内task；单纯断开fetch未表达真实任务主动取消；现有by-request只返回已生成制品。
- 比较期越界会整份拒绝；固定三核心KPI与新的两主指标／辅助指标及局部失败语义尚未对齐。
- 金额币种、产品明细金额／分摊、客户查询接线尚待真实依据；配置版本不是跨Oracle连接的同一读取时点。

## 2. 批次边界

合同内修复可先实施：报告显式／否定／用途表达、现有response_mode贯通、既有已生成报告恢复、正式模板暖白雾蓝与在线先摘要版式。无需新增业务字段、DTO、能力开关或权限体系。

以下增量经本ADR审查后再接入运行时：滚动长周期请求与执行窗口、核心与辅助requirement的可交付规则、核验摘要先行与真实报告任务状态／取消／恢复。不能用修改旧Literal、删除校验或未声明callback实现。

## 3. Query Routing → Execution：版本化期间选择

优先复用既有构建器／resolver／profile注册位置；在同一合同模块发布additive V2，不改变V1历史载荷及hash。

`ReportingPeriodRequestV2` 的最小语义字段：

```text
schema_version = reporting-period-request.v2
period_type = day | week | month | quarter | half_year | year | custom
period_mode = completed | current_to_date | rolling | exact
period_start: date
period_end_exclusive: date
granularity = day | month
comparison = previous_equivalent | year_over_year | none
cutoff_at: timezone-aware datetime | null
```

服务端权威请求时间／公司时区解释相对时间：排除今天；滚动月回推日历月并处理月末；明确截至现在时冻结请求时间。源数据截止不能代替用户统计期间。比较窗口与趋势仍由Execution按已发布profile编译，不写入第二份RoutePlan。

对应 `StandardReportRequestV2 / ReportRequestPlanV2` 继续绑定精确QueryEnvelope、RoutePlan及唯一报告Goal；历史转报告沿原精确分析引用授权，不放宽ScopeGrant。版本分派仅接收声明的V1或V2，未知字段／版本拒绝。

Execution窗口使用显式V2绑定新sidecar，同时保留V1消费者。主期、比较期、趋势的时间角色与query fingerprint必须保留，日粒度只从真实日数据查询，不把月度alias伪装日数据。预算不足返回有界不可用／部分结果，不截取后称完整。

## 4. Execution → Evidence → Analysis：复用核验与局部结果

复用ToolResultEnvelope、GovernedEvidenceBundle、requirement覆盖、冲突状态、Bounded Delta、AnalysisOutput与VerifiedSnapshot；不建第二套取证或分析链。

新profile以版本／hash明确：订单销售额与订单数为默认主指标，实际应付是辅助项；用户明确要求的客户／产品成为其任务requirement。旧profile及旧快照的三个核心条件保持原样。

- 主期可核验而比较期不可用：比较单元格missing，保留主期并声明不能计算增长。
- 用户明确要求维度而缺失：目标partial，不伪装总体分析已完成该目标。
- 冲突、币种／粒度不明：受影响值不得形成经营结论；独立可验证结果仅在既有合同允许时交付。
- 授权、身份、scope、证据hash／引用闭包失败仍fail closed，不转成局部成功或补证。
- 任何金额／客户／产品字段绑定须使用真实批准定义；没有依据时能力明确不可用。

如现有Evidence／Analysis DTO不足以表达某个局部状态，先给出精确合同差异再审查，不静默放宽既有验证器。统一结果需保留取数一致性的真实证明；只有profile版本时不宣称数据库快照一致。

## 5. Analysis → Delivery：渐进交付

只在不可变AnalysisOutput、VerifiedSnapshot、CitationCatalog和当前权限全部核验后，形成可交付摘要。复用已有Delivery view类型与response_mode；正式报告冻结、HTML／PDF生成与传输不重新分析。

同一报告任务分开保留分析可交付状态与制品状态：

1. 核验分析完成：允许已有AnswerView形式的摘要进入当前会话。
2. 继续原Delivery冻结和渲染：状态为报告生成中；无ready制品不显示可下载链接。
3. 文件生成失败：保留原核验摘要，只把制品标失败；重试在权限和引用仍有效时复用原分析。
4. 仅报表模式：不输出分析正文，仍有真实状态与最终受控入口。

新增相邻交接必须版本化，并通过已有orchestrator调度，禁止从Analysis或Delivery隐藏回调Execution。若必须新增SSE事件／字段，同一变更同步events.py、shared-types、web events.ts、sseParser与回归；不能只发送新字典绕过合同。

## 6. 报告任务状态、取消与恢复

优先使用已有报告／执行状态及存储扩展点，先验证是否能承载按request_id的状态；不足时只增加必要的版本化运行状态记录及Alembic迁移，不引入消息中间件或另一调度器。

对当前用户的安全投影至少包含：request_id、既有生成状态、可用摘要view、已生成报告引用、公开原因码。身份、ScopeGrant、分析引用和原始错误仅服务端持有。只读状态入口与主动取消入口分别鉴权；客户端不能提交actor、scope或内部artifact hash扩大权限。

- 页面刷新／切页／短断线：继续同一已接受任务，当前dialogue store恢复真实状态。
- 主动停止：通知原ExecutionCancellation并停止未完成Delivery步骤；不能只断传输，也不强称同步外部调用可立即杀死。
- 重试：绑定原结果与幂等键，不重复制品或扩权；原分析不能安全复用时说明需重新查询。
- 进程重启恢复所有running任务不在本次承诺中；若未来需要，另冻结持久任务恢复策略。

## 7. Delivery外观与历史兼容

按已展示的推荐A经营简报与用户明确要求的暖白＋雾蓝集成；保留气泡，不修改全站主题。正式模板只消费既有RenderModel，不复制合成样例数据。在线先摘要、指标和趋势，正式导出保留简化封面；图表、表格、限制与引用同源。

模板及renderer/cache身份按现有版本机制更新，历史快照／已落盘制品不改写；与共享模板共用文件的报告族同步版本以免旧制品被静默复用。样式变更不新增运行能力开关。

## 8. 开关、检查与回退

新跨层运行能力使用一个真实边界 `FF_V2_SALES_REPORT_INTERACTION_V1`（typed默认false）。依赖原受管标准报表、统一执行、证据分析核验、来源规则授权和服务端会话；启用前完整同步根.env中文说明、本地／示例YAML、.env.example=false及配置测试。关闭后维持既有V1请求／报告路径，已持久结果仍按当前权限读取。该开关不绕过任何控制面。

必须覆盖：普通分析／显式报告／用途表达／仅报表、多轮转换、滚动／自然期与月末、主期有效比较缺失、金额冲突与来源不明、维度缺失、核验摘要后文件失败、仅报告不发正文、取消与断线区别、刷新和身份变化、幂等、撤权、旧版兼容、default-off／enabled／rollback及审计。

后端pytest、前端vitest、受影响evaluation和必要PC浏览器门禁通过后，真实身份／来源／期间／版本对账另验。业务字段缺失不以mock通过冒充完成。不在本ADR中批准删除旧路径、提交合并、部署切流或扩大admin来源／查询范围。

## 9. 审查结论及实现约束

负责人已明确批准本 ADR。业务币种／客户／产品映射仍另以真实定义确认，不由本 ADR 推定。

- 实际复用 `report_jobs` 的 JSON 扩展位置保存 `report-interaction-task.v1`，未新增数据库表或迁移。只保存身份绑定、状态与尝试次数；摘要和原始数据不落入任务载荷。
- 渐进摘要使用 `report-delivery-progress.v1` 交接；HTTP 请求显式协商 `report_delivery_progress_version`，且必须同时协商原 execution progress。旧客户端不接收未知事件。
- 原已接受进程内任务继续使用同一个取消 token。任务状态最多读取最近 8 条，前端恢复最多轮询 120 次；超界提示报告中心，不能无限轮询。
- 已核验待渲染快照按原授权有效期在进程内最多保留 8 份。渲染超时 45 秒，总尝试次数最多 3 次（含第一次）；重试重新授权后仅执行 Delivery 渲染和原快照存储，不调用 SQL 或 Analysis。
- 明确“截至目前”的截止点必须与 QueryEnvelope.received_at 相等；JSON 读回保留 datetime 与 IANA 时区语义，不把午夜时间静默改成 date。
- 比较期可比进度不足标记 `REPORT_COMPARISON_PROGRESS_UNAVAILABLE`；明确不比较标记 `REPORT_COMPARISON_NOT_REQUESTED`，两者不能混为缺数据。
- V2 新 profile 只要求真实主期指标，辅助应付与比较可在已声明失败规则内缺失；权限、取消、策略、证据和未知错误仍失败关闭。币种未知时不生成金额增长结论，并保留读取时点一致性未证实的限制。
- 此增量挂在唯一 report Goal。普通 inline 仍走现有分析入口及其受管期间限制，不能通过伪造 report Goal 获得新期间能力；将普通分析入口泛化到相同滚动窗口尚未在本批实现。

合同、端点和回退细节见 [sales_report_interaction_v1.md](../api/sales_report_interaction_v1.md)；实际检查结果写入原[需求记录](../plans/2026-10-19-sales-conversation-report-rules.md)，不以 mock 代替真实业务验收。
