# 多目标路由 P0 只读基线（2026-09-24）

状态：**已完成静态审计与定向契约测试；未做真实模型、真实工具或流量验证**。本报告以当前脏工作区为基线，不把 HEAD 误当运行真值。

## 工作区保护记录

- 分支：`codex/qa-authorization-hardening`；HEAD：`df349ae678c78ee334337310f7526cdd091c744a`。
- 审计前 `git status --porcelain=v1` 约 674 条（其中已跟踪改动约 365 条；包含未跟踪目录，Git 对数个旧测试临时目录报访问拒绝，因此不是全盘精确计数）。路由、授权、执行、交付文件均已有用户未提交改动。本批不修改这些运行文件，也不清理、暂存、提交或创建新 worktree。
- 已只读检查目标文件局部 diff。`understanding.py` 的现有改动保留模型网络策略错误传播；`resolver.py` 有业务编号实体消歧；`goal_registry.py` 加入网页证据和结构化文件来源；`scope_grant.py` 加入知识+记录组合与文件绑定；`execution_plan.py` 对单节点 web search 加固定边界。它们不是本批新改动，后续补丁须在现状上增量实施。
- 预计触碰的脏文件差异摘要（新增/删除行，取自 `git diff --numstat`）：`goal_routing_service.py` 339/29，`resolver.py` 35/10，`goal_execution_resolver.py` 16/24，`plan_executor.py` 144/4，`fixed_e0_skill_plan_compiler.py` 50/10，`execution_plan.py` 21/0，`execution_result.py` 63/0，`scope_grant.py` 28/0，`goal_registry.py` 16/0，`understanding.py` 3/0，`delivery_v1.py` 6/1，`container.py` 443/15，`config.py` 93/0；`route_plan.py` 当前无 tracked diff。此摘要与下列 SHA-256 作为后续覆盖检查基线；不在报告复制业务原文或完整 diff。
- 文件 SHA-256：`understanding.py` `EE64AB0C5940E7EEAFA5E903FBA4A6BF295AA0273A072A367521683E1A922726`；`resolver.py` `3C72656546BA9C069731C581C1A4CA29E56E93F1D5A7C752D81A3EB626559F1A`；`goal_routing_service.py` `E47027A95DA4C6472321B8CB917BD76190423125A66C538ECBD9B9D22155CA69`；`goal_execution_resolver.py` `2D50FAA1161664AD4F87B686A54A10E88DDAB76C6E9BBF1A3F4B74E37E8D6FAF`；`plan_executor.py` `F57077337D5AC9E30C730F93495491BC331337D56254ADFF1BD437C0ED854632`；`container.py` `7F32C4337F026FB139E6A319698CB3C6696E4DDA57DA2C3AE5A0D23463256655`。
- 冻结策略评估文件 `tests/evaluation/test_query_understanding_v1.py` SHA-256：`E9DD8AD474F2C16A9040FB895442C1441C4750FE8F0A3A61DA7B75125B11F599`。本批不改该文件或任何冻结标签。

## 实际入口、开关与缺口

普通聊天入口为 `apps/api/app/api/chat.py` → `application/chat_service.py`：服务端 QueryEnvelope/单次 ContextPacket → `route_plan_service.plan` → `goal_routing_service.route` → `goal_execution_resolver.resolve`（启用时；否则 LegacyExecutionIntentAdapter）→ 现有按 target 的主路径或兼容路径。`GoalRoutingService` 用 `SemanticUnderstanding`/提示词候选、`DeterministicResolver`、`_build_goals`、`AuthorizedScopeService` 产生受限 Goal/Grant；`RoutePlanService` 验证并封存；`GoalExecutionResolver` 再校验 RoutePlan/hash、Grant/hash、actor、版本、来源，才绑定 Execution target。文档 fixed-E0 路径另由已授权固定 Skill 编译器 → `CurrentOrchestrationRuntime` → 唯一 `PlanExecutor` → Evidence/Analysis/Delivery；不能把它当通用组合编译器。`/api/workspace/route` 是兼容建议入口，不是普通聊天权威链。

只读取 `.env` 中白名单开关：`FF_V2_QUERY_UNDERSTANDING_BRAIN_V1`、`GOAL_ROUTING_V1`、`ROUTE_PLAN_V1`、`AUTHORIZED_SCOPE_GRANT`、`PENDING_ROUTE_STATE`、`GOAL_EXECUTION_RESOLUTION_V1`、`SKILL_FIXED_E0_CHAT_PRIMARY_V1`、`SKILL_MULTI_KB_RETRIEVAL_V1` 均为 `true`；未发现 `FF_V2_MULTI_GOAL_*`。代码 `FeatureFlags` 的相关字段默认 `false`，示例 `.env.example` 对相关路由开关亦为 `false`。配置值不证明运行进程已重启/加载。本文未打印其它 `.env` 项或密钥。

| 失败模式 | 真实入口及当前机制 | 风险/可验证结论 |
| --- | --- | --- |
| 合并同类不同目的 | `goal_execution_resolution.target_for_goal_types(set(...))`，`GoalExecutionResolver.resolve` 用 Goal type 集合选一个 target | 同类型多个实例在执行选择处失去区别；不能宣称通用多目标已打通。 |
| 目标遗漏 | `rewriter.py` 提示未注册 Goal 留空；`GoalRoutingService._taxonomy_candidate` 及确定性 fallback 可重造候选 | 未支持目标可在正式结果中消失；当前没有独立的原始需求覆盖证书。 |
| 参数串用 | `DeterministicResolver.resolve` 从整个 `packet.effective_query` 解时间/业务标识，`_build_goals` 将请求级实体、时间和匹配槽位投射给每个 Goal | 多订单、多时期、多客户可串条件；已有记录+知识组合有专门投影，不能推广为一般隔离。 |
| 依赖遗漏 | 候选和 RoutePlan 有依赖 DAG；`ExecutionPlan`/`PlanExecutor` 有节点 DAG | 语义边未通用映射到节点及受控结果引用；已有调度器不能证明自然语言依赖正确。 |
| 未支持需求消失 | 候选 `goal_type` 受注册表约束；未知目标在 `_build_goals` 返回拒绝，缺独立保留清单 | “理解但无能力”与“理解不确定”无法逐目标交代。 |

## 能力状态（五个维度不能互相替代）

| 能力 | 代码实现 | 已注册/声明 | 本地开关 | 数据绑定 | 通用组合计划 |
| --- | --- | --- | --- | --- | --- |
| 受授权知识问答 | 是，文档五层链及 fixed-E0 | `knowledge.question_answer` 与固定 `knowledge.answer-policy` | 上述相关开关为 true | 真实 KB/Release 需逐请求验证 | 否；固定知识范围或已审定知识+记录组合，不是任意 Goal。 |
| 记录查询 | 是，既有只读业务/文件来源路径 | `business.order.lookup` | 路由开关 true | 具体标识、SourceBinding 与角色逐请求验证 | 仅专门组合/兼容投影；通用为否。 |
| 描述/比较分析 | 既有 LF 等特定能力 | Goal 注册 | 不能仅以总路由开关判断 | 指标/Profile/时间/来源需单独验证 | 通用为否。 |
| 查找已发布资料目录 | 管理端 `get_document_catalog` 存在；聊天片段检索不等于完整目录 | 未见独立普通用户查目录 Goal/Skill | 无独立启用证据 | QUERY 权限、发布版本、可见字段投影未核验 | 否。 |
| 指定制度全文总结/版本比较 | 有知识问答、附件分析和报告相关构件 | 无已审核的版本比较 Goal/工具闭环证据 | 未证实 | 完整正文及“最新有效版”规则待定 | 否。 |
| 产品清单导出 | 有导出/报告模块名 | 未见该业务目的的已批准 Goal→能力映射 | 未证实 | 产品来源/行字段权限未证实 | 否。 |
| 报告交付 | 既有已核验业务快照/Delivery 报告 | `delivery.report_request` | 相关环境开关需按具体报告检查 | 只对已核验且适用的内容类型成立 | 不能直接把文档比较报告视为可用。 |
| 公网搜索 | 独立单节点编译/工具存在 | `web.search` | 专项开关和会话网络授权待核 | 来源策略逐请求验证 | 当前计划校验强制单节点，不可直接混入通用组合。 |

“本地开关=true”只表示配置意图，不等于服务已重启、真实授权或运行成功。以上未做实时数据库/模型/浏览器核验。

## 定向验证

命令：`apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests/test_understanding_candidate_v1.py apps/api/app/tests/test_query_understanding_prompt_v1.py apps/api/app/tests/test_goal_routing_service.py apps/api/app/tests/test_route_plan_validator.py tests/evaluation/test_query_understanding_v1.py -q -p no:cacheprovider`。

结果：退出码 0，进度条全部通过（约 223 个测试节点）；未运行全仓 pytest、Vitest、真实模型或业务回归。冻结评估只是给定候选的策略/契约基线，不是 8～10 目的模型召回率证明。P1 设计进入所有者审核，P2 前不修改运行契约。
