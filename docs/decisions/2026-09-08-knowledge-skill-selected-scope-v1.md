# 知识问答 Skill 对齐授权选库集合

状态：Owner 已授权实施（2026-09-08）；本地验证开关启用，部署验收另行记录。

## 问题与决策

首版 Fixed E0 驾驶舱要求选中集合与整个 ScopeGrant 都恰为一个库。
这与既有授权范围内语义选库（Top 1–3）不兼容：授权多个库的用户即使只选中一个库，也可能被拒绝。
此外旧 KnowledgeSearchTool 未传递固定快照、当前会话和身份版本。

沿用五层主链和 Execution Skill 扩展点。发布 `knowledge.answer-policy@1.1.0`
（manifest revision 2，Catalog revision 2），增加 `knowledge-skill-scope.v1` 和
`knowledge-skill-compile-request.v2`。不增加用户权限、公开执行 API 或 SSE 事件。

- 路由产生的选库顺序与 source/KB 绑定被封存在编译请求中，选中集合必须是原授权范围和请求快照的子集。
- 显式 scoped 请求是硬边界；会话身份、选择计划、RoutePlan、ScopeGrant 必须一致。
- 每个已选库编译为一个 `knowledge_search` 节点；调用上限等于节点数，至多 3；共享 10 秒执行预算。
- 使用原 PlanExecutor 的并行调度，一个 ExecutionResultBatch；单库自然是一节点计划。
- ToolExecutionContext 按封存节点派生精确单库上下文，复用固定版本 RetrievalService、实时访问校验及不可变证据成员校验。
- Evidence 复用 RRF 选择有界候选，保留原 candidate/provenance 身份；统一充分性、分析和引用交付。
- 任一已选库检索失败、超时、越权或版本不匹配，当前批次明确失败；不会将故障当作无命中或问题不明确。此批采用整次失败，不交付部分成功结果。
- 交付前通过既有访问校验重新检查已选快照，撤权后不输出答案。

## 配置与回滚

`FF_V2_SKILL_KNOWLEDGE_SELECTED_SCOPE_V1` 默认 false，本地 `.env` 为 true；
依赖 `FF_V2_SKILL_FIXED_E0_CHAT_PRIMARY_V1` 及其快照/授权/五层主链依赖。
修改后须重启 API。关闭新开关恢复原 Fixed E0 单库路径；原 V1 编译契约仍可解析。
新请求采用当前精确 Skill pin；历史 1.0.0 工件不得被当成新版本重新执行。

## 验证

`test_knowledge_skill_selected_scope.py` 覆盖多库授权下选一库、双库、三库及顺序、
未选库不调用、逐库能力授权、重复/越界/过期输入、实际 PlanExecutor 到 Delivery、
固定快照与成员校验、检索失败与错误版本、配置与回滚边界。
另运行原编译器/Primary、调度器、检索、路由与 Skill Catalog 回归。

### 本轮验证结果（2026-09-08）

- 最新专项测试 27 条，包含同一来源绑定多个库、文档/附件限制不得丢失、交付前撤权；均通过。
- 受影响的后端回归共 153 条通过（包含上述专项测试）。
- 前端 Delivery/引用面板/SSE 解析回归 46 条通过。
- `tests/evaluation/test_knowledge_base_release_snapshot_acceptance_v1.py`：10 条通过。
- 本次变更的静态检查与差异空白检查通过。
- 后端全量首轮：3924 passed / 10 failed / 8 skipped。运行期间共享工作区的附件迁移和配置文件发生更新，旧进程中的 0036 版本与磁盘上的 0037 不一致；配置模型也存在同类旧进程差异。
- 新进程复查这 10 条：9 passed / 1 failed。剩余失败再次单独复现：`test_create_all_stamp_0021_upgrade_adds_missing_integrity_triggers`，附件迁移 `20260908_0036_chat_attachment_jobs.py` 在已有表的 create_all/stamp 场景重复创建 `chat_attachment_jobs`。该迁移不属于本次修改，未改动其他进行中的附件工作。

因此本轮知识问答 Skill 专项回归通过，但不能宣称全系统验收全绿。
未重启正在运行的 API、未切换生产流量，也未以真实生产账号完成端到端验证。
