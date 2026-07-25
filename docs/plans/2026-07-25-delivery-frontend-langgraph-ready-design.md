# Delivery 与 Frontend LangGraph-ready Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 建立 Analysis→Delivery→Frontend 的版本化结构化输出，并保持未来 LangGraph 迁移时领域契约不变。

**Architecture:** Delivery 作为 Analysis 的交付子边界，只消费 `AnalysisOutputEnvelopeV1` 并确定性生成 `DeliveryPlanV1` 和 `AnswerViewModelV1`。完整业务载荷保存在 Artifact Store，普通 graph state 只保存引用、哈希和安全 projection；Vue 通过 block registry 渲染，不解析自由 Markdown。

**Tech Stack:** Python 3.11、Pydantic v2、FastAPI SSE、Vue 3、TypeScript、Pinia、Vitest、Pytest；后续由独立 adapter 接入 LangGraph。

---

## 目标

在不改变四层主链、不立即引入 LangGraph、不切换真实答案的前提下，建立
Analysis→Delivery→Frontend 的稳定数据协议，使 RAG、DB、描述性分析和报告都可以使用同一套
结构化输出。

## 已确认约束

- 四层主链仍为 `Query Routing -> Execution -> Evidence -> Analysis`；
- Delivery 是 Analysis 的交付子边界；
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
- old/new citation set diff
- latency

不得把完整业务内容写入普通 Trace。

执行：

```powershell
pytest apps/api/app/tests/test_delivery_shadow_v1.py `
  apps/api/app/tests/test_execution_evidence_config_v1.py -q
```

预期：default-off、local-on、disabled rollback、shadow diff 和配置镜像同步通过。

建议 commit：

```text
feat(delivery): add shadow view model comparison
```

### Batch D4：Frontend Block Registry

目标：先在 console 或独立 preview route 渲染 Shadow View Model。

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

建议 commit：

```text
feat(web): add typed delivery block renderer
```

### Batch D5：SSE 与持久化

目标：发布最终 `answer_view`，刷新后恢复同一 DOM。

必须同步铁律 #10 的五个文件。升级 `message-structured-result.v2`，提供 V1 adapter。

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

1. Delivery 作为 Analysis 子边界，而不是第五条数据处理主链；
2. V1 采用确定性文案，LLM Stylist 只保留为后续 Shadow Port；
3. `answer_view` 是最终权威快照，`answer_delta` 只作为兼容预览；
4. 完整报告放在 Artifact Drawer/独立 route，聊天只保留摘要和入口；
5. Primary 切换必须经过 Shadow comparison 和人工冒烟门禁。
