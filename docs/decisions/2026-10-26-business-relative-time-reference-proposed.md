# 自然语言业务查询的相对时间参考点

状态：Accepted。负责人于 2026-10-26 明确同意“按提问时间理解”。已在 Query Routing 统一入口实施；共享加载状态以本轮报告为准。保留原文件名以维持既有链接。

## 已复现的问题

2026-10-26 的浏览器独立验收 browser-06 中，用户输入“帮我查下一下，去年7月份的销售数据”，补充“销售总额”后，改写仍正确保留“去年7月份”，但最终合成 SQL 范围是 2019-01-01 至 2020-01-01。证据：`logs/routing-flexibility-20261026/browser-06-observations.jsonl`，请求 `3d6694fc-1120-4d51-8a22-084967c569aa`。

这是两个不同问题：月份被相对全年分支吞掉属于解析缺陷，按现有 TimeResolution 修复；2019 年来自业务源参考日期 2020 年，属于当前业务时钟规则，不应偷偷改掉。

2026-07-21 shared-relative-time-report ADR 明确要求 source cutoff，并规定“never use server today”；compact-sales-date-range ADR 同样约束。2026-10-24 operating guide 的“生产继续读可信请求时间”描述与当时业务路径实际实现不一致。修改前源码与 `test_relative_time_uses_source_cutoff_instead_of_request_year` 执行旧规则。本决策替代这两个 ADR 中普通自然语言业务提问的参考日期规定，其余数据控制、快照和回退规则仍有效。

## 已批准的最小行为调整

面向用户的自然语言业务问题，“去年/上月/今年”等按 QueryEnvelope 已有 `request_context.received_at` 投影到已有 `query_input.timezone` 计算。示例：2026-10-26 的“去年7月”解析成 2025-07-01 至 2025-07-31；不能受数据截至 2020 年影响而变成 2019 年。

数据截止日继续独立用于数据时效、覆盖范围、结果限制和来源证据，不作为用户日历的替代。超出当前数据覆盖时准确提示缺数据，不把时间倒退到有数据的年份。显式日期、固定历史报表、既有快照、指标口径和权限均不变。

最小接线在 Query Routing 的时间参考选择及其报告规划调用方，复用现有可信 Envelope、TimeResolution、时区错误澄清和 `relative_time_v1` 边界；不新增请求字段、模型用途、SQL 能力或第二套时钟。Execution 继续只消费解析好的范围，Analysis/Delivery 不重解析时间。旧后台兼容调用须明确标注其参考日期，不能顺带改变历史快照。

## 接线、验证与回退

`goal_routing_service._time_reference_date` 仅从 Envelope 取可信接收时间及声明时区；V1 解析、V2 原生投影、多目标解析与待澄清订单条件复核复用该入口。标准报告的 `ReportRequestResolver` 已使用同一 Envelope 时间，无须增加第二套实现。来源 `data_as_of`、数据覆盖和历史报表快照不改。错误时区继续沿既有澄清/拒绝规则处理。

确定性证据：`logs/routing-flexibility-20261026/request-clock-baseline.xml` 为修改前的失败记录；`request-clock-fixed.xml` 为固定时钟、不同源截止日、显式日期和跨年时区的 11 项通过记录。原生投影单测按此批准语义更新，冻结评测未改。完整浏览器及扩展回归见同目录 `REPORT.md`。

用固定请求时钟、不同源截止日、跨年时区、显式日期、相对月份、报告复用和无数据范围进行定向回归；冻结评测不改。针对本次浏览器场景重新核对最终参数，而不只检查改写文本。实施时同步更新旧 ADR 的适用范围及 operating guide，不更改业务数据或权限。

回退按本增量补丁逆向恢复业务参考日期选择，保留独立的月份解析修复和证据；不覆盖其他任务的修改。共享加载需另行按精确目标安排。
