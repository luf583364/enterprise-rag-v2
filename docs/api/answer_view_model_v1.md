# Answer View Model v1

## 2026-12-22 知识库和附件的短事实排版

普通单目标知识问答与逐主体问答共用短事实排版。同一主体、同一维度下，连续三条及以上简短事实默认分点。已经识别的分点、纯文字要求优先。已有编号、章节、表格和长段落保留独立结构。记录检索、原始签名文本和引用编号不变。

知识库相邻行在原有合表条件下，若仅列序不同，还须同时具备相同的文件 ID、表 ID、首列和完整唯一列名（含单位），且用户未要求保留原序。按首行列名排列后续值，引用仍随原行。已转为表格的旧版键值列表在 Markdown 中也按同一列序呈现。

附件聊天沿用 `attachment-demand-output.v1`。Delivery 仅将范围、维度、证据一致的连续无标题短事实按同一阈值编入无标题的 `key_findings`，每块最多 12 项。标题、条款、备注、表格、结论和建议隔开各组。每项保留原文、主张 ID 和引用。前端按服务端提供的分组渲染，不从正文重新推断。附件侧未收到独立的文字排版偏好时，依据已核准的文档结构呈现。

## 2026-12-17 知识问答去重与结论顺序

同一目标、主体、维度和连续正文段内，重复的普通陈述只展示第一次，保留每条陈述原有的引用编号，按首次出现顺序去重。仅忽略首尾空白和末尾一个中文句号。分节、步骤、业务行、表格及要求逐条或原顺序展示的内容不做这种合并。多主体问答只有在每个主体各自核验通过同一条陈述、正文明确点名所有主体、维度和核验状态一致时，才可共同展示。主体比较、缺项、条件或文字有差异时保留原有区分。

明确标注的独立结论可移到同一范围的依据、背景、数据或表格之前。步骤、未标注的正文和明确的顺序要求优先保留。时效与缺项提示仍按原规则呈现。两份文档间的百分点差值由 Analysis 在核验的计算陈述中先给差值再给两个原值。Delivery 不重算、不改写已签名内容，流式文字和 AnswerView 共享展示顺序。引用编号随原证据走，因此首条可见引用不一定是 1。

## 2026-12-16 知识问答的表格与引用

逐主体事实问答根据已核验的内容选择阅读方式。单个短事实直接回答，三个及以上简短单行事实默认分点。简短的多主体对照可以共用表格。遇到多条结论、长段落、步骤或内嵌表时，按目标和主体分节，原有步骤顺序及每条引用保持不变。同一目标下相同的时效说明只展示一次，主体缺口仍在对应主体下说明。业务日期待审核与事实缺失分别处理。

用户明确要求分点或纯文字时，简单的已核实表格可以逐行列出列名、完整值和依据。复杂标记、无法确定逐行引用的旧表以及展开后超过正文容量的内容保留原有可表示形式。分组核对引用中的来源类型、文件和表标识，已有定位信息不一致的行不可合并。无文件和表标识的旧引用沿用原有分组约束。

同一目标、主体、维度内，连续且标题、列和单位一致的已核实行共用一张表。每行只使用该行已核实的引用，存在分组表头时保留其上下文。独立来源、不同条件、歧义行及无法证明逐行来源的旧文本继续使用保守投影。行分组由 Delivery 负责，Markdown 和结构化表格共用分组结果。保留原始签名投影的文字和哈希。未新增 SSE 字段或引用类型。

Web 数值列的表头与单元格采用一致的对齐方式，并给引用角标留出空间。流式传输结束后移除接收进度文字，保留已渲染节点及中断提示。笼统的执行拒绝不能推断为账号缺少业务权限。知识库范围、版本或来源证明核验失败时单独提示，真实拒权仍按权限类提示。

2026-11-05 增补：新附件结果通过现有 `capabilities` 中的 `attachment-demand-output.v1` 声明按请求呈现。消费者尊重 `order/label/visibility` 和块类型，不补缺失栏目，不凭附件来源套报告。旧视图保留原合同。正文、复制及历史使用同一视图；就绪产物才有实现了的操作。见[版本与回退](../decisions/2026-11-05-demand-driven-attachment-delivery.md)。

## 1. 目的

`AnswerViewModelV1` 是 Delivery 输出给 Web、消息持久化和报告投影的唯一结构化视图模型。
它是完整快照，不是数据库游标，也不是自由 Markdown。

## 2. 顶层 Schema

```text
AnswerViewModelV1
  schema_version = "answer-view-model.v1"
  view_model_id: ContractId
  delivery_plan_ref: ArtifactRef
  request_id: ContractId
  trace_id: ContractId
  status: "ready" | "partial" | "refused" | "failed"
  locale: NonEmptyString
  timezone: IanaTimezone
  data_as_of: AwareDateTime | null
  blocks: AnswerBlockV1[]
  citations: CitationItemV2[]
  artifacts: ArtifactDescriptorV1[]
  capabilities: DeliveryCapabilityV1[]
  reason_codes: NonEmptyString[]
  created_at: AwareDateTime
  content_hash: Sha256
```

`blocks` 最多 32 个。普通聊天完整 payload 建议不超过 256 KiB；大表只保留 preview 与
`artifact_id`。

## 3. 通用 Block

每个 block 均包含：

```text
BaseAnswerBlockV1
  block_id: ContractId
  kind: BlockKind
  label: string | null
  order: Integer[0..31]
  binding: ContentBindingV1
  citation_ids: ContractId[]
  visibility: "primary" | "secondary" | "details"
```

`citation_ids` 必须来自顶层 `citations`，并且映射到 binding 中的 Evidence ID。

## 4. 可判别联合

### SummaryBlockV1

```text
kind = "summary"
headline: string | null
body: string
```

`body` 来自已验证 Claim 原文或已通过 Narrative Verifier 的候选文案。

普通知识问答以 Analysis 核验通过的 claim 及其顺序为定稿。Goal Delivery 将独立成段的纯文本表格投影为 `data_table`。同一目标、主体和分析维度内，标题和表头一致的相邻行合并展示，每行沿用其 claim 的原始引用。旧格式中，有标题且每项均为“标签：值”的列表也可按两列展示。一个旧 claim 引用了多份来源、只能确定整张表的出处时，保留表级引用。流程、用户点名要的列表和含富文本的单元格保留原文格式。兼容文本保留已核验的 Markdown 和引用编号，已有消息按保存的视图恢复。文档业务日期未经审核时，正文前提示资料的时效限制。

当所有目标均可交付、唯一限制为文档业务日期未经审核时，Answer View 保留 `partial`，在 `reason_codes` 附加 `GOAL_DELIVERY_DOCUMENT_DATE_ONLY`。聊天页显示“已按文档作答 · 有效性待确认”。内容覆盖不足或旧快照缺少这一标记时，仍显示“部分交付”。关于现行有效性的提问继续走原有时效核验。

### KeyFindingsBlockV1

```text
kind = "key_findings"
items:
  finding_id
  text
  statement_kind:
    | "fact"
    | "calculation"
    | "comparison"
    | "inference"
    | "recommendation"
  claim_id
  citation_ids[]
```

Frontend 必须用显式文本标记 inference/recommendation，不能只靠颜色。

### MetricGridBlockV1

```text
kind = "metric_grid"
items:
  metric_id
  label
  value: ScalarValue
  formatted_value
  unit
  trend: "up" | "down" | "flat" | "unknown"
  comparison_text: string | null
  claim_id: ContractId | null
  calculation_id: ContractId | null
  evidence_ids[]
```

`formatted_value` 只允许确定性本地化格式化，不得改变原始 value。

### DataTableBlockV1

```text
kind = "data_table"
data_view_id
columns:
  column_id
  label
  value_type
  unit
  width_hint: "compact" | "normal" | "wide"
rows:
  row_id
  cells:
    column_id
    value
    formatted_value
    status
    citation_ids[]
row_count
preview_row_count
overflow = "horizontal_scroll"
wrap_cells = true
sticky_header = true
artifact_id: ContractId | null
```

规则：

- 内容默认换行并完整显示；
- 宽度超过容器时，只在表格下方出现横向滚动条；
- 不允许单元格省略号作为唯一访问方式；
- 大表 preview 后通过 Artifact/分页读取，不把所有行塞进聊天消息；
- 列标题来自受控 semantic label，不由前端翻译物理字段。

### ChartBlockV1

```text
kind = "chart"
chart_type: "line" | "bar" | "stacked_bar" | "donut"
title
unit
categories[]
series:
  series_id
  label
  values: ScalarValue[]
  data_view_id
  evidence_ids[]
accessible_summary
accessible_table_block_id
```

图表必须有标题、单位、范围、图例和可访问表格替代。不得只靠颜色表达系列或状态。

### LimitationsBlockV1

```text
kind = "limitations"
items:
  limitation_id
  code
  message
  severity
```

blocking limitation 不得折叠或隐藏。

### CitationsBlockV1

```text
kind = "citations"
citation_ids[]
display: "capsules" | "numbered_list"
```

引用胶囊来自顶层 Citation，不从回答文本重新解析 `[1]`。

### ArtifactBlockV1

```text
kind = "artifact"
artifact_id
artifact_kind: "report"
title
status: "pending" | "ready" | "failed"
open_mode: "drawer" | "route"
```

完整报告使用独立 Artifact 区域，聊天中只显示摘要和入口。

### ActionsBlockV1

```text
kind = "actions"
actions:
  action_id
  action_type
  label
  enabled
  disabled_reason
  target_artifact_id
```

Frontend 不根据 route 或权限自行推断 action；后端显式给出 enabled/disabled reason。

### RefusalBlockV1

```text
kind = "refusal"
title
message
reason_code
recoverable
suggested_actions[]
```

不得暴露内部策略、SQL、Prompt、堆栈或未授权资源名称。

## 5. CitationItemV2

```text
CitationItemV2
  schema_version = "citation-item.v2"
  citation_id
  evidence_id
  source_type: "table_fact" | "chunk" | "db_row" | "analytics_snapshot" | "temporary_attachment" | "public_web"
  file_id
  file_name
  page
  table_id
  source_span
  preview_text
  score
```

相较现有 `CitationItem`，V2 必须增加 `evidence_id`，从而形成：

```text
Block -> Claim/DataView -> Evidence ID -> Citation ID -> Source locator
```

这是后端唯一映射链。Frontend 只展示，不重新关联。

`temporary_attachment` 只扩展 `source_type`，并使用现有 `file_id` 定位槽承载附件引用。Frontend 必须依据 source type 展示为“上传附件”，不得将其解释为知识库文件。未增加默认 null 字段，因此旧 AnswerView JSON/hash 保持不变。

`public_web` 复用 `file_name=title`、`source_span=url`、`preview_text=snippet/受限正文预览`。执行结果必须把搜索排名保留到 Evidence；直接联网问答由 Analysis 按当前问题选取相关的证据原文要点，不能把搜索第一条固定当作答案（2026-10-27 修复）。每个要点须通过原有 `exact_excerpt` 核验；标题与 URL 仍仅由 Evidence 的单一引用目录提供。无相关可靠证据明确无法确认，不回退无关片段。Frontend 只能把它展示为公开网页来源；`PUBLIC_WEB_SNIPPET_ONLY` 等 limitation 必须原样保留，不能把搜索摘要标成网页原文。

## 6. ArtifactDescriptorV1

```text
ArtifactDescriptorV1
  artifact_id
  kind: "report"
  version
  title
  status
  snapshot_ref: ArtifactRef
  available_formats: ("html" | "pdf" | "xlsx" | "csv")[]
  created_at
  expires_at: AwareDateTime | null
```

导出必须基于同一 Report Snapshot，禁止导出时重新查询数据。

## 7. 实时传输与持久化

### V1 建议

保留现有 `answer_delta` 作为兼容的临时文本预览，新增一个最终权威事件：

```text
type = "answer_view"
view_model: AnswerViewModelV1
```

收到 `answer_view` 后：

1. Frontend 使用它替换临时文本展示；
2. Pinia 保存当前 turn 的 View Model；
3. Server Message Store 持久化相同 View Model；
4. 刷新时直接恢复 View Model，不重跑 Delivery，不从 Markdown 重建结构；
5. 旧客户端忽略未知事件并继续显示兼容文本。

多目标交付在正文之前通过 `route.flags.answer_view_expected` 告知客户端是否准备结构化视图。
为 `true` 时，对话页保留兼容文本，正文从结构化事件开始展示一次；若本轮结束或中断时只收到文本，则展示已收到的文本。
为 `false` 时直接流式展示文本。回放缺少此字段的旧 `multi_goal_delivery_v1` 事件时，沿用等待结构化正文的逻辑。

如果实施该事件，必须同步更新：

- `apps/api/app/schemas/events.py`
- `packages/shared-types/src/events.ts`
- `apps/web/src/types/events.ts`
- `apps/web/src/utils/sseParser.ts`
- 对应 SSE 回归用例

### 消息持久化

建议发布 `message-structured-result.v2`：

```text
MessageStructuredResultV2
  version = "message-structured-result.v2"
  answer_view_model: AnswerViewModelV1
```

V1 table blocks 继续可读。迁移期间：

- 写入 V2；
- 读取 V1 时使用 legacy adapter；
- 不从历史文本猜测缺失 block；
- idempotency 比较包含 View Model content hash。

## 8. Frontend 组件边界

```text
AnswerViewRenderer
  -> blockRegistry[kind]
      -> SummaryBlock
      -> KeyFindingsBlock
      -> MetricGridBlock
      -> GovernedDataTableBlock
      -> AccessibleChartBlock
      -> LimitationsBlock
      -> CitationCapsulesBlock
      -> ArtifactCard
      -> DeliveryActions
      -> RefusalBlock
```

组件只接收对应 block DTO。任何组件不得：

- 请求数据库、向量库或工具；
- 重新计算 KPI；
- 根据文本猜 Citation；
- 解释物理字段名；
- 注入 `v-html` 或执行任意脚本；
- 修改 block 的事实值后再导出。

## 9. 页面信息层级

聊天回答默认阅读顺序：

1. 状态与数据截止时间；
2. 一句话结论；
3. 关键发现或指标；
4. 图表/表格；
5. 限制与缺失信息；
6. 引用；
7. 报告和导出操作。

复杂报告在右侧 Drawer 或独立 route 打开；聊天气泡不展开完整长报告。

## 10. 响应式与可访问性

### Desktop 1440/1680/1920

- Answer 宽度服从现有 `--workspace-readable`；
- Metric Grid 最多 4 列；
- Chart 最小宽度 420px；
- Table 容器 `max-width: 100%`、`overflow-x: auto`；
- 页面根节点禁止因 block 产生横向滚动。

### Tablet/Mobile

- Metric Grid 2/1 列；
- Chart 和 Table 单列；
- Artifact Drawer 在 720px 以下全屏；
- 操作按钮使用可换行底栏；
- 表格横向滚动必须可键盘聚焦并有可访问说明。

### 状态

每种 block/renderer 必须覆盖：

- loading
- ready
- empty
- partial
- refused
- permission_denied
- failed
- export_progress
- unsupported_version

## 11. 验收测试

- discriminated union 类型穷尽；
- unknown block 安全降级；
- 不使用 `v-html`；
- 1440/1680/1920 无页面级横向滚动；
- 长文本单元格完整换行；
- 宽表内部滚动条可见；
- 引用胶囊刷新前后一致；
- View Model V2 消息 round trip；
- SSE live 与 history hydrate DOM 等价；
- 图表有可访问表格；
- 键盘、focus-visible、screen reader label；
- HTML/PDF/XLSX/CSV 使用同一 snapshot hash。
