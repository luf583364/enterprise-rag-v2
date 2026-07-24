# EE-01～EE-04 审查交接

日期：2026-07-22
状态：实现完成，等待 owner / Claude 复核；未进入 EE-05。

## 本批完成

1. **EE-01 基线冻结**：新增 16 条只含安全 Projection 的 frozen eval，覆盖 RAG、DB、Analytics、三类 composite、权限、空结果、失败、脱敏、Citation、追问和单次记忆。
2. **EE-02 中立合同**：新增 immutable、`extra=forbid`、显式版本和 canonical hash 的 `AgentRunState v1`、Patch、NextAction、`ExecutionResultBatch v1`、`ToolResultEnvelope v1`、公共 refs、PolicyProof、Provenance、Freshness 与四类鉴别 payload。
3. **EE-03 数据控制**：ExecutionPlan 在调用前绑定 request/actor/workspace/plan/ScopeGrant/runtime 和授权维度。capability/source/entity/KB/document 或版本不匹配均在 connector/service 调用前 fail closed；PlanExecutor 返回安全 denial code。
4. **EE-04 结果适配**：同一次已治理结果纯转换为 `business_records.v1`、`aggregate_metrics.v1`、`document_excerpts.v1`；不重查、不重算、不重读记忆。Citation 的编号、预览、来源字段收口到 domain canonical mapper，API 只做同构 DTO 校验。

## 有意保留的兼容边界

- 当前 `PlanExecutionResult` 和旧 `ToolResultEnvelope` 仍是既有样机执行链的兼容投影；正式合同分别以 `CanonicalPlanExecutionResult` / `CanonicalToolResultEnvelope` 暂时 re-export。
- legacy envelope 新增 `typed_payload`，用于“单次执行、双路消费”；旧 `payload` 尚未删除，EE-05/EE-06 完成运行时和 EvidenceIngressPort 后再按 Gate 收口。
- 本批没有安装 LangGraph、没有接客户生产库、没有创建第二套记忆、没有修改最终回答/Claim/Report 合同。
- 本批没有新增 `.env` 开关：它尚不是进入主链的新运行能力。计划中的真实 rollout flag 和四份配置镜像在 EE-11 实施；owner 批准前旧链继续权威。

## 审查重点

- `RequestRef.actor_id/workspace`、Grant hash、Plan hash、runtime versions 是否形成完整绑定；
- 重试/后续 Delta 是否只能复用或缩小 ScopeGrant（后续 EE-09 继续补齐）；
- payload union 是否需要在 v2 增加 forecast/hypothesis，而不是塞入 observed facts；
- DB Decimal 使用精确字符串跨 Python/JSON/TypeScript，是否符合前端与报表合同；
- Citation mapper 是否仍满足端到端 `CitationItem[]` 单一来源铁律；
- EE-05 切换 Batch 前，不应删除 legacy projection 或启用新权威路径。

## 验证证据

- EE-01～EE-04 定向回归：`62 passed`。
- Ruff：changed Python files `All checks passed`。
- 完整后端回归：`1077 passed, 8 skipped, 11 failed`。其中 10 项依赖缺失的 `apps/api/data/lf_ceshi_analytics.db`；另 1 项是未触及的旧 `test_reports_api.py::test_background_job_pending_to_succeeded_and_history` 后台任务失败。EE 定向 Gate 全绿，完整套件不能声明全绿。
- Pytest cache 因当前目录权限出现 `PytestCacheWarning`，不影响用例执行结果。

## 停止点

本次严格停止在 EE-04。EE-05（中立编排运行时、正式 Execution Batch、幂等 replay/partial/timeout/cancel）未实施，等待 owner / Claude 审查通过后再继续。
