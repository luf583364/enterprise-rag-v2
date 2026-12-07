# P7 / P8：前端会话、恢复、流式与终态

基线 `audit-20261112-b01`。本节使用当前源码，不把页面标签、旧报告或测试名称当作实际运行证明。[前端源哈希核对](../evidence/frontend-source-check.json)为 244/244 与初始基线一致；[清单](../evidence/frontend-inventory.json)、[静态导入边](../evidence/frontend-relations.json)、[30 条叶子路由](../evidence/frontend-route-map.json)提供导航。只有冒号心跳进行了本轮纯函数隔离运行，见 [FE-PROBE](../evidence/frontend-parser-probe.json)；没有提交聊天、登录、取消或重启请求。

## 入口与装配

`main.ts:11` 挂载 Vue、单个 Pinia 与 router。`router/index.ts:9` 注册 11 个直接页面入口；`modules/console/routes.ts:31` 用 `navigation/registry.ts` 中的 18 个后台导航项动态生成子路由，另有 `/admin/profile`。共 **30 个叶子路由 / 29 个页面文件**，销售与物流共用 SalesBiView。`/admin` 布局及空路径重定向不另算业务页面。所有 30 条都有组件和静态依赖去向；这不是 30 条业务链路已运行。

|用户入口|实际路径|已核对责任|尚未证明|
|---|---|---|---|
|智能对话 `/dialogue`|DialogueView → dialogue store → runBusinessTurn → streamChat → `POST /api/chat`|消息/附件引用/历史握手；按事件更新对应会话；后台任务恢复|实际登录用户的当前默认模型、后端装配及同一次请求全程|
|业务页 `/business`|BusinessView → analytics store → requestAnalytics → `POST /api/business/analytics`|JSON分析请求，默认business-default会话和template叙述|当前数据库绑定与真实查询结果；见P5|
|知识库 `/knowledge`|KnowledgeView → KnowledgeRetrievalPreview → preview API|独立请求/响应，**不经过 SSE parser**|参见 [P2 样板](retrieval-preview.md)|
|其它 27 条叶子路由|[route-map](../evidence/frontend-route-map.json)逐项组件、权限、API模块/调用点|源码注册与模块导航完整登记|未逐按钮完成业务语义及运行验收；清单保留未知，未称死代码|

```mermaid
flowchart LR
  V[DialogueView] -->|符号调用 F-FE-06| D[dialogue store]
  D -->|符号调用 F-FE-09| B[runBusinessTurn / runChatTurn]
  C[旧 chat store：页面可达性未证明] -->|符号调用 F-FE-22| T[streamChat]
  B -->|符号调用| T
  T -->|HTTP POST 或恢复 GET| API[/api/chat 与 agent-runs/events]
  API -->|SSE 事件交接| P[SseParser]
  P -->|事件交接| D
  D -->|内存状态投影| M[MessageBubble / Delivery renderer]
  D -->|HTTP 读取| H[/api/sessions messages / pending-task]
  M -->|Office 状态轮询| O[SkillRunPanel]
```

图中都是源码调用/合同关系；不是实时 trace。节点定位见下方 F-FE 编号与 route-map。

## P7 逐步链路

|步|动作、符号|输入/前提及读取|分支、输出、副作用、失败与结束|证据|
|---|---|---|---|---|
|1|刷新 → router.beforeEach / auth.initialize|浏览器会话提示；服务器 `/me` 与 access context|本地提示不包含身份凭据；未认证去登录；要求改密先去改密；能力不足回首页。网络失败不会凭本地提示授予身份|F-FE-01|
|2|会话列表 → hydrateSessionList|服务器 session 列表、identityRevision；`dialogue`/`qa`类型|生成缺失默认会话；选择服务器会话；失败留当前本地列表并显式错误|F-FE-02～03|
|3|打开旧会话 → selectSession / hydrateMessages|session ID；内存已有消息/已hydrated集合|仅在内存空时读取消息；身份变更丢弃迟到响应；接着恢复 pending、agent、report；不会自动重提业务问题|F-FE-04～05|
|4|提交追问 → sendMessageForSession|用户原话trim、引用、网络绑定、memory-capability|primary只传revision/correlation，history空；旧模式传最多20条成对闭合消息。新请求不读取助手错误轮作为业务历史|F-FE-06～08|
|5|服务器拒绝旧 revision|HTTP失败code、原mode、刷新capability|只对primary revision冲突且新revision ready进行一次重试；有网络绑定不自动重试。其它入口拒绝删除乐观消息对并读服务器历史|F-FE-06|
|6|恢复待补条件|pending task ID/revision；POST resume返回token与expiry|验证同一task且未过期才保存；下一次用户输入携带，取消待办也是用户回合，非客户端直接删服务器状态|F-FE-18|
|7|恢复已执行的后台任务|agent run列表、requestID、状态、deadline|失败/中断且仍有效只显示“继续”；观察任务使用GET events；用户点击继续才POST resume|F-FE-17|
|8|重建历史显示|MessageDTO structured_result v1/v2、delivery_status|按既有版本投影view/table/files/progress；非法文件清单不生成下载；历史消息状态不等于文件当前授权仍有效|F-FE-20～21|

## P8 逐步链路

|步|动作、符号|输入/读取|分支、输出、副作用、结束/异常|证据|
|---|---|---|---|---|
|1|send → runChatTurn|用户原话、server memory条件、attachments、能力协商版本|固定 workspace auto；把 camelCase 转 snake_case；不调用另一前置路由器|F-FE-09|
|2|streamChat|POST `/api/chat` 或 GET owned run/events；AbortSignal|90秒无网络数据超时；只有精确的v2字段422拒绝可重协商一次v1；HTTP错误保留状态|F-FE-10|
|3|UTF8 decode → SseParser.feed|网络字节、双换行事件块|验证事件/数据类型和顺序；done前EOF拒绝；冒号保活块被当非法事件，是本轮隔离复现的首个偏离|F-FE-11～14；FE-PROBE-03/04|
|4|applyChatEvent|request/session/run绑定、sequence、plan_revision|正文、引用、view、分段草稿、进度各存对应字段；迟到、旧序号、终态后progress不应用|F-FE-15|
|5|runChatTurn返回 → sealAssistant|error/route/final view/progress综合结果|HTTP200/done均不单独证明业务成功；failed/permission_denied封为error，其余完成；保留部分正文和引用|F-FE-09、15|
|6|停止输出|当前run controller、agentRunID、report requestID|发送明确取消请求再停止读；取消失败显示未确认；本地状态error且保留已收正文，不假定后台计算已停止|F-FE-16|
|7|连接断开/刷新|已保存request/run、服务器状态|agent观察重放/明确resume；report按request恢复；不自动重发原始问题|F-FE-17、19|
|8|Office独立执行|office_skill_run绑定request/session|聊天done后SkillRunPanel继续每2秒poll；只有succeeded显示下载；cancelling不是cancelled|F-FE-24|

## 核心函数卡片

以下卡片共同输入版本为 b01，具体文件字节见 frontend-source-check；所有运行未知均指没有同基线的真实页面请求trace。相关测试仅作为可复用验证入口，本轮未运行这些测试。

### F-FE-01 · router.beforeEach / auth.initialize

源码：[router/index.ts:57](../../../../apps/web/src/router/index.ts#L57)、[auth.ts:56](../../../../apps/web/src/stores/auth.ts#L56)。调用方是 Vue Router 导航；输入 `to`、用户/能力状态、localStorage 的session-present提示。initialize仅在未初始化或force时探测；无提示时直接匿名，有提示才读identityApi.me并加载accessContext；请求序号拒迟到结果，401清提示，其它失败设错误。beforeEach依次处理login、匿名、强制改密、`/dialogue?new=1`、capabilities；new会话意图先hydrate，再移除query防止刷新重复创建。权限依据来自服务器context，前端仅隐藏/阻止导航，真正资源权限仍由后端检查。副作用为状态与探测GET；登录另行POST，不由本函数自动发生。完成是返回true/重定向，不代表业务API可用。未知：本机当前cookie/角色未读取；未运行登录。

### F-FE-02 · hydrateSessionList

源码：[sessions.ts:164](../../../../apps/web/src/stores/sessions.ts#L164)。调用方ensureHydrated（合并同一次加载promise）。输入startNewDialogue、当前identityRevision；读sessionsApi.list。清/重建persistedSessionIds，按DTO保留网络binding和revision；可插入新的dialogue本地会话，为缺失dialogue/qa补默认。选最新持久会话并尝试持久化当前dialogue。identity变更不应用结果。失败时hydrationStarted=false且用户可见错误，保留本地状态；finally只解除本身份loading。副作用包含在后续ensurePersistedSession中可能POST建会话，因此“刷新列表”不是完全无写入。完成是布尔hydrated，不是消息已恢复。测试入口sessionBootstrap.test.ts、sessions.test.ts；当前列表顺序与账号数据未实测。

### F-FE-03 · ensurePersistedSession

源码：[sessions.ts:218](../../../../apps/web/src/stores/sessions.ts#L218)。调用方hydrate、memory准备与消息持久化。输入sessionID；前提用户已认证且本地存在记录。已知persisted直接true；两个固定default ID禁止建库，未知ID false；同ID并发复用pendingPersistence。POST `{session_id,session_type,title}`，成功或409记持久化；其它失败false。identityRevision变化不接受结果；finally清本身份pending。状态写在Pinia，真正owner/重复ID由API保证（本函数将409理解为已存在，不能以此证明所有409具有相同语义，需与sessions API核对）。返回true仅允许下一步memory probe。测试sessions.test.ts；未提交建会话请求。

### F-FE-04 · dialogue.selectSession

源码：[dialogue.ts:183](../../../../apps/web/src/stores/dialogue.ts#L183)，调用方DialogueView watchers/历史选择。输入目标ID；ensureSession建立内存bucket，更新selected ID、trace bucket和已读标记；顺序hydrateMessages→loadPendingTask→restoreAgentTask，随后启动restoreReportTask。函数立即true，不等待恢复完。每条异步链在下游检查identity/active run；选择新会话不会把旧任务输出写入新会话。状态/草稿/activeRuns均按session键隔离。未知：同时有agent及report时的真实服务器返回与选定顺序；不由静态图推断无竞态。

### F-FE-05 · dialogue.hydrateMessages

源码：[dialogue.ts:337](../../../../apps/web/src/stores/dialogue.ts#L337)。输入targetSessionID，读取hydratedSessions和messagesBySession。已hydrated返回；先标记，非空内存直接返回，避免覆盖流式内容。ensurePersistedSession后GET listMessages，只有身份未变且目标bucket仍存在且仍为空才remote.map(toChatMessage)。失败撤hydrated标志并设置可重试错误；retryHistoryLoad显式重置再读。无自动合并新旧消息；非空会话的全量刷新由refreshPrimaryTranscript负责。副作用为内存、可能建会话；GET本身无业务重提。完成表示本次读取已处理，并不证明后台任务结束。

### F-FE-06 · dialogue.sendMessageForSession

源码：[dialogue.ts:486](../../../../apps/web/src/stores/dialogue.ts#L486)。调用方sendMessage、队列派发、主体选择、取消待办。显式输入content/attachmentRefs/outputRef/refresh/queue/skill pins；隐式读取身份、网络binding、待澄清凭据、memory能力。空文/已有active run/正在恢复/网络blocked直接false。先建立preparing run；队列必须绑定同revision且重新检查网络可用；memory准备失败删除准备状态并显示未发送。绑定网络必须primary，禁止回退客户端历史。

准备成功才建立乐观user/assistant两条，client_message_writes_allowed为true才append用户消息。原问trim保留；附件去空去重；primary发送空history、唯一correlation及服务器revision，其它模式用completedChatHistory最近20条。execute回调被identityRevision与run对象双重约束。收到结果后仅无network binding、primary revision冲突、刷新状态ready且revision变化时再execute一次；不是一般模型重试。有network/egress入口拒绝删除临时两条；primary入口拒绝也删除并读取服务器history。未消费的澄清在前路由失败保留，路由事件负责清除已消费凭据。stream_incomplete可按request恢复已完成report；否则保留result text/citations再seal。finally只释放自己run，按结果继续队列或暂停，必要时恢复report。布尔true表示本次提交已形成结果/错误展示，**不等于业务成功**。无新增权限，重复执行风险受correlation、revision及后端幂等控制；其后端保证见主链审计。测试dialogue.business.test.ts:945/1285/1330/1346及dialogue.network.test.ts:499；未真实提交。

### F-FE-07 · dialogue.resolveMemoryCapability

源码：[dialogue.ts:1144](../../../../apps/web/src/stores/dialogue.ts#L1144)。调用方F-FE-06。输入sessionID，先ensurePersistedSession，身份变化AbortError；GET memory-capability，404转为缺少能力错误，**不**降级disabled。成功返回DTO，frontend没有在此全面运行时校验DTO字段，服务器schema是上游保证者。primary拥有会话事实和消息写入，client只请求下一轮；非登录模式由disabledMemoryCapability明确产生客户端模式。state无独立历史库。未知：运行端三个memory开关和DTO实际值由父审计确定。

### F-FE-08 · completedChatHistory

源码：[chatHistory.ts:30](../../../../apps/web/src/utils/chatHistory.ts#L30)。调用方dialogue/send及chat/send。输入带role/content/status的消息数组、可选maxTurns；没有I/O或权限决策。遍历保存最近一个完整非空user，只有下一条完整非空assistant才追加成对记录；失败、streaming、孤立assistant及被后user覆盖的user均不进入历史。status缺失按complete兼容。最后slice(-maxTurns)，dialogue传20，单位实际是**消息条数**，通常10轮问答，不应称20完整轮。输出只role/content，结构化view、附件、引用不在本函数中转入模型历史；这些由其它请求字段/服务端对象保证。测试dialogue.business.test.ts:735/986；未做新实跑。

### F-FE-09 · runBusinessTurn / runChatTurn

源码：[business.ts:130](../../../../apps/web/src/api/business.ts#L130)、`:138`。runBusinessTurn纯转发并发planning回调；runChatTurn以streamChat作为唯一交互入口。输入camelCase BusinessTurnRequest转ChatRequest snake_case：workspace auto，v2 task progress、v1 report progress、v2 delivery、v1 verified sections；按显式输出引用选report/answer；network binding仅带method/revision，不由浏览器授权。

边收事件边调用页面回调，过滤检索提示型answer_delta以免写正文；保留最后table、citations、route、view、progress。结束后status优先级为授权拒绝→ErrorEvent→reject route→复合failed/refused或view failed/refused→其余展示判断。取消route作为已处理的用户动作映射success，非任务成果成功。catch保留已收正文、requestID、引用及events，传输/契约错误转failed结果，不让异常吞掉半成品。此结果`status=success`与AnswerView partial并存合法，展示仍按view标部分交付。副作用只有网络和回调，不查询第二个workspace router。测试api/business.test.ts、dialogue.business.test.ts:860。异常原因显示与业务语义不能只看这个粗粒度status。

### F-FE-10 · streamChat

源码：[chat.ts:36](../../../../apps/web/src/api/chat.ts#L36)。两调用方F-FE-09和旧chat.send。输入request、AbortSignal、onEvent、可选observeRunId/onRun；没有observe ID时POST `/api/chat`，有时GET `/api/chat/agent-runs/{id}/events`且不带业务body。读取响应X-Agent-Run-ID交回store；90秒计时覆盖等header及每次reader.read，任意字节刷新静默计时，不覆盖服务端模型总预算。

只有新请求明确v2、HTTP422且唯一literal_error位于delivery_stream_version并期望v1时重发一次v1，随后start追加兼容warning；其它HTTP失败抛ChatApiError，已执行请求不因普通故障自动重发。JSON响应走兼容合成start/route/table/answer/citations/done；SSE以TextDecoder保留跨包UTF8，Office session和agent files run/session额外校验。收到done时parser.finish、cancel reader、立即return，不等HTTP EOF；EOF先补换行交付尾块再finish，无done报incomplete。abort取消reader，finally清timer/listener并releaseLock。业务取消另由F-FE-16发送，reader cancel本身不等于后台停。测试chat.test.ts:119/144/165/266/284；FE-PROBE仅复现纯parser，不含真实网络reader。

### F-FE-11 · SseParser.feed / parseBlock

源码：[sseParser.ts:65](../../../../apps/web/src/utils/sseParser.ts#L65)、`:593`。调用方streamChat/兼容parseSseText；输入已解码字符串。feed累加buffer，按CRLF/LF双换行取块，空白块跳过，非空块交parseEvent。parseBlock跳过空行/冒号注释，收event和data，多data用换行合并；未知event、无event或无data抛SseContractError。`id:`不参与语义也不存恢复游标。

**已证实接缝 F-P8-HB：**后端[observe:118](../../../../apps/api/app/application/orchestration/bounded_agent_online.py#L118)合法保活注释 `: keep-alive\n\n` 被feed当非空块转parseBlock，注释跳过后无event，立即抛错。最早偏离是客户端解析心跳，尚未到90秒静默超时或后台业务终态。[FE-PROBE-01/02](../evidence/frontend-parser-probe.json)正常/空行对照通过，03/04注释完整包与跨包均失败；源码实跑而非仅猜测。特定用户run是否超过15秒无事件未知。测试chat.test.ts:165只用空行保活，后端test_bounded_agent_online.py:35明确产冒号注释，分开通过不能证明接缝兼容。

### F-FE-12 · SseParser.parseEvent

源码：[sseParser.ts:98](../../../../apps/web/src/utils/sseParser.ts#L98)。JSON.parse后要求payload.type与event名称一致；按type校验table/route/resource selection/view/sections/delivery/progress/office/files/citations。view v1检查基本标识、64位content hash、blocks/citations及citation项；v2还要求revision、versioned delivery ref、非空允许kind、reason/artifacts/capabilities数组和Decimal等值类型。它不重新分析事实、不重算业务数字，也不据hash文本本身证明真实性。

report_summary要求v1事件+v2 view、存在pending且无ready产物、无enabled action，再用view校验；Office绑定当前request；agent_files绑定当前session且重复清单须完全相同。delivery草稿和final须F-FE-23匹配。完成返回同一事件供store消费；非法输入抛错，外层保留已有内容。未知：所有后端生产分支的真实schema兼容尚未运行遍历。

### F-FE-13 · SseParser.enforceSequence

源码：[sseParser.ts:153](../../../../apps/web/src/utils/sseParser.ts#L153)。输入已校验事件和seen状态。首事件只接受start或error；禁止done后任意事件、重复start、error后正文/view/分段/进度/office/files；answer_view最多一次，final后不能再发草稿或verified section。report_summary必须只一次、绑定request且早于final；verified sections结束要有绑定final或最后正文/error；delivery draft要有final/error且done request一致。done带message_id时要求非空字符串及request匹配。合法事件更新内部flags/request/session；不写数据库。未带message_id且没有draft/sections的普通done，没有统一在此比较requestID；这是校验范围事实，暂无异run事件真实证据，不升格缺陷。测试sseParser.test.ts:268/278/532/676。

### F-FE-14 · SseParser.finish

源码：[sseParser.ts:84](../../../../apps/web/src/utils/sseParser.ts#L84)。输入buffer和seenDone；剩余非空尾块最后解析一次，清buffer；未done抛stream_incomplete，已done返回尾事件。调用方在done即调用，也在EOF调用。完成条件是传输合同封口，不是答案/文件已完成。异常会通过runChatTurn投影为failed并保留已收文本。FE-PROBE正常对照验证done封口；本轮未执行断网场景。

### F-FE-15 · dialogue.applyChatEvent / sealAssistant

源码：[dialogue.ts:1207](../../../../apps/web/src/stores/dialogue.ts#L1207)、`:1117`。调用方受isCurrent闭包约束的transport回调；输入event +固定session run。start绑定request/timestamp；route保存/清澄清并记report_task；answer_delta的正文由另一个onAnswerDelta通道追加，本分支只记检索提示/出货补充。table/citations/view落对应字段。view failed/refused立即error；verified section/delivery chunk要求当前streaming与request匹配；progress再要求session、递增sequence、非倒退plan revision、稳定agentRunID且之前非终态。agent files同时比较run/session；Office比较request/session。error保留既有正文、无正文才用error.message，seal error；done只写request/messageID/latency，最终封口由runChatTurn结果决定。

seal记录trace快照、清临时verifiedSections/activity；complete且空正文但非Office时给明确空回答/零命中提示；client writes permitted时异步持久化assistant（失败不阻止显示）。非当前session完成记未读。副作用内存/可选message POST；状态`complete`表示显示回合封口，view partial仍是部分交付。测试dialogue.business.test.ts:236/387/403/440/1028；真实跨会话回调未运行。

### F-FE-16 · dialogue.abortStream

源码：[dialogue.ts:858](../../../../apps/web/src/stores/dialogue.ts#L858)。输入目标session（默认当前）和cancelReport=true；读取该run/agentID/requestID。若有agentID，POST cancel，非2xx或网络失败追加“后台取消尚未确认”；有reportRequested另POST report cancel。随后立即release该run、abort controller、暂停队列；已streaming正文保留并追加不完整提示，business标CLIENT_STREAM_STOPPED，seal error。取消HTTP异步，不等待它才能解除UI；用户看到“输出已停止”与服务器最终cancelled严格分开。身份切换传false只停止旧观察，不替新身份发取消。测试dialogue.business.test.ts:176/440/584/643。后台是否停止须查同run状态，不能以UI停止证明。

### F-FE-17 · restoreAgentTask / resumeAgentTask

源码：[dialogue.ts:906](../../../../apps/web/src/stores/dialogue.ts#L906)、`:890`。selectSession触发restore；已认证、session已持久且无active run才GET列表，取最后一条，假设后端store.list有时间顺序（后端list_runs按store顺序过滤，可见性过滤不能当原始顺序证明）。若对应assistant complete且run completed，直接结束。failed/interrupted且deadline未过，只设置可继续，不自动resume。否则创建/复用assistant，清正文/旧progress、用observeRunId GET重放当前attempt事件，client写消息关闭；完成再seal；已存在相同request完成消息时丢临时重复助手。身份或run被替换则忽略迟到结果。

用户点resume才POST `/resume`，失败提示保留已完成操作，成功再observeOnly读取。后端[bounded_agent.py:267](../../../../apps/api/app/api/bounded_agent.py#L267)检查cancelled/deadline/session memory revision；completed或已有job不再开新工作。当前attempt_start默认游标由后端events决定，前端没有Last-Event-ID断点续读。副作用：restore只观察，resume启动原任务后续执行；并非重新发一个新用户问题。未知：真实中断重启/恢复可达性未跑；心跳缺陷会影响长观察。

### F-FE-18 · loadPendingTask / recoverPendingTask / cancelPendingTask

源码：[dialogue.ts:378](../../../../apps/web/src/stores/dialogue.ts#L378)、`:406`、`:436`。load仅在认证、持久session且无运行/恢复时GET，generation+identity拒迟到；disabled清本地，unavailable提示重新完整提问，none清旧澄清；404/501保留旧API兼容，其它错误显式。recover以pending ID与expected revision POST，成功须同ID、有效expiry、当前session/identity/generation都一致才存新opaque resume token；失败删本地credential并提示刷新。activeClarificationResume还会在每次消费前删除过期credential。cancelPendingTask先确保有效credential，再发送“取消当前任务”正常用户轮，服务器裁决持久状态，不由浏览器直接改服务器待办。副作用为resume能力刷新及新user turn；测试dialogue.business.test.ts:625/1066。

### F-FE-19 · restoreReportTask / recoverCompletedReport

源码：[dialogue.ts:970](../../../../apps/web/src/stores/dialogue.ts#L970)、[reportExport.ts:260](../../../../apps/web/src/api/reportExport.ts#L260)。restore读owned session的报告task，优先未恢复running/rendering及未显示ready/failed/interrupted；绑定requestID建立仅观察run，最多120次状态请求，每次间隔1.5秒。summary必须同request；ready后GET by-request取secure_report_path才显示完成链接；failed/cancelled/interrupted显示错误。120次后给“后台仍处理”文字并seal complete，此complete是前端停止等待，**不是报告ready**。401/403拒恢复；身份/abort检查阻止迟到写入。stream_incomplete的轻恢复recoverCompletedReport最多12次，仅404每0.5秒再查；其它错误返回null。所有恢复都不重提业务查询；实际报告权限和链接校验见P6。测试dialogue.business.test.ts:1085；无真实轮询运行。

### F-FE-20 · structuredResultFromMessage / 历史投影函数

源码：[messageStructuredResult.ts:12](../../../../apps/web/src/utils/messageStructuredResult.ts#L12)、`:44`、`:51`、`:58`、`:66`、`:79`。调用方两store持久化与toChatMessage。有answerView时输出message-structured-result.v2及可选shipment/office/files/progress；否则v1 blocks含attachments/table及任务数据，无内容返回null。v2优先分支不另外保留v1 blocks，符合不同版本形状，不是把任意字段都混入一个对象。

读取progress要求request匹配并validateTaskProgress；读取agent files要求session匹配且validateAgentFiles通过，否则undefined（非法历史不变可点击下载）；attachments只读v1、最多32个非空128字符ref并去重；answerView只接受v2外壳及view v1/v2版本，此处没有完整SseParser view内容校验，依赖服务端持久化合同；table仅v1并检查列行类型/metadata。没有新增引用映射或文件访问。未知：历史污染场景和schema升级兼容的真实记录未读取，本节不假定历史等于实时验证。

### F-FE-21 · dialogue.toChatMessage / chatMessageStatus

源码：[dialogue.ts:1453](../../../../apps/web/src/stores/dialogue.ts#L1453)、[chatHistory.ts:17](../../../../apps/web/src/utils/chatHistory.ts#L17)。输入MessageDTO；保留messageID/request/时间/citations，调用F-FE-20提取view/progress/files/table，Office额外要求type、contract、同session/request和runID，user保留attachmentRefs。delivery_status failed或view failed/refused→error，pending→streaming，其它→complete。视图partial不会被改为ready；消息complete与交付partial是不同维度。恢复不保存旧transport traceSnapshot（从DTO不存在的字段无法补造）；也不从文字重新推断业务结构。测试dialogue.business.test.ts:1192、dialogue.network.test.ts:118；旧record实际覆盖另见未知。

### F-FE-22 · 兼容 chat.sendMessage / abortStream / applyEvent

源码：[chat.ts:234](../../../../apps/web/src/stores/chat.ts#L234)、`:308`、`:325`；此处是stores/chat.ts，勿与api/chat.ts同名混淆。当前源码有useChatStore定义及测试，但全src未发现非测试调用；BusinessView仅type-import ChatMessage，并不是调用方。发送前同样memory capability，primary revision/correlation，普通history没有dialogue的20条截断参数；发execution-progress.v2，但不主动协商dialogue的delivery-stream.v2等。applyEvent处理agent_files/start/context/route/retrieval/delta/table/citations/view/progress/warning/error/done；done若仍streaming才按route/view封口，不把error重新变complete。此store**没有**run header onRun、观察恢复与server agent cancel调用；abortStream只停止本地controller并保留正文/error。与新dialogue store是源码行为差异；旧store当前页面可达性未证明，不能由函数差异直接认定用户故障。测试chat.lifecycle.test.ts/chat.error-delivery.test.ts；此store不可据未找到静态调用就称死代码，需另查动态使用或历史兼容约束。

### F-FE-23 · applyDeliveryChunk / requireDeliveryFinal

源码：[deliveryStream.ts:225](../../../../apps/web/src/utils/deliveryStream.ts#L225)、`:638`。调用方SseParser与dialogue reducer使用同一纯函数；输入上个draft/event/current requestID。begin只允许第一次sequence1，绑定request/trace/view IDs、版本、hash、plan ref、citations与有序blocks；后续要求同版本/view且sequence恰好+1。block_start要求前块完成、与manifest槽匹配；text只summary，metric/row/chart分别校验类型、列/序列身份、数目、引用、Decimal字符串等；whole block仅允许finding/limitations/citations/refusal，end要求接收数与total相同。总序号最多4096，块最多32，不无限收流。输出新draft，不创建事实或改变数值。

final要求request/trace/view/schema/hash/ref/citations及可选capabilities一致，全部块完整，locale/timezone/data_as_of/revision一致；剔除artifact/actions后排序内容须与draft确定性内容一致。失败抛Error由parser转SseContractError；草稿不是正式交付，done前需要final/error。未知：`content_hash`在此比较两份服务器值，非客户端独立对业务内容重算；事实正确性仍是后端责任。测试deliveryStream.test.ts。

### F-FE-24 · SkillRunPanel.refresh / cancel / download

源码：[SkillRunPanel.vue:20](../../../../apps/web/src/components/dialogue/SkillRunPanel.vue#L20)、`:35`、`:49`；调用方MessageBubble按office event run/session挂载。refresh先abort旧请求/clear timer，generation递增；GET managedSkillsApi.run，非终态2秒后再读；迟到结果丢弃，错误清run并显示手动刷新，**不无限自动重试故障**。cancel禁止终态/重复点击，POST后若cancelling继续poll，页面明确未确认最终取消。download只在succeeded，用run/artifact请求原件或派生pdf/png；未重算完整工作簿只原件，不提供会触发计算的预览。卸载递增generation并停止请求/计时，不等于取消服务器Office任务。succeeded且unresolved_count>0标部分完成，不能把文件已核验等于所有目标完成。测试SkillRunPanel.test.ts；无真实Office任务运行。

### F-FE-25 · validateAgentFiles / MessageBubble.additionalAgentFiles

源码：[sseParser.ts:198](../../../../apps/web/src/utils/sseParser.ts#L198)、[MessageBubble.vue:188](../../../../apps/web/src/components/MessageBubble.vue#L188)、`:341`。清单要求run/session合法ID、1～16文件、artifact ID不重复、filename安全且≤255、sha256小写64hex、URL精确绑定run/artifact；streamChat再比较响应header/observeRunID。历史也复用此校验。MessageBubble只在assistant且同session展示；有结构化renderer/draft/Office等时保留文件列表，普通正文则去掉已内联同URL避免重复。下载用同源anchor+download，身份来自当前cookie，后端每次重新guard、hash校验（见P6）。这些校验只能保证绑定/形状，不能证明当前权限或文件字节已取到；点击可因权限/release变化拒绝。测试dialogue.network.test.ts:118。

## 合同与状态交叉表

|生产者 → 合同 → 消费者|字段转换/默认/拒绝|完成及版本语义|证据|
|---|---|---|---|
|memory-capability → SessionMemoryCapabilityDTO → dialogue.send|mode primary时history=[]，clientCorrelationID/revision；client writes由服务器字段决定；绑定network时非primary拒绝|探针成功只证明允许提交，非任务成功|F-FE-06～08|
|dialogue → BusinessTurnRequest → ChatRequest|camel→snake；attachments去重；workspace auto；display指令仍在message，不由UI另改effective_query|v2 delivery可仅在精确422降为v1，其它不隐式fallback|F-FE-09～10|
|bounded observe → SSE文本 → SseParser|id被忽略；JSON事件必须type/name一致；冒号心跳块当前被拒|done传输封口；没有done则incomplete|F-FE-11～14|
|task_progress v2 → parser → dialogue|phase/status/node/operation形状校验；序号/plan_revision/run身份受控；终态后进度不覆盖|completed/limited/refused/failed/cancelled不同；UI消息complete独立|F-FE-15|
|verified_section / delivery_chunk → parser/reducer|section身份/引用/序号；draft绑定及final一致性|分段展示不是final；无final/error不得以done封口|F-FE-12～14、23|
|ErrorEvent + done → runChatTurn/store|错误优先；保留已收正文、引用；不把done映成无条件业务成功|失败结果可有部分内容|F-FE-09、15|
|MessageDTO → toChatMessage|structured v1/table/attachments 与v2/view分派；无效file/progress丢弃；旧trace不补造|delivery pending→streaming；failed/refused→error；partial保持|F-FE-20～21|
|agent_files → parser/store/history → anchor|精确绑定run/session/artifact URL；sha256格式；不把用户文字当可信下载|后台未整体completed也可能保留合法已注册文件；下载时再验证|F-FE-25；P6后端|
|office_skill_run → MessageBubble → SkillRunPanel|当前request/session匹配；仅用ID再GET真实state|聊天done后仍可queued/running；succeeded才下载，unresolved独立|F-FE-24|
|report task state → recovery polling → report link|same request summary；ready再GET by-request；失败不显示成功文件|120次耗尽只停前端等待，后台任务未知|F-FE-19|

|状态对象|创建/更新者与持久化|消费者与失效|
|---|---|---|
|auth user/context + identityRevision|auth store，提示key在localStorage但无凭据|所有异步回调；退出/切身份同步清缓存并提升revision|
|sessions / networkBinding|sessions store读服务器DTO；必要时POST；列表仅内存|导航/发送；刷新再读，网络revision变化重新准备模型能力|
|messagesBySession / trace / drafts / queued|dialogue store；primary消息服务端写，兼容append best-effort；草稿/队列本地内存|MessageBubble/Composer；身份变化清除、删会话删对应bucket|
|activeRuns|发送准备时创建；准备→streaming→finally移除；逐session对象身份|锁输入、回调归属、取消；UI切换不把A输出附B|
|pending task / clarification credential|GET task与POSTresume；credential仅内存|下一轮用户输入；expires检查、服务器route消费、task unavailable清除|
|agent job / event journal|后端持久run与进程JOBS；前端只保存runID/observe|GET events按attempt_start重放；resume要revision/deadline；当前运行未核对|
|report task|后端task state；前端绑定request轮询|summary/ready link；有界等候耗尽不改变后台状态|
|Office run|后端managed skill job；前端poll state|SkillRunPanel；terminal停止poll，错误转手动重试，卸载只停观察|
|delivery draft / final view|parser+store独立调用同一pure projector；最终view来自服务器|renderer；final一致性判定，网络断开保留已收部分但不能伪称final|

## 明确未知、覆盖与后续最小核对

1. **源码确认 + 隔离运行确认：心跳合同不兼容。** 当前backend每15秒无业务事件发冒号注释；frontend纯parser对真实字节报错，未到业务done。最小后续修复应在共享parser处理注释块并保持未知业务事件拒绝，补真实producer字节、跨包、error/done、取消与旧调用方测试；本轮没有实施。真实run是否命中此缺陷需同request网络事件与后台journal对照。
2. **待验证：旧chat store当前可达性。** 它与dialogue共用传输/解析器，但不发服务端cancel、不恢复agentID；全src未找到非测试useChatStore调用。本轮曾根据BusinessView的ChatMessage导入推测它是调用方，逐符号核对后推翻：该导入为纯类型，真实业务页调用analytics API。不得将该旧store差异升级为已证实页面故障。
3. **待验证：恢复后显示与服务器终态。** report轮询耗尽会封前端回合但明确后台仍处理；Office done后继续poll；agent可能保留失败任务文件。需要独立检查“等待结束/分析完成/文件ready/实际下载”，不合并成一个success。

本前端分工登记：244自有TS/Vue文件，29页面、30叶子路由、9store、156 store函数、177 API函数、166 API URL表达式、34事件consumer分支、951模板事件绑定；解析失败0。**API URL是调用点，非唯一API数量；模板事件是语法发现，不是业务入口已理解数。** 30/30叶子路由映射到页面与静态依赖，但只有 `/dialogue` 的会话/传输职责在本节深读；`/business`已追到analytics JSON入口但业务计算由P5审计，`/knowledge`见P2，其它页面业务语义仍按清单待核。25张核心卡片覆盖这里确认的关键控制点，相关转发/校验作为卡内依赖记录；未宣称所有156 store函数或177 API函数完成语义分析。

本轮运行：纯parser四组对照，2正常通过、2按预期复现拒绝；真实业务请求0。运行浏览器版本、角色可达性、实际memory模式、并发跨会话、取消完成、刷新后文件当前权限仍待主审计场景证明。机器可读清单的未知项不计作“已理解/已运行”。
