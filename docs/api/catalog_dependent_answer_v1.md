# 目录依赖回答：内部版本交接

负责人批准依据：[ADR](../decisions/2026-10-17-catalog-dependent-answer-boundary-v1.md)。
规范源：`apps/api/app/domain/agent_run/goal_catalog_analysis_request.py`。

本能力复用 `FF_V2_GOAL_RESULT_BINDING_V1`。仅当前请求的目录→知识回答接入；
不扩展未知业务字段、跨请求结果复用、全文依赖或多文档/库过滤合同。

## Evidence view v5

保留原 v3 的 request/trace/actor/release、route/grant/context/governance hash、
证据项、eligible_goal_ids、built_at 与 content_hash，增加：

- `catalog_evidence: GoalCatalogEvidenceBatchV2`：由原目录治理器核验的完整目录证明。
- `catalog_dependencies: dict[goal_id, tuple[parent_goal_id, ...]]`：只包含本次具备充分证据的依赖消费者，1–32 项。

构建时重验原 execution batch、编译、授权、Evidence 准入与覆盖。目录证明必须绑定同一
request/actor/route/grant/batch。消费者依赖列表必须与原签名 RoutePlan 完全一致；
上游必须是无依赖、ready、非空的目录目标。每库一个文档身份，检索证据的库、Release、
document、revision、content hash 都须在上游选择内。目录证明不免除内容日期、覆盖或冲突检查。

## Analysis request v5

保留原完整签名 RoutePlan、状态顺序与分析预算，Evidence view 显式为 v5。
仅此版本允许上述已核验目录依赖；v1–v4 继续原来的限制。分析只消费原正文证据，
目录项不充当事实依据。状态中目录仍由单独的目录分析/交付分支负责，禁止伪造知识声明。

## Delivery request v4

保留原 v2 的已验证 Analysis batch、grant ref、引用目录、时间与 hash；增加
`analysis_request: GoalAnalysisRequestV5`，须与 batch 的 analysis_request_hash 完全一致。
只有该请求中已核验的目录前提可满足对应消费者依赖。目录目标本身不变成知识事实。

复合交付前重新读取目录治理证明；请求、授权、执行批次或目录条目与已分析的证明不一致、
撤权或目录缺失时抑制事实。复核必经原治理器；两次快照的采集时间和快照 hash 可以不同。
复核通过后使用原已分析证明交付，保留 Analysis 的证据 hash，不用新时间重写旧交接。
复合交付器核对目录 Analysis 的 evidence_hash 与消费证明一致；最终引用只保留原检索引用。
不修改公开 Chat/SSE、前端类型或引用转换；内部证明不得序列化进公开事件。

## 兼容及失败

目录工具返回 `empty` 且没有载荷/来源版本时，不等于已验证的空目录快照。
v2 治理将其映射为无文档的 failed / `GOAL_CATALOG_EXECUTION_EMPTY`；依赖消费者继续 blocked，
独立成功目标可继续交付。不生成目录身份、不宣称知识库没有文档；携带非法载荷或来源版本仍拒绝。

旧版本消费者明确拒绝新版本，不降型、不删依赖。开关关闭不创建新交接版本。
取消检查在每次外部授权等待返回后、下一次 embedding/rerank 启动前，以及最终证据入口返回后执行。
已经运行中的同步调用不保证立即终止；修复保证已观察到取消后不再从这些等待点启动后续工作或返回成功。

启用与回退沿现有开关四面配置；代码/开关变更需重启 API。业务验收仍需核对真实资料、
实际授权及当前请求 trace；合成端到端测试不代表真实模型准确率。
