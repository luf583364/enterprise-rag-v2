# ADR: 多主题已收录资料清单的逐主题交付

## Status

Accepted by owner on 2026-09-24. Scope: existing `knowledge.question_answer` path only.

## Context

“在聚丙烯、碳纤维和员工差旅制度方面有哪些已收录资料”是资料目录问题。旧路径只声明一个通用 Evidence requirement，Analysis 把多主题内容混写为事实 Claim，Delivery 再按 Claim 哈希排序并重复生成摘要/关键发现，导致三主题串题、来源身份不清。已上线的请求级多 KB 检索和 Global Rerank 并不是本次错误的充分原因。

## Decision

1. Query Routing 仅在可确定解析出 2–5 个主题的“已收录资料/文档/文件”问句上，将有序主题放入现有 `AnalysisDirective.dimension_ids`，并附 `KNOWLEDGE_DOCUMENT_INVENTORY_FACETS` reason code。无法可靠解析时保留旧问答路径；不新增 Execution 编排或检索调用。
2. Analysis 仍只消费已治理 Evidence。候选 Claim 增加可选 `dimension_id`，必须属于指令主题；每项只引用同一 KB、Release、文档修订的证据，正文只概述该文档在所问主题上的内容。所有目录 Claim 强制独立语义核验。缺乏**已验证** Claim 的主题在核验后生成明确的“暂无足够证据”限制；这不声称知识库中绝无该资料。
3. Verified Claim 仅携带主题 ID 和 Evidence 引用，不复制文件名、页码或版本。Delivery 从同一 Citation catalog 和服务端 lineage 生成资料名、版本、页码/位置，并按主题顺序创建独立段落；不再为该形态重复生成总摘要/关键发现。普通问答、附件和业务记录呈现不变。
4. 保留现有 ScopeGrant、精确 Release/index lineage、Evidence admission/sufficiency、Claim verification、Citation 与 Coverage 路径。没有新模型、缓存、RRF 参数或 SSE 字段。旧 Claim 不序列化空 `dimension_id`，保留历史 hash 兼容。

## Consequences

- 一次请求的模型输出最多 8 项资料 Claim；召回不到的主题只显示证据不足，不把别的主题的资料挪用。所有主题均无可验证资料时仍按既有整体拒绝路径处理。
- 这是现有 `FF_V2_KNOWLEDGE_SEMANTIC_ANALYSIS_V1` 能力中的错误修复，不新增顶层能力开关。若关闭既有语义分析能力，将回到其既有非语义路径；多 KB 检索的两个原开关保持独立。
- 路由仅识别明确的目录式句型；更自由的复杂问题需要另行定义路由契约和质量用例。未用单个在线样本宣称准确率或 P95 改善。

## Alternatives Considered

- 仅改生成 Prompt：不能保证主题身份、证据闭合和交付顺序。
- 每个主题再检索一次：增加请求耗时和模型调用，破坏刚完成的请求级共享检索设计。
- 在 Analysis 文本中拼接文件名/版本/页码：复制 Citation 来源身份，违反单一来源；改由 Delivery 从已封口引用目录呈现。

## References

- [Analysis Directive v1](../api/analysis_directive_v1.md)
- [Analysis Candidates v1](../api/analysis_candidates_v1.md)
- [Verified Analysis Snapshot v2](../api/verified_analysis_snapshot_v2.md)
- [Fixed E0 multi-KB retrieval decision](2026-09-23-fixed-e0-request-level-multi-kb-retrieval-v1.md)
