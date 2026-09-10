# 附件文档交付模板 v1

状态：按用户 2026-09-10 明确提供的模板实施；仍沿用已批准的五层主链和 Analysis/Delivery 合同。

## 用户要求与边界

固定阅读顺序为结论、文件概览、核心发现、行动建议。主题内分行列出子项；同类办理事项的证明材料、提交时点构成表格；建议按原文支持的对象分组。限制、交付状态和数据日期统一后置。版式复刻不等于复写案例中的业务断言：“无出勤记录”不得擅自替换为“旷工”。

本次是现有 `attachment_full_text_analysis.v1` 能力的扩展，不新增工具、检索、记忆或编排链，不改变 Evidence、AnalysisOutput、DeliveryPlan、AnswerView 或 SSE 字段。输入仍为当前用户获准会话的附件全文 Evidence。

## Analysis 内部扩展

- 扩展点：`AttachmentDocumentStrategyPort.propose_document(AnalysisInputV1) -> AttachmentDocumentProposalV1`，版本 `attachment-document-proposal.v1`。旧 `propose()` 接口保留。
- `AttachmentRecordSetV1` 声明标题、2–8 列和 1–32 行字符串；必须矩形、列名唯一，完整表示不超过 16,000 字符。
- 表格标题、列语义和每一行关联一起序列化成候选事实，独立走原 ClaimVerifier。不得把标题或部分通过的单元格直接交付。核验结果绑定同一候选集和 AnalysisInput hash。
- 只有独立核验通过且 Evidence 闭合的表格才能生成现有 `VerifiedDataViewV1(kind=record_set)`。所有单元格继承完整事实的 Evidence 引用；字段形状标记 `attachment.record.column.{index}` 只声明列次序，不包含业务授权语义。
- 相同表格出现在不同附件时，候选 ID、subject、Evidence 和 DataView 分别保留，不能按文本相同而跨附件合并。
- 原提案角色上限、总输出 token、核验并发 4 和全文 60 秒共享期限保持。没有新增网络重试，也不以模板为由绕过不支持、超时或范围不一致。

## Delivery 与前端

Delivery 识别上述声明形状，再比对已验证事实的全文、subject 和每个单元格的 Evidence；不匹配即拒绝。使用既有 `data_table` block 插入核心发现原位置，表格候选的 JSON 不作为正文输出。其他主题按已验证顺序显示。

Delivery 给已验证段落添加列表标记，不修改措辞、数字、限定条件或引用。前端根据既有 summary/key_findings/data_table 类型渲染，一个“核心发现”标题、连续主题编号、对象分组建议。安全 Markdown 只用于叙述列表与强调，关闭自由文本表格解析；表格仍只来自 typed block。三列以内的附件表格列内换行，宽表保留原有横向滚动。

部分内容未核验、来源未完整读取或真实失败继续明确展示，位置移到正文后。改位置不改变 data-control。普通业务分析和混合来源沿用现有展示。

## 配置、失败与回滚

`FF_V2_ATTACHMENT_DOCUMENT_TEMPLATE_V1`：FeatureFlags 默认 false；本地 `.env`、local YAML=true；example env/YAML=false，均含中文用途、依赖、边界和回滚注释。依赖现有附件全文能力、GLM completion 和 Delivery v1。父级全文能力未开启时不会构造此链。

实际工厂同时向附件策略与 AnswerView projector 注入开关。关闭后新请求恢复此前纯文本附件提案与投影；已保存的 typed table 继续能读取。重启 API 后生效，前端刷新资源。开关不能关闭证据核验；无需数据库迁移、索引重建或改写聊天记录。

只运行定向测试与隔离附件复验；结果见 [执行报告](../reports/2026-09-10-attachment-document-template.md)。未执行全量回归。
