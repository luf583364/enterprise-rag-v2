# 交付偏好来源最小增量（后续独立合同提案，本轮不实施）

状态：Deferred / Proposed（2026-10-25 负责人确认）。仅解决自动默认 answer 与用户明确选择 answer 不可区分的问题。
不授权实施，不增加业务分析、Excel 生成、模型用途或数据外发能力。
本提案移出本轮路由修复阻塞项，仅保留为后续独立合同增量，不创建相关开发任务、请求/Envelope 字段或开关。
本轮状态为“现有合同内修复与独立验收完成；共享服务部署待安排。”下方内容仅为保留的方案参考。

## 已验证的问题

`apps/web/src/api/business.ts` 普通对话自动填 `delivery_preference="answer"`；
`ChatRequest` 同字段也默认 answer。`DeliveryPreference` 仅含 mode、stream、export_formats，
`QueryEnvelopeService` 复制这些字段后，无法得知 answer 是自动默认还是用户明确选择。
因此本次修复可保留自然语言的分析/Excel 诉求，却不能承诺所有第三方客户端主动指定 answer 的优先级。
单靠字段是否出现也不够，因为现有前端总是发送该字段。

## 建议的最小增量

1. 在聊天请求增加可选 `delivery_preference_origin: "automatic" | "user_explicit"`。
   新前端自动值发送 automatic，仅真实用户选择才发送 user_explicit。
   旧客户端缺省按 automatic 兼容；不得从模型输出推断该来源。
2. QueryEnvelope 的 DeliveryPreference 增加对应 `origin`，纳入原 envelope hash、回放投影与版本校验。
   版本采用仓库既有向后兼容机制，合并前由合同负责人确认适用版本，不能静默改变旧 hash。
3. automatic 允许已验证自然语言覆盖默认 mode；user_explicit 与自然语言发生实质冲突时，
   使用现有 objective 澄清，不静默选择任何一方。格式并集只适用于无冲突的肯定请求；
   明确“不要导出”与客户端导出偏好冲突时同样澄清。
4. RoutePlan/Execution/Delivery 仍消费已有 delivery_intent；不增加下游字段。
   origin 只表示偏好来源，不能提升认证、数据范围、工具准入或报告权限。

## 修改面与验证

- 请求：`apps/api/app/schemas/chat.py`、`packages/shared-types/src/chat.ts`、聊天请求消费者和
  `apps/web/src/api/business.ts` / `apps/web/src/api/chat.ts`。
- Query Routing：QueryEnvelope 合同、入口适配/服务端 builder、规范化 hash/replay、
  `domain/agent_run/understanding.py` 交付合成与对应校验。
- 文档：query_envelope_v1、semantic_task_context_v1 及运行手册。
- 门禁：旧客户端兼容；自动 answer + Excel；显式 answer 与明确报告冲突；显式 report 无报告权限；
  明确禁止导出；非法 origin；来源/hash 篡改；回放旧版本；关闭后的兼容行为。
- 若按新能力批准上线，遵守 AGENTS 的默认关闭开关、四处配置镜像与灰度/回退要求；
  本提案阶段不创建开关、不改 `.env`。回退保留原三字段形状，不猜测旧请求的用户选择。

## 后续独立审阅参考（非本轮待办）

候选兼容规则为“旧客户端缺省 automatic；新客户端显式选择冲突时澄清”，尚未批准或实施。
当前无法完整区分第三方客户端自动默认 answer 与用户主动选择 answer 的来源及冲突优先级，不能宣称该语义已完成。
本轮修复已结项，不依赖这项增量；不因保留本提案启动下一轮任务。
