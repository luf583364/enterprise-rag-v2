# Attachment document content profile v2 / replay contract

本约定细化既有 Analysis Claim、DeliverySectionSpecV1、AnswerViewModelV1；五层职责和 SSE 事件结构不变。

## Analysis 内部内容

`apps/api/app/domain/agent_run/attachment_document_template.py` 为 schema 与模板版本唯一来源。

`AttachmentDocumentContentV2` 字段：schema_version=`attachment-document.v2`；slot=`conclusion|overview|finding|recommendation`；title/body/items/note/audience。items 每项为 `{text, children: string[]}`；普通字符串项正规化为无 children 的条目。note 用于列表之后的已核验备注，Delivery 不从括号或缩进推断业务层次。JSON 使用排序键、紧凑分隔符、原 Unicode，整个 canonical JSON 为待核验 Claim.text。推荐步骤不得包含换行、子项或备注；每条一个 Claim。finding 标题必填；recommendation 受众和正文必填。

Analysis 按候选显式选中的来源及下述完整事实优先规则，生成现有 `premise_claim_ids`；历史 `premise_finding_indices` 字段不作为运行时前提权威。最终输出保留 Verified Claim IDs 与 Evidence IDs，Delivery 不接收未核验旁表。

结论/概览（`role=overview`）及建议（`role=action`）按每个已引用的 Evidence 独立绑定前提：若该来源已有的 `exact_excerpt` fact 文本与同一 Evidence 的**完整正文完全相等**，直接使用该 fact；否则才使用引用相应来源的 finding 前提。这样，finding 的独立核验收窄其冗余引用时，不会连带撤销另一条完整原文对概览、建议事实条件或受众身份的支持，也不会把窄 finding 改成宽 finding。引用身份与版本仍绑定当前 Analysis input / Evidence bundle，不按文件名、文本相似度或跨文件替换来源。截断 coverage sentinel 不能代表全文；无法覆盖时仍沿既有缺失前提/前提证据不匹配路径拒绝。此规则修正了此前 recommendation 仅可使用 finding 前提的局部限制。

这只是既有事实前提绑定的修复：exact fact 必须先经共同 Verifier 验证，概览/结论/建议仍使用 `premise_bound_interpretation` 并独立核验完整正文与其所有已引用 Evidence；不会因前提存在直接通过，无依据的建议受众、改变原文条件或虚构完成状态仍须拒绝，也不扩大 Evidence、模型预算或正式 DTO。map 的连续来源组仅在模型显式选择后展开为原 Evidence；未选择的组不补入前提。参见 `attachment_full_text_analysis_v1.md` 的私有来源表示说明。

Delivery 将 recommendation 按已核验 audience 分成 KeyFindings sections：label 为受众，items 的 statement_kind 全为 recommendation，各 item 绑定自己 Claim ID。前端识别 typed recommendation block，输出一次“行动建议”标题和各 audience 子标题，不再要求一整个受众的建议合并为一个 item。

候选建议应提出有依据的下一步核对或待确认条件。原文出现某角色，不等于授予其新的配置、审批或业务规则决定权；不得承诺未经证实的效果。没有证据支持的适当执行者时省略该建议，不编造负责人。此约束属于模型候选语义提示，独立核验仍校验完整建议与来源，不使用关键词授权或自动放行。

## 请求与历史 DTO

- `POST /api/chat` 新增可选 `attachment_analysis_refresh: boolean = false`；true 只绕过已完成附件分析复用，其他路由忽略，不扩权。
- `message-structured-result.v2` 新增可选 `attachment_analysis_request: {message: string, attachment_refs: string[]} | null`。仅用于在原会话以完整原输入重新分析。内部 `attachment_analysis_reuse_key` 不属于公开 DTO，不接受客户端写入。
- 复用不新增 SSE 事件类型；继续使用 start、answer_delta、citations、answer_view、warning、done。warning code 为 `attachment_analysis_reused`，在正文后、done 前。AnswerView/Citation/request lineage 保持原值；访问审计使用当前请求 ID 记录原 request ID。
- 复用不会新增用户/助手消息对；primary 客户端在收到复用 code 后重新同步服务端会话历史。当前会话 revision 仍须匹配，持久化 active turn 继续使用原 lease/冲突处理。
- 模板/模型配置/权限/数据 profile/附件 manifest 变更失效；客户端不能指定复用键或被复用的历史 request ID。
- 同一 client_correlation_id 的已完成请求重试优先命中原结果，包含 refresh=true 的重试，不要求旧 expected revision 仍为当前最新 revision；请求输入/权限/文件身份仍须匹配复用键。新一次主动重新分析使用新的 correlation ID。
- 只有明确携带 enabled `attachment-document.v2` Delivery capability 的正式模板视图允许复用；标题相似的旧回答/其他附件路径不自动取得该能力。引用 file_id 还须属于原附件请求范围。

相关决策：`docs/decisions/2026-09-10-attachment-fixed-template-and-reuse-v2.md`。
