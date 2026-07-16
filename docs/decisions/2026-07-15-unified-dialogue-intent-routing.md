# ADR: 统一对话入口的分层意图路由

- 状态：Accepted
- 日期：2026-07-15
- 决策人：Owner + Codex

## 背景

当前 `/dialogue` 页面已经统一了承载位置，但前端仍用本地正则在
`/api/business/analytics` 与 `/api/chat` 之间选择。后端 `/api/chat` 则依赖显式
`workspace_mode`，Knowledge Workspace 内部另有 `doc/db/chat/hybrid/clarify` Router。
这导致顶层能力选择缺少单一来源，也无法稳定记录“为什么选择 RAG、经营分析或两者”。

## 决策

新增独立的顶层 `WorkspaceIntentRouter`，只负责输出：

- `knowledge`：复用现有 Knowledge/RAG 管线；
- `analytics`：复用现有 Business Analytics 管线；
- `hybrid`：进入受控的 `HybridExecutionPlan`，先确定性查数，再按实体绑定检索知识；
- `clarify`：返回可点击澄清，不猜测执行引擎。

路由采用“显式用户偏好 > 强确定性规则 > 受约束 LLM 兜底 > 澄清”。LLM 只输出
`WorkspaceIntentCandidate` 封闭 JSON，不生成 SQL、不调用工具、不回答问题。原始 Query 永久保留；
顶层不统一改写 Query，各引擎继续拥有自己的 Query Adapter。

旧请求未携带新路由偏好时继续严格遵循 `workspace_mode`，默认值仍为 `knowledge`。单引擎请求直接
旁路进入原管线，不经过混合合并器。

## 可观测性

顶层与引擎内部共用 `trace_id`，用 OTel 风格 Span 记录规则版本、候选路由、最终路由、原因码、
置信度、是否调用 LLM、校验结果和各阶段耗时。Span 不存原始正文、数据库值或模型思维链。
脱敏 Query 进入现有 Query Log，保留 30 天；结构化统计长期保留。日志失败不得使用户查询失败。

## 取舍

- 不采用纯前端正则：规则会漂移且无法形成统一数据飞轮。
- 不采用自由 Tool Agent：调用顺序、权限边界与失败降级难以审计。
- 不把顶层路由并入 Knowledge Router：两者标签空间不同，且已有 LoRA Shadow 飞轮只评估
  Knowledge 内部五路由。
- P0 不开放任意多工具循环；`hybrid` 只支持已批准的“确定性分析 → 实体绑定 → RAG 证据”。

## 性能目标

- 强规则决策 P95 < 5ms；
- 日志采集与批量写入增量 P95 < 10ms；
- 只有规则不能确定时才调用一次 LLM；
- 单引擎路径不增加 LLM 调用；
- 混合路径任一辅助引擎失败时可降级，不能污染已成功的确定性结果。
