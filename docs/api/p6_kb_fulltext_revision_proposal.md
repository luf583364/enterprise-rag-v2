# P6d KB revision 全文受限合同 v1

2026-09-30：所有者已批准受限版本化全文载荷与独立 Evidence 来源配置；主 ADR/API 的批准记录由主任务同步。本文件记录具体可审接口和限制。

## 扩展点

沿用 `Query Routing -> Execution -> Evidence -> Analysis -> Delivery` 和原 `PlanExecutor`。
`knowledge_document_full_text` 属于 Execution。Routing 必须产生 `knowledge.question_answer + summary`、指定文档的逐 subject 精确身份和当前实例 Grant。无唯一文档身份先澄清，不能按词面重合分配来源。

开关 `FF_V2_KB_DOCUMENT_FULL_TEXT_GOAL_V1`：2026-09-30 所有者授权后，本地 `.env`/local YAML 为 `true`，代码及示例默认仍 `false`。依赖多目的路由/执行、活跃 Release 快照与发布业务日期审核、可用版本库和 FileStore。开关关闭移除全文工具，保留原路径及显式 unavailable；修改开关后需重启 API。启用不构成真实全文与模型验收。

## Execution DTO 与可信读取

`KnowledgeRevisionFullTextPayloadV1` (`kb_document_full_text.v1`) 包含排序唯一的 1–16 个文档。每份 `KnowledgeRevisionFullTextV1` 包含原授权身份（KB、Release、document、revision、content_hash、display_name）、原 `KnowledgeBaseSnapshotRef`、实际字节数、解析器名称/版本、完整文本哈希/字符数和连续字符分段。`KnowledgeRevisionTextChunkV1` 包含序号、char_start/char_end、原文和文本哈希。

首次支持 `.txt/.md` 且 MIME 为受支持纯文本/Markdown；严格 UTF-8 解码，仅移除 UTF-8 BOM，保留 CRLF、空白、全部正文。每段最多 4,000 字符，全文最多 200,000 字符、10 MiB 原始字节；整个载荷最多 2 MiB，超限返回逐目标明确失败，不截断。

读取前后重新校验有效 Grant、实时 ACL、活跃 Release 清单身份、启用文档与 live revision、原始字节 SHA256/长度。使用既有 `FileStore.read_revision_blob`；storage_ref、物理文件路径与原始字节不进入层间 DTO。PDF/DOCX 首版不能证明完整性，返回 `KNOWLEDGE_FULLTEXT_PARSER_COMPLETENESS_UNAVAILABLE`。错误编码、空文档和超限均为逐目标失败；授权、版本身份或内容哈希证明失败封闭整个请求。

绑定的原工具在真实读取后签发 server-only `GoalRevisionReadReceiptV1`（node_id、实际 result_hash、完整文档 manifest_hash 集、verified_at）。Runtime 收集并随本次 outcome 交给 Evidence，不能由 payload 自签或伪造 indexed membership。

## Evidence DTO 与相邻层准入

`GoalRevisionFullTextEvidenceBatchV1` 独立封印 request/trace/actor/runtime Release、route/grant/compilation/result/current snapshot 哈希、评估政策哈希、逐目标 entry、items、逐段 admission decisions 与 assessed_at。

`GoalRevisionEvidenceDocumentV1` 复用标准 `DocumentSupportContent`、`SourceProvenance`、`Freshness`、`TemporalScope`、`PolicyProof` 和唯一 Evidence-owned citation mapper。新增必须的 `GoalRevisionBlobProofV1`，包括精确 revision/Release 身份、原始字节数、解析器版本、完整文档及段哈希、连续字符范围、真实读取 receipt、当前匹配的业务日期审核条目和审核清单哈希。

全文 `SourceProvenance.source_kind=knowledge_document`，snapshot_id 为真实 KB Release，index_version 为 None，content 不带 indexed lineage。独立 `knowledge-revision-blob-provenance/v1` 要求活跃 snapshot 与 revision-blob proof，不改变原 document_support/index policy，不能将 revision_id 冒充 index_version。

Evidence 核验原编译计划/实例 Grant/结果/receipt、执行结束后当前快照、逐 subject 的精确文档绑定、完整文档集合、连续字符分段和全部文本哈希。完整文档的任何段不足时，该目标整体拒绝，没有已截断的摘要候选。独立其他目标只在主合同允许的普通执行失败时继续部分交付；日期未知、授权/来源/版本准入拒绝或任一必需知识证据不足，仍整体拒绝事实，不能借部分交付放宽准入。

可信日期只来自 `active_date_review_for_identity(identity, ref)` 返回的当前活跃 Release 精确匹配条目/清单哈希。缺记录为 `DOCUMENT_BUSINESS_DATE_UNKNOWN`，该目标无正文 Evidence、无公开引用；上传时间、审核时间、chunk effective_date 不构成业务生效日期。未来或政策不允许的日期仍由原 freshness/admission 算法拒绝。

Analysis 用显式 `GoalDocumentEvidenceViewV4 / GoalAnalysisRequestV4` 接收 indexed/fulltext union；旧 ViewV1/V2/V3 不能静默接受全文来源。复用原 Knowledge strategy、claim verification、Evidence-owned citation 和原 Delivery，公开 SSE 合同不变。

## 续接与验证边界

旧 continuation checkpoint V1 不保存 revision-read receipt。`goal_requires_current_execution` 在 domain 统一声明订单、KB 全文及目录必须当前执行：capture 不保存这些结果，restore 遇到旧记录跳过 seed，由原 `PlanExecutor` 在新签发的当前 Grant、当前活跃 revision/完整清单和原请求预算下真实重执行；全文签发新 receipt，目录绑定当前快照。Evidence 不读取来源，不给旧结果补造证明，全文自身不扩展 checkpoint schema。

仅有全文/订单重执行且无其他 seed 时，原 Executor 仍产出 BatchV1；同时存在其他目标的续接 seed 时可产出 BatchV2。全文 Evidence 接受 BatchV2 中**没有对应 continuation_ref**且持有当前真实读取 receipt 的新全文结果；任何 copied 全文（包括伪造新 result_hash 的旧 payload）仍为 `GOAL_FULLTEXT_ORIGINAL_READ_PROOF_UNAVAILABLE`。其他已复制目标的 indexed Evidence 继续要求原 checkpoint/context 的独立核验，此接口不能将它们顺带准入。当前 V2 混合路径定向验证为新全文 ready + 来源失效旧目标 failed，没有旧目标正文。

定向验证覆盖完整中文/CRLF/BOM、连续字符保留、缺段、缺/伪造 receipt、当前 Release 变化、实时 ACL/过期、业务日期缺失/错误 revision、默认关闭/开启依赖/镜像同步、明确格式拒绝、全文不缓存/旧记录跳过/原预算内真实重执行、新 receipt 的 V1 与 V2 混合准入，以及 Evidence→原 Analysis→Delivery 引用闭合。均为 fake 相邻层验证，不构成真实模型、真实工具、浏览器验收或 P6 完成声明。

2026-09-30 所有者另行批准的知识续接原证明使用 `CompletedGoalRecordV2 / GoalContinuationCheckpointV2`：原 `knowledge_search` 成功结果必须携带原 producer 真实 `GoalMembershipReceiptV1`，receipt 绑定原 node、result_hash、完整 lineage_hash 与原执行时间；跨轮保存原 record 和原 receipt，不对复制结果重签。empty 可不带 receipt。共享 DTO 位于无 Evidence 依赖的 `domain/agent_run/goal_membership.py`，原 Evidence 导入路径 reexport 同一类。Execution 当前轮 receipt 只来自本轮真实执行，不向已复用结果索取新 receipt。

原 SQLite AES-GCM、AAD、TTL、授权前置、强制审计和链容量保持不变；加密明文按 schema 精确分派 V1/V2，不改表。V1 仍可读取，但不能静默升级原成功知识结果或补造 receipt；需要 V2 而缺原证明时明确拒绝。Evidence context V4 重新核验原 checkpoint 闭包及当前授权/活跃来源/日期/主题，未通过不得事实交付。当前专属定向验证包括真实工具 producer 回执入 V2、跨轮原 record 不变、node/result/lineage/时间篡改、V1 兼容与未知 schema 拒绝、加密存储审计失败/隔离/篡改/TTL/容量，以及旧目录必须重新读取当前完整清单。
