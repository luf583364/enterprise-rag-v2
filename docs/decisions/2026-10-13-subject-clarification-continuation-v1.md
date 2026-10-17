# 主体消歧与检索后澄清续接 v1

状态：**负责人已批准实施（“可以实施”）；实现及自动化验证完成，真实会话验收进行中**。

## 真实问题与当前断点

2026-10-13 请求 `41372803-79f3-4eab-9614-6e624534760c`：“东华能源碳纤维的法人是谁？”
`logs/history-routing-20261013/subject-proof/api.stdout.log` 记录 standalone、history_turns=0，
一个 knowledge.question_answer Goal、一个 subject；Coverage missing、matching=0、mismatched=4，
原因 `GOAL_EVIDENCE_SUBJECT_UNVERIFIED`。这证明主体覆盖未建立，不证明存在两家公司、
候选原文含有法人姓名或库中没有答案。旧附件与权限失败不是这次日志证明的断点。

源码核对：

| 当前路径 | 可复用部分 | 不能直接承担的责任 |
|---|---|---|
| `goal_document_admission_context.py::build_goal_document_admission_context` | 来源、Release、回执、原文跨度校验 | 单目标未绑定主题仅以完整标签 `find` 建立原文主题证明；不等于公司身份或法人事实证明 |
| `chat_service.py` 的 multi-goal evidence refused 分支 | 真实终止原因与既有终态交付 | 返回 `(None, reason, message)`，没有可续接的主体缺项证明 |
| `route_clarification_service.py` / `PendingRouteStateV5` | actor/session、TTL、一次性令牌、CAS、加密原上下文 | V5 确认的是多份文档的完整名称和版本，不是公司实体；不能将公司名称冒充文档名称 |
| `goal_routing_service.py::resolve_slot_reply` | 原 Goal 与单目标补槽 | 补注册实体、业务编号、时间等槽；不替换未注册的知识主题或展开候选主体 |
| `ClarificationRequest.safe_options` | 内部已有选项概念 | 多目标验真明确要求空选项；公开 RouteClarificationEvent 没有选项字段 |
| `dialogue.ts` / `clarificationResume.ts` | 会话归属、凭据过期、原聊天发送链 | 当前仅保留凭据，没有按消息呈现/禁用主体选项的能力 |
| `GoalEvidenceStatusBatchV1` / Composite Delivery | 原顺序、独立普通失败的部分交付 | 任一 insufficient 仍为整体 refused；不能把它改成 failed 来交付其余事实 |

现有 Entity Registry 有已发布别名匹配，可复用已有审核身份；不能自动写入模型推测的别名。

## 决策与范围

推荐采用**现有澄清存储和主链的版本化扩展**。仅改终态文案不能恢复原问题；
仅修改前端把“公司名”拼成新问题会丢失权威上下文及选择来源。这两种更短方案都不足。
不新增实体平台、独立记忆库、任务平台或第二条执行链。

1. 主体未确定：有安全候选则选择；无可靠候选则自由文本补充，不编造选项。
2. 主体已确定但缺事实、冲突或时效不足：保留对应原因，不反复询问公司名。
3. 用户选“都看一下”或明确要求分别回答：保留原需求，将主体分别核验并分项展示。
4. 未选择时直接分别回答，仅限候选完整、数量在现有预算内、各主体和全部事实均已核验；
   明确按可能解释分别作答，不能宣称已确定用户指哪家。不能根据词数拆分主体。
5. 首版继续遵守现有部分交付边界：普通独立失败按既有合同处理；证据 insufficient
   仍整体不交付事实。扩大“证据不足时部分交付”属于独立合同变更，不包含在本次批准范围。

## 已批准合同差异

### A. Evidence → 既有编排器：主体缺项证明

增加 `subject-clarification-evidence.v1`，不修改既有充分性判定或把缺项变成 ready。
字段：原 request/trace/actor/session、Goal/Requirement/subject ID、Route/Grant/Release hash、
`reason = ambiguous_subject | unresolved_subject`、候选引用集合、证明 hash 与到期时间。
仅相关 Goal 的主体确未确定且存在可解释缺项时签发；`matching=0` 本身不能触发消歧。
证据错误、权限拒绝、时效错误及主体明确但缺答案均走原路径。

候选只表示“可以请用户确认的主体”，不是所问事实。来源限：
- 本请求权限内的已发布 Entity Registry 身份/审核别名；或
- 本请求已获准处理的文档中有原文依据的完整主体名称。

文档候选提取属于 Execution 的现有知识能力，沿已有注册/协议调用并计入当前预算。
若使用模型，只允许提出名称及原文位置，不授予绑定或权限；每次模型调用仍执行用途/外发检查。
Evidence 验证候选名称原文跨度、内容 hash、KB/文档/revision/Release、准入回执、来源权限与去重。
上下文只能说明名称出现而不能证明与问题有关时，不自动接受其为答案主体；最多以待确认候选展示，
不能据此声称母子公司或业务归属。无可靠提取结果就自由文本澄清，不隐藏提取失败。
候选最多沿用内部 safe_options 的 16 项上限；超限要求缩小范围，不截取前 16 后称“全部”。

编排器只转交类型化缺项结果，不自行生成公司关系，不调用第二套检索。
新证明是澄清材料；Analysis 的事实输入仍只能来自已核验 Evidence。

### B. Query Routing：PendingRouteStateV6 与主体回复

在既有存储中增加 `pending-route-state.v6` 分支，保持旧 V1–V5 不变。
继承身份、版本、TTL、令牌 hash/CAS；新增原 Goal/subject 目标、缺项证明 hash、候选集 hash
和非执行授权上界封印。候选名称/来源及原问题使用既有受审计加密原上下文保存；
普通 pending JSON 和日志不保存正文、姓名或明文令牌。表结构若无需变更则不加迁移，
如确需新增列则按 AGENTS 增加 Alembic revision。

一次性回复沿现有 PendingRouteResume，新增可选 `selected_option_id`；原 message 保留。
选项 ID 为当前状态内不透明 ID，不能成为 entity_id、document_id 或授权凭据。
手动名称与点击选项使用同一服务端解析/重验入口；“都看一下”仅展开该状态中完整已验证的候选集。
自由文本新名称是用户指称意图，仍需在原资源上界内重新确认；不能自动扩大文档/企业数据权限。
手动回复歧义未消除时轮换令牌、保留目标，沿用有界澄清轮数和 TTL。

恢复时核验 actor/session、认证与网络绑定、原目标/候选证明、版本和当前权限，再生成新不可变计划。
复用原权威问题与本轮用户选择，保留需求 ID 和因果关联；不改写原请求记录。
同一个问题多个主体优先保留一个 Goal 多个 subject；独立完成条件才生成多个 Goal，
不得为前端排版强制一公司一 Goal。展开后的每项证据按主体隔离，旧结果不冒充本轮检索。

重复点击只允许一次 CAS 消费；过期、伪造、跨会话和已消费凭据返回既有安全失败语义。
用户独立新问题应关闭旧 pending 并正常处理；携带凭据本身不代表用户一定在回答澄清。
关闭能力后不创建/消费 V6；旧 V6 以明确“该澄清已不可继续，请重新提问”结束，不悄悄转成新问题。

### C. Delivery / 客户端：显示澄清选项，不承担业务判断

公开 RouteClarificationEvent 增加可选的版本化 `subject_choice`：
`schema_version`、安全问题、`options[{option_id,label}]`、可选 `all_option_id`。
凭据仍只保留在当前前端内存，不写入聊天历史。旧客户端忽略新增视图仍能阅读问题并输入名称；
新客户端只使用服务端选项，不从 Markdown 猜公司名。
SSE 与非流式响应使用同一投影；按铁律 #10 同步 schemas/events.py、shared-types、
web/types/events.ts、sseParser.ts 与回归；请求 DTO 的选项字段同步各端。

选项显示在对应助手澄清消息下，支持键盘/读屏。点击沿现有发送入口提交，重复点击禁用。
保留当前同会话单写、跨会话隔离和队列；旧消息或后台会话选项不得自动携带到另一个问题。
过期/已消费/刷新后失去凭据的选项明确不可继续，不能让按钮看似可用却静默失败。

## 实施顺序、依赖与回退

按负责人批准实施 A/B/C；复用原 pending 表与加密上下文，不新增数据库表或独立编排。
合同/存储/隔离、主体回复、候选展示和多主体交付已接线，真实资料效果单独验收。
共享调用方包括流式/非流式聊天、历史消息恢复、旧补槽/文档澄清、复合 Goal、后台会话与队列。

唯一能力开关 `FF_V2_SUBJECT_CLARIFICATION_V1`，默认 false；依赖现有受治理多目标运行、
pending state、加密原上下文与当前 ACL/Release 能力。候选提取超时使用明确自由文本提问或原安全终态，
不在缺来源/权限证明时发选项。沿用请求/模型/工具预算和有界澄清 TTL，不加隐藏重试。
配置已同步 `.env`、`.env.example`、两份 YAML；运行值以根目录 `.env` 为准。
回退为关闭该旗、重启 API、刷新客户端；V1–V5 和原证据拒绝不变，V6 明确停止续接。

## 可执行验证计划

所有合成公司/姓名和来源仅在临时测试库/fakes，不写生产知识库或冻结评估集。

| 案例 | 预期产品结果 / 核验 |
|---|---|
| 合成“星河”有两家候选：星河材料有限公司、星河研发有限公司 | 原问题出现两个选项及都看一下；选择后继续原属性查询 |
| 点击候选 / 手动输入同一全称 | 得到同一目标绑定与授权范围，原问题保留 |
| 都看一下 / 原问题明确分别回答 | 两个主体、姓名、引用、日期分开，顺序稳定；不可交叉借证据 |
| 主体与事实均明确 | 直接回答，没有多余澄清 |
| 无候选 / 主体明确却缺事实 | 前者请求补全；后者指出缺事实，不进入澄清循环 |
| 仅文档日期或历史任职记录 | 不生成当前任职结论；按原时效规则说明限制 |
| 一个独立普通失败 / 一个 insufficient | 前者沿原部分交付；后者沿当前整体拒绝，无静默改状态 |
| 无权限候选 / ACL、Release、网络绑定变化 | 不展示或继续不可用候选；不泄漏存在性 |
| 重复、过期、篡改、跨 actor/session 点击 | 一次消费或明确拒绝，没有重复执行或串话 |
| 处理中切会话、队列发送、独立新问题 | 原会话归属不变，新话题关闭旧澄清 |
| 问候、常识、历史追问、附件、旧 V1–V5 澄清 | 原路径不退化 |

可立即运行的**现状基线**（不代表新功能验收）：

```powershell
$env:PYTHONPATH='apps/api'
& apps/api/.venv/Scripts/python.exe -X utf8 -m pytest apps/api/app/tests/test_route_clarification_resume.py apps/api/app/tests/test_multi_goal_slot_continuation.py apps/api/app/tests/test_multi_goal_document_subject_open_v5.py apps/api/app/tests/test_goal_partial_delivery_v3.py apps/api/app/tests/test_knowledge_content_topic_match.py apps/api/app/tests/test_multi_goal_runtime_handoff.py --basetemp artifacts/history-routing-20261012/subject-clarification-review-retest -q
```

实现后补充上述新行为测试，再运行受影响模块、现有冻结评估、前端全量测试和构建。
本地真实账号验证至少记录“问题→选择→继续”与“分别回答”的请求因果链、候选数量、
选择结果/权限、各层实际状态与最终来源。不在普通日志记录敏感候选正文或令牌。
无合格真实公司证据时只能验收澄清/限制，不能声称真实法人答案已恢复。

已批准 A/B/C 作为同一主链的版本化扩展；保留第五条部分交付边界。
理解点：用户选择确认的是指称意图，来源核验确认的是事实，前者不能代替后者。

## 首版实际边界（2026-10-14）

- Execution 只从本次获准知识结果中的明确公司名称字段提取完整名称和原文跨度；没有引入额外模型调用。纯散文、简称或不可靠候选回到手动补全，不能把它们当作事实关系。
- Evidence 重验候选准入、原文 hash、跨度和来源；新 V6 内容主题准入支持多个主体的精确名称证明，旧 V5 保持原行为。名称出现不证明所问属性，Analysis 仍逐条核验 claim 与主体、证据的关系。
- 首次主体缺项才开启 V6。继续查询后事实仍不足时返回具体限制，不重复询问已选名称；没有新增“失败转成功”的部分交付规则。
- 点击和手动输入已展示名称共用同一入口；未知手动名称通过下述受治理回复判断，独立新话题沿普通历史选择与原路由处理。
- “都看一下”仅对两个以上已展示候选可用。系统不因两个关键词自行拆公司，也没有增加无用户选择的自动候选展开路径；原来明确多主体的问题仍沿既有多目标主链处理。
- 自动化与实际运行证据集中记录在 `docs/reports/2026-10-12-assistant-availability-audit.md`，浏览器夹具不能代替真实模型或生产资料验收。

### 10 月 14 日续答入口修正

真实请求证明普通历史预检可能在 pending 恢复之前失败，前端又把失败视作消费凭据，导致下一条全称被当作公司介绍。
有效 V6 现在先在 Query Routing 内验证账号/会话、令牌、TTL、授权/版本及网络绑定，再判断当前回复。
已展示选项确定性处理；自由文本复用 query_rewrite 模型，仅输入本条文本与固定澄清任务说明，输出 subject/incomplete/other。
该判断不读取旧资料、不决定事实或权限；服务端生成既有 QueryPlan，交给同一 ConversationContextTool/RoutePlan 链。
subject/incomplete 同步排除普通历史文本与来源；other 仍执行普通历史依赖预检。选中后再次验证 pending、当前授权及原范围上界，CAS 消费规则不变。
模型/格式异常保留真实失败，不伪装成缺少名称；不完整名称才有界续问。前端在路由确认消费或成功完成时清理凭据，路由前失败保留至 TTL。
没有新增公开 DTO、SSE 事件、存储或功能开关；沿原 FF_V2_SUBJECT_CLARIFICATION_V1 关闭回退。

### 负责人已批准：仅事实缺项时逐主体部分交付（2026-10-14 已实现，分别回答真实交付已验证）

负责人在本轮明确回复“批准，按此边界实施”。以下是获准的合同边界。

依据：2026-10-14 真实请求 `e1f063d0-b7c5-4935-bed1-2f6e4a2ed7b4` 已恢复已选主体，
执行、Evidence 准入通过，Analysis 返回 `KNOWLEDGE_EVIDENCE_DOES_NOT_ANSWER_QUERY`。
已发布《项目信息.docx》同时提到母公司与子公司，但其法定代表人陈述只归属子公司。
不能借用该姓名回答母公司，也不能声称母公司在所有知识库中没有该事实。
当前 Analysis Batch/Delivery 将事实缺项与拒绝统一为 refused，并扣住其他已核验结果。
负责人要求分项回答时，这构成现有合同差距；以下变更不属于本 ADR 前次批准的第 5 条范围。

批准边界：仅在所有目标来源、主体匹配、权限、用途许可、版本和 Evidence 准入已通过时，
允许 Analysis 将“找不到所问事实”区分为不足。拒权、来源验证失败、主体串用、冲突、时间要求不满足、
模型异常和未经核验的声明仍走原控制，不转成普通缺项，不扩大可回答范围。

具体合同差异（已获批准，以新版本实施，不修改旧版本语义）：

| 合同/边界 | 当前 | 建议 |
|---|---|---|
| Analysis 的逐 Goal 结果与 Batch | verified/refused/failed；refused 全局优先 | 新版增加显式 insufficient；同时带完整逐 subject_id 状态，状态覆盖原 Goal 全部主体，不拆改原需求 |
| 逐主体状态 | 仅通过 Claim scope 体现成功主体 | 类型化 subject_id、verified/insufficient、verified_claim_ids、reason_codes；成功须有独立核验 Claim，缺项不得带 Claim/引用 |
| Analysis → Delivery Request/Projection | 不足与拒绝共用 refused | 新版只把 verified + insufficient 组合为 partial；全部 insufficient 无事实回答；任何真实 refused 仍整体不交付 |
| 用户展示 | 整体失败提示 | 按原主体顺序：已核验事实及独立来源/日期；不足项明确主体与缺少事实。显示“部分完成”，不伪装全部成功 |

不把某 Goal 强行改成 failed，也不让 Delivery 自行推断不足原因或恢复被扣住的 Claim。
Analysis 可在现有预算内逐主体生成与核验，但不检索、不新建记忆；多 Goal 与单 Goal 多主体共用该规则。
用默认关闭的 `FF_V2_GOAL_FACT_PARTIAL_DELIVERY_V1` 隔离新版 Analysis→Delivery 路径；已补齐 FeatureFlags、
根 .env 中文注释、example 和两份 YAML 镜像。本地 .env=true，示例=false；依赖主体澄清及其既有前置能力。
关闭该开关并重启 API 恢复旧合同与整体拒绝。无需新表或第二条编排链。

实际版本为 `GoalAnalysisBatchV3`、`GoalDeliveryRequestV3`、`GoalDeliveryProjectionV3` 及组合交付投影 V2。
新增 `SubjectFactResultV1` 逐项绑定 subject_id、显示名称、状态和已核验 Claim ID；版本校验拒绝串主体与漏项。
仅全部准入成功、无依赖且全部为知识事实问答时启用；目录、业务、报告及其他组合保持旧合同。
Analysis 在已有预算中逐主体生成并独立核验，不增加检索；缺事实须有明确原因，冲突、时效不符、
模型异常或核验拒绝仍整体拦截。Delivery 只读取既有状态和 Claim，公开 SSE 字段与前端解析不变。

验收：两主体分别成功；一成功一事实缺项；均缺项；缺项后转新问题；权限/用途/来源/时效拒绝仍全拒；
恶意把其他公司 Claim 绑定目标主体拒绝；单/多 Goal 一致；旧版本、关闭开关及 SSE 兼容回归。
至少用真实资料验证一次“有证据的子公司 + 缺对应事实的母公司”结果，保留两部分的实际来源边界。

真实请求 `66652dd8-c829-4c62-be77-32329e1b8a2a` 已通过该路径：母公司 insufficient，子公司 verified，
整体 `GOAL_DELIVERY_PARTIAL`，落库 complete。子公司仅引用《项目信息.docx》，并声明业务日期未审核；
不将文档记录当成当前任职证明。测试、先前失败与实际运行的详细记录见既有 availability audit；
新开关下完整澄清续答也已通过：`8752bbb9-ef39-4380-9e2f-6d0516d45675` 发出手动补充提示，
`bcdadace-dee7-4ad3-b041-6ae53c7025ee` 仅凭补充全称恢复同一 pending/Goal，并交付有引用的原问题答案。
负责人回贴页面结果确认。实际语料可靠选项为 0 个，因此生产验收为手动名称路径；
点击/都看一下、隔离与拒绝边界保留夹具验证范围，不冒称已在生产页面逐项验收。
