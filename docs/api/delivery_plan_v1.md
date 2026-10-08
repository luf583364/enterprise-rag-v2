# Delivery Plan v1

## 1. 目的

`DeliveryPlanV1` 把已验证 Analysis 输出组织成稳定的阅读顺序。它只描述“如何呈现”，不决定
“事实是什么”。

```text
AnalysisOutputEnvelopeV1
+ DeliveryRequestV1
+ CitationCatalogV1
-> DeliveryPlannerPort
-> DeliveryPlanResultV1
```

V1 Planner 必须是同步、确定性、无 IO 的实现。

## 2. DeliveryRequestV1

```text
DeliveryRequestV1
  schema_version = "delivery-request.v1"
  delivery_request_id: ContractId
  request_ref: RequestRef
  surface: "chat" | "artifact" | "report_preview" | "export"
  format: "view_model" | "html" | "pdf" | "xlsx" | "csv"
  detail_level: "concise" | "standard" | "detailed"
  locale: NonEmptyString
  timezone: IanaTimezone
  max_inline_rows: Integer[1..200]
  max_inline_blocks: Integer[1..32]
  requested_at: AwareDateTime
```

这些字段来自 QueryEnvelope、RoutePlan、AnalysisDirective 和受控系统配置的确定性投影。
Delivery 不得通过 LLM 猜测 locale、timezone、权限或导出格式。

## 3. CitationCatalogV1

```text
CitationCatalogV1
  schema_version = "citation-catalog.v1"
  evidence_bundle_ref: ArtifactRef
  items: CitationCatalogItemV1[]

CitationCatalogItemV1
  evidence_id: ContractId
  citation_id: ContractId
  source_type: "table_fact" | "chunk" | "db_row" | "analytics_snapshot" | "temporary_attachment" | "public_web"
  file_id: ContractId | null
  file_name: string | null
  page: integer | null
  table_id: ContractId | null
  source_span: string | null
  preview_text: string | null
```

Catalog 由 Evidence 层的唯一 Citation Mapper 产生。Delivery 只能按 Evidence ID 选择，
Frontend 只按 `citation_id` 展示，不得二次匹配。

`temporary_attachment` 只扩展 `source_type`，附件引用放入现有 `file_id` 定位槽。该 source type 明确表示临时上传附件，不得解释为知识库文件或 chunk。由于没有新增默认为 null 的 DTO 字段，旧 Catalog 的 JSON 和 hash 保持不变。

`public_web` 复用现有定位槽：`file_name` 是搜索结果标题，`source_span` 是已验证的无凭据 HTTPS URL，`preview_text` 是搜索摘要或受限正文预览。它不新增 DTO 字段；摘要级 Evidence 必须保留其 limitation，不能表述为已读取网页原文。

## 4. DeliveryPlannerPort

```text
plan(DeliveryPlanRequestV1) -> DeliveryPlanResultV1
```

```text
DeliveryPlanRequestV1
  schema_version = "delivery-plan-request.v1"
  idempotency_key
  analysis_output: AnalysisOutputEnvelopeV1
  analysis_output_ref: ArtifactRef
  delivery_request: DeliveryRequestV1
  citation_catalog: CitationCatalogV1
```

领域 Port 禁止依赖 FastAPI、Vue、LangGraph、SQLAlchemy、LLM Provider、数据库或向量库。
DTO 只校验自身 lineage、ref/hash 和 outcome 闭包；Planner/Adapter 在收到已解析的
`VerifiedAnalysisSnapshotV2` 后，负责校验 Claim、Data View、Calculation、Matrix、
Limitation、Evidence 与 Citation 的跨 Artifact 闭包。该校验不得隐藏 Artifact IO，也不得由
Frontend 补做。

## 5. DeliveryPlanResultV1

```text
DeliveryPlanResultV1
  schema_version = "delivery-plan-result.v1"
  result_id
  outcome: "planned" | "planned_degraded" | "not_deliverable" | "refused"
  plan: DeliveryPlanV1 | null
  reason_codes: NonEmptyString[]
```

只有 `planned` 和 `planned_degraded` 可以携带 Plan。

## 6. DeliveryPlanV1

```text
DeliveryPlanV1
  schema_version = "delivery-plan.v1"
  delivery_plan_id
  analysis_output_ref: ArtifactRef
  analysis_output_hash: Sha256
  request_ref: RequestRef
  surface
  format
  detail_level
  locale
  timezone
  sections: DeliverySectionSpecV1[]
  citation_ids: ContractId[]
  artifact_policy: ArtifactPolicyV1
  created_at: AwareDateTime
  content_hash: Sha256
```

### Section Spec

```text
DeliverySectionSpecV1
  section_id: ContractId
  kind:
    | "summary"
    | "key_findings"
    | "metric_grid"
    | "data_table"
    | "chart"
    | "limitations"
    | "citations"
    | "artifact"
    | "actions"
    | "refusal"
  label_key: NonEmptyString
  order: Integer[0..31]
  binding: ContentBindingV1
  options: DeliverySectionOptionsV1
```

### Content Binding

```text
ContentBindingV1
  claim_ids: ContractId[]
  data_view_ids: ContractId[]
  comparison_matrix_ids: ContractId[]
  calculation_ids: ContractId[]
  limitation_ids: ContractId[]
  evidence_ids: ContractId[]
```

非 `actions` section 至少有一个绑定。所有 ID 必须存在于 Analysis Output 或 Citation Catalog。

### Section Options

`options` 是按 kind 判别的受控联合，不允许开放 `dict`：

```text
SummaryOptions
  max_claims: 1..8
  show_data_as_of: boolean

KeyFindingsOptions
  max_items: 1..12
  group_by: "none" | "statement_kind" | "subject"

MetricGridOptions
  columns: 1..4
  show_unit: boolean

DataTableOptions
  max_inline_rows: 1..200
  overflow: "horizontal_scroll"
  wrap_cells: boolean
  sticky_header: boolean
  progressive_reveal: boolean

ChartOptions
  chart_type: "line" | "bar" | "stacked_bar" | "donut"
  accessible_table_required: true
  legend: boolean

LimitationsOptions
  initially_expanded: boolean

ArtifactOptions
  artifact_kind: "report"
  open_mode: "drawer" | "route"

ActionOptions
  allowed_actions:
    | "open_artifact"
    | "export_pdf"
    | "export_xlsx"
    | "export_csv"
    | "view_evidence"
```

`chart_type` 只能根据 Data View kind 和列类型确定性选择。模型不得任意选择误导性图表。

## 7. 默认顺序

V1 使用以下稳定顺序，并跳过没有绑定内容的 section：

```text
summary
key_findings
metric_grid
chart
data_table
limitations
citations
artifact
actions
```

针对不同任务：

| 任务 | 默认块 |
|---|---|
| RAG 问答 | summary, key_findings, limitations, citations |
| DB 精确查询 | summary, data_table, limitations, citations |
| 描述性分析 | summary, metric_grid, chart, data_table, limitations, citations |
| 对比分析 | summary, key_findings, data_table, chart, limitations, citations |
| 报告 | summary, artifact, actions, limitations, citations |

这只是按数据形态选择，不包含具体业务 KPI 或行业语义。

## 8. NarrativeStylistPort（后续可选）

V1 不需要 LLM。后续如启用：

```text
style(NarrativeCandidateRequestV1) -> NarrativeCandidateV1
verify(NarrativeCandidateV1, ContentBindingV1) -> NarrativeVerificationResultV1
```

必须默认关闭并 Shadow 运行。验证至少包括：

- Claim ID 引用闭包；
- 所有数字、日期、单位、实体必须来自绑定内容；
- 不得新增 Citation；
- 不得移除 blocking Limitation；
- 不得改变 fact/inference/recommendation 类型；
- 失败时回退 Claim 原文，而不是静默使用模型文案。

## 9. LangGraph Projection

```text
DeliveryStateProjectionV1
  schema_version = "delivery-state-projection.v1"
  idempotency_key
  delivery_plan_ref: ArtifactRef | null
  outcome
  section_count
  next_action:
    | "project_frontend"
    | "project_frontend_degraded"
    | "refuse"
  reason_codes
```

未来 adapter：

```python
def delivery_plan_node(state, runtime) -> Command:
    result = planner.plan(runtime.artifacts.resolve(state["analysis_output_ref"]))
    projection = projector.project(result)
    return Command(
        update={"delivery": projection},
        goto=projection.next_action,
    )
```

以上只是 adapter 形状，领域代码不得导入 `Command`。

## 10. 失败语义

| 条件 | 结果 |
|---|---|
| Analysis outcome 不可交付 | `not_deliverable` |
| Snapshot/ref/hash 不一致 | `refused` |
| 绑定 ID 不存在 | `refused` |
| Citation evidence 不闭包 | `refused` |
| 可选图表无法表达 | `planned_degraded`，移除图表并保留表格 |
| 表格过宽 | 仍 `planned`，表内滚动 |
| 导出能力不可用 | `planned_degraded`，隐藏对应 action 并显示原因 |
| 权限或 scope 失效 | `refused` |

## 11. 验收测试

- RAG/DB/analytics/report 四类默认计划；
- section order 稳定；
- 不同输入顺序产生相同 hash；
- 所有 binding 闭包；
- citation 单一映射；
- 图表降级到表格；
- 过宽表格不改变页面级 layout；
- disabled/shadow/primary 兼容；
- fake planner 可替换，不影响 Analysis；
- Port AST 禁止基础设施和框架依赖。
