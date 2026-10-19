# 目录依赖检索的证据与分析交接修正

状态：负责人于 2026-10-17 明确回复“同意按该 ADR 继续完成”。已完成本文范围的实现及相关自动验证；不代表真实提供商验收或生产切流。证据见[审查修复接续](../reports/2026-10-17-tool-invocation-chain-audit.md)。

## 已复现的问题

EX-3 可以将目录身份交给检索，两个节点均成功且检索实际使用 file_id。
但完整 Chat 链在 `EvidenceAssembler.build_goal_document_partial_evidence_view_v3`
拒绝带 `depends_on_goal_ids` 的检索目标。即使删除这一处检查，
`GoalAnalysisRequestV3._closed` 仍拒绝有依赖的 Analysis entry。
因此不能仅移除校验，也不能删除原 RoutePlan 中的依赖来假装独立目标。

复现：`logs/executor-completion-20261017/test_catalog_delivery_probe.py`。
使用已审核日期的合成文档仍在 Evidence 停止；不依赖模型输出质量或真实资料缺日期。
未审核业务日期的制度类材料继续按现有证据规则拒绝，本次不更改日期策略。

## 最小合同差异（已按批准范围实现）

保留原五层责任和旧版本的“独立目标”约束，只增加以下明确版本：

| 边界 | 原合同 | 新增合同 |
| --- | --- | --- |
| Evidence → Analysis | `GoalDocumentEvidenceViewV3` 只允许独立、充分覆盖的知识目标 | `GoalDocumentEvidenceViewV5`：在现有证据项之外携带原 `GoalCatalogEvidenceBatchV2` 的目录核验证明；仅允许已核验目录作为检索上游 |
| Analysis 输入 | `GoalAnalysisRequestV3` 拒绝所有依赖 | `GoalAnalysisRequestV5`：保留完整签名 RoutePlan、原依赖及状态顺序，验证目录证明与实际执行批次、授权、请求完全一致；原知识内容仍逐条核验 |
| Analysis → Delivery 消费 | 现有版本分派 | `GoalDeliveryRequestV4` 携带经验证的 `GoalAnalysisRequestV5`，核对其哈希及原依赖；原复合交付器再核对目录证明一致，继续用原引用身份 |

`v4` 已用于全文证据，不复用或冒充它。新版本只在原结果绑定开关开启、实际存在目录→检索依赖且所有前提满足时构建。普通独立知识问答和旧版本不变。

## 证明要求

1. 目录由原 `govern_goal_catalog` 完成当前快照、身份、授权及版本复核；工具返回 `ok` 不能直接充当证明。
2. 目录证明的 request/actor/route/grant/batch 哈希与当前交接一致。目录状态必须 ready 且非空；失败、空、未覆盖或被拒绝不能使依赖目标获得可交付资格。
3. 每个消费目标只依赖当前已支持的目录目标；上游本身不得另有依赖。保留当前每库一个文档限制，不增加任意业务工具串联。
4. 检索证据的 kb/document/revision/content hash 必须属于对应上游目录选择并处于消费者原授权范围；来源改变、错误版本或跨请求证明均失败关闭。同一库的多个上游必须选择同一文档，不同库保留各自精确身份。
5. 检索自身的来源、日期、覆盖、冲突、声明核验照常执行。目录只证明选择了哪些文档，不能证明文档正文事实。
6. 目录的展示内容使用目录专用交付；事实引用只来自检索 Evidence，不借用目录项生成事实引用。
7. 交付前重新走原目录治理器验证当前授权与版本，再比较请求、授权、执行批次与目录条目。采集时间改变不等于目录改变；不得用两次包含采集时间的快照 hash 相等作为成功条件。复核通过后保留原 Analysis 所用证明及其 hash。

## 接线范围

复用 `evidence_assembler.py`、`goal_evidence_status.py`、原 Analysis 请求构建及版本分派、
`chat_service.py` 的目录核验/复合交付入口。新 DTO 放在现有 domain 合同目录；同步
`docs/api/`、`packages/shared-types/` 的相应合同来源及操作手册。
没有新增编排器、记忆、工具、数据表、公开 SSE 字段或前端业务推断。

复用 `FF_V2_GOAL_RESULT_BINDING_V1` 的默认关闭及四面配置，依赖原目录与执行反馈能力。
关闭时不构造新版本，保留旧独立查询；旧版消费者必须明确拒绝 v5，不能静默降型。
代码和开关修改需重启 API；不包含发布切流授权。

## 验收与回退

修复前失败的“目录→精确检索→证据→声明核验→带引用回答”须通过，并验证：
错误目录版本/来源/请求/载荷、目录空/失败/撤权、未知日期、被替换证据、独立目标部分失败、
取消和超时、开关关闭、旧版消费者拒绝。测试替身不得替换最终证据准入或删除依赖。

复跑执行、目录治理、部分证据、Analysis、复合 Delivery 和相邻冻结回归；
真实资料与真实模型验收单列。回退关闭原绑定开关并重启，不删除资料和原服务端任务。

## 本次需要的负责人判断

负责人已同意将“已由 Evidence 核验的目录身份依赖”作为一个显式版本的交接能力，
而不是删除现有独立目标校验。此处涉及两层合同，按根 AGENTS.md 的
“If it needs to change two layer contracts, the change requires an ADR and explicit owner review”
要求，该具体差异获审查后实施。既有授权已覆盖 Execution 内修复；本决定不重复申请它。
