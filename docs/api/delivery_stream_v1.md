# Delivery Stream v1

## 2026-11-05：v2 呈现能力协商

`ChatRequest.delivery_stream_version` 新接受 `delivery-stream.v2`。协商 v2 时，事件 `schema_version` 为 `delivery-stream.v2`，begin 新增 `capabilities`，逐项沿用最终 AnswerView 的能力合同；其它 payload 形状、序号、引用与最终哈希校验不变。新客户端读取两个版本，v2 必须携带能力数组且与最终视图一致，单流不得换版本。请求 v1 时 begin 不序列化该字段；未协商和关闭既有 SSE 开关的兼容行为不变。该变化不增加 Analysis 内容、不修改旧持久结果。前后端需配套加载，详情见[决策](../decisions/2026-11-05-demand-driven-attachment-delivery.md)。

状态：2026-10-20 负责人已批准；实现与本地技术验证完成，共享开发 API 尚未重载，真实业务接入待验。
批准范围见 [ADR](../decisions/2026-10-20-agent-structured-stream-proposal-v1.md)。

## 边界与协商

能力 `delivery-stream.v1` 属于 Delivery，仅只读投影已经核验的 AnswerViewModelV1/V2。
不调用模型、数据库、工具或第二份记忆；原 Evidence 引用、数字、数据范围和权限不变。
复用 `POST /api/chat` 的一次 fetch/SSE 和取消链路，沿用原请求预算与超时。

同时满足以下条件才新增 `delivery_chunk`：

1. `FF_V2_DELIVERY_INCREMENTAL_SSE_V1=true`，并满足原 `FF_V2_DELIVERY_VIEW_SSE_V1` 依赖。
2. ChatRequest 的 `stream=true` 且 `delivery_stream_version="delivery-stream.v1"`。
3. collector 已收到无冲突的合法最终视图与原 `done`。

未协商、开关关闭、非流式 JSON 请求均保持原路径。QA 消费者兼容忽略草稿，保留原文本和完整视图；
智能对话消费者显示独立 `DeliveryDraft`。这不是模型尚未核验时的逐 token 分析流。

## 事件与顺序

公共根字段为 `type="delivery_chunk"`、`schema_version="delivery-stream.v1"`、
`request_id`、`trace_id`、`view_model_id`、`sequence`、`payload`，禁止额外根字段。
当前既有 AnswerView 合同要求 `trace_id=request_id`；草稿保持同一身份。
序号从 1 连续递增，每请求最多 4096 条；先 `start`，再 `begin`，随后各块按原 order 顺序完整交付。

| operation | 内容与提交单位 |
| --- | --- |
| begin | 原视图版本、DeliveryPlan 引用、期望最终 hash、revision、locale/timezone/data_as_of、原 Citation 目录、块 ID/kind/order/total_items；不含未交付值 |
| block_start | 原 binding/citation_ids/visibility 与该块头；正文只有标题，指标只有稳定槽位，表只有列/计数，图只有 categories/series 元数据 |
| text | 既有已验证 summary 的追加文本，每条 1–512 字符；总数按 Unicode code point 计 |
| metric | 一个完整原 MetricItemV1/V2，保留比较、单位、引用和 Decimal 字符串 |
| row | 一个完整原 DataTableRowV1/V2；列集合必须相等，禁止半行与重复 ID |
| chart_period | 连续 index 的一个完整时段，包含全部 series_id/value；禁止半组系列或缺失补零 |
| block | 完整原 key_findings、limitations、citations 或 refusal 块 |
| block_end | 该块接收项数必须等于 manifest；图表此时才交付原 accessible_summary |

上限沿原合同：32 块，64 指标，表预览 200 行/256 列，图 2000 时段/64 系列，2048 引用。
草稿事件无 Artifact/Actions；正式资源和导出操作仍来自最终视图。
严格 DTO 见 `apps/api/app/domain/agent_run/delivery_stream_v1.py`、事件根见
`apps/api/app/schemas/events.py`，前端类型见 `packages/shared-types/src/delivery-stream.ts`。

## 封印、失败与降级

服务端在发出第一条草稿前完成有界投影校验。投影预算超限或 schema 不适配时，
发出 `delivery_incremental_budget_exceeded` 或 `delivery_incremental_unavailable` warning，
退回原完整视图，不发送一半协议。原上游错误、缺少 done、视图冲突不产生草稿。

最终 `answer_view` 仍恰好一次，随后原 `done`。前端验证完整视图与 manifest 的身份、版本、
引用、hash、locale/timezone、每个已收块和值完全一致，才接受为正式结果。
hash 在 begin 中只是期望身份，不证明尚未接收对象完整。
禁止重复/乱序/未知 operation、错请求/块、非法值、错误后内容及最终结果不匹配；按原 SSE 合同错误失败关闭。

停止、错误和无 done 的 EOF 保留已接收内容并标记未完成，禁止正式导出；不自动重试、补数或重连。
客户端断开不代表服务端取消成功，仍沿原取消确认规则。
草稿仅保存在本页请求内存，不写正式历史。完成后保留其 DOM 以免重建图表、详情及输入区；
持久化仍只保存原完整 AnswerView。会话切换不把旧请求事件写进新会话。

图表没有合同内固定轴范围时，先以等价表按完整时段交付，块完成后显示图形，
不编造轴范围或扩大 V2 仅 line 的白名单。没有适用块时不强制创建指标或图表。
网络事件到达即更新，无前端定时播放；服务端 checkpoint 只保障取消与调度，不注入等待。

## 配置、验证与回退

typed 默认 false；`.env.example` 和 example YAML 为 false，本机 `.env` 和 local YAML 为 true，
均包含中文依赖/边界/回退说明。YAML 仅审计镜像，不能替代 `.env`。
本机值是下次加载意图，当前 5100 API 的 OpenAPI 尚无新增协商字段，不能视为已启用。
等待已约定的并行窗口交接后才可重载并开展真实有权限请求；不得因此扩大数据外发。

关闭 `FF_V2_DELIVERY_INCREMENTAL_SSE_V1` 并在交接后重载 API，恢复原完整对象交付。
前端保留兼容消费者即可；无需改表、索引、权限、历史或 Embedding。
代码撤回仅精确撤回本批 diff，不能覆盖并行窗口修改。
技术测试、合成 HTTP 浏览器和真实业务验收证据分别记录在
[同一执行方案](../plans/2026-10-19-enterprise-agent-integrated-execution-plan.md)，不以合成结果替代业务验收。
