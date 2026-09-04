# 知识库语义选库与报告叙事 Primary 切换设计

日期：2026-09-04
状态：已实施并切换 Primary
范围：Query Routing / Delivery；本批不改通用 AgentRun 业务接管

## 目标

1. 立即把 `FF_V2_GOVERNED_REPORT_NARRATIVES_V1` 切为本地运行主用；它只消费已经核验的
   `AnswerViewModelV1`，不增加查询、计算或数据权限。
2. 修复 Profile 语义选库与当前 Release 快照主线不兼容的问题，验证通过后把
   `FF_V2_KNOWLEDGE_BASE_SEMANTIC_ROUTING_V1` 切为本地运行主用。
3. 关闭任一开关并重启 API，必须恢复原有确定性全授权选库或原报告导出行为。

## 方案选择

当前活动 Release 各自固定不同的 `ProfileIndexVersion`，但这些索引都绑定同一 embedding
fingerprint。强制重发全部知识库以共享一个索引会制造不必要的 Release 变更和批量激活风险，
也不符合请求快照允许每个 KB 独立固定版本的现行合同。

采用请求快照联合语义搜索：语义索引读取器接收快照中的
`kb_id -> profile_index_version_id -> profile_version_id` 精确绑定，逐一重开不可变 artifact，
验证所有 artifact 与当前 provider 的 fingerprint 一致，并验证每个 KB 恰好命中快照指定的
ProfileVersion。校验完成后只生成一次 query embedding，在同一向量空间内计算候选分数，最多
输出三个候选。结构化 reranker 和 `AuthorizedResourceSelector` 仍是唯一排序与计划权威。

## 主线数据流

`ScopeGrant -> EligibleKnowledgeBaseSet -> candidate Snapshot -> snapshot-bound semantic recall
-> bounded rerank -> ResourceSelectionPlan -> selected Snapshot refs -> Retrieval -> Evidence`

候选 Snapshot 可以包含 1–10 个已授权且可运行 KB；Execution 只检索最终选中的 0–3 个 KB。
任何授权、Release、Profile、artifact、fingerprint 或返回候选错绑均整单 fail closed，不回退到
词法选库。语义开关关闭时，仍检索全部 1–10 个 Eligible KB。

## 验收与回滚

- 单元测试覆盖：多索引联合搜索、单次 query embedding、版本/指纹错绑、越权候选、零候选、
  主线启用与关闭行为。
- 回归覆盖：语义 selector、授权资源路由、文档 RAG、报告快照/导出/SSE、配置镜像同步。
- 本地 `.env` 两个开关为 `true`；`.env.example` 和 example YAML 保持安全默认 `false`，local
  YAML 保持 `true`。
- 回滚只需把对应根 `.env` 开关改为 `false` 并重启 API，不修改数据库和既有 Release。
