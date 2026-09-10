# Attachment document content profile v2 / replay contract

本约定细化既有 Analysis Claim、DeliverySectionSpecV1、AnswerViewModelV1；五层职责和 SSE 事件结构不变。

## Analysis 内部内容

`apps/api/app/domain/agent_run/attachment_document_template.py` 为 schema 与模板版本唯一来源。

`AttachmentDocumentContentV2` 字段：schema_version=`attachment-document.v2`；slot=`conclusion|overview|finding|recommendation`；title/body/items/note/audience。items 每项为 `{text, children: string[]}`；普通字符串项正规化为无 children 的条目。note 用于列表之后的已核验备注，Delivery 不从括号或缩进推断业务层次。JSON 使用排序键、紧凑分隔符、原 Unicode，整个 canonical JSON 为待核验 Claim.text。推荐步骤不得包含换行、子项或备注；每条一个 Claim。finding 标题必填；recommendation 受众和正文必填。

proposal 的 `premise_finding_indices` 是本次 proposal 中 finding 的零起始位置，在 Analysis 内转为现有 premise_claim_ids；不得越界或指定重复索引。最终输出保留 Verified Claim IDs 与 Evidence IDs，Delivery 不接收未核验旁表。

Delivery 将 recommendation 按已核验 audience 分成 KeyFindings sections：label 为受众，items 的 statement_kind 全为 recommendation，各 item 绑定自己 Claim ID。前端识别 typed recommendation block，输出一次“行动建议”标题和各 audience 子标题，不再要求一整个受众的建议合并为一个 item。

## 请求与历史 DTO

- `POST /api/chat` 新增可选 `attachment_analysis_refresh: boolean = false`；true 只绕过已完成附件分析复用，其他路由忽略，不扩权。
- `message-structured-result.v2` 新增可选 `attachment_analysis_request: {message: string, attachment_refs: string[]} | null`。仅用于在原会话以完整原输入重新分析。内部 `attachment_analysis_reuse_key` 不属于公开 DTO，不接受客户端写入。
- 复用不新增 SSE 事件类型；继续使用 start、answer_delta、citations、answer_view、warning、done。warning code 为 `attachment_analysis_reused`，在正文后、done 前。AnswerView/Citation/request lineage 保持原值；访问审计使用当前请求 ID 记录原 request ID。
- 复用不会新增用户/助手消息对；primary 客户端在收到复用 code 后重新同步服务端会话历史。当前会话 revision 仍须匹配，持久化 active turn 继续使用原 lease/冲突处理。
- 模板/模型配置/权限/数据 profile/附件 manifest 变更失效；客户端不能指定复用键或被复用的历史 request ID。
- 同一 client_correlation_id 的已完成请求重试优先命中原结果，包含 refresh=true 的重试，不要求旧 expected revision 仍为当前最新 revision；请求输入/权限/文件身份仍须匹配复用键。新一次主动重新分析使用新的 correlation ID。
- 只有明确携带 enabled `attachment-document.v2` Delivery capability 的正式模板视图允许复用；标题相似的旧回答/其他附件路径不自动取得该能力。引用 file_id 还须属于原附件请求范围。

相关决策：`docs/decisions/2026-09-10-attachment-fixed-template-and-reuse-v2.md`。
