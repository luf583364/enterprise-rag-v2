# P0 统一对话入口路由实施记录

日期：2026-07-15

## 已完成

- 新增顶层 `WorkspaceIntentRouter`：显式偏好 > 强规则 > 一次受约束 LLM 兜底 > 澄清。
- 冻结顶层标签：`knowledge / analytics / hybrid / clarify`。
- LLM 只允许返回严格 JSON 候选；SQL、表名、答案、工具选择和额外字段会被拒绝。
- 新增 `/api/workspace/route`，旧 `/api/chat` 与 `workspace_mode` 默认行为不变。
- `/dialogue` 增加“自动 / 经营数据 / 企业知识”选择器，前端正则不再拥有顶层决定权。
- Knowledge 继续调用原 RAG Chat；Analytics 继续调用原结构化分析接口。
- Hybrid 生成固定 DAG：确定性分析 → 产品绑定 → 知识证据；运行时复用 Stage 2
  `KnowledgeEnricher`，知识失败时保留确定性分析结果。
- 顶层 `workspace_trace_id` 传入下游请求；Query Log、Audit 与 `workspace.route` Span 可关联。
- 登录用户的 `default_kb_id` 会作为统一入口的知识库默认绑定，读取失败时保留兼容默认值。

## 日志边界

- Span 只保存结构化标签、原因码、规则版本、置信度、fallback 状态和耗时。
- 脱敏 Query 复用 `QueryLogRecord` 清洗器；不记录模型思维链、数据库行或完整证据正文。
- 日志写失败不会改变路由结果。
- 现有配置保留 30 天 Query Log；长期飞轮使用结构化标签与人工纠正数据。

## 验证结果

- 后端全量 pytest：通过（含 8 skip），0 failed。
- 后端 ruff check：全量通过。
- 新增路由、fallback、trace、API 目标测试：20 项通过。
- 前端 Vitest：30 files / 102 tests 全部通过。
- 前端 `vue-tsc --noEmit`：通过。
- 前端生产构建：通过。
- 前端 ESLint：0 error；`ProfileCenterPage.vue` 存在本任务之前的模板缩进 warning。
- `git diff --check`：无空白错误；存在一个与本任务无关的 CRLF 提示。
- 强规则微基准：10,000 次，平均 0.0031ms，P95 0.0034ms；LLM 只在无强规则时调用。

## 启用说明与剩余边界

- `workspace_routing.llm_fallback_enabled=true` 且 GLM 配置有效时才调用 LLM；否则安全降级为澄清。
- Hybrid 的知识检索仍受 `analytics.enrichment.enabled`、产品主数据绑定及知识元数据约束控制；
  关闭时返回纯确定性分析，不能伪装成已完成双引擎分析。
- 当前多轮上下文尚未参与顶层 LLM Prompt；明显追问可由强规则或引擎内部上下文处理，复杂指代
  仍会进入澄清。这应作为下一项 P0 试用优化，而不是在本批引入自由 Agent。
- 未执行 git add / commit / push。
