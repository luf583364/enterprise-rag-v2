# Query/Router 首批保真修复

开始：2026-10-14；2026-10-15完成本批代码与离线复核。范围：现有 Query Routing 内的槽位、上下文和改写校验。
本批不提交、推送、部署、重启、激活索引；不修改 Executor、模型配置、公开 DTO/SSE 或冻结评测数据。
开工重读最新 AGENTS.md，保存6个源文件的工作区原状后局部补丁，保留其它任务已有修改。

## 已复核的组件问题

| 问题 | 修改前证据 | 本批处理 | 真实请求影响 |
|---|---|---|---|
| 年份误作牌号 | `那2024年呢`→牌号`那2024`；成立年份同类复现 | 共享牌号终止边界排除年/月/日，保留显式牌号、订单优先 | 本批未发起真实请求 |
| 显式纠正被旧主体覆盖 | `我说的是宝武碳业`仍有效查询旧公司的法人 | 区分替换与答案反馈；单主体和单年份按原文字面替换，保留未变条件；连续替换重建 | 当前是组件/接口内测试证据 |
| pass_through 原意可变 | 构造候选把成立年份核对变成公司介绍仍被接受 | 仅允许首尾空白；输入 canonical raw 后重验 typed 候选，拒绝原意变化 | 未观察到真实模型产出该错误 |
| 用户限制被裁切 | 248字符用户轮次尾部的单位/否定/范围不进模型提示词 | 保留完整用户条件；助手仍压缩；总历史上限2000不变，超限不调用模型 | 下游理解接口无独立结构化限制兜底，已确认提示词缺口 |

## 真实入口与共享调用方

当前本地开关意图为：SHARED_CONTEXT_TOOL、CONVERSATION_MEMORY_ACTIONS、
QUERY_UNDERSTANDING_BRAIN_V1、MULTI_GOAL_ROUTE_ENTRY_V1、SUBJECT_CLARIFICATION_V1=true。
这不代替进程加载状态或完整会话验收。

当前聊天入口→服务器记忆/来源准备→历史选择或 pending 主体预检→ConversationContextTool /
ConversationQueryAgent→RoutePlanService / GoalRoutingService→原 Executor。
主体 pending 预检复用 QueryPlan override，跳过普通重写与第二次语义理解，原修复未重建。

共享 `extract_slots` 调用方已检索：上下文 Agent、routing_preference、DeterministicResolver、
GoalRoutingService、route_clarification_service、chat_service、数据库 catalog/access、
DB service、Goal database access/evidence、报告源核验及知识/记录组合入口。补丁在共享提取处，
没有各入口新增一套日期判断或更改 time guard。
`resolve_context` 由上下文 Agent 及兼容聊天/旧服务测试消费；提示词组装同时服务旧改写、
QueryPlan 和语义理解。模型结果 canonical raw 后再次校验，旧 `.rewrite` 兼容也使用同一保真谓词。

## 同时核对的已有真实调用基线

| request 前缀 | 用途与实测 | 依据 |
|---|---|---|
| 8752bbb9 | 当前输入的历史依赖判断3906ms；语义理解12391ms；整个路由13360ms | history selection=standalone，model.completion 分用途 |
| bcdadace | 主体回复分类3235ms；路由1531ms；无第二次理解；分析两次 complete 为6969/5812ms | subject preflight=subject，history selection=pending_subject |

原始安全计数/耗时制品：`logs/query-router-fidelity-20261014/model-call-baseline.json`。
这不是本批优化后的性能结果，不累加嵌套 span，不把两次不同请求当 A/B。
Purpose `query_rewrite` 仍包含历史判断、主体分类、实际改写；未发现可删重复调用的证据。
本批没有新增格式修正重试或隐式模型调用，也没有据耗时合并控制。

## Bad-case 与验证

通过既有 SqliteBadCaseStore.capture_pending 登记6条合成组件问题及变体，label为空、status=pending：
91a62296、2c26699b、35435d45、86f931f8、502077d2、c88e138c。
metadata明确 offline_component_reproduction、synthetic_case 与用户历史，不生成审核标签，不晋升训练。
登记及开工前原状见 `logs/query-router-fidelity-20261014/before-results.json` 和 `before/`。

新增 `test_query_router_fidelity.py` 覆盖年份变体、订单/中文牌号优先、主体与条件位置变化、
连续两次主体切换、答案反馈、相对主体澄清、无效 typed/JSON/legacy 候选、出网拒绝及超限无调用。
首次与既有 Agent、上下文工具、DB/routing、理解提示词一起的109项定向检查通过。
最终定向集238项通过，覆盖主体续接、来源拒权、时间、槽位、模型错误及旧兼容入口；
其中新文件最初包含40项合成回归；最终补至45项，不修改冻结集。各次检查存在重叠，不相加。
旧兼容夹具把“在建产能有多少”变成“产能是多少”，丢掉在建限定；夹具改为保留原意，
原记忆一次选择、事件序列、引用和统计断言未放松，已在最终定向集中通过。
前端 Vitest：131个文件、863项通过；Vue 组件已有 lifecycle 警告，未更改前端代码。
10-14完整后端/评测被中断，没有完整XML，不能计为通过。10-15以4个隔离进程重跑644个测试文件，
用独立临时配置、目录及日志，无新增依赖。初跑7026项：6943通过、42失败、41跳过、0错误。
已确认过长临时路径触发Windows硬链接WinError 3：相同存储测试长路径失败、短路径通过。
短路径复核文档修订存储52项、知识库变更53项全部通过；没有修改存储实现，原失败记录保留。
这些复核与全量测试重叠，不增加全量唯一测试数，也不代表产品任意长路径已获支持。

剩余6项修订操作/基线导入失败同样依赖硬链接长路径；管理端3项加整个基线导入文件共20项短路径复核通过。
另1项是本批引入的冻结用例CTX03回归：较晚的“型号的碳纤维”被误判为主语边界，丢掉生产属性。
共享修复改为保留最早谓词边界，并保护明确完整公司名；新增生产/制造、两种回复形状和公司名含“生产”的5项变体。
CTX03使用原冻结数据通过，未修改预期值或删除校验。

已按JUnit中的class/name逐项核对，42项初跑失败全部在复核通过记录中找到，没有未覆盖的初跑失败。
最终代码的相关模块及整个tests/evaluation目录：472项，441通过、31按既有阶段门禁跳过、0失败/错误，
含45项新增保真测试。完整四组使用修复CTX03前的代码；修复后没有再次重跑全套，最终相关复核单独列示，
不把全量初跑或产品任意场景改称全绿。Ruff和本批git diff --check通过。
制品：`shard-*-20261015.xml`、`fidelity-evaluation-final.xml`、三个`*-short-path.xml`，
汇总为 `logs/query-router-fidelity-20261014/verification-summary-20261015.json`。

## 回退、审核与剩余验收

本批为既有合同内修复，没有新增 runtime capability/开关，没有改变授权优先级和业务字段映射。
关键槽位识别及主体继承补丁仍交负责人审核；不能据自动化通过自行切流。
回退只撤销本批相对开工原状的补丁，不使用 git restore 覆盖其它任务改动。
六个运行时源文件的独立补丁为 `logs/query-router-fidelity-20261014/runtime.patch`，
已通过 `git apply --reverse --check --ignore-space-change` 检查；回退需从仓库根只反向应用该补丁，
保留本次前已存在的修改。`patch-manifest.json`保存最终六个文件的校验值；CTX03修复后已重新生成。
先检查再回退：`git apply --reverse --check --ignore-space-change logs/query-router-fidelity-20261014/runtime.patch`，
确认适用于当前工作区后去掉`--check`反向应用；不强制覆盖冲突。代码加载/回退需按原方式重启API，本批未执行。
完整用户轮次无法纳入原历史预算时会更保守地停止/澄清；这是明确的兼容行为变化，应在真实长会话验收。
文本保真闸门不能证明模型新增文字的任意语义正确性，权威主体/来源、授权及证据校验仍必须执行。

当前 MCP 提供知识库/文档检查，没有聊天调用工具。本批没有重启或新建真实业务会话，
不扩大现有资料出网用途。法人→补全主体、两次切换、年份/单位替换、专业知识/闲聊、多目标与敏感数据
的完整真实验收及性能 A/B 均未完成；不能宣告整体可用、准确率或稳定性达标。

理解点：负责人已指出显式更正公司改变主体；补充说明纯“这个答案不对”不提供新的主体或条件，
应重查原问题。是否能独立解释相对主体为什么必须澄清，仍待理解验收，不替代技术门禁。
