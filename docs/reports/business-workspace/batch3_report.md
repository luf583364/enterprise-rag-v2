```text
warning: unable to access 'C:\Users\19161/.config/git/ignore': Permission denied
warning: unable to access 'C:\Users\19161/.config/git/ignore': Permission denied
On branch main
Your branch is up to date with 'origin/main'.

Changes not staged for commit:
  (use "git add <file>..." to update what will be committed)
  (use "git restore <file>..." to discard changes in working directory)
	modified:   apps/api/app/api/admin.py
	modified:   apps/api/app/api/documents.py
	modified:   apps/api/app/application/chat_service.py
	modified:   apps/api/app/application/container.py
	modified:   apps/api/app/application/ingestion_service.py
	modified:   apps/api/app/domain/retrieval/chunker.py
	modified:   apps/api/app/domain/retrieval/planner.py
	modified:   apps/api/app/infrastructure/persistence/tables.py
	modified:   apps/api/app/infrastructure/vector/base.py
	modified:   apps/api/app/infrastructure/vector/memory_store.py
	modified:   apps/api/app/infrastructure/vector/sqlite_store.py
	modified:   apps/api/app/schemas/chat.py
	modified:   apps/api/app/tests/test_admin.py
	modified:   apps/api/app/tests/test_ingestion.py
	modified:   apps/api/app/tests/test_persistence_sqlite.py
	modified:   apps/api/app/tests/test_retrieval_answer.py
	modified:   apps/api/app/tests/test_retrieval_infra.py
	modified:   apps/api/config/application.example.yaml
	modified:   apps/web/src/router/index.ts
	modified:   apps/web/src/views/KnowledgeView.test.ts
	modified:   apps/web/src/views/KnowledgeView.vue
	modified:   docs/reports/BLOCKERS.md
	modified:   packages/shared-types/src/chat.ts

Untracked files:
  (use "git add <file>..." to include in what will be committed)
	apps/api/alembic/versions/20260713_0002_add_workspace_mode.py
	apps/api/app/application/business_service.py
	apps/api/app/domain/analytics/
	apps/api/app/domain/workspace/
	apps/api/app/tests/test_metric_dimension_registry.py
	apps/api/app/tests/test_sales_smoke_dataset.py
	apps/api/app/tests/test_source_binding_contract.py
	apps/api/app/tests/test_workspace_foundation.py
	apps/api/data/
	apps/api/scripts/
	apps/api/tests/
	apps/web/src/views/BusinessView.test.ts
	apps/web/src/views/BusinessView.vue
	docs/plans/
	docs/reports/business-workspace/

no changes added to commit (use "git add" and/or "git commit -a")
```

# Business Workspace Batch 3 阶段报告

## 1. 范围与实现结果

本批只实现 Descriptive Analytics Core，验收数据仅来自 Batch 2 独立 Smoke SQLite。
未执行 `git add`、`git commit` 或 `git push`，未连接生产 Oracle/MySQL，未修改 P9
`domain/db/`、冻结 SSE、Knowledge Context/Retrieval/Generation 文件或 Batch 2 已有
Metric/Dimension 含义。

实现链路：

```text
Business question
  -> rule-first AnalyticsPlanner (optional LLM plan fallback)
  -> one shared registry/status + P9 SQL validation path
  -> explicit-column parameterized Smoke query
  -> CanonicalSalesRecord
  -> Decimal-only Statistical Analyzer
  -> apply_result_policy
  -> StructuredAnalysisResult
  -> template / template+LLM / pure-LLM narrative policy
  -> structured API or frozen SSE TableEvent + AnswerDeltaEvent
```

关键保证：

- Rule 与 LLM fallback 的 `AnalyticsQueryPlan` 都调用同一个
  `validate_plan_contract()`，再调用同一个 `build_analytics_query()`。
- Query Builder 直接调用 P9 `domain/db/catalog.py._validate_catalog_sql`；没有复制第二套
  SQL 安全判定。所有 filter 值只进入绑定参数。
- 所有聚合、同比/环比、占比、排序和派生客单价均由 Python `Decimal` 确定性计算；
  `model_dump(mode="json")` 输出字符串数值。
- `avg_order_value` 调用 Batch 2 `DerivedFormula` 的销售额总和/去重订单数，不做行平均。
- 总数量跨单位无换算表时拒绝；分单位统计允许，缺单位行被排除并披露。
- 可空维度进入“未知客户/未知产品/未知区域”并参与排名/占比。
- 生产 Metric/Dimension 的 `pending_owner_confirmation` 状态仍无法通过 production
  validator；本批没有生产绑定通道。

Batch 3 文件：

- `apps/api/app/domain/analytics/planner.py`
- `apps/api/app/domain/analytics/query_builder.py`
- `apps/api/app/domain/analytics/statistical.py`
- `apps/api/app/domain/analytics/narrative.py`
- `apps/api/app/application/business_service.py`
- `apps/api/app/api/chat.py`（仅 Business 分支和结构化业务分析路由；Knowledge 调用保持原样）
- `apps/api/config/application.example.yaml`（仅 `analytics` 块新增 narrative 配置；生产绑定仍 false）
- `apps/api/app/tests/test_analytics_planner.py`
- `apps/api/app/tests/test_analytics_query_builder.py`
- `apps/api/app/tests/test_statistical_analyzer.py`
- `apps/api/app/tests/test_narrative_policy.py`
- `apps/api/app/tests/test_analytics_golden.py`
- `apps/api/app/tests/test_business_analytics_service.py`
- `apps/api/app/tests/test_workspace_foundation.py`（Batch 3 解锁分析/查询后，仅更新旧的能力未开放预期；
  `report_generation` 仍验证 `capability_not_ready`）

## 2. Analytics 契约

冻结模型已落地：`AnalysisType`、`AnalyticsQueryPlan`、`AnalyticsRouterDecision`、
`ChartPayload`、`StructuredAnalysisResult`。计划包含 metric/dimension、时间范围、比较类型、
Top N、参数化 filters 与请求角色；结构化结果包含 KPI、图表、表格、row count、数据截止时间、
source query IDs 和 narrative facts。

主计划称“七段式”，但冻结枚举实际列出八个标题；实现完整保留全部八个，不合并、不省略：

1. 数据范围
2. 核心指标
3. 趋势
4. 排名和分布
5. 数据变化描述
6. 数据截止时间
7. 数据来源
8. 限制说明

因果问题固定返回：

```text
当前版本提供描述性分析，仅展示已发生的数据变化，不对变化原因作因果判断。如需进一步判断，请结合已核实的业务事件和外部证据。
```

该路径在 Planner 阶段终止，不调用 LLM、不生成 SQL。

## 3. 黄金验证

`test_analytics_golden.py` 将 Analytics 结构化输出逐项与 Batch 2 直接 SQL fixture 比较，
包括字符串精度和排序。

| 问题 | expected | actual | 一致 |
| --- | --- | --- | --- |
| 本月销售额 | `33775.89` | `33775.89` | 是 |
| 本月订单数 | `7` | `7` | 是 |
| 最近 12 个月趋势 | 12 行，`2025-01=27887.51`，`2025-12=33775.89` | 同 12 行、同顺序、同精度 | 是 |
| 本月同比 | `8.16%` | `8.16%` | 是 |
| 本月环比 | `25.82%` | `25.82%` | 是 |
| Top 10 客户 | 首位 `C010/Customer 10/35087.18`，共 10 行 | 同值、同排序 | 是 |
| 区域销售占比 | East `34.72`、North `17.40`、South `27.71`、West `20.17` | 同值，总和 `100.00` | 是 |
| 环比下降最多产品 | `P300/Resin A/11448.28/0.00/-11448.28` | 同值，Top N=`1` | 是 |
| unknown 区域 | `未知区域/8603.64/1.33` | 同值并参与占比 | 是 |
| 数量按单位 | `piece=1426.000`、`ton=2528.000` | 同值 | 是 |
| 数量有值但缺单位 | `6` | narrative facts=`6` | 是 |
| 跨单位无换算表 | 拒绝 | `cross-unit quantity aggregation requires a conversion table` | 是 |

额外边界测试覆盖月末、闰年 2 月、跨年同比/环比、Top N 稳定排序、派生客单价
`4825.13` 以及 API JSON 无金额 float。

## 4. Narrative 三方案受控对比

同一条真实 Smoke 结构化结果用于三个模式；LLM 两种模式采用本地受控适配器，并人为加入
12/18 ms 固定等待以使时延可观察。下表的 token 是现有 TokenEstimator 估算值，**不是线上
供应商账单或真实网络延迟**。

| 方案 | 数值一致性 | 本地时延 | prompt tokens | 可测试性 | 结论 |
| --- | --- | --- | --- | --- | --- |
| 确定性模板 | 100%，无改数入口 | `0 ms` | `0` | 最高，逐段/逐数字断言 | 推荐主干 |
| 模板 + LLM 润色 | 受控合法输出 100%；任何数字变化自动回退 | `12 ms` | `168` | 高，模板是 reference | 可选语言润色 |
| 纯 LLM narrative | 受控合法输出 100%；仍必须过同一 Gate | `18 ms` | `281` | 低于前两者，prompt 更大 | 第一版不推荐 |

篡改实验把 `33775.89` 改成 `999.99`：

```text
fallback_used=True
mutated_number_present=False
structured_number_preserved=True
```

因此推荐：确定性模板为默认；模板+LLM 仅用于流畅度，且必须通过段落、禁用词与数字 Counter
一致性校验；纯 LLM 保留实验模式，不作为第一版默认。

禁用词单一代码常量为：`导致/原因是/必须/建议立即/预测/风险很高`。无“证据来源：”
标注时命中即抛 `NarrativePolicyError`；配置示例镜像同一列表。模板本身不含禁用表达。

## 5. 权限与 Audit 验证

同一问题“本月销售额和订单数”：

| 角色 | 返回 Metric | Table columns | Audit |
| --- | --- | --- | --- |
| `admin` | `sales_amount_total`, `order_count` | 两列 | `ok` |
| `viewer` | `order_count` | 仅 `order_count` | `ok/field_access_filtered` |
| `guest` | 无结果 | 无 | `denied` |

guest 实际 Audit 摘要：

```json
{
  "request_id": "manual-guest",
  "db_slot": "sales_smoke",
  "query_type": "descriptive_analytics",
  "slot_keys": [],
  "row_count": 0,
  "outcome": "denied",
  "reason": "access_denied:order_count,sales_amount_total"
}
```

结构化表在离开后端前调用 P9 `apply_result_policy`；非授权 Metric 先从计划移除，结果 KPI、
Chart、Table 与 narrative facts 都基于过滤后的计划生成。`business_lookup` 同样复用 P9
`format_result + apply_result_policy`，viewer 查询订单时只收到
`order_id/sale_date/order_status/company_id`，不收到金额或客户/产品字段。

## 6. Batch 4 API 契约

### 6.1 结构化接口

```http
POST /api/business/analytics
Content-Type: application/json
```

请求：

```json
{
  "message": "本月各区域销售额占比",
  "session_id": "default",
  "narrative_mode": "template"
}
```

`narrative_mode` 可选值：`template`（默认）、`template_llm`、`pure_llm`。角色仍由现有
`resolve_role` 从 API key 解析，不接受请求体伪造。

响应摘要：

```json
{
  "decision": {
    "capability": "descriptive_analytics",
    "confidence": "rule",
    "plan": {
      "analysis_type": "distribution",
      "metric_ids": ["sales_amount_total"],
      "dimension_ids": ["region"],
      "comparison": "none"
    },
    "reason": "rule_match"
  },
  "result": {
    "kpis": [{"metric_id": "sales_amount_total", "value": "33775.89"}],
    "tables": [{
      "columns": ["region", "sales_amount_total", "share_pct"],
      "rows": [["East", "11726.80", "34.72"]]
    }],
    "row_count": 7,
    "source_query_ids": ["analytics-..."]
  },
  "narrative": "【数据范围】...",
  "narrative_mode": "template",
  "fallback_used": false,
  "warnings": []
}
```

金额、数量、比率和 count 在 JSON 中均为字符串；前端不得重新计算或 `parseFloat` 后参与口径。
`generated_at/data_as_of` 为 ISO 8601，时区语义固定 `Asia/Shanghai`。

### 6.2 现有 Chat/SSE 接口

```json
POST /api/chat
{
  "message": "本月销售额",
  "workspace_mode": "business",
  "stream": true
}
```

事件顺序：`start -> table -> answer_delta -> done`；权限过滤或失败时可在 table/answer 之前出现
现有 `warning`。只复用冻结 `TableEvent` 与 `AnswerDeltaEvent`，没有修改 SSE schema。
`workspace_mode` 缺省或为 `knowledge` 时，`chat.py` 仍调用原 `run_chat_stream/run_chat`，
Knowledge Workspace 路径未复制、未改写。

## 7. 手工验证证据（工单 §9）

1. 对 Smoke Dataset 逐条提问十类黄金问题；金额、订单数、12 月趋势、同比/环比、Top 10、
   区域占比、下降产品、unknown 区域、数量分组及缺单位计数均与第 3 节一致。完整自动对拍覆盖
   fixture 全部 11 条 SQL 和跨单位负例。
2. “为什么销量下降”返回第 2 节固定话术，`result=None`、reason=`causal_question_boundary`，
   未调用 LLM 或查询。
3. admin/viewer/guest 同题结果与第 5 节一致；guest denied Audit 已从现有 sink 实际读取。

安全边界补充证据：

```text
production DB driver/connection grep: NO_PRODUCTION_DB_MATCH
data/app.db SHA-256: 6A29B615D9A14C5B448FB58DA8C6AB092C178593B0EB4A848B6A8826FC89D042
P9 domain/db diff: no Batch 3 change
SSE events.py diff: no Batch 3 change
```

初始状态中已有 Retrieval 等无关修改仍存在，本批未覆盖、回退或 stage。

## 8. 自动 Gate

| 检查 | 结果 |
| --- | --- |
| `cd apps/api && .venv/Scripts/python.exe -m pytest` | 通过：`481 passed, 8 skipped, 0 failed/error` |
| Batch 3 专项测试 | 通过：`36 passed`（最终全量计数已包含） |
| 黄金结构化结果 vs SQL fixture | 全部一致 |
| 权限差异化 + denied audit | 通过 |
| Narrative 三方案 + 数字篡改回退 | 通过 |
| `ruff check .` | 通过：`All checks passed!` |
| Batch 3 文件 `ruff format --check` | 通过：`13 files already formatted` |
| 全仓 `ruff format --check .` | **未通过**：同 Batch 2 的 33 个既有越界文件；`223 files already formatted` |
| `git diff --check` | 通过：无输出 |
| Knowledge Workspace 回归 | 全量 pytest 通过；knowledge API 分支未改变 |

全仓 format 是已在 `docs/reports/BLOCKERS.md` 记录并满足三次复现规则的同一基线问题；
本批复跑仍为完全相同的 33 文件，Batch 3 文件不在列表中。格式化它们会违反 §5 允许清单并
覆盖并发工作，因此没有越界修复，也不将 scoped check 冒充全仓 Gate。

## 9. 工单 §10 清单

- [x] 黄金验证全部通过，数值、排序和占比与直接 SQL 一致。
- [x] 禁用词表、固定段落和 narrative 数值一致性 Gate 全绿。
- [x] 权限差异化与 denied audit 正确记录。
- [x] Narrative 三方案受控对比完成并给出推荐。
- [ ] 全量测试 + lint/format 全绿：pytest、lint、Batch 3 format、diff 已绿；全仓 format 被
  既有 33 文件基线阻塞。
- [x] Knowledge Workspace 零回归。

## 10. 遗留问题与停止点

- 生产 Oracle 映射、业务口径和权限配置仍受 Batch 2 五项生产启用 Gate 阻塞；所有生产候选
  Metric/Dimension 保持 `pending_owner_confirmation`。
- 当前只有 Smoke Dataset 执行器；不存在生产 Analytics Adapter、生产聚合 SQL 或 NL2SQL。
- 真实 LLM 供应商时延与账单成本未在本批联网测量；第 4 节明确为受控本地实验。上线前可在不改变
  数值 Gate 的前提下补充供应商观测。
- 全仓 Ruff 格式基线等待 Claude/owner 独立处理。除该既有 Gate 外，Batch 3 交付已完成。

现停止，等待 Claude 复核。
