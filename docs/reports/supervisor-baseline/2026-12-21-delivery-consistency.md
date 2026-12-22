# 跳过 Supervisor 重复建设后的交付一致性验证

2026-12-21 · 本机 `codex/supervisor-delivery-b` · 基线 `bcb33a5b` 加已有工作区修改。本次检验覆盖当前工作区，不代表单独检出该提交即可得到同样的交付页面。

## 分工和本批范围

对照 [Supervisor 的目标链路](../../plans/2026-12-18-supervisor-natural-language-understanding.md#02-目标链路与分工) 和 [Delivery 专项审查](../../plans/2026-12-21-delivery-presentation-review.md)，按谁有权决定业务事实划分工作。

| 事项 | 本批处理 |
| --- | --- |
| 识别意图、澄清、续答、承接上下文、绑定指标与期间、确定查询范围 | 跳过重复建设。保留 Supervisor 原有实现、开关和待验收事项。 |
| 核对证据是否支持结论、检查必答项和计算结果 | 复用 Analysis 的既有核验结果，跑事实核验、答案完整性与知识表格回归。没有增加语言规则或补写结论。 |
| 摘要选哪些已核验事实、依据如何跟随对应正文、复制与导出能否保留这些信息 | 本批实际修复。使用合成数据，无真实业务读写、模型请求、后端重启或发布。 |

## 复现、改动与边界

1. **摘要来源错配。** 同一文件不同区段支持 6 条结论，其中前 4 条共用一处依据。修复前，摘要绑定 6 条，旧计划重放也带出第二处。两项回归均先失败。现在[规划器](../../../apps/api/app/application/delivery/delivery_planner_v1.py)按展示上限绑定结论及依赖，[投影器](../../../apps/api/app/application/delivery/answer_view_projector_v1.py)只显示选中结论对应的来源。原计划和完整目录不改写。所需证据落在该节绑定以外时停止投影。已存成最终视图的旧消息没有批量重算。
2. **复制与所见内容不一致。** 原实现强制展开明细、移除所有状态、追加全部候选来源。实际筛选到一行仍复制 4 条来源，未收到表格的中断草稿也会带出表格来源。现在[复制逻辑](../../../apps/web/src/utils/copyPlainText.ts)使用已交付块、已显示的单元格引用和原始目录序号。收起明细不进正文，关键限制、文件失败说明和数据截止时间保留。只操作副本，页面折叠状态不变。没有按文字猜引用或新建引用目录。
3. **指标单位重复。** 用真实 Chromium 检查导出时，PDF 中有两处 `CNY CNY`。旧版卡片也复现了 `100.00 元CNY` 和 `0 kgkg`。[指标卡](../../../apps/web/src/components/delivery/DeliveryMetricGridBlock.vue)统一使用一次带单位的显示值。[报告渲染模型](../../../apps/api/app/application/delivery/report_render_model_builder.py)在旧版数值末尾已有完全相同的独立单位时，分开展示值和单位。仅产生变化的渲染输入使用 `kpi_unit_layout=separate`。原始值、已封存快照、V3/V4 的独立渲染入口不变。

## 验证证据

本机记录目录为 `.tmp/verification/delivery-consistency/20261221-a/`。原失败和修复后结果分开保存。测试次数按最后一轮统计。

| 检查 | 结果 | 记录 |
| --- | --- | --- |
| 后端 40 个定向测试文件 | 501 项通过，0 失败，0 跳过。另在局部格式化后复跑 49 项，不重复计数 | `all-final.xml`、`formatted.xml` |
| 前端 19 个测试文件 | 367 项通过，Vue 类型检查通过 | `web-fin.json`、`ts-final.log` |
| 桌面对话入口 | 模拟会话的 3 项 Playwright 回归通过，含复制、表格操作、阅读布局 | `e2e-final.log` |
| 隔离浏览器 | 已完成草稿、重开视图筛选后均仅保留原编号 3。键盘打开第 2 条正文依据、鼠标打开第 3 条表格依据。旧附件复制保留一次截止时间，中断样本无尚未收到的表格来源 | `before2-browser.log`、`final-browser.log` |
| 实际生成 HTML、PDF、XLSX、CSV | 两份合成快照分别生成四种格式，明细 12 行全在，指标值 100、120 和单位 CNY 保留。用 PDF 文本提取、工作簿读取和 CSV 解析比对。两份快照前后内容哈希不变，只有需要改正的指标报告渲染输入哈希发生变化 | `actual-final.xml`、`render-verification.json`、`before-render/` |
| 静态检查 | 本批后端文件 Ruff 检查和改动区间格式检查通过。规划器、投影器和 `test_delivery_claim_reading_order.py` 在改动前已有整文件格式差异，保留无关修改 | 本机 `before/` 保存本批前副本 |

可复查的回归包括[摘要与旧计划](../../../apps/api/app/tests/test_delivery_claim_reading_order.py)、[报表投影](../../../apps/api/app/tests/test_report_delivery_export_v1.py)、[桌面对话复制](../../../apps/web/e2e/chat.spec.ts)和[指标显示](../../../apps/web/src/components/delivery/DeliveryBlocks.test.ts)。

## 仍需单独验收

[第二阶段最后一批真实业务结果](2026-12-17-stage-two-defect-retest.md)为 25/30，目标至少 27/30。先复验正式业务题，达到门槛再跑 40 次稳定性对照。本批不能证明线上准确率或响应速度改善，也不代替 [Supervisor 独立验收](2026-12-21-supervisor-metric-choice-acceptance.md)。未做实际账户撤权、生产数据和真实导出下载验证。

如需回退，分别撤销本批的摘要选取、前端复制和单位呈现差异，保留原工作区其余变动。无需回退数据、修改开关或重建索引。
