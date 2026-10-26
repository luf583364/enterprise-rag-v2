# 附件固定模板与重复分析复用 V2

日期：2026-09-10。用户确认：固定复刻“结论 → 文件概览 → 核心发现 → 行动建议”的结构，提示均置末尾；同用户、会话、附件版本、问题和模板版本重复分析复用，主动重新分析才更新。只做受影响功能定向测试，不做全量回归。

## 问题原因

上一版将“HR端：建议一、建议二、建议三”作为一个 recommendation Claim。`ClaimVerifierV2` 对整个 Claim 作一个支持/不支持判定；任一子句不成立，整组删除。每个解释/建议又自动依赖同 Evidence 下所有 finding，导致无关 finding 被拒绝也能连带删除建议。

此前真实候选同时混合不同假别的提交时点、原件要求，并加入“系统执行清零”。实际记录仅有 `ATTACHMENT_SEMANTIC_NOT_ENTAILED`，没有逐句理由，不能确定模型究竟否定了哪句。这里不是用户内容黑名单，而是应用的证据一致性规则：事实与数值必须受证据支持；推论/建议必须有已通过核验的事实前提；建议可以提出提醒、清单、台账，但不能新增制度义务、处罚、时限或将其描述为已经实施的流程。

规则位置：

- `apps/api/app/application/attachment_semantic_analysis_strategy.py`：候选粒度、角色、事实前提绑定。
- `apps/api/app/application/claim_verifier_v2.py`：事实和依赖候选的核验次序、前提闭包、失败删除。
- `apps/api/app/application/attachment_semantic_entailment_verifier.py::_verification_prompt`：独立语义核验规则。

## 五层边界与固定结构

继续沿用既有附件五层主链；不新增编排链、不绕过 Evidence/Analysis。

Analysis 的内部内容 profile 为 `AttachmentDocumentContentV2`，版本 `attachment-document.v2`。完整规范 JSON 仍作为现有 CandidateClaim/VerifiedClaim 的 `text` 接受核验，标题、受众、正文和子项一起受核验约束；不把布局当成未核验旁路。它是明确声明的版本化内容 profile，不增加 SSE 字段，不修改 Claim 的证据绑定语义。

| 槽位 | Analysis 内容 | Delivery 展示 |
| --- | --- | --- |
| conclusion | 一个独立 inference 的 body | 结论段 |
| overview | 独立 inference 的 body、items | 文件介绍、章节要点列表 |
| finding | fact 的 title、body、items；或完整 record_set | 有序主题、子项；材料/办理要求在原顺序中的表格 |
| recommendation | 每条建议一个 recommendation，明确 audience、body | 行动建议下的受众分组，每组独立编号 |

建议及概览的正式前提 Claim IDs 由服务端按下述完整事实优先规则生成，历史 `premise_finding_indices` 不作为运行时绑定权威。每步独立核验，一条 HR 建议失败不剔除其他通过的 HR 建议。材料表仍整体核验，不展示未通过的行或单元格。

2026-10-26 修正：文档介绍可能独立于八个展示 finding，单用交集会在独立语义核验前丢弃概览/结论；finding 的候选引用也可能在独立核验时收窄，不能把候选声明当作最终支持。对 `role=overview` 和 `role=action`，逐已引用来源优先绑定保留**全部**原文的同源现有 exact fact；没有完整 exact fact 的长段才依赖语义 finding。不会把窄 finding 的已验证支持扩宽；截断 sentinel 不代表全文。任何缺失或不匹配仍拒绝。所有 exact 前提先经事实核验，新解释/建议的完整正文、受众及嵌入事实再独立核验；通用 premise-bound 合同、DTO、verification_mode、来源/版本绑定及预算不变。最初 overview-only 修复证据为 `docs/reports/attachment-preauth-20261025/overview-premise-red-valid.xml`、`overview-narrowing-red.xml` 和 `overview-narrowing-regression.xml`；后续建议前提及显式组选择修复见 `group-only-red.xml`、`group-only-joint.xml`。不同批次不累加为一次验收，隔离合成验证不能替代真实文档内容验收。

Delivery 只从已核验 profile 取字段，固定章节顺序、编号和受众分组。受众用已有 KeyFindings section label 和 recommendation statement_kind 传给前端；前端不从自由文本猜测业务分组。空的结论、概览、建议槽位显示“—”，不补写事实；现有核验限制在末尾保留。无法交付的整体拒绝结果仍使用拒绝路径。

重复排版使用 Analysis artifact 的 created_at，当前 observed_at 只用于权限时效检查；相同 artifact、Evidence、语言、时区、模板版本的 view ID、hash、文本完全相同。旧 profile 仍可读取；模板开关关闭后保留旧策略，开启时要求明确的 typed slots，不静默接受自由文本模板。

这保证模板结构及重复结果稳定，不承诺主动重新调用生成模型时逐字相同。也不硬编码《考勤4.png》的内容；原文的“无出勤记录”不能被模板改成“旷工”。

## 持久化复用

扩展现有 actor-owned SessionPersistenceStore 的已完成消息查询方法。复用键存于已有 MessageRow 的 structured_result_json 中，无新增表/列或数据库迁移；公开会话 DTO 会剔除内部复用键。

缓存身份包含 actor/auth session/授权修订、会话、原问题、语言时区、请求资源、工作区、交付偏好、运行配置/模型版本指纹、release、数据 profile、source binding、附件 manifest 内容指纹、文件名、模板版本。请求时间、随机 request ID、后续消息 revision 不改变分析身份。

每次仍先执行现有认证、授权上下文和运行快照冻结、会话所有权/修订检查，并读取 actor/session-owned 附件 manifest 检查存在性及版本。只有纯附件、非报告、primary 会话路径允许复用。活跃会话继续由既有持久化 turn lease 管理；不增加第二个锁或记忆库。

命中后重放原 AnswerView、兼容正文、Citation IDs、原 request lineage，不重新生成/核验，也不新增消息对；新访问的审计记录指向原请求与复用键。复用提示用现有 WarningEvent 的新 code `attachment_analysis_reused`，在内容之后出现；前端同步已有会话消息，避免留下临时重复消息。

2026-09-11 接线审查补充：缓存命中也必须在重放任何内容前完成新访问审计，复用现有 `require_audit_sink`，不得把 `NullSink` 当作写入成功。审计不可用或写入失败返回 `audit_persistence_unavailable`，不重放缓存、不重新调用分析或退回旧路径；日志中的成功复用信息仅在审计写入成功后记录。原身份、会话、附件版本及交付前复核仍全部执行。

只有完整完成、具有正式附件模板视图的消息可存复用键。已明确剔除候选的 partial 结果可以携原限制复用；超时、服务错误、证据未处理或其他临时失败不复用。附件删除、权限/版本变化导致拒绝或失效。失败的主动更新不覆盖上次成功结果。

`ChatRequest.attachment_analysis_refresh=true` 绕过复用。回答底部“重新分析”发送该字段。新结果保存原 message 和全部 attachment_refs，重载历史后也能完整重新分析，多附件不从当前可见引用缩减范围；旧历史记录兼容使用可见附件引用。

## 配置与回滚

- `FF_V2_ATTACHMENT_DOCUMENT_TEMPLATE_V1`：本地 `.env=true`，example=false。现有模板能力升级，关闭恢复旧候选结构。
- `FF_V2_ATTACHMENT_ANALYSIS_REUSE_V1`：新增，代码默认 false，本地 `.env=true`，example=false，两份 YAML 已同步。依赖附件全文分析、模板开关及 primary 会话模式；开关关闭后每次走既有分析链。
- `.env` 变更需要重启 API；生产模型预算保留原 60 秒，核验规则、并发上限和授权边界不放宽。
- 本工作未执行提交、合并或阶段切换；真实模型端到端复验尚未通过，见验证报告。
