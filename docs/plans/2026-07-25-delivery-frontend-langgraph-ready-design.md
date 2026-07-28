# Delivery 与 Frontend LangGraph-ready Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 建立 Analysis→Delivery→Frontend 的版本化结构化输出，并保持未来 LangGraph 迁移时领域契约不变。

**Architecture:** Delivery 是 Analysis 之后的正式第五层，只消费 `AnalysisOutputEnvelopeV1` 并确定性生成 `DeliveryPlanV1` 和 `AnswerViewModelV1`。完整业务载荷保存在 Artifact Store，普通 graph state 只保存引用、哈希和安全 projection；Vue 通过 block registry 渲染，不解析自由 Markdown。

**Tech Stack:** Python 3.11、Pydantic v2、FastAPI SSE、Vue 3、TypeScript、Pinia、Vitest、Pytest；后续由独立 adapter 接入 LangGraph。

---

## 目标

在不立即引入 LangGraph、不切换真实答案的前提下，建立五层主链中
Analysis→Delivery→Frontend 的稳定数据协议，使 RAG、DB、描述性分析和报告都可以使用同一套
结构化输出。

## 已确认约束

- 五层主链为 `Query Routing -> Execution -> Evidence -> Analysis -> Delivery`；
- Delivery 是 Analysis 之后的正式第五层，Frontend 是系统边界外消费端；
- Analysis 不查询 DB/Vector/Tool；
- Delivery 不增加事实、不修改数字、不生成 Citation；
- Frontend 不解释业务语义、不重算指标、不解析 Markdown 猜结构；
- 所有普通 graph state 只保存引用、哈希和安全 projection；
- 正式接线必须使用默认关闭的 Feature Flag；
- 真实用户主链先 Shadow，再由 owner 决定 Primary。

## 架构

```mermaid
flowchart LR
    A["VerifiedAnalysisSnapshotV2"] --> B["AnalysisOutputEnvelopeV1"]
    E["Evidence CitationCatalogV1"] --> C["DeliveryPlanV1"]
    B --> C
    R["DeliveryRequestV1"] --> C
    C --> D["AnswerViewModelV1"]
    D --> W["Vue Block Registry"]
    D --> M["Message Store"]
    D --> S["ReportSnapshot"]
    S --> X["HTML / PDF / XLSX / CSV"]
```

### LangGraph 迁移后的目标图

```mermaid
flowchart TD
    AF["analysis_finalize"] -->|deliverable| DP["delivery_plan"]
    AF -->|limited| DP
    AF -->|not_ready| BR["bounded_replan"]
    AF -->|refused| TR["terminal_refusal"]
    DP --> DV["delivery_validate"]
    DV -->|valid| FP["frontend_project"]
    DV -->|contract error| TR
    FP --> PD["persist_delivery"]
    FP --> ED["emit_delivery"]
    FP -->|optional block unsupported| DD["degraded_delivery"]
```

领域服务仍返回 Pydantic DTO；只有 LangGraph adapter 负责创建 `Command`。

## 分批实施

### Batch D1：契约冻结

目标：只建立 DTO、shared types、hash/closure tests，不接真实主链。

状态：**2026-07-26 已完成，等待 owner 复核。** 本批没有修改 SSE、消息持久化、
Frontend 渲染或运行时 Feature Flag。

创建：

- `apps/api/app/domain/agent_run/analysis_output.py`
- `apps/api/app/domain/agent_run/delivery_v1.py`
- `apps/api/app/domain/agent_run/answer_view_model.py`
- `packages/shared-types/src/analysis-output.ts`
- `packages/shared-types/src/delivery.ts`
- `packages/shared-types/src/answer-view-model.ts`
- 对应 contract tests

修改：

- `packages/shared-types/src/index.ts`

验收：

- Python/TypeScript union 对齐；
- JSON fixtures 双向兼容；
- 无 `dict[str, Any]`、`list[dict]`；
- 无基础设施或 LangGraph 依赖；
- 引用闭包、hash、outcome 和 Data View Cell 状态测试通过。

执行：

```powershell
pytest apps/api/app/tests/test_analysis_output_contract_v1.py `
  apps/api/app/tests/test_delivery_contract_v1.py `
  apps/api/app/tests/test_answer_view_model_contract_v1.py -q
npm --prefix apps/web run test -- --run src/types/answer-view-model.test.ts
```

预期：所有 contract、round-trip、closure 和 discriminated union 用例通过。

建议 commit：

```text
feat(contracts): define analysis delivery view model v1
```

### Batch D2：纯 Delivery Planner 与 Projector

目标：从已封存 Analysis Output 确定性产生 Plan 和 View Model。

创建：

- `apps/api/app/domain/agent_run/delivery_ports.py`
- `apps/api/app/application/analysis_output_adapter_v1.py`
- `apps/api/app/application/delivery_planner_v1.py`
- `apps/api/app/application/answer_view_projector_v1.py`
- unit tests with fakes

要求：

- 无 IO；
- 相同输入相同 hash；
- RAG/DB/analytics/report fixtures；
- optional chart 失败降级为 table；
- authority/evidence/hash 失败拒绝；
- 不调用旧 AnswerService。

执行：

```powershell
pytest apps/api/app/tests/test_delivery_planner_v1.py `
  apps/api/app/tests/test_answer_view_projector_v1.py -q
```

预期：RAG、DB、analytics、report fixtures 全部通过；optional chart 用例返回 typed degraded。

建议 commit：

```text
feat(delivery): add deterministic delivery planner v1
```

### Batch D3：Shadow 与可观测性

目标：在现有权威答案旁路生成 View Model，只做比较。

实施状态（2026-07-27）：已完成被动接线。Analysis Shadow 仅在正式
`AnalysisDirectiveDecision` 与当前 Evidence 的 RoutePlan ID/revision 一致时使用
Handoff v2；随后以 Evidence 发布的唯一 Citation Catalog 运行确定性 Delivery
Planner 与 Answer View Projector。普通 Trace 只记录 hash、数量、reason code 和
耗时，不记录完整业务 payload。该批次不新增 SSE、消息持久化、Frontend 或 Primary
切换。

新增 Flag：

```text
FF_V2_DELIVERY_VIEW_MODEL_V1=false
```

同步：

- `FeatureFlags`
- `.env`
- `.env.example`
- `application.local.yaml`
- `application.example.yaml`
- 开关同步测试

记录：

- analysis_output_hash
- delivery_plan_hash
- view_model_hash
- planner version
- block counts
- fallback/degraded reason
- citation count（旧主链 citation set 尚未作为类型化输入提供，因此不得伪造 set diff）
- latency

不得把完整业务内容写入普通 Trace。

执行：

```powershell
pytest apps/api/app/tests/test_delivery_shadow_v1.py `
  apps/api/app/tests/test_execution_evidence_config_v1.py -q
```

预期：default-off、local-on、disabled rollback、shadow diff 和配置镜像同步通过。

当前工作树没有受版本控制的根 `.env` 或 `application.local.yaml`；安全模板保持
`false`。需要本机试运行时，由 owner 在实际运行目录把
`FF_V2_DELIVERY_VIEW_MODEL_V1=true` 写入 `.env` 及 local YAML 审计镜像并重启 API；
关闭该开关并重启即回滚到原被动 Analysis Shadow，用户答案链不变。

建议 commit：

```text
feat(delivery): add shadow view model comparison
```

### Batch D4：Frontend Block Registry

目标：先在 console 或独立 preview route 渲染 Shadow View Model。

状态：**2026-07-27 已完成，等待 owner 复核。** 本批只建立类型化前端投影和独立
`/admin/delivery-preview` 契约预览页；由于 D3 Trace 只保存安全哈希与计数，
预览页明确使用本地类型化 fixture，不伪装成实时 Shadow 业务载荷。没有接入 SSE、
消息持久化、真实制品下载或 Primary 切换，这些仍属于 D5。

创建：

- `apps/web/src/components/delivery/AnswerViewRenderer.vue`
- `apps/web/src/components/delivery/blockRegistry.ts`
- 每种 block 的小组件和测试
- `apps/web/src/modules/console/pages/DeliveryShadowPreviewPage.vue`

复用：

- `tokens.css`
- 现有 Citation capsules
- 现有受治理 Table
- ECharts wrapper
- Report Preview Drawer

验收：

- 1440/1680/1920；
- 表格默认换行，内部横向滚动；
- loading/empty/partial/refused/error；
- unknown block；
- 键盘和 screen reader；
- 不使用 `v-html`。

执行：

```powershell
npm --prefix apps/web run test -- --run src/components/delivery
npm --prefix apps/web run build
```

预期：组件状态、unknown block、宽表、引用和 production build 通过。

实际验证（2026-07-27）：

- D4 定向 Vitest：4 files / 10 tests passed；
- 全量前端 Vitest：57 files / 195 tests passed；
- `vue-tsc -b && vite build`：通过；
- ESLint：0 errors；仅保留既有 `ProfileCenterPage.vue` 的 240 条缩进 warning；
- 已覆盖 ready/loading/empty/partial/refused/error、unknown block、Canonical
  `CitationItemV2`、表格完整换行与内部横向滚动、键盘焦点、screen reader 状态和
  `v-html` 禁用；
- 1440/1680/1920 的布局约束由 `min-width: 0`、响应式双栏和表内滚动实现；最终视觉
  冒烟仍由 owner 在浏览器中复核。

建议 commit：

```text
feat(web): add typed delivery block renderer
```

### Batch D5：SSE 与持久化

目标：发布最终 `answer_view`，刷新后恢复同一 DOM。

必须同步铁律 #10 的五个文件。升级 `message-structured-result.v2`，提供 V1 adapter。

状态：**2026-07-27 已完成，等待 owner 复核。** D5 只接入最终
`AnswerViewModelV1` 的 canonical SSE、消息持久化与前端恢复，没有新增查询、
检索、分析或第二条编排链。`DeliveryViewCollectorV1` 是请求级幂等发布边界：
相同 hash 重试只发布一次，不同 hash 冲突 fail closed；未来 LangGraph 的
`emit_delivery_node` 可以复用同一个 `accept/wrap_stream` 协议。服务端消息存储写
`message-structured-result.v2`，V1 table 继续通过适配器读取；前端 live SSE 与
history hydrate 共用同一渲染器，不从 Markdown 猜测结构。

真实运行由 `FF_V2_DELIVERY_VIEW_SSE_V1` 控制，安全默认关闭，并强制依赖
`FF_V2_DELIVERY_VIEW_MODEL_V1`。关闭并重启 API 后，完整恢复旧
text/table/citation SSE 与消息写入路径；旧客户端忽略新事件仍可显示兼容文本。
复合请求不会把某个子结果冒充最终 View Model，投影不可用时显式 warning 并保留
Legacy 答案。

验证结果（2026-07-27）：

- 后端 `apps/api/app/tests` 全量通过；
- D5 SSE/持久化/刷新恢复定向回归 26 项通过；
- 前端 58 个测试文件、199 项测试全部通过；
- 前端生产构建通过；
- Ruff 与 `git diff --check` 通过；
- ESLint 0 error；仍有 240 个既有 `ProfileCenterPage.vue` 缩进 warning，与
  D5 文件无关。

验收：

- live SSE 与 history hydrate DOM 等价；
- citation capsules 不丢失；
- retry/idempotency 不产生两个不同 View Model；
- old client 忽略新事件仍显示兼容文本；
- server-memory primary 只有 server 写消息。

执行：

```powershell
pytest apps/api/app/tests/test_chat_delivery_view_sse_v1.py `
  apps/api/app/tests/test_server_memory_primary.py `
  apps/api/app/tests/test_owned_session_message_store.py -q
npm --prefix apps/web run test -- --run src/stores/chat.delivery-view.test.ts
```

预期：SSE、消息 round-trip、refresh hydrate、legacy compatibility 和 idempotency 通过。

建议 commit：

```text
feat(chat): persist and stream answer view model v1
```

### Batch D6：ReportSnapshot 统一

目标：HTML/PDF/XLSX/CSV 从同一 View Model/ReportSnapshot 生成。

状态：**2026-07-27 已完成实现与兼容性回归，等待 owner 复核。** D6 只增加
`AnswerViewModelV1 -> ReportSnapshot` 纯投影、一次构建四格式导出和正式表格完整性
约束；没有接真实用户主链、没有启用新开关，也没有进入 D7。

要求：

- 不重新查询；
- 不重新计算；
- snapshot hash 进入导出 provenance；
- PDF 表头重复、表格不截断；
- XLSX 冻结表头、格式和来源说明；
- CSV 稳定字段顺序、UTF-8 BOM、中文标题和单位；
- permission/masking 与聊天一致。

执行：

```powershell
pytest apps/api/app/tests/test_report_delivery_snapshot_v1.py `
  apps/api/app/tests/test_export_consistency.py `
  apps/api/app/tests/test_report_xlsx.py -q
```

预期：四种输出共享同一个 snapshot hash，且无二次查询。

实现结果：

- projector 与 render model 各执行一次；
- 四种格式共享 `snapshot_content_hash` 与 `render_input_hash`；
- 预览继续保持原有限行，正式 HTML/PDF 不截断冻结表格；
- 截断的 Answer View 表格 fail closed，不从 Artifact 或数据源补查；
- 脱敏单元格仅导出“已脱敏”，原始值不进入 ReportSnapshot；
- 合同说明：`docs/api/report_delivery_snapshot_v1.md`。

建议 commit：

```text
feat(report): render exports from delivery snapshot
```

### Batch D7：LangGraph Adapter

前六批通过且 owner 批准后再执行。

创建：

- `apps/api/app/orchestration/langgraph/state_v2.py`
- `apps/api/app/orchestration/langgraph/delivery_nodes.py`
- `apps/api/app/orchestration/langgraph/reducers.py`
- checkpoint/replay/interrupt tests

约束：

- Domain/Application 不 import LangGraph；
- state 只存 ref/projection；
- reducer associative、commutative、idempotent；
- node 名称发布后视为持久化 API；
- interrupted thread 迁移前不得重命名/删除节点；
- replay 不重复导出或消息写入，side effect 使用 idempotency key。

执行：

```powershell
pytest apps/api/app/tests/test_langgraph_delivery_state_v2.py `
  apps/api/app/tests/test_langgraph_delivery_replay_v2.py -q
```

预期：checkpoint、resume、replay、reducer 和 side-effect idempotency 通过。

建议 commit：

```text
feat(orchestration): adapt delivery contracts to langgraph
```

## 测试矩阵

| 场景 | Analysis | Delivery | Frontend |
|---|---|---|---|
| RAG 单答案 | Claims + citations | summary/findings/citations | 引用胶囊 |
| DB 订单查询 | record_set | summary/table | 完整换行、表内滚动 |
| 指标分析 | metrics/time_series | metric/chart/table | 图表+可访问表 |
| 混合查询 | claims + record_set | ordered mixed blocks | 同一回答组合展示 |
| 缺少技术标准 | limited/refused | limitations/refusal | 明确缺口，不伪造 |
| 宽表 | data view | horizontal_scroll | 页面不横移 |
| 大表 | artifact ref | preview + action | 分页/抽屉 |
| 刷新 | same hash | persisted view | DOM 等价 |
| 可选图表失败 | deliverable | degraded table | 显示原因 |
| 引用不闭包 | contract error | refused | 安全错误 |

## Owner Gate

在进入 Batch D1 实现前，需要 owner 确认：

1. Delivery 是五层主链的正式第五层，Frontend 是系统边界外消费端；
2. V1 采用确定性文案，LLM Stylist 只保留为后续 Shadow Port；
3. `answer_view` 是最终权威快照，`answer_delta` 只作为兼容预览；
4. 完整报告放在 Artifact Drawer/独立 route，聊天只保留摘要和入口；
5. Primary 切换必须经过 Shadow comparison 和人工冒烟门禁。
