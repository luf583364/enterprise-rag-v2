# 服务端内部交接合同

2026-12-21 的 [自然月答复要求](../../docs/api/route_plan_v6.md) 仅在服务器语义候选、v6 目标及内部 Analysis 结果间传递。客户端没有新的可写字段，SSE 继续使用原文本及引用事件。

知识概览的可选 `overview_points` 随服务器保存的候选和 Goal 传递。缺省字段保持原哈希；补查只接受原计划绑定的缺项。详见[多目标路由合同](../../docs/api/multi_goal_routing_v1.md)。

2026-10-17 已批准完整版本的内容/时效分离：内部语义候选和 GoalSpecV2 可选
`document_answer_purpose=document_content|business_validity|null`，null 在候选/Route 中省略以保持旧哈希。
全文 `goal-revision-blob-proof.v3` 明确 date_basis=document_content_only，审核与审核哈希均 null，
unknown freshness + DOCUMENT_CONTENT_DATE_UNREVIEWED；V1/V2 的日期审核不变。
原权限、版本、解析完整性和 Citation 身份不变；Evidence 与 Analysis 核对用途及正式约束，
Delivery 不得丢失日期限制，总体 partial。复用原无日期内容与全文开关；不导出为客户端可构造权限。
规范与回滚见[多目标合同](../../docs/api/multi_goal_routing_v1.md)。

2026-10-17 已批准的请求内文档范围：内部 AuthorizedScopeGrantV3 的可选版本化扩展
`document_scope_derivation` 使用 `goal-document-scope-derivation.v1`，包含父 KB QUERY Grant、
授权目录快照及精确逐目标 source/KB/document/Release/revision/hash 配对，参与子 Grant hash。
旧路径无扩展时省略该字段，旧序列化/哈希不变。Execution/Evidence 重验，
全局注册表/实时守卫不变；不在 `src/` 导出父授权、目录证明或新的前端输入。
规范类型在 `apps/api/app/domain/query_routing/scope_grant.py`，兼容/回滚语义见原分析质量 ADR。

2026-10-17 A2.1：全文集合 kb_document_full_text.v1 显式接受纯文本嵌套文档 V1 和
`kb-revision-document.v2`（PDF/DOCX）；后者带解析器/版本、完整单元数和逐分段物理位置。
Evidence 的 `goal-revision-blob-proof.v2` 绑定原版本哈希、解析产物 manifest 与本次读取回执。
公开 Citation/SSE 字段和 source_type 不变，PDF page、DOCX body/paragraph、table_id/source_span
均沿原 Citation mapper 传递，前端不得重建映射。配置及边界见原分析质量 ADR 的 A2.1。

分析质量增强复用 GoalAnalysisBatch / GoalDeliveryProjection 的原字段和版本。
`KNOWLEDGE_ANSWER_INCOMPLETE` 是内部完整性限制；有限回答的总体状态必须为 partial，
不能以事实 verified 或条目 ready 表示任务完整。strict 的纯缺项失败不连带隐藏独立成功目标；
其它核验/安全失败保持原规则。具体封闭原因集合与兼容语义见
[多目标合同](../../docs/api/multi_goal_routing_v1.md)和
[分析质量决策](../../docs/decisions/2026-10-17-analysis-quality-and-bounded-calls-v1.md)。
不导出模型覆盖检查的原始输出，不新增公开 SSE 字段。

已选文档内容归纳/比较沿用 GoalAnalysisRequestV4、GoalAnalysisBatchV2 及原 Citation 合同；
消费原 summary/comparison 意图，联合结论不得伪装成 V3 的单主体 SubjectFactResult。
`FF_V2_GOAL_DOCUMENT_SYNTHESIS_V1` 关闭时保留原汇总行为、比较不可用；详见上述决策。

`src/` 中的公开 Chat/SSE 类型不包含服务端授权证明或完整证据正文。

业务记录的 `missing_fields` 与 `RESULT_TRUNCATED` 在 Evidence → Analysis → Delivery 中保留。
条目可用不代表任务完整：有已知字段缺项或截断时，原合成交付 outcome 为 partial，
保留已有记录与 Citation；依赖完整回答的报告为 blocked。知识答案已有的
`KNOWLEDGE_ANSWER_INCOMPLETE` 同样不能作为完整报告的前提。
该修复只消费既有字段，不新增公开 SSE 类型；未证明的集合完整性和字段原因不得推断。

目录依赖回答增加的 `goal-document-evidence-view.v5`、`goal-analysis-request.v5`、
`goal-delivery-request.v4` 是服务端内部合同。规范 schema 来自
`apps/api/app/domain/agent_run/goal_catalog_analysis_request.py`，字段与兼容语义见
[合同说明](../../docs/api/catalog_dependent_answer_v1.md)。

这些类型不作为前端可构造/提交的请求导出，也不新增 SSE 字段。前端继续消费原有
AnswerDelta、引用与受控交付视图；如未来需要公开投影，应另行定义不含内部证明的 DTO。

订单范围查询增加 `order-range-query.v1`、`order_range_records.v1` 和业务 Evidence / Analysis /
Delivery v2。规范见 [内部合同](../../docs/api/governed_order_range_v1.md)。这些类型只在服务端五层
之间传递；前端继续消费原有文本、表格和 CitationItem[]，不导出查询参数证明或数据库物理字段。


## RoutePlan v6

[AnalysisBindingV1](../../docs/api/route_plan_v6.md) 仅在服务端路由和逐目标执行间传递。共享类型继续使用计划引用与摘要，H8 澄清可下发展示引用 `proposal_ref`。前端随原恢复凭据和用户输入可回传 `displayed_proposal: {ref, question}`，不接收指标授权、绑定或模型槽位。缺少完整回执不允许简短确认。
