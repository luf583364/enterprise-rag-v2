# Batch 3：BadCase 前端工作台（Router 对比人审）

> 依赖：Batch 2（`router_comparisons` 持久化 + 指标 API + review 写接口）。
> 阻塞下游：Batch 4 的验收需要本批产出的真实人工标注（`gold_route`）。
> 总纲见 [`00_master_plan.md`](00_master_plan.md) §7、§6、§10。

## 1. 任务目标

在现有 Bad Case 工作台上新增"Router 对比"人审视图：对比总览指标卡、对比记录列表（分歧/未审核/
Shadow 异常/版本筛选）、详情复核（Main/Shadow 预测并排 + Trace 摘要 + Gold Route 标注 +
保存并下一条）、Holdout 隔离展示、数据集导出入口（本批占位，Batch 4 接真）。**复用现有设计
系统与页面骨架，不新造交互模式。**

## 2. 背景

主计划 §7 已定：优先在 [`BadCasesPage.vue`](../../../apps/web/src/modules/console/pages/BadCasesPage.vue)
现有 `queue`/`candidates` 双 Tab 旁新增第三个 `router` Tab，复用其三栏布局（列表/复核表单/
侧栏）、`ConsolePageHeader`/`StatusBadge`/`PageState` 模式；若字段密度撑不下现有布局，允许
新建同级兄弟页面（`RouterComparisonsPage.vue` + `nav.ts` 一条导航），但必须复用同一套组件与
视觉语言，并在阶段报告说明取舍理由。前端 API 客户端模式参照
[`modules/console/api/index.ts`](../../../apps/web/src/modules/console/api/index.ts)
（真实 API + `VITE_AI_CONSOLE_MOCK` mock 兜底）。

## 3. 当前代码位置

- 工作台页面：`apps/web/src/modules/console/pages/BadCasesPage.vue`（三栏布局与状态模式的
  复用源）
- 前端 API 客户端与类型：`apps/web/src/modules/console/api/{index.ts,types.ts}`、
  `apps/web/src/types/observability.ts`
- 后端接口（Batch 2 产出）：`apps/api/app/api/router_comparisons.py`
- Trace 摘要数据源（复用不改）：`GET /api/observability/spans/{request_id}`、
  `GET /api/observability/queries/{request_id}`

## 4. 冻结契约

- 消费 Batch 2 的 `RouterComparisonRecord`/`UnlabeledMetrics`/`LabeledMetrics` DTO，前端
  TypeScript 类型逐字段镜像（沿用 `packages/shared-types` 或 `types/observability.ts` 现有
  镜像惯例，二选一并在报告说明）。
- 本批允许对 Batch 2 的 review 接口做**纯增量扩展**（不破坏已有字段语义）：
  `POST /api/router-comparisons/{id}/review` 新增可选字段
  `split: "train"|"eval"|"holdout"`（默认 `"train"`）与
  `clarification_question: str | null`（仅 `gold_route=="clarify"` 时有意义，供 Batch 4
  导出满足 io-contract 的 clarify 不变式）。
- 列表接口新增可选查询参数 `queue`：`all | disagreement | unreviewed | shadow_abnormal |
  spot_check`。`spot_check` = 一致样本（`agreement==true`）按 `query_hash` 确定性哈希抽样
  固定比例（配置项，默认 5%）——落实业主"一致样本随机抽查"候选来源，且可复现。

## 5. 允许修改文件

- `apps/web/src/modules/console/pages/BadCasesPage.vue`（新增 `router` Tab；**现有两个 Tab
  的代码路径不改行为**）或新建 `RouterComparisonsPage.vue`（+ `modules/console/nav.ts`、
  `modules/console/routes.ts` 各一条增量）
- `apps/web/src/modules/console/api/index.ts`、`types.ts`（新增
  `getRouterComparisons/getRouterMetrics/getRouterLabeledMetrics/reviewRouterComparison`）
- `apps/web/src/modules/console/api/mock/`（对应 mock 数据文件，沿用现有 mock 开关模式）
- `apps/web/src/types/observability.ts` 或 `packages/shared-types/src/`（DTO 镜像）
- `apps/api/app/api/router_comparisons.py`（仅 §4 所述纯增量扩展）
- 对应前后端测试文件

## 6. 禁止修改文件

- `BadCasesPage.vue` 现有 `queue`/`candidates` 两个 Tab 的既有行为（新增代码不得改变其
  API 调用、状态流转与渲染结果；既有测试断言一个不许改）
- `apps/api/app/domain/observability/router_comparison.py` 的指标计算函数（Batch 2 契约，
  只消费）
- `schemas/events.py`、`domain/routing/`、设计系统组件（`StatusBadge`/`ConsolePageHeader`
  等）的 props 签名

## 7. 实现要求

1. **总览指标卡**：`agreement_rate`（标明未标注口径）、`labeled_sample_count` +
   `main_accuracy`/`shadow_accuracy`（`labeled_sample_count` **永远同屏展示**，为 0 时
   accuracy 显示"—"而非 0%，对应主计划 §6.2 铁律）、Main/Shadow 路由分布并排条形。
2. **列表**：列 = 时间/query 预览（脱敏版）/Main 路由/Shadow 路由/agreement/shadow_status/
   review_status/adapter 版本；筛选 = `queue` 五档 + adapter 版本下拉；**默认隐藏
   `split=="holdout"` 的已标注记录**，需显式勾选"显示 Holdout"才可见（防止人审时记住
   holdout 内容，对应主计划 §7）。
3. **详情复核**：Main/Shadow 预测并排卡片（含各自 latency 与 status）；Trace 摘要（经
   `request_id` 拉取 spans 的 `chat.context`/`chat.route` 关键 attributes，只读展示）；
   Gold Route 单选（五路由 + "无效样本"）；选 `clarify` 时展开可选
   `clarification_question` 输入；`split` 选择（train 默认/eval/holdout）；保存后立即展示
   自动判定的 主正确/Shadow 正确/都错误 三态徽章（读取后端回填的 `main_correct`/
   `shadow_correct`，前端不自行计算）。
4. **保存并下一条**：保存成功后自动跳转当前筛选队列中的下一条 `unreviewed` 记录；队列耗尽
   给出空状态提示。
5. **数据集导出入口**：按钮占位（点击提示"导出将在 Batch 4 开放"），位置与文案定稿，
   Batch 4 只换 handler 不动布局。
6. **诚实降级**：任何后端未提供的数据（如用户负反馈来源，主计划 §12 第 6 项待确认）不得
   伪造，参照现有页面"Track B 字段"占位说明的写法。

## 8. 测试要求

- 前端：`vue-tsc`/`eslint`/`vitest`/`build` 全绿；新增组件渲染测试（给定 mock
  `RouterComparisonRecord` 断言并排预测/三态徽章/holdout 默认隐藏）；api 客户端测试
  （queue 参数、review 请求体含 split/clarification_question）；**现有 BadCases 队列/候选
  Tab 的既有测试零改动零回归**。
- 后端：review 接口增量字段的校验测试（非法 split 拒绝、clarify 才允许
  clarification_question）；`queue=spot_check` 确定性抽样测试（同一数据两次调用返回同一
  子集）。全量 `pytest -q` 0 failed/error，ruff 全绿。

## 9. 手工验证

1. 开启 Shadow 跑出若干真实对比记录，在工作台逐条完成 ≥20 条真实标注（覆盖五个 gold 路由值
   和至少 1 条"无效样本"、至少 2 条 holdout），确认"保存并下一条"流畅。
2. 标注后刷新总览，`labeled_sample_count` 与实际标注数一致，accuracy 数值与手算一致。
3. 确认 holdout 记录默认不可见、勾选后可见。
4. 现有 Bad Case 队列/候选两个 Tab 手工回归（收入队列/promote/reject 全流程各走一遍）。

## 10. Gate

- [ ] 前端全量检查（vue-tsc/eslint/vitest/build）全绿
- [ ] 现有 BadCase 两个 Tab 零回归（测试 + 手工）
- [ ] `labeled_sample_count` 同屏铁律、holdout 默认隐藏、三态徽章后端回填
- [ ] spot_check 确定性抽样可复现
- [ ] 手工验证 4 项通过并附截图

## 11. 阶段报告格式

`docs/reports/router-shadow-flywheel/batch3_report.md`：页面结构取舍说明（Tab vs 兄弟页）、
各状态截图、≥20 条真实标注的操作记录、现有 Tab 回归结果。

## 12. 提交纪律

同前序批次：Codex 不提交，完成后停止等待 Claude 复核。

## 13. Codex 执行提示词

> 业主把下方代码块整段复制给 Codex 即可开工。前置条件：Batch 2 已由 Claude 复核并提交。

```text
# Codex 任务书：Router Shadow Batch 3 — BadCase 前端工作台（Router 对比人审）

你是 enterprise-rag-v2 仓库的实施工程师。本次只做 Batch 3，做完即停，等 Claude 复核。

## 第一步（必做，动手前）
1. 通读 docs/plans/router-shadow-flywheel/00_master_plan.md（重点 §6、§7、§10）。
2. 通读 docs/plans/router-shadow-flywheel/03_badcase_workbench.md——本批唯一实施依据。
3. 复读 apps/web/src/modules/console/pages/BadCasesPage.vue（三栏布局/双 Tab/PageState 模式）
   与 apps/api/app/api/router_comparisons.py（Batch 2 产出）。
4. 运行 git status，把输出原样记进阶段报告开头；无关的未提交改动不得覆盖、不得 stage。

## 硬性纪律（违反任一条 = 本批直接判失败）
- 只改工单 §5 允许清单内的文件；§6 禁止清单绝对不碰。
- 禁止 git add / git commit / git push。
- 现有 BadCases 队列/候选两个 Tab 的行为与既有测试断言一个不许改。
- labeled_sample_count 必须与任何 accuracy 数值同屏展示；为 0 时 accuracy 显示"—"不显示 0%。
- holdout 记录默认隐藏，显式勾选才可见。
- 三态判定（主正确/Shadow 正确/都错误）读后端回填字段，前端不自行计算。
- 后端只允许工单 §4 列出的纯增量扩展（review 加可选 split/clarification_question、列表加
  queue 参数），不得改动 Batch 2 既有字段语义与指标函数。
- 不伪造后端未提供的数据；mock 只进 mock 文件，不进真实路径。
- 前端测试用 cd apps/web && npx vue-tsc --noEmit && npx eslint . --ext .ts,.vue &&
  npx vitest run && npm run build；后端用 apps/api/.venv/Scripts/python.exe -m pytest。
- 卡壳规则：3 次未过 → 写 docs/reports/BLOCKERS.md → 停下等 Claude。

## Gate（全绿才算完成，自检结果逐项写进报告）
- 前端四件套全绿；后端全量 pytest 全绿；ruff 全绿；git diff --check 无输出
- 现有 BadCase Tab 零回归；工单 §9 手工验证 4 项完成并附截图；§10 清单逐项勾选

## 交付物
1. 代码 + 测试（工单 §7/§8）。
2. docs/reports/router-shadow-flywheel/batch3_report.md（格式按工单 §11）。
3. 停止，等待 Claude 复核。
```
