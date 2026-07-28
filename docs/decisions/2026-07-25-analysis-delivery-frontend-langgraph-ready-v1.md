# ADR：Analysis Delivery Frontend LangGraph-ready v1

## 状态

2026-07-26 Accepted for contract design，经 owner 批准。Delivery 的层级归属由
`2026-07-26-five-layer-runtime-delivery-boundary-v1.md` 修订为正式第五层；本文的
Analysis Output、Delivery Plan、View Model、Artifact、Citation、Frontend 和
LangGraph-safe projection 设计继续有效。

该决策只冻结契约和迁移方向，不在本批次切换真实用户答案主链。

## 背景

当前项目已经具备 `VerifiedAnalysisSnapshotV2`，它能够封存已验证的 Claim、Calculation、
Comparison Matrix、Evidence Reference 和 Limitation。但是它不是完整的用户交付协议：

1. 现有 `DeliveryBundle` 仍依赖旧 `VerifiedAnalysisSnapshot`，并使用 `list[dict]`
   表达 KPI、Chart 和 Table；
2. 普通业务明细、时间序列和指标集合没有统一的已验证数据视图；
3. 聊天文本、`TableEvent`、经营分析卡片、报告快照和消息持久化各自拥有部分展示语义；
4. 前端需要从自由文本、旧业务 DTO 和 SSE 事件中推断如何展示，刷新后还可能产生形态差异；
5. 未来迁移 LangGraph 时，如果节点直接读写大对象、框架对象或前端 DTO，会导致 checkpoint
   膨胀、重放不稳定，并把业务契约绑定到编排框架。

项目目标运行时采用五层主链：

```text
Query Routing -> Execution -> Evidence -> Analysis -> Delivery
```

Delivery 是 Analysis 之后的正式第五层。Frontend 是系统边界外的消费端，不是第六层。
Delivery 不得查询数据库、向量库、工具或会话记忆，也不得扩展授权范围。

## 参考项目中吸收的原则

| 参考 | 吸收 | 不吸收 |
|---|---|---|
| LangGraph | typed state、局部 state update、reducer、conditional edge、checkpoint、interrupt | 框架类型进入领域 DTO；把完整 Evidence/表格载荷塞进普通 graph state |
| Evidence.dev | 数据产品按组件组织；同一数据支持文章、报表和仪表盘 | 在展示模板内执行 SQL |
| Dify | 显式 Answer/End 终点；工作流终点拥有确定输出 | 用字符串模板作为最终事实契约 |
| Open WebUI Artifacts | 复杂结果与聊天气泡分离；Artifact 可版本化、可重新打开 | 执行模型生成的任意 HTML/JS |
| LlamaIndex structured output | Schema 约束的模型候选输出 | 未经确定性验证的模型 JSON 直接进入前端 |

## 决策

采用四段稳定对象：

```text
VerifiedAnalysisSnapshotV2
        |
        v
AnalysisOutputEnvelopeV1
        |
        v
DeliveryPlanV1
        |
        v
AnswerViewModelV1
        |
        +--> Chat renderer
        +--> Artifact drawer
        +--> ReportSnapshot / HTML / PDF / XLSX / CSV
```

### 1. Analysis 封口

Analysis 的正式输出为 `AnalysisOutputEnvelopeV1`。它：

- 封装 `VerifiedAnalysisSnapshotV2` 的引用、哈希和 outcome；
- 增加 `VerifiedDataViewV1[]`，表达普通记录表、指标集合、时间序列和比较矩阵投影；
- 为 Limitation 提供稳定 ID；
- 区分 `deliverable`、`deliverable_with_limitations`、`not_ready`、`refused`；
- 不包含布局、CSS、Vue 组件名、HTML 或导出实现。

只有前两个 outcome 可以进入 Delivery。

### 2. Delivery 规划

`DeliveryPlanV1` 只决定阅读顺序和展示形态。每个 section 必须通过
`ContentBindingV1` 引用 Analysis 输出中的 Claim、Data View、Matrix、Calculation、
Limitation 或 Evidence ID。Delivery 不得新增事实、数字、实体、时间范围或引用。

V1 默认使用确定性 Planner。未来可增加 `NarrativeStylistPort` 生成文案候选，但候选必须经过
引用闭包、数字一致性和禁止新增实体检查；验证失败时回退到已验证 Claim 原文。

### 3. Frontend 视图模型

`AnswerViewModelV1` 是前端唯一需要理解的交付形状。它使用可判别联合块：

- `summary`
- `key_findings`
- `metric_grid`
- `data_table`
- `chart`
- `limitations`
- `citations`
- `artifact`
- `actions`
- `refusal`

前端通过 block registry 映射 Vue 组件，不解析 Markdown 来猜表格或图表。未知 block 必须保留
在持久化载荷中，并显示安全的“不支持此内容块”占位，不执行任意 HTML/JS。

### 4. LangGraph-ready 状态

普通 graph state 只保存 checkpoint-safe projection：

```text
AnalysisDeliveryStateV1
  request_ref
  analysis_output_ref
  delivery_plan_ref
  answer_view_model_ref
  lifecycle
  next_action
  reason_codes
  safe_errors
```

完整 Analysis Output、Delivery Plan、View Model 和 Evidence 由 Artifact Store 按引用解析。
领域层不导入 `langgraph`。未来 LangGraph adapter 将领域结果映射为 `Command(update=..., goto=...)`。

Reducer 必须满足：

- Artifact Ref：空值可写入；相同 ID+hash 幂等；同一 ID 不同 hash 冲突；
- lifecycle：单调推进，禁止从 terminal 回退；
- reason codes：稳定去重合并；
- errors：按 error ID 合并，不保存堆栈、SQL、Prompt 或敏感元数据；
- block order：由完整 `DeliveryPlanV1` 决定，不在 reducer 中拼接。

### 5. 运行节点与条件边

```text
analysis_finalize
  | deliverable / deliverable_with_limitations
  v
delivery_plan
  | planned
  v
delivery_validate
  | valid
  v
frontend_project
  +--> persist_delivery
  +--> emit_delivery

analysis_finalize -- not_ready --> bounded_replan
analysis_finalize -- refused --> terminal_refusal
delivery_validate -- contract_error --> terminal_refusal
frontend_project -- unsupported_optional_block --> degraded_delivery
```

Report/Export 是 `AnswerViewModelV1 -> ReportSnapshot` 的受控投影，不重新进入 Execution DAG。

## 数据与安全不变量

1. Delivery 输入只能来自 `AnalysisOutputEnvelopeV1`，不能读取原始 Tool Result。
2. 所有事实块必须具有 `ContentBindingV1`；无绑定内容只能是 UI 标签、操作提示或安全错误。
3. 所有数值必须逐字等于已验证 Claim、Calculation 或 Data View 中的标量值。
4. Citation 由 Evidence 层的唯一映射结果提供，前端不得二次匹配文件名、页码或文本。
5. Delivery 不能扩大 tenant、workspace、role、source、entity、row 或 field scope。
6. 报告、聊天和导出必须基于同一个不可变 View Model/Report Snapshot。
7. 不允许模型生成的 HTML、SQL、脚本或 Vue 组件进入 Answer View Model。
8. 权限、证据验证或引用闭包失败时 fail closed；可选图表不支持时可以 typed degraded。

## 非功能要求

- 同一 `AnalysisOutputEnvelopeV1` 和同一 `DeliveryRequestV1` 必须产生相同 content hash。
- View Model 构造不进行网络或数据源 IO。
- 普通聊天 View Model 建议不超过 256 KiB；大表和完整报告使用 Artifact Ref。
- 前端必须覆盖 loading、empty、partial、refused、permission-denied、error、export-progress。
- 1440/1680/1920 桌面宽度不产生页面级横向滚动；宽表只在表格容器内横向滚动。
- WCAG 2.1 AA：键盘操作、focus-visible、非颜色状态、图表文本/表格替代。

## Feature Flag 与迁移

正式接线时新增：

```text
FF_V2_DELIVERY_VIEW_MODEL_V1
```

要求：

- `.env.example` 和 example YAML 默认 `false`；
- 本地 `.env` 与 local YAML 由 owner 决定是否 `true`；
- disabled：继续现有 SSE、`DeliveryBundle` 和历史消息路径；
- shadow：生成并校验 View Model，但不发给用户；
- primary：发出并持久化 View Model，旧文本仅作为兼容摘要；
- 回滚：关闭 flag 并重启 API，不删除旧消息或快照。

如新增 SSE 事件，必须一次性更新铁律 #10 规定的五个文件和回归测试。

### 当前 D3 Shadow 接线（2026-07-27）

`FF_V2_DELIVERY_VIEW_MODEL_V1` 当前只控制被动、不可见的 Delivery Shadow：

- 仅消费与当前 Evidence RoutePlan ID/revision 完全一致的 Handoff v2；
- Citation Catalog 由 Evidence 发布，Delivery 和 Frontend 不再重建来源映射；
- 生成 `AnalysisOutputEnvelopeV1 -> DeliveryPlanV1 -> AnswerViewModelV1` 后只把
  hash、block/citation 数量、reason code 与耗时写入普通 Trace；
- 任何投影或 Trace 写入失败均被隔离，不改变 Legacy 答案、Citation、SSE 或历史消息；
- 本批次没有 SSE、持久化、Frontend 渲染或 Primary 切换。

因此该开关关闭时完全不构建 Delivery Observer；开启也只产生安全旁路观测。真实
用户交付仍需后续 D4/D5 和独立 Owner Gate。

## 备选方案

### 方案 A：Analysis 直接输出 Markdown

拒绝。Markdown 不能可靠表达表格完整性、图表数据、引用绑定、权限状态和刷新持久化。

### 方案 B：Frontend 直接渲染 Verified Snapshot

拒绝。会把 Claim 排序、指标选择、引用解析和 Limitation 语义复制到浏览器。

### 方案 C：现在直接引入 LangGraph

暂缓。当前先稳定领域契约和 projection；否则框架迁移会与真实答案切换、Delivery 改造同时发生，
难以回滚和定位问题。

## 影响

### 正面

- RAG、DB、分析和报告使用同一交付协议；
- 前端不再依赖自由文本猜测结构；
- 刷新前后显示一致；
- 能在不改领域契约的情况下迁移 LangGraph；
- 报告与聊天共用一个事实来源。

### 代价

- 需要维护 block registry 和版本兼容；
- `VerifiedAnalysisSnapshotV2` 到新输出契约需要显式 adapter；
- Citation 与 Evidence ID 的闭包需要补齐；
- 新旧 SSE 和消息持久化会有一段双写/Shadow 期。

## 参考

- `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`
- `docs/api/verified_analysis_snapshot_v2.md`
- `docs/api/analysis_output_envelope_v1.md`
- `docs/api/delivery_plan_v1.md`
- `docs/api/answer_view_model_v1.md`
- `docs/decisions/2026-07-24-analysis-handoff-runtime-neutral-v1.md`
- https://docs.langchain.com/oss/python/langgraph/graph-api
- https://docs.langchain.com/oss/python/langgraph/persistence
- https://evidence.dev/
- https://docs.openwebui.com/features/chat-conversations/chat-features/code-execution/artifacts/
- https://github.com/langgenius/dify
