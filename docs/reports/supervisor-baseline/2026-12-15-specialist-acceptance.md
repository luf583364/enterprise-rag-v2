# 阶段 4 · 业务查询、附件分析与报告协作

2026-12-15　[计划书](../../plans/2026-12-15-supervisor-specialist-roadmap.md)　[题目和独立口径](2026-12-15-business-quality-baseline.md)

**建议继续隔离验证 C1–C3，暂缓正式试点。** 已用同一批合成销售订单核对月报、专题和调查的数值，发现并修复两处可复现问题。尚无真实身份下的双源读权、月报对账快照和逐单独立对账表。C4、C5 需评审合同。未把任何替身结果计入真实 30 题通过率。

## 一、两个已复现缺陷

| 触发条件和首次失败 | 改动与结果 | 回退与余留边界 |
|---|---|---|
| CSV 里华东 6 月 140 万、7 月 100 万，另有同额合计行。原逻辑只认重复键，合计被当作独立区域，真实聊天处理函数给出 280→200 万，减少 80 万。空分组与逐单中混入合计也未拦截。新增 5 项检查后首次 3 失败、13 通过 | [附件分析的行校验](../../../apps/api/app/application/analysis/attachment_sales_report.py#L50) 在求和前拒绝以合计标记作为订单号或区域键，区域汇总声明分组列却缺键也停止。复用原限制说明和计算复核。保留没有区域列的月总额表。另验零基期、应付列不能代替销售列。[16 项附件聊天检查](../../../apps/api/app/tests/test_attachment_sales_report.py#L202) 通过 | 无新开关。若撤销行校验，合计风险重现，应暂停混合粒度表的使用。现有识别针对明确标签，不推断任意自定义分组合计。真实订单号恰为保留标签时需提供无歧义明细 |
| S1 月报的快照三项数字正确。重新用 openpyxl 打开 XLSX，月度销售总额是文本 `'2100000'`，订单数和应付金额是数值。最初按全行字符串探测失败，随后按表头及数值逐列断言定位到销售总额 | V3/V4 投影均使用“销售总额”，[XLSX 数值列判定](../../../apps/api/app/infrastructure/reporting/xlsx_renderer.py#L32) 原先识别“销售额”却未覆盖此表头。补全共用金额列词项。[同源测试](../../../apps/api/app/tests/test_report_snapshot_v4_projection.py#L129) 校验快照内容、哈希、日期、列顺序和重开的数值单元格 | 撤销该词项恢复旧导出行为。保留长数字精度、订单号和公式防护，未重写现存文件。既有导出仍需按原版核查 |

未修改 API、权限、配置、报告模板、已发布来源和冻结用例。两个既有未跟踪附件模块在本批修改后按仓库 Ruff 格式化，格式化前后 AST 一致。交付时需包含原有未跟踪的附件策略、测试、S1 等依赖，单独检出当前 HEAD 不包含这一工作区组合。

## 二、逐项验证

### C1 与订单发运

[内存订单和发运数据](../../../apps/api/app/tests/test_lf_order_detail.py#L47) 经[原销售与物流工具](../../../apps/api/app/domain/db/lf_order_detail.py#L158)及 [Supervisor 测试](../../../apps/api/app/tests/test_supervisor_lf_chain.py#L29)验证，模型选择使用脚本化替身。下表计实际详情工具读取，不含路由模型和状态读取。

| 编号 | 已验事实 | 未证实项 |
|---|---|---|
| B01 | 测试买方 2025-06 只有 A、B，月首登记、月末已完结。简单查询读销售 1 次，协调模型 0 次 | 正式订单金额、区域权限与字段对账 |
| B02 | 按销售回执读发运，销售 1 次，物流 1 次。A 有 WB01 未出库、WB02 已送达，重复行合并。B 可见范围无匹配。重复选销售不重复读，乱序先拒绝。物流失败能保留销售并说明缺项 | 真实多轮“第二笔”指代与页面刷新 |
| B03 | 授权空集只查销售 1 次，物流 0 次 | 真实来源同期间空集 |
| B04 · C1 | [组合入口](../../../apps/api/app/application/orchestration/governed_knowledge_record_composite_primary.py#L46)下测试订单与模拟发票规则各取一次。[组合断言](../../../apps/api/app/tests/test_governed_knowledge_record_composite_primary.py#L173) 检查 db_row 与 chunk 两类引用，知识模型只收到政策文字。任一必需来源为空、超时、版本变动、证据或权限失败均不可单源冒充成功。[聊天验证](../../../apps/api/app/tests/test_governed_knowledge_record_chat.py) 覆盖关闭路径 | 模拟条款不能用来认定实际订单合规，待真实适用条件 |
| B05 | 首次销售 1 次后恢复，原授权与版本合法时仅续读物流 1 次。来源变化或撤权后新增读取 0 次，进度终态 refused，回答无敏感行。正常委派时进度按销售、物流顺序对应工具 | 未改动真实账号授权 |

### C2、C3 与同源销售算例

[S1](../../../tests/agent_acceptance/fixtures/report_work_modes/customer_sales.csv) 的销售额与实际应付按元读取，以下金额折为万元。区域按客户所属销售区域，S07 发货地不改变归属。[独立分组分析](../../../apps/api/app/tests/test_report_work_intent.py#L90) 与[附件流程](../../../apps/api/app/tests/test_attachment_sales_report.py)均采用该表。

| 覆盖 | 已运行的结果与边界 |
|---|---|
| A01、A02、F01 | 2026 年 7 月 S07–S09，销售 210，应付 205。环比 240→210，−30、−12.5%。去年 7 月 170，同比 +40，独立计算约 +23.53%。华东 140→100，华南 100→110。附件问答完整性另核 |
| A03、A04、A05 | 同比下滑前提被纠正并停止下钻。华东 E1 −35、E2 −5，华南客户 S1 +10，因此净额 −30。调查只陈述贡献，提示动因缺证。缺 8 月的调查不填零，未将这一反例算作三个月完整汇总题通过 |
| C3、F02 | 合成调查问法由单附件全文 Goal 进入报告子图，工具调用、结果、视图各 1，引用限定本附件，变化为 −12.5%，E1 减少 35。缺金额列、汇总表缺客户、行粒度异常和所有者拒绝均有保护用例。原 F02 问句对所有客户求最大影响，当前确定性调查先选区域，不能把区域内最大值当作全局最大 |
| F03、F04 | [复用键](../../../apps/api/app/application/analysis/attachment_analysis_reuse.py#L21) 绑定主体、会话、附件和清单版本。[复用](../../../apps/api/app/tests/test_attachment_analysis_reuse.py)和[交付复核](../../../apps/api/app/tests/test_attachment_delivery_access.py)覆盖刷新、来源变化、访问失败及其他会话。尚未按真实页面执行同名 S1→S2、无重新授权新对话 |
| P01 · C2 | 新用例把 S1 三笔合成为销售月度输入，进入正式 Evidence、Analysis、V4 快照序列化与恢复、XLSX 导出重开。2026-07-01 至 07-31 对应 3、2100000、2050000。快照质量 limited，测试数据源单位限制保留。独立[报告委派开关测试](../../../apps/api/app/tests/test_supervisor_report_specialist.py#L43)验证开关两态各执行一次、待渲染摘要后才有正式文件，改目标和撤权停止。未把两套夹具描述成同一真实请求 |
| P02、P03 | 总经理专题说明华东少 40、华南多 10，净少 30，不披露 E1。只看华东时给出 100，未展示华南或公司总额。仅检验查询限定，不能证明真实华东角色权限 |
| P04 | [失败后重试](../../../apps/api/app/tests/test_sales_report_interaction_v1.py#L536) 限原主体，在禁用取数和分析的替身下复用冻结哈希并恢复 ready。[下载与历史](../../../apps/api/app/tests/test_reports_api.py#L229)以另一个持久化夹具验证四格式的版本、导出任务及下载。PDF 使用替身，未验字体或真实排版。真实同次失败、恢复、下载链仍待验证 |

**静态与运行边界。** [单附件选路](../../../apps/api/app/application/query_routing/goal_routing_service.py#L505)要求开关、单一附件、无额外知识范围且无未解析组合。以 2026-12-15 为参考日在 [attachment_sales_question](../../../apps/api/app/domain/query_routing/report_work_intent.py#L78) 逐条代入开发集的 A/F/P 首问，A03 进入调查，P02、P03 进入专题，其余返回 None。这仅说明专项规则的识别范围，不裁定其他聊天路径。若要承诺全局客户排名，需核准比较对象、净额与绝对值口径、缺行和并列规则。

**F02 原句复验，隔离交付内容未通过。** 在[通用附件全文聊天夹具](../../../apps/api/app/tests/test_p6_attachment_chat_recovery.py)使用语义选路替身、原 CSV 解析和实际附件执行、证据与交付流程，禁止业务工具。一次读取获得全部 10 行，S04 与 S07 均进入证据。按 6 月、7 月客户记录独立复算，E1 减少 35，E2 减少 5，S1 增加 10，净额减少 30 万元。观察到[分析调用](../../../apps/api/app/application/orchestration/attachment_full_text_primary_runtime.py#L282)没有传入销售计算核验器。该夹具的默认交付只列 8 段原文，遗漏 S07，未交付最大客户变化及净额。[新增回归](../../../apps/api/app/tests/test_attachment_sales_report.py#L234)锁定可独立复核的行集合、数字与附件引用，未把漏答设为正确预期。此结果仅代表通用全文夹具，不代表真实模型、定向阅读或在线问答结果。

## 三、C4、C5 评审草案

**真实来源缺口。** [业务来源 v1](../../api/business_sales_provider_v1.md)与 [SalesSelection、SalesMonth、SalesReceipt](../../../apps/api/app/domain/analytics/sales_provider.py#L41)支持按自然月查询人民币销售总额，区分已观测的零、已核对的空集与未发布月份。隔离测试使用临时回环 mTLS 和模拟 Oracle，未接入企业数据库。该合同不足以逐单对账或反推历史客户归属。现有详情查询仅返回订单号、日期、状态，未证明具有可与附件联合使用的正式明细金额。

| 事项 | C4 · F05 附件与正式订单 | C5 · P05 调查与简报 |
|---|---|---|
| 入口与依赖 | 复用附件读取、受管业务查询与同一执行 DAG。新增逐单明细投影及联合使用规则须先评审，不能直接把月度总额与单行匹配 | 仅在 C1–C4 已有可验证结果后组合。依赖 C4 差异、独立销售比较、适用制度和授权读者 |
| 需批准的输入 | 同期和同币种、订单键及唯一性、含税和冲销口径、单位与舍入、附件哈希、业务版本、两端可见行列与联合授权 | 原版本引用、对象与期间、制度版本和生效期、报告读者、解释范围、调查预算 |
| 证据和输出 | 每条差异绑定两端获准原行，保留一致、金额不同、仅附件、仅系统、无法唯一匹配五类。按端独立回算行数与金额，重复键不强配。缺覆盖不能误判为单边缺失 | 复用标准分析核验、引用和报表版本机制。区分事实、推断和未证实动因。不得把数据库明细转给知识模型。缺必需来源时显示缺口，不交付完整调查 |
| 停止与复验 | 任一侧撤权、版本变化、口径未定或预算耗尽则停止。双源相等、差额、双向缺行、重复键、访问中断和权限缩小各需独立样本 | 改为只看华东时重新核验范围，仅改读者不得扩大取证。旧快照访问复核、撤权、渲染失败恢复及新增证据生成新修订均要核验 |

建议先完成 C4 的合同评审与最小受控样本，随后再评估 C5。涉及跨层合同变化时需负责人评审 ADR、类型与兼容、失败与审计、开关和回退，不能只把新名称加入专家名单。未新增运行入口或放宽数据权限。

## 四、验证记录

环境为 Windows、Python 3.12.8、pytest 9.1.1，分支 `codex/supervisor-delivery-b`、HEAD `e7662586` 和本地在制改动。使用 `apps/api/.venv`、仓库隔离配置及 `.tmp/verification/specialists/<独立批次>` 临时目录。以下命令在 `apps/api` 下运行，复验时请将 TEMP、TMP 及 pytest 的 `--basetemp` 设为新的隔离目录，禁用插件自动加载并显式加载 anyio。批次重叠，不合并计数。

- 既有业务、组合、附件与权限检查 127 通过。
- 既有报告、来源与导出检查 89 通过，3 项因 `os.link` 创建测试临时硬链接被沙箱拒绝而失败。仅这三项经审核后在沙箱外沿用合成输入重跑通过，未更改生产逻辑或放宽断言。
- 修复后的销售附件定向检查 16 通过。后续增加 F02 行覆盖断言，重跑同文件 17 通过。新增报表交叉检查初轮出现销售总额单元格类型不符，修复后关联批次 65 通过。四个触及的 Python 文件 Ruff 检查与格式通过。

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
.venv/Scripts/python.exe -B -m pytest -p anyio.pytest_plugin -p no:cacheprovider -o addopts= -q app/tests/test_supervisor_lf_chain.py app/tests/test_lf_order_detail.py app/tests/test_governed_knowledge_record_chat.py app/tests/test_governed_knowledge_record_composite_primary.py app/tests/test_attachment_sales_report.py app/tests/test_report_work_intent.py app/tests/test_supervisor_report_specialist.py app/tests/test_attachment_delivery_access.py app/tests/test_attachment_analysis_reuse.py
.venv/Scripts/python.exe -B -m pytest -p anyio.pytest_plugin -p no:cacheprovider -o addopts= -q app/tests/test_report_delivery_export_v1.py app/tests/test_report_snapshot_v4_business_surfaces.py app/tests/test_sales_report_interaction_v1.py app/tests/test_supervisor_report_specialist.py app/tests/test_goal_report_html_artifact.py app/tests/test_report_delivery_snapshot_v1.py app/tests/test_p6_report_artifact_chat_api.py app/tests/test_sales_provider.py app/tests/test_reports_api.py
.venv/Scripts/python.exe -B -m pytest -p anyio.pytest_plugin -p no:cacheprovider -o addopts= -q app/tests/test_report_snapshot_v4_projection.py app/tests/test_supervisor_report_specialist.py app/tests/test_attachment_sales_report.py app/tests/test_report_work_intent.py app/tests/test_governed_report_inline_summary.py app/tests/test_sales_report_interaction_v1.py::test_failed_artifact_retry_reuses_frozen_snapshot_without_execution_or_analysis app/tests/test_report_xlsx.py app/tests/test_report_delivery_export_v1.py app/tests/test_reports_api.py::test_v4_exports_recover_from_persisted_jobs_after_refresh
.venv/Scripts/ruff.exe check --no-cache app/application/analysis/attachment_sales_report.py app/tests/test_attachment_sales_report.py app/tests/test_report_snapshot_v4_projection.py app/infrastructure/reporting/xlsx_renderer.py
.venv/Scripts/ruff.exe format --check --no-cache app/application/analysis/attachment_sales_report.py app/tests/test_attachment_sales_report.py app/tests/test_report_snapshot_v4_projection.py app/infrastructure/reporting/xlsx_renderer.py
```

未跑完整仓库整合 CI、真实模型、真实业务来源或正式发布。负责人决定试点、权限与放行。
