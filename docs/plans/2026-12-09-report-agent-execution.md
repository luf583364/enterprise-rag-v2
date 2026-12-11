# 报表 Agent 实施与验收计划

目标：普通聊天入口能对同一份授权数据分别完成标准月报、专题简报和有界调查。成功以用户收到的答案及其数值、引用、权限、版本为准。技术栈沿用 FastAPI/Pydantic、现有 Supervisor 和 Vue/TypeScript；Quarto 与 ReportBro 是拟接入的交付工具。负责人确认的产品语义见[本批技术提案](../decisions/2026-12-09-report-agent-work-modes.md)。

## 现状与第一批证据

- 聊天入口为 `apps/api/app/application/conversation/chat_service.py`。现有 `GoalRoutingService` 调用 `ReportRequestResolver`；`governed_analytics_chat_primary.py` 将标准请求与绑定历史分析的请求分别交给现有协调器。历史输出需验证引用、hash、授权，不能把它等同于“按新问题再查一次”。
- 执行与输出已有 `standard_sales_report_plan_compiler.py`、`governed_standard_report_coordinator.py`、V4 冻结报告及进度/重试恢复。源代码有实现，是否在目标环境生效另验。三份 HTML 样稿只是交互参考。
- 已执行隔离入口探针：在固定请求时间 2026-07-20，V1/V2 均把“给我7月销售月报”解析为 6 月；“2025年6月销售月报，重点看华东”两条路径均返回只含标准期间的计划；换成“华东区域销售报告”则被现有分类器标为不支持。不能向用户宣称已支持专题筛选。
- 原因调查有明确合同缺口：`rewriter.py` 对 causal_explanation 要求空 Goal，`test_goal_routing_service.py` 有拒绝该请求的既有用例。新增调查先审技术合同，保留旧路径的拒绝，不能删除门禁让模型自行查数。

## 实施顺序

| 批次 | 执行动作与主要文件 | 完成证据与回退 |
| --- | --- | --- |
| 0 · 入口基线与期间 | 在 `app/tests/test_sales_report_interaction_v1.py` 留下修前失败；修复 `domain/reporting/request_plan_v2.py` 与 `application/reporting/report_request_resolver.py` 的月份回退，共用 `domain/analytics/time_model.py`。复核无期间、完整年月、滚动期间和旧版。后续验收统一用明确年份，或先完成澄清 | 保存失败与通过记录；既有入口、预算、格式原样工作。可独立回退本批解析变更 |
| 1 · 意图与委派合同 | 审查本批 ADR；以 `docs/api/report_request_plan_v1.md`、`domain/reporting/request_plan_v1.py`、`request_plan_v2.py`、`application/query_routing/goal_routing_service.py` 为起点，补齐新版本/codec、Goal 注册、主 Agent 与工具预算，保留旧载荷。逐项核对旧固定月报、历史引用、附件与多 Goal 入口 | 三种明确输入生成不同计划；否定生成文件、只要报表、标准报表加调查、未知地区、只改读者均有合同测试。关闭能力和未知版本返回明确兼容结果 |
| 2 · 标准报表 | 在现有标准编译、Evidence、Analysis、V4 快照链验证三项核心指标及覆盖；把数据质量和经营异常分开。明确正式/初步/不可核算、核心与可选指标、唯一可选核查建议 | 开始、部分、全覆盖、零值、币种/口径冲突、原因不明分别验收。核心数字齐而原因未明可正式出报；单纯月报不启动调查 |
| 3 · 专题简报 | 在受管 Execution 编译器和既有数据规则绑定中解析授权维度，分别编译重点与基准；Evidence 验证维度覆盖与口径；Analysis 按用户问题和读者选择规模、比较、净增量、抵消、趋势，避免净增近零时夸大比例。附件与正式数据冲突时显式展示差异 | 同一集团总额与标准报表相符；华东行等于授权明细汇总。只允许华东的角色无法借贡献率反推公司数据；未识别维度不能静默丢弃 |
| 4 · 有界调查 | 复用 Supervisor 的补证入口（核对 `application/analysis/goal_supplement_handoff.py`、`application/orchestration/supervisor_task_plan.py`、`application/execution/plan_executor.py`）。先验证比较方向，再以新增信息的判别能力选择下一步，记录证据、缺口、剩余预算、终止原因；保护取消与重试幂等 | 涵盖同比与环比相反、已可解释、只定位贡献、证据循环、预算耗尽、授权撤销、主动取消。调查可以只交付回答；不能按用户提问预设原因 |
| 5 · 渲染与对话体验 | 在现有 `application/delivery/` 和 `infrastructure/reporting/` 编制受控快照适配，对接核准版本 Quarto 和 ReportBro，仅在能力可用时声明对应格式。修改受影响的聊天制品预览；有 DTO/SSE 变化时同步 shared-types、前端 parser、恢复逻辑与旧客户端 | 自然语言→计划→取证→答案→打开 HTML；离线中文字体、长表、文本替代、窄屏、失败重试与历史记录。模板故障可复用快照重新渲染，关闭新渲染器恢复现有受控交付 |
| 6 · 来源与版本 | 优先接能解释真实缺口的授权内部来源；外部/第三方先登记许可、成本、可发字段、地区/产品/币种/发布日期。复用 `network_source_service.py`、`report_version_service.py` 与历史制品授权检查。引入新数据时创建关联修订 | 同源冲突、不可比、发布日期晚于旧报告、预算超限、历史权限变化分别验证。原报告保持原证据，新版标出证据和判断变化。具体外部供应商另行批准 |
| 7 · 验收与发布 | 更新 `docs/architecture/system_operating_guide.md` 标明实际加载能力、依赖与关闭影响，更新受影响合同。新独立能力的类型化开关、根环境配置及两个 YAML 镜像须完整。按仓库合并门禁执行 pytest、vitest、受影响 evaluation，经负责人同意再切流 | 保存脱敏请求、路由、真实工具调用、快照引用、最终答案、导出及权限拒绝；分开报告隔离验证与运行环境结果。按能力关闭并恢复既有路径，保留历史快照和用户数据 |

## 同一份数据、三种提问的验收夹具

已建立[合成订单夹具](../../tests/agent_acceptance/fixtures/report_work_modes/customer_sales.csv)，包含客户区域、发货区域、订单、日期、销售额和实际应付金额。业务口径已确认按客户所属销售区域汇总。表中单位为万元。隔离测试使用现有销售统计算子；正式核数另外验证授权字段和数据来源。下一批端到端验收还须固定授权身份、时区、版本、as-of 和币种。

| 区域 | 2025年7月 | 2026年6月 | 2026年7月 |
| --- | ---: | ---: | ---: |
| 华东 | 80 | 140 | 100 |
| 华南 | 90 | 100 | 110 |
| 合计 | 170 | 240 | 210 |

1. “出一份2026年7月销售月报。”结果应含 210，按环比减少 30（12.5%）。同比有合格证据时增加 40（23.5%）。只提示异常；检查实际工具调用中无额外调查。
2. “给总经理一份2026年7月简报，解释华东对整体变化的贡献。”应指出华东环比减少 40，华南增加 10，抵消后净减 30。若用户只获华东权限，交付华东可见事实，明确跨区对比的限制。
3. “2026年7月销售为什么下滑？有必要就按客户查。”先说明同比上升、环比下降，按环比调查。在客户明细可用的变体定位减量；只有区域汇总时停止于华东及其金额，不声称客户流失，也不补造交易。记录哪类授权证据可以区分客户采购下降与份额流失。
4. 将核心来源截止提前，检查初步版/不可核算；移除可选原因证据但保留已核齐数字，检查正式月报仍可交付。上传表与正式数据冲突、对话继续、付费来源、同题重跑和取消至少各保留一组用例。正式输出的事实、推断、建议逐项核对。

正式区域绑定验收需记录授权来源、客户关联键、字段版本和有效期。加入一笔跨区发货订单及一名期间内调整销售区域的客户。若来源只保存当前归属，历史报告应标明可核算范围；历史归属无法核对时，不用当前主数据改写旧月的区域贡献。

## 当前可重复检查

第二批已接入标准报表专业子图。在 Supervisor 聊天入口，启用开关时按已授权的单一报表目标委派，保留早到摘要、原制品身份和原执行合同；关闭时仍通过原运行时处理。`customer_sales_region` 已登记为销售订单头的逻辑维度，执行状态为 disabled，等待物理来源与历史有效期绑定。专题及调查的自主取证尚待实现。

本批使用项目 `apps/api/.venv` 做小规模验证：`test_supervisor_report_specialist.py`、`test_report_work_intent.py::test_supervisor_receipt_uses_the_validated_route` 及 `test_analytics_registries_p0_v2.py::test_period_and_customer_dimensions_preserve_time_role_and_domain_grain`，共 9 项通过。委派用例运行真实 Supervisor 和专业子图，底层出报流使用合成冻结快照和可控制的渲染等待，未访问实际销售服务。

负责人已批准跨层技术提案及客户销售区域口径。批次 0 的期间修复、批次 1 的显式指令识别与固定模板准入保护、Supervisor 内部工作方式记录及批次 3 的隔离核数已落地。专题和调查的正常入口目前交付明确的范围限制；受管区域取数、按中间证据改变下一步、Quarto/ReportBro 生产渲染均待后续批次。真实路径依据为 `governed_analytics_policy.P0_SALES_DIMENSION_IDS` 与月度查询合同，当前仅发布月份维度。

从 `apps/api` 执行 `python -m pytest -q app/tests/test_report_work_intent.py`。覆盖两代标准入口、冻结计划往返、否定指令、公司汇总、区域增减及客户贡献。7 月华东客户销售额 100 万元，按发货区域误算会得到 50 万元。该测试向统计算子传入合成行，不能证明真实账号持有这些行的读取权限。

从 `apps/api` 执行 `python -m pytest -q app/tests/test_sales_report_interaction_v1.py app/tests/test_report_period_selection_v2.py app/tests/test_goal_routing_service.py app/tests/test_governed_standard_report_coordinator.py`。该组合覆盖报表期间、路由及既有协调器。三模式的登录后聊天、真实业务数字、外部来源及生产渲染器须在后续对应批次逐项留证。

2026-12-09 在 Python 3.12 下运行以上四个套件，加上 `test_report_work_intent.py`、`test_supervisor_task_plan.py`、`test_bounded_agent_online.py`、`test_governed_reporting_config.py`，隔离临时目录下 252 项通过，1 条 Pydantic 弃用警告。补充订单数和实际应付金额断言后，工作方式套件单独复跑 19 项通过。验证使用本地测试配置和合成数据，未启用新来源或切换生产流量。

## 专题简报及有界调查的附件验收

在 Supervisor 打开报表子图且附件 CSV 能力可用的配置下，普通聊天可按经授权的单份附件生成专题简报或开展调查。以 9 笔合成订单验收。专题给出华东环比减 40 万元与华南增 10 万元，调查先核对附件合计环比减 30 万元、同比增 40 万元，再定位至客户 E1、E2。专题不调查客户；只有区域汇总时，调查说明缺失的客户证据。请求与观察方向相反时提前停止。

定向用例 `apps/api/app/tests/test_attachment_sales_report.py` 从聊天入口运行授权解析、真实文件读取、Evidence、Analysis 和 Delivery。两条主例经过 Supervisor 子图，检查计划、实际交付、源版本与委派回执。路由模型使用隔离替身。企业数据库的客户区域绑定、正式报表文件及外部来源另行验收。

最终定向验证共 15 项通过。覆盖附件用例、原标准报表开关两态、执行中撤权和未识别声明拒绝交付。使用项目 Python 3.12 虚拟环境，仅使用本地合成数据。
