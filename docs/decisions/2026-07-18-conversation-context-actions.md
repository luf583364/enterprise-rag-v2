# 对话上下文操作：RAGFlow 式渐进兼容方案

日期：2026-07-18
状态：已实施第一阶段。复用 `ConversationContextTool` 的统一上下文编排由
`FF_V2_SHARED_CONTEXT_TOOL` 与 `FF_V2_CONVERSATION_MEMORY_ACTIONS` 双开关灰度保护；既有链路对新增的封闭动作词保持向后兼容。

## 决策

保留现有 `ChatRequest.history`、`ConversationContextTool`、工作记忆选择器、
`ConversationQueryAgent`、RAG/业务分析路由及冻结的 SSE 契约。新增的不是第二套
记忆系统，而是 `QueryPlan.conversation_action` 这个封闭词表：

- `new_question`：按既有路由处理；
- `continue_topic`：沿用已有改写和检索；
- `recall_user` / `recall_assistant`：由 `ConversationHistoryExecutor` 直接读取会话原文，
  不调用模型、不检索、无引用；
- `verify_previous_answer`：以会话中上一条用户问题重新执行受治理检索；
- `correct_previous_answer`：同样重新执行该问题，并将用户的否定反馈写入既有待审核 Bad Case 队列；
- `clarify`：没有足够上下文时按既有澄清链路返回。

这模仿 RAGFlow 将原始对话、当前工作记忆与长期记忆分层的思想，但不引入新的
Agent 框架或向量化聊天记录。当前会话原文仍是“刚才问了什么”的唯一事实来源。

## 安全边界

小模型只可在规则未命中时输出受 Pydantic 校验的结构化 `QueryPlan`。它不能生成答案、
SQL、工具参数、权限参数或记忆内容。若它判断为“核验/纠错”，实际被重新检索的文本
强制取自服务器已收到的会话历史，而不采用模型给出的 `effective_query`。

用户纠错只创建 `pending` Bad Case，绝不立即写入提示词、检索索引或训练集；后续仍需
经过既有人工审核和 frozen-eval 隔离检查。

## 数据流

```text
用户消息 + 当前会话 history
  -> ConversationContextTool（recent window + working memory + QueryPlan）
  -> conversation_action
     -> recall_*：ConversationHistoryExecutor
     -> verify/correct：上一条用户问题 -> 原有 RAG/DB 路由
     -> new/continue：原有 RAG/DB 路由
  -> 原有 SSE 事件序列 / 可观测性 / Bad Case 队列
```

## 非目标与后续门槛

本阶段不把所有聊天写入向量库、不新增跨会话用户画像、不改变 Session API 的单写入规则，
也不让记忆绕过知识库绑定、行级权限或数据库治理。跨会话长期记忆只有在明确数据保留期、
用户可查看/删除、用户与租户隔离、敏感信息规则及人工验收题库完成后，才允许作为独立批次。

回退方式：关闭 `FF_V2_CONVERSATION_MEMORY_ACTIONS`（或 `FF_V2_SHARED_CONTEXT_TOOL`）后，现有请求历史和旧工作记忆链路保持可用；
所有新增语义分类失败都会退回原有规则或澄清流程，不能默认转向知识库检索。

## 2026-10-14：既有合同内保真修复

负责人本轮明确：纯答案反馈重查原问题；显式主体或条件替换属于 `continue_topic`，
不使用 `correct_previous_answer` 覆盖当前输入。沿既有用户历史重建连续的单主体、
单显式年份替换；多主体或“母公司/子公司”无法确定具体对象时澄清。助手猜测不参与重建。
名称只表达用户请求，授权与主体/来源绑定继续由原路由校验；没有新路由优先级或跨层字段。

`pass_through` 只允许首尾空白差异。模型补全须保留当前非指代请求的原文字序，
属性、数值、单位、否定不能被改写丢掉；无效候选由现有原句回退或澄清处理，不增加调用。
该检查是保守的文本保真闸门，不宣称能证明任意新增文字的语义正确性。

用户历史不再生成仅保留标识的摘要；改写/理解提示词在原2000字符总预算内使用完整的
所选用户轮次，助手仍使用既有压缩。无法容纳所选依赖时停止本次模型请求，不截断用户条件。
复用原失败/澄清合同、权限与出网检查；没有增加开关、索引、独立记忆或 Executor 职责。
真实会话加载状态与验收范围见当日[保真修复报告](../reports/2026-10-14-query-router-fidelity.md)。
