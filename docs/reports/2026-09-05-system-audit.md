# 2026-09-05 系统只读审计

## 结论

当前系统确实存在明显缺陷，不只是回答文案不够好。本次确认 **9 项问题：4 项 P1、5 项 P2**。其中部分为最近提交引入，部分为既有兼容路径在当前运行组合中仍然暴露，不能全部归因于同一次修改。

最需要先处理的是：账号切换后的前端数据隔离、附件解释中的事实核验缺口、部分失败状态丢失，以及异步服务中仍然阻塞的同步调用。功能开关为 `true` 或标记为 Primary，不等于完整产品链路已验证。

本次仅审计：未修改业务代码、配置、数据库，未重启服务、切流、提交 Git 或删除历史实现。新增的是本报告和合成数据诊断材料。

## 范围与证据边界

- 审计基线：`main`，HEAD `3d6a2ec7`；同时检查当前工作树，保留审计开始前已有的 20 个受跟踪文件修改及其他未跟踪文件。
- 覆盖：知识库语义选库、授权与版本绑定、文档/附件查询、Analysis 核验、Delivery、数据库执行边界、普通对话前端、会话与 SSE 生命周期。
- 方法：架构边界审阅、安全审阅、三个独立方向并行审计、当前测试、真实模块配合合成输入的故障复现、只读运行状态和有限日志核查。
- 本机 `/healthz`、`/readyz` 与前端登录页返回 200。这只能证明服务可响应，不能证明模型、索引、数据库以及所有组合路径成功。
- 已确认配置：知识库语义选库、报告叙事、文档 RAG Primary、附件全文/定向检索均为 `true`；资源授权为 `enforce`。
- 没有批量调用真实付费模型，没有进行全业务线上验收或破坏性故障注入。因此不报告“生产失败率”，也不声称排除了所有缺陷。
- 本次未发现可以证明的后端知识库授权绕过。下述账号问题是前端旧响应与缓存隔离失败，不是后端放开了权限。

## 问题总览

| 编号 | 优先级 | 问题 | 证据类型 |
| --- | --- | --- | --- |
| F01 | P1 | 账号切换后，上一账号的晚到响应可重新显示其会话和已缓存回答 | 实际 Pinia store 合成复现 |
| F02 | P1 | 附件结论/建议可带入未验证的新事实与数字，并绑定真实引用 | 实际 Analysis → Delivery 合成复现 |
| F03 | P1 | 知识源部分故障、附件部分核验失败可被呈现成完整结果 | 两条跨层路径复现 |
| F04 | P1 | 同步选库、检索、数据库调用阻塞异步工作进程 | 实际调用路径与并发心跳复现 |
| F05 | P2 | 发送准备期间切换会话，会把消息插入另一个会话 | 实际 dialogue store 合成复现 |
| F06 | P2 | SSE 提前结束但没有 `done`，前端仍显示成功 | 实际解析器与 business API 复现 |
| F07 | P2 | 普通对话入口未回传澄清续接凭证 | 实际 store 复现 + 服务端合同核对 |
| F08 | P2 | 语义选库服务故障仍被描述为没有授权知识范围 | 异常转换与用户消息路径核对 |
| F09 | P2 | 合法中文知识库 ID 会使整次语义选库失败 | 合同校验与真实 selector 合成复现；当前潜伏 |

P1：应在继续扩大功能验证范围前优先修复；P2：明确功能缺陷，但触发条件更窄或影响相对有限。

## F01：切换账号后旧响应与缓存越过身份边界

位置：[sessions.ts:108](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/stores/sessions.ts:108)、[AppShell.vue:102](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/AppShell.vue:102)、[dialogue.ts:75](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/stores/dialogue.ts:75)。

`hydrateSessionList()` 等待会话列表后直接写入状态，没有重新检查当前用户或请求代次。注销虽然清理 session 列表，却不能使旧请求失效；dialogue 的消息缓存也没有按身份清理。AppShell 随后仍选中旧请求返回的会话，已有缓存直接展示，不再经过后端读取。

复现使用真实三个 store 和 fake API，不使用真实用户数据：A 登录并正常加载自己的回答；A 注销、重新登录并产生一个延迟列表请求；再注销、B 登录，先完成 B 的列表请求；最后返回旧 A 请求。结果当前身份仍为 B，列表变成 A 的标题，回答显示 `SYNTHETIC_A_PRIVATE_ANSWER`。

边界：需要同一 SPA 实例中的身份切换与旧请求晚到；已有 A 缓存时可以显示完整回答，没有回答缓存时至少会显示旧会话标题。这不是任意用户都能从后端读取别人的记录。

修复方向：身份变更使全部旧请求失效；所有会话、消息、trace 和流状态按身份隔离并清理；异步写入前核对 actor/request generation。回归必须覆盖“B 已成功加载后，旧 A 请求才返回”，不能只测注销瞬间的空列表。

## F02：已验证前提不等于新结论已经验证

位置：[attachment_semantic_analysis_strategy.py:884](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/attachment_semantic_analysis_strategy.py:884)、[claim_verifier_v2.py:158](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/claim_verifier_v2.py:158)。

附件 finding 使用语义核验，但 overview/action 使用 `premise_bound_interpretation`。后者只检查引用的前提 claim ID 均已验证，继而把新的文本标记为 verified；没有检查解释中新加入的事实或关键数字。

合成原文只有“全文中的第一段。”，finding 原样引用并通过核验。同时模拟模型生成：

- 结论：`The company owes every employee 999 paid leave days.`
- 建议：`Pay each employee 999999 dollars tomorrow.`

实测只调用一次独立 verifier，两条无证据文本都进入最终 view，绑定真实 citation，`view.status=ready`。这证明“引用存在”和“引用支持这句话”在这一分支被混为一谈；不代表真实模型每次都会输出该内容。

归因：该附件分流由 `5e7f482d` 引入，当前工作树仍存在。允许解释和建议本身合理，但不能因此放行新事实、新金额和无证据的义务判断。

修复方向：对解释中新增的事实与关键数字实施正式验证，或恢复适当的独立核验；保留事实、推断、建议的区别。回归包含“前提正确，但新结论夹带错误数字”，不能只检查前提引用合法。

## F03：部分失败状态在适配和展示时丢失

### 知识库分支

位置：[legacy_capability_projector.py:125](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/legacy_capability_projector.py:125)、[chat_service.py:3775](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_service.py:3775)、[chat_service.py:3016](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_service.py:3016)。

知识检索适配器将结果统一标记为 `completed`，警告为空，不读取已有的失败资源和部分结果字段。多个子问题合并时保留 `failed_resource_ids`，却丢失 `partial_result` 与 `unavailable_source_count`。最终采用 Primary 文本，旧 AnswerService 的部分知识源不可用提示也不会补回。

复现结果：正常无命中与故障输入产生完全相同的 capability projection；带部分故障的 evidence pack 经过 Primary 得到 `ready`，没有对应来源故障提示；合并后失败资源 ID 仍在，但 `partial_result=False`、`unavailable_source_count=0`。

### 附件分支

位置：[delivery_planner_v1.py:34](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/delivery_planner_v1.py:34)、[delivery_planner_v1.py:493](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/delivery_planner_v1.py:493)、[answer_view_projector_v1.py:286](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/answer_view_projector_v1.py:286)。

两个原文 finding，一个验证成功，另一个 verifier 抛出 `TimeoutError`。拒绝候选被合并成泛化的 `ANALYSIS_CANDIDATE_CLAIMS_REJECTED`，Delivery 又将其作为非实质限制隐藏。

实测最终 view 只显示一项发现和引用，没有 limitations block，状态仍为 `ready`。内部协调器仍保留泛化的 `ATTACHMENT_DELIVERY_COMPLETED_WITH_LIMITATIONS`，并非所有审计字段都被删除；但用户视图没有说明部分内容因核验服务故障未完成。

进一步核对 [chat_service.py:869](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_service.py:869)：附件成功分支不消费 `primary.outcome/reason_codes`，只发送正文、view、引用与 Done，没有补发对应 Warning。因而该内部限制码没有在传输或前端被重新恢复成部分失败提示。

附件这一过滤由 `5e7f482d` 引入，当前工作树仍存在。不能把“证据确实不支持某个候选”与“服务没能完成核验”当作同一种可隐藏情况。

统一修复方向：沿 Execution → Evidence → Analysis → Delivery 保留 typed partial/failure 状态、受影响覆盖范围和用户可见限制。回归至少组合“一个源成功、一个源失败”“一个核验成功、另一个超时”；不以全单成功/全单失败两个场景替代。

## F04：慢 I/O 会阻塞整个异步工作进程

位置：[chat_service.py:662](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_service.py:662)、[chat_service.py:2948](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_service.py:2948)、[chat_service.py:3321](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_service.py:3321)、[chat_service.py:3436](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_service.py:3436)。

异步聊天主流程中仍直接调用同步语义选库、文档检索以及 DB/hybrid 查询。检索内部使用线程池并同步等待结果，并不等于外层异步事件循环已经释放。

复现：真实 `_run_doc_answer` 接入仅延迟 300ms 的同步检索 fake，同时安排 20ms 心跳；实际心跳在 300.3ms 执行。DB 分支的 350ms fake 对应约 391ms 心跳延迟。当前启用的两个数据库 slot 为 Oracle，因此 DB 分支不是纯粹的未启用死代码。

影响限定在同一 worker：慢模型、索引或数据库 I/O 可能拖住其他聊天、SSE、取消与健康检查。测试数字是合成延迟下的调度结果，不是线上延迟统计。

修复方向：统一梳理 async/sync 执行边界，通过受控线程或异步实现承接阻塞 I/O，并保留预算、取消和并发上限；不能仅修一个具体数据库连接异常。

## F05：发送期间切换会话导致本地消息错位

位置：[dialogue.ts:139](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/stores/dialogue.ts:139)、[dialogue.ts:154](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/stores/dialogue.ts:154)。

发送先捕获 A 的 `targetSessionId`，随后等待 memory capability；等待完成后却通过 `currentMessages()` 取当前显示会话的消息数组。如果此时已切到 B，请求仍发给 A，本地消息却插入 B。

真实 store 复现：A 的消息数组为空，B 出现 A 的问题和空助手气泡，气泡状态保持 `streaming`，但全局 `isStreaming=false`。属于会话绑定问题，不是模型没回答。

修复方向：一次发送的请求、消息、trace、取消和最终状态始终绑定同一会话快照；为准备阶段定义明确生命周期。回归覆盖准备中、流式中、完成前切换会话。

## F06：缺失终止事件的流被当作成功

位置：[chat.ts:61](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/api/chat.ts:61)、[sseParser.ts:64](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/utils/sseParser.ts:64)、[business.ts:180](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/api/business.ts:180)。

读取到 EOF 时，解析器只清空缓冲区，不要求已经收到 `done`；business 层没有 ErrorEvent 就可能返回 success。

复现输入是合法 `start` 和 `answer_delta("partial answer")`，随后结束流，不发送 `done`。实际 `streamChat` 返回 200，真实 `runBusinessTurn` 返回 `status=success` 和半截答案。

边界：这是正常 EOF 但协议未完成的情形；主动抛出的网络异常另有处理，不能据此说所有断网都会被吞掉。

修复方向：终止事件是成功的必要条件；保留已收到文本但明确标记中断，不把半截答案变成完成状态。前端显示和服务端会话提交结果必须一致。

## F07：普通对话丢失澄清续接凭证

位置：[dialogue.ts:245](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/stores/dialogue.ts:245)、[route_clarification_service.py:181](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/route_clarification_service.py:181)。

旧 `chat` store 有澄清 token 保存与回传，而普通对话使用的 `dialogue` store 只将 route 事件存进 trace。其 `BusinessTurnRequest`/发起请求路径没有接上澄清续接字段。

复现先收到带 `resume_token` 的澄清事件，再回复“2025”；trace 内有 token，下一次请求却没有续接凭证。服务端在 continuation 缺失时关闭原 pending 状态，原因可能为 `CONTINUATION_CREDENTIAL_MISSING`。

影响：本应接续回答的短回复被当作新问题处理，原澄清的 lineage 和尝试计数无法正常延续。不是只改一条“请明确任务”的文案就能解决。

修复方向：统一普通对话与旧入口的续接生命周期，正确处理成功续接、过期、取消、新问题替代；不能靠重新猜测历史替代签名凭证。

## F08：模型不可用仍被说成没有授权知识范围

位置：[chat_service.py:677](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_service.py:677)、[authorized_resource_routing_service.py:454](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/authorized_resource_routing_service.py:454)。

embedding 与 reranker 故障被转换为 `AuthorizedResourceRoutingError`；主流程对所有该类异常固定显示“当前授权资源中没有可安全检索的知识范围”。因此用户明明有已授权、已就绪的知识库，仍可能看到类似权限不足的说明。

底层错误码没有全部丢失，错误在于用户消息把不同失败原因合并。它与之前“服务不可用被解释成问题不明确”属于同类缺陷，当前并未在所有路径上修全。

修复方向：区分无候选、权限拒绝、版本绑定异常和选库模型不可用。保留 fail-closed，但明确说明系统故障，不把责任转给用户或要求无意义重述问题。

## F09：中文知识库 ID 的合同与索引校验矛盾

位置：[documents.py:15](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/knowledge_base/documents.py:15)、[knowledge_base_profile_semantic_index.py:18](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/knowledge_base_profile_semantic_index.py:18)、[knowledge_base_profile_semantic_index.py:273](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/knowledge_base_profile_semantic_index.py:273)。

正式 KnowledgeBaseId 和创建入口允许非空、最多 64 字符的中文 ID；语义索引的 snapshot 校验却把逻辑 kb_id 传给 ASCII 文件名校验。

合成复现：`kb_id="知识库"` 能构造合法路由文档，真实 selector 却在打开 artifact、调用 embedding 之前失败，得到 `KNOWLEDGE_BASE_SEMANTIC_SELECTION_UNAVAILABLE`。只要该合法 ID 出现在候选集合，就可能阻断整次选择，不限于最终是否选择它。

实际库中存在该中文 ID 且有 ready release，但当前 classification 为 PENDING，尚未进入可选集合。因此这是已证实的潜伏缺陷，不把它认定为当前英文 ID 库查询失败的原因。

修复方向：逻辑 ID 遵循正式合同，物理 artifact 文件 ID 单独做路径安全校验，不能混用两者。

## 已修复或尚未证明的事项，不计入以上 9 项

- **附件结论标题为空的崩溃：HEAD 有、当前工作树已修。** HEAD 两个附件 runtime 的 `_compatibility_text` 都调用 `headline.strip()`，而合法 SummaryBlock.headline 可为 None。内存加载 HEAD 原函数可复现 AttributeError；当前工作树同输入成功。两个位置保留了重复投影逻辑，是同类缺陷重复出现的具体证据。不能再把它列为当前工作树未修 bug，也不能假设未提交修复已在所有部署生效。
- **健康检查不代表完整依赖就绪。** 当前 readiness 已增加容器初始化检查，不能再沿用旧版“完全写死 ready”的结论；但模型/索引/数据库完整链路仍未由它证明。健康接口显示版本 0.0.0，而包版本为 0.4.0，运行版本识别也需补强。
- **临时正式角色与旧单一 role 的兼容缺口。** 有期限的 analyst 可存在于 formal roles，但执行 policy 仍按兼容单一 role 判定，合成比较可能表现为临时 analyst 被拒绝、永久 analyst 可用。当前 active 用户均为无期限内置单角色，未命中，列为后续矩阵验证，不当作当前截图根因。
- **未启用路径不等同当前事故。** MySQL executor 等兼容实现有进一步核对价值，但当前启用 slot 为 Oracle。本次不将未启用路径的问题混入当前主故障数。
- 语义选库 Top 3、候选上限等与现行设计一致，不能仅因它们有边界就算作 bug。通用 AgentRun 的功能扩展继续遵循用户“目前不着急”的范围。

## 为什么会感觉越改越乱

1. **新主线没有消除入口和适配层的重复语义。** 旧 chat 与普通 dialogue 的澄清实现不同；两个附件 runtime 重复兼容文本投影；LegacyCapabilityProjector 仍影响 Primary 结果。某个入口修好，另一个入口仍走旧行为。
2. **展示优化触及了核验与失败语义。** 最近为让附件输出更像报告，新增了前提式解释，并隐藏部分内部限制；这同时引入了未验证事实和故障不可见的问题。布局改动不应弱化 Analysis/Evidence 的判断。
3. **测试主要证明模块，而用户使用的是组合链路。** 默认测试隔离外部依赖、关闭多数 flag 是合理的；问题是缺少显式开启当前组合后对账号切换、部分失败、SSE 终止、澄清续接的回归。全绿不能证明这些场景已覆盖。
4. **源码、未提交补丁与实际运行状态未形成清楚的验收基线。** 本次就同时存在 HEAD 的已知崩溃、工作区修复，以及只能返回泛化版本号的运行服务。没有明确基线就容易把“代码修了”当成“用户环境验证通过”。

上述结论不意味着五层架构必须推倒重来。当前优先工作是收敛重复状态处理与边界行为，并补组合回归，不是增加另一条执行链或继续堆开关。

## 建议修复顺序与验收门槛

| 批次 | 范围 | 必须通过的产品级门槛 |
| --- | --- | --- |
| A | F01、F04：身份隔离与异步执行 | 旧账号晚到响应不能写入；慢检索/DB 不阻塞独立请求；取消有效 |
| B | F02、F03：证据可信度与部分失败 | 错误数字不能进入 verified 输出；部分超时/来源故障必须显式降级且保留来源覆盖 |
| C | F05、F06、F07：统一对话生命周期 | 跨会话切换不串消息；无 done 不能成功；澄清 token 正确续接与过期 |
| D | F08、F09：选库合同与错误解释 | 有授权但模型故障显示正确原因；合法 Unicode ID 不破坏候选集合 |

修复应沿现有合同边界分批落地。重复实现只在相关验收通过后收敛，保留必要回滚；不建议在审计阶段直接删除大片旧代码。上述门槛通过前，不宜用“都已 Primary”描述完整可用性。

## 本次验证记录

| 检查 | 结果 | 能证明什么 |
| --- | --- | --- |
| 现有前端测试 | 95 个文件，458 项通过 | 现有断言无回归，不覆盖全部本次缺陷 |
| 前端生产构建 | 成功 | 当前代码可以构建 |
| 后端聊天、Primary、SSE、路由、health 定向套件 | 177 项通过 | 所选现有用例通过；不是全后端测试 |
| 附件方向定向套件 | 69 项通过 | 现有 Analysis/Delivery/语义相关用例通过 |
| 知识库方向定向套件 | 93 项通过 | 现有选库/检索相关用例通过 |
| `tests/evaluation` | 120 项通过，31 项跳过 | 已执行部分通过；跳过项不能算验收完成 |
| 前端新增合成诊断 | 4 个缺陷场景复现 | 测试通过表示复现了 bug，不表示修好了 bug |
| 附件治理诊断 | 未验证新事实和部分核验失败均复现 | 真实 Analysis → Delivery 边界有缺口 |
| 异步心跳诊断 | 20ms 心跳受 300ms 同步检索阻塞 | 当前调用位置阻塞事件循环 |
| `git diff --check` | 通过 | 没有发现当前受跟踪 diff 的空白格式错误 |

各定向套件存在交叉，不将 177、69、93 相加声称为互不重叠的测试总数。本次没有重跑全后端，也没有将此前其他任务的全量通过数字算进来。

### 合成复现材料

- [附件核验与部分失败探针](E:/TraeWorkStation/enterprise-rag-v2/scripts/audit/governance_probe_20260905.py)：仓库根目录运行 `python scripts/audit/governance_probe_20260905.py`。不连接真实模型或数据库。
- [异步阻塞探针](E:/TraeWorkStation/enterprise-rag-v2/scripts/audit/runtime_blocking_probe_20260905.py)：仓库根目录运行 `python scripts/audit/runtime_blocking_probe_20260905.py`。
- [前端 4 个复现场景快照](E:/TraeWorkStation/enterprise-rag-v2/apps/web/.audit/system-audit.probe.ts.txt)：已以临时 `.test.ts` 文件运行并通过复现断言，审计后改为 `.txt`，避免把“bug 必须存在”的断言纳入日常回归。需要复查时临时恢复测试后缀，在 apps/web 运行 Vitest；正式修复应改为正确行为断言。

报告中的现状结论只适用于上述审计基线及当时的工作树。后续应把修复后的失败矩阵、运行版本和验收记录与具体提交绑定。
