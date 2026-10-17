# 普通知识问答的业务日期分级规则

状态：2026-10-12 用户明确批准“采用分级规则，恢复普通知识问答”。

仅无时间、最新状态、政策有效性、统计要求的 `knowledge.question_answer`，可使用有权限、已发布、固定版本的文档内容回答。业务日期仍为 unknown，禁止生成审核日期或将发布日期替代业务日期。回答必须逐项引用，并明确“业务日期未审核；回答仅描述所引文档，不代表当前状态或政策有效性”。

沿用 Execution -> Evidence -> Analysis -> Delivery：受信的请求绑定构造器在满足规则时写入 Freshness.reason_code `DOCUMENT_CONTENT_DATE_UNREVIEWED`；Evidence 仅允许这一项日期限制参与内容覆盖，其他限制、冲突、权限及版本校验仍拒绝；Analysis 保留限制；Delivery 显式展示文档内容范围。无 DTO 字段或 SSE 结构变化。

请求的原文、解析后问题和结构化时间约束均参与判定；时间敏感或业务目标保持原严格规则。完整修订文本能力不在本次切换范围内。

开关 `FF_V2_KNOWLEDGE_UNDATED_CONTENT_V1` 默认 false；本地验证 true，依赖现有多目标知识执行链。重启 API 生效；置 false 并重启恢复原严格行为。不得影响出网、资料用途许可、来源绑定或证据引用校验。
