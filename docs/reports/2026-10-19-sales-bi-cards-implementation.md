# 销售 BI 六卡版落地

## 交付

已将负责人确认的六卡预览接入 `SalesBiView`，复用当前 AppShell、主题 tokens、字号/间距/圆角、AppSelect、AppDatePicker、ChartPanel、DeliveryTableBlock 与证据/限制组件。仅桌面设计，没有手机端重排规则。

六卡为期间合计、月均、期间变化、最高月份、最低月份、末月表现，辅助显示真实月度小图、峰谷较月均、峰值占比和末月变化。下方为描述统计摘要、月度趋势/月均虚线、完整季度合计/比较、变化观察区与默认折叠的精确明细。卡片月份与季度按钮重新请求原受控查询；筛选变更、授权复核及撤权仍清除旧结果。

## 数字与接入

原接口没有均值、峰谷及阶段比较，所以在既有 Analysis `registered_formula` 扩展点新增闭合公式集，绑定经过原有完整月份校验的 period_sum 与全部证据，并在 VerifiedAnalysisSnapshotV3 校验时重新计算核对。Delivery 只选择既有结果及月份标签，前端只格式化 Decimal 字符串和渲染，不重新计算业务统计，不增加查询入口或第二套编排。完整口径见 [决策说明](../decisions/2026-10-19-sales-bi-monthly-summary-v1.md)。

`FF_V2_SALES_BI_SUMMARY_V1` 默认 false，本地 `.env=true`，依赖受控数据接口和其完整权限/证据链。example 为 false，local/example YAML 镜像齐备。只在结构化 BI 查询生效，普通聊天和报表窗口维持原调用。关闭并重启 API 即恢复期间合计与原通用渲染。没有更改 DTO 字段或 SSE 事件。

2026-10-19 18:38 已通过项目启动器重启本仓库 API，复用原前端，未执行迁移；`/readyz=ready`，两个配置开关 `sales_bi_summary_v1` / `controlled_data_api_v1` 均为 true。刷新 `/sales-bi` 会重新查询新结果。

## 验证

- 前端 Vitest：61 项通过（SalesBiView、Decimal 展示、businessDisplay、DeliveryBlocks、AnswerViewRenderer）。类型检查与 Vite 生产构建通过。
- Playwright：销售 BI / 查询规则相关 9 项通过；最终版本补跑六卡场景通过。覆盖 1440 / 1680 / 1920 桌面、真实配色菜单、三列两行对齐、无横向溢出、精确明细、键盘展开、月份/季度请求边界、旧渲染、无权限/撤权/定义变化与显式失败。
- 后端定向回归通过：新统计、period_sum、两月比较、VerifiedAnalysisSnapshotV3、结构化查询服务、配置镜像及 `tests/evaluation/test_standard_sales_report_gate.py`。包含真实十二个月 Evidence→Analysis→Delivery 的类型闭合与旧路径回退测试；截图样本的合计、均值、峰谷、半年度/季度变化均与 Decimal 结果一致。
- 另跑原 governed_sales_analysis / period_sum / 配置测试通过。扩展 AnswerViewModel 合同回归中，6 项 `test_v2_nonnull_report_summary_remains_hash_bound` 因当前工作区另一组报表测试导入不存在的 `_report_request_lineage_matches` 失败；未修改该调用链来掩盖问题。因此不能声称全项目门禁全绿。
- 浏览器数据是合成 fixture；完整链路测试使用合成受控证据，未冒用账号或绕过权限读取真实业务库。真实登录下的业务数据结果仍需负责人验收。

## 协作收尾

解决的实际问题：销售 BI 不再把单个原始数字、长金额和展开的大表平铺在同一层级，能先看规模与变化，再下钻明细和证据。

负责人已确认预览方向和复用前端规则；尚未确认其能独立解释统计校验与开关边界，不宣称理解验收完成。待理解点：为什么均值/变化率放在 Analysis，亿元缩写可以放在展示层。

仍依赖 AI 的点：数据范围与计算证据是否闭合。下一步验证方法：用真实账号查询同一期间，对照导出/来源明细核查合计与峰谷，再切换单月和零基期测试范围核查明确的不可比较状态。

改动保留在本地，未提交或推送 GitHub。

## 后续修订：手动查询、固定展示与人民币

负责人反馈进入页面自动展示搜索结果，并且隔一段时间图表会动。代码证据：`loadRules` 末尾自动调用 `queryData`；30 秒 `setInterval` 设置 checkingAccess 后，`v-if="result && !checkingAccess"` 卸载再挂载整棵结果组件。修复仅调整查询生命周期：进入/刷新规则不再查询，移除定时器，权限未变化时复用同一图表 DOM。返回页面时仍复核元数据，撤权/变更/超时/失败仍清理结果；每次业务查询的后端鉴权不变。

负责人同时确认金额为人民币。LF 两项金额新增独立指标版本 v2（CNY、CONFIRMED），旧 v1 和其它来源不变；币种贯穿 Execution/Evidence/Analysis/Delivery，前端显示元/万元/亿元，不换汇、不改原始精度、不重标历史。当前本地只读核对：`data_query_rule_states` 为空，没有旧状态 hash 需要重新确认；未修改状态表或授权。

验证：SalesBiView 23 项通过；浏览器 10 项通过（增加五分钟无轮询、查询前无结果、权限复核时同一图表 DOM 和明细展开状态、CNY 展示）；前端相关 60 项、类型检查、生产构建通过。新增人民币两项来源的版本/历史兼容与完整 Evidence→Analysis→Delivery 测试，以及币种篡改拒绝验证通过。定向后端兼容回归通过。未做全项目测试或真实账号业务库读取。

理解验收仍待确认：区分用户手动查询、权限复核与数据轮询；负责人已明确币种和交互需求，但未验证其能独立定位代码。仍依赖 AI 核对精确版本闭合，下一步可用真实账号手动查询后保持页面五分钟，再切换回页面核查无位移和无重复业务请求。
