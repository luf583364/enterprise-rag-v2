# Batch 3：Descriptive Analytics Core

> 依赖：Batch 1（workspace_mode）+ Batch 2（Canonical Sales Model + Smoke Dataset + Metric/
> Dimension Registry）。
> 阻塞下游：Batch 4（前端需要本批的 API 契约）、Batch 5（Report 需要复用 AnalyticsQueryPlan）。
> 总纲见 [`00_master_plan.md`](00_master_plan.md) §10、§16-19。

## 1. 任务目标

实现 Business Capability Router 的 `descriptive_analytics`（+ 完善 `business_lookup`）能力：
自然语言问题 → `AnalyticsQueryPlan` → Governed Query Builder → 参数化 SQL → `row_filters`/
`role_fields` → `StructuredAnalysisResult` → Narrative（模板/LLM 润色，二选一或对比后确定）。
**验收全部在 Batch 2 的 Smoke Dataset 上完成**；生产数据只有在
[`00_master_plan.md`](00_master_plan.md) §12 口径签字**且 Batch 2 轨道 B 的生产启用 Gate 五条件
全绿**后，经独立小批次绑定才能启用对应 Metric/Dimension——本批不含任何生产数据绑定。

## 2. 背景

主计划 §18 已冻结数值计算边界：SQL/Python 做全部确定性计算，LLM 只组织语言、不碰数字。主计划
§10 已给出 Capability Matrix。Batch 1 已交付 `capability_not_ready` 的优雅降级，本批要把
`descriptive_analytics` 从"降级提示"升级为真实实现。

## 3. 当前代码位置

- Business Router 骨架（Batch 1 产出）：`apps/api/app/application/business_service.py`
- Canonical Sales Model / Metric / Dimension Registry（Batch 2 产出）：
  `apps/api/app/domain/analytics/`
- 现有 P9 查询构建参考模式：[`domain/db/catalog.py`](../../../apps/api/app/domain/db/catalog.py)
  的 `_validate_catalog_sql`（SELECT-only/禁 DML/禁 `SELECT *`/占位符声明），
  [`domain/db/result_policy.py`](../../../apps/api/app/domain/db/result_policy.py) 的行列脱敏
  模式
- 现有 answer_strategy 的"规则优先、LLM 兜底歧义"范式参考：
  [`domain/generation/strategy.py:28`](../../../apps/api/app/domain/generation/strategy.py)
  `decide_answer_strategy`
- SSE 事件契约（复用不改）：[`apps/api/app/schemas/events.py`](../../../apps/api/app/schemas/events.py)

## 4. 冻结契约

（沿用主计划 §16、§17 的 `AnalyticsQueryPlan`/`StructuredAnalysisResult`/`ChartPayload`/
`AnalysisType`/`ComparisonType`/`TimeRange` 定义，逐字落地，不重复抄录。）

2026-07-13 修订注意：金额/数量全程 `Decimal` 且在 API JSON 中序列化为**字符串**（主计划 §17
序列化纪律）；`avg_order_value` 等派生指标走 `DerivedFormula`（主计划 §13 / Batch 2 §4.3），
Statistical Analyzer 不得对行取 `avg` 冒充单均；数量类指标跨 `quantity_unit` 无换算表时拒绝聚合
（按单位分组允许）；维度空值行进 unknown bucket 并在限制说明披露（Batch 2 §4.2）。

追加本批新增的 Router 判定契约：

```python
class AnalyticsRouterDecision(BaseModel):
    capability: BusinessCapability
    confidence: Literal["rule", "llm_fallback"]
    plan: AnalyticsQueryPlan | None
    reason: str
```

`confidence="rule"` 优先；只有规则无法判定意图时才允许 `llm_fallback`，且 `llm_fallback` 产出的
`AnalyticsQueryPlan` 必须再过一遍与 `rule` 路径相同的 Metric/Dimension `status` 校验和 Query
Catalog 式 SQL 校验——**不存在"LLM 判定的计划可以跳过校验"的特殊通道**。

## 5. 允许修改文件

- `apps/api/app/application/business_service.py`（接入真实 `descriptive_analytics`/
  `business_lookup` 分支）
- `apps/api/app/domain/analytics/planner.py`（新文件，Analytics Planner：问题 → Plan）
- `apps/api/app/domain/analytics/query_builder.py`（新文件，Governed Query Builder：Plan → 参数化
  SQL，**复用** `catalog.py` 的校验函数而非重写）
- `apps/api/app/domain/analytics/statistical.py`（新文件，Statistical Analyzer：确定性计算，
  同比/环比/占比/排名/贡献度）
- `apps/api/app/domain/analytics/narrative.py`（新文件，Narrative Generator：模板 + 可选 LLM 润色）
- `apps/api/app/api/business.py` 或复用 `chat.py` 的既有路由扩展（视 Batch 1 骨架落地方式而定，
  Codex 实现前与 Claude 确认路由挂载方式）
- `apps/api/config/application.example.yaml`（新增 `analytics.*` 配置块：narrative 生成方式开关、
  禁用词表等）
- 对应测试文件

## 6. 禁止修改文件

- `apps/api/app/domain/db/`（P9 治理栈，只能被调用/复用校验函数，不得改动其内部实现）
- `apps/api/app/schemas/events.py`（SSE 契约 FROZEN）
- `apps/api/app/domain/context/`、`domain/retrieval/`、`domain/generation/strategy.py`、
  `domain/generation/map_reduce.py`（Knowledge Workspace 答案预算链路，本批不涉及）
- Batch 2 产出的 `sales_model.py`/`metric_registry.py`/`dimension_registry.py` 的既有定义
  （可以新增注册项，不得改变已有 `status="ready"` 项的字段含义）

## 7. 实现要求

1. **Router 规则优先**：关键词/句式规则覆盖主计划 §10 列出的问题类型（总量/统计值/趋势/排名分布/
   变化描述），只有规则未命中时才走 LLM 兜底判定 capability（不是判定数值，数值判定永远走 SQL）。
2. **Governed Query Builder 复用而非重写校验**：新查询模板必须复用
   `catalog.py._validate_catalog_sql` 同款 SELECT-only/禁 DML/禁 `SELECT *`/占位符校验逻辑
   （可以抽出公共函数供两边调用，但不得写第二套校验规则允许更宽松的 SQL）。
3. **Statistical Analyzer 是唯一数值计算入口**：同比/环比/占比/排名/贡献度必须有独立可单测的纯
   函数，**LLM 不参与这一步**。
4. **Narrative 三方案对比实验**（主计划 §18 要求）：本批必须实现至少"确定性模板"和"模板+LLM
   润色"两种，跑一组 A/B 对比（同一批 Smoke Dataset 问题），在阶段报告里给出准确性（数值是否被
   LLM 意外改动，应为 0）、延迟、成本（token 数）、可测试性的对比结论，并给出推荐（预期结论：
   确定性模板做主干，LLM 润色仅用于语言流畅度，且润色后必须有数值一致性校验步骤——LLM 输出的
   narrative 如果篡改了任何数字，必须被自动检测并回退到纯模板）。
5. **禁用词表 Gate**（主计划 §19）：narrative 输出必须过一个正则扫描测试，命中"导致/原因是/必须/
   建议立即/预测/风险很高"等词且无明确证据来源标注时，测试直接 fail。
6. **七段式输出结构**（主计划 §19）：数据范围/核心指标/趋势/排名和分布/数据变化描述/数据截止
   时间/数据来源/限制说明，固定为 narrative 模板的骨架，不是软约定。
7. **权限**：`business_lookup`/`descriptive_analytics` 的字段级/行级过滤复用
   `apply_result_policy`（`result_policy.py`），无权限字段不得出现在 `StructuredAnalysisResult`
   里（不是前端隐藏，是后端就不返回）。

## 8. 测试要求

后端：
- `test_analytics_planner.py`：规则命中率、LLM 兜底路径的校验闭环（LLM 产出的 plan 依然要过
  Metric status 和 SQL 校验）。
- `test_analytics_query_builder.py`：SQL 注入类用例（恶意 filter 值不得拼进 SQL 字符串）、
  `SELECT *` 拒绝、DML 拒绝。
- `test_statistical_analyzer.py`：同比/环比边界（月末、闰年、跨年）、Top N 排序稳定性、占比总和
  =100%（`Decimal` 量化口径，容差仅来自量化位数，禁止 float 金额运算）、多单位数量聚合的拒绝/
  按单位分组行为、unknown bucket 参与占比的正确性。
- `test_narrative_policy.py`：禁用词表扫描、七段式结构断言、数值一致性校验（LLM 润色前后数字必须
  相同）。
- **黄金验证**（复用 Batch 2 fixture）：Analytics 结果与直接 SQL 计算结果逐项比对相等。
- 全量 `pytest -q` 0 failed/error，ruff 全绿。

前端：本批不涉及前端改动（Batch 4 负责），但需提供 OpenAPI/契约文档供 Batch 4 使用。

## 9. 手工验证

1. 用 Batch 2 的黄金问题清单逐条在 Smoke Dataset 上提问，人工核对回答的数值、排名、占比与
   expected facts 一致。
2. 故意问一个"为什么销量下降"的因果类问题，确认收到业主原文冻结的固定话术（"当前版本提供描述性
   分析…"），不是被 LLM 自由发挥。
3. 用不同角色（有/无价格权限）各跑一次同一个分析问题，确认返回的字段/数值不同，且无权限访问被
   正确拒绝并审计（检查 Audit 记录）。

## 10. Gate

- [ ] 黄金验证全部通过（数值/排序/占比与直接 SQL 一致）
- [ ] 禁用词表测试全绿，narrative 数值一致性校验全绿
- [ ] 权限差异化测试通过，denied audit 正确记录
- [ ] Narrative 三方案对比报告已产出并给出推荐
- [ ] 全量测试 + lint 全绿
- [ ] Knowledge Workspace 零回归

## 11. 阶段报告格式

`docs/reports/business-workspace/batch3_report.md`：黄金验证结果表（问题/expected/actual/是否
一致）、Narrative 方案对比结论、权限测试结果、遗留问题（尤其是哪些 Metric 仍 `pending_owner_
confirmation` 因而未接生产）。

## 12. 提交纪律

同前序批次：Codex 不提交，完成后停止等待 Claude 复核。

## 13. Codex 执行提示词

> 业主把下方代码块整段复制给 Codex 即可开工。前置条件：Batch 1、2 已由 Claude 复核并提交。

```text
# Codex 任务书：Business Workspace Batch 3 — Descriptive Analytics Core

你是 enterprise-rag-v2 仓库的实施工程师。本次只做 Batch 3，做完即停，等 Claude 复核。

## 第一步（必做，动手前）
1. 通读 docs/plans/business-workspace/00_master_plan.md（重点 §10、§16-§19、§24、§25）。
2. 通读 docs/plans/business-workspace/03_descriptive_analytics.md——本批唯一实施依据。
3. 复读 Batch 2 产出的 apps/api/app/domain/analytics/ 与黄金问题 fixtures。
4. 运行 git status，把输出原样记进阶段报告开头；无关的未提交改动不得覆盖、不得 stage。

## 硬性纪律（违反任一条 = 本批直接判失败）
- 只改工单 §5 允许清单内的文件；§6 禁止清单绝对不碰。
- 禁止 git add / git commit / git push。
- 后端测试一律用 apps/api/.venv/Scripts/python.exe -m pytest。
- 所有数值（SUM/COUNT/AVG/MIN/MAX/同比/环比/占比/排名/贡献度）只能由 SQL/Python 确定性计算；
  LLM 只组织语言。narrative 里的数字与 StructuredAnalysisResult 不一致时，必须被自动校验拦下
  并回退纯模板输出。
- Governed Query Builder 必须复用 domain/db/catalog.py 的校验逻辑（可抽公共函数供两边调用），
  不得出现第二套更宽松的 SQL 校验；禁止任何形式的 NL2SQL、execute_sql(sql)、SELECT *。
- LLM 兜底判定的 AnalyticsQueryPlan 必须过与规则路径完全相同的 Metric status 校验和 SQL 校验，
  没有特殊通道。
- 禁用词表（导致/原因是/必须/建议立即/预测/风险很高）做成自动化测试，无证据来源标注时命中即 fail。
- narrative 固定七段式：数据范围/核心指标/趋势/排名和分布/数据变化描述/数据截止时间/数据来源/
  限制说明。
- status=pending_owner_confirmation 的 Metric/Dimension 不得产出生产数据结果（Smoke 环境除外）；
  本批不含任何生产数据绑定（生产启用是 Batch 2 轨道 B Gate 全绿后的独立小批次）。
- 金额/数量一律 Decimal 计算并在 API JSON 中序列化为字符串；禁止 float 参与金额运算；数量跨
  quantity_unit 无换算表时拒绝聚合；avg_order_value 走 DerivedFormula（sum/count_distinct），
  不得对行取 avg。
- 用户问"为什么"类因果问题时，返回主计划 §4 冻结的固定话术，不许 LLM 自由发挥。
- 验收全部在 Batch 2 Smoke Dataset 上进行，黄金验证逐项与 expected facts 对拍。
- 卡壳规则：3 次未过 → 写 docs/reports/BLOCKERS.md → 停下等 Claude。

## Gate（全绿才算完成，自检结果逐项写进报告）
- cd apps/api && .venv/Scripts/python -m pytest 全绿
- ruff format --check . && ruff check . 零告警
- git diff --check 无空白错误
- 黄金验证（数值/排序/占比 vs expected facts）全部一致
- Narrative 三方案对比实验完成并给出推荐结论
- 权限差异化 + denied audit 测试通过
- 工单 §9 手工验证 3 项完成并留证，§10 清单逐项勾选

## 交付物
1. 代码 + 测试（工单 §7/§8）。
2. 供 Batch 4 使用的 API 契约说明（路由/请求/响应示例，写进阶段报告或独立小节）。
3. docs/reports/business-workspace/batch3_report.md（含黄金验证结果表、Narrative 对比结论）。
4. 停止，等待 Claude 复核。
```
