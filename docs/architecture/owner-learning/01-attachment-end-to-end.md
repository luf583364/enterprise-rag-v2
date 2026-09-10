# 第一课：附件解读完整链路——从上传到回答与历史恢复

配合[技术掌握与渐进优化计划](../../plans/2026-09-07-system-mastery-and-incremental-improvement.md)。本课面向**能看懂代码，但缺少大型项目系统开发经验**的负责人；不再从语法讲起。

这一课要掌握的不是某一个函数，而是：一次附件解读怎样由前端、接口、运行时、存储和展示协作完成；在哪里保持权限与数据一致；出现问题时怎样沿链路缩小范围。可以分几次深入，但始终保留下面的完整地图。

## 1. 用一个具体功能贯穿全课

场景：在智能对话中上传一个自编的测试文本，输入“概述附件的主要内容”，看到带来源的回答，再重新打开同一会话，查看已有回答。

**本课范围：** 先追已实现的附件全文主路径，以及服务端会话记忆为 `primary` 时的保存/恢复。定点问答、开关关闭与拒答作为对照分支，不混入成功主线。上传不等于发布到知识库，不把临时附件等同于已发布文档。

**证据范围：** 2026-09-07 核对了下列关键调用与边界，并运行隔离测试。没有上传真实文件到运行中的系统，没有调用在线模型、业务数据库或重启服务。这里是源码级链路与合成验证，不宣称当前服务进程已按同一配置运行，也不是所有解析器与权限组合的全量审计。

## 2. 先把完整去回程看清楚

有三类关键请求：上传文件、发送问题、读取历史。新会话还会涉及创建会话、查询记忆能力等辅助请求；不是用户点一次操作就只有一次 HTTP 请求。

```mermaid
sequenceDiagram
    actor U as 用户
    participant F as 智能对话前端
    participant A as HTTP 接口
    participant R as Query Routing
    participant X as Execution
    participant E as Evidence
    participant N as Analysis
    participant D as Delivery
    participant S as 附件与会话存储

    Note over F,S: 准备：确认已有服务端所属会话，必要时先创建
    U->>F: 选择测试附件
    F->>A: POST /api/chat/attachments（文件、session_id）
    A->>A: 身份、会话归属、上传校验
    A->>S: 解析并保存原文件、提取文本与分析清单
    S-->>A: 附件记录
    A-->>F: 201 + attachment_ref

    U->>F: 发送“概述附件的主要内容”
    F->>A: POST /api/chat（问题、attachment_refs、会话信息）
    A->>R: 可信身份、请求封装与运行版本
    Note over A,S: 服务端 primary 模式准备本轮会话写入；上下文只形成一份共享结果
    R->>X: 经校验的 RoutePlan、ScopeGrant 与上下文
    X->>S: 在授权范围内读取附件并执行
    X->>E: 带来源与执行状态的结果
    E->>N: 证据包与充分性决定
    N->>D: 已核验分析结果及证据引用身份
    D-->>A: AnswerView + 兼容文字
    A-->>F: SSE 文字与结构化 answer_view
    A->>S: complete_turn 保存文字与结构化回答
    A-->>F: done（若保存失败，先给出 error）
    F-->>U: 渲染回答、引用与限制说明

    U->>F: 重新打开同一会话
    F->>A: GET /api/sessions/{session_id}/messages
    A->>S: 按当前身份与会话归属读取
    S-->>A: 已保存的消息与 structured_result
    A-->>F: 消息 DTO
    F-->>U: 恢复 AnswerView 并用同一展示组件渲染
```

图中五层是职责图，不是五个远程服务，也不是目录搬迁建议。具体调用由现有附件 runtime 和各层适配器协作完成；HTTP 接口不是语义路由层，前端也不是第六层。附件准备、历史读取是周边生命周期，不应为套图而再次执行全部五层。

## 3. 沿真实函数走一遍

路径链接指向真实代码；用函数名定位，不要求从头通读几千行的大文件。

| 站点 | 文件与定位符 | 重点追踪 |
| --- | --- | --- |
| ① 选择文件 | [DialogueView.vue](../../../apps/web/src/views/DialogueView.vue)：`handleFilesSelected`、`ensureAttachmentSession`、`uploadAttachment` | 为什么上传前必须有服务端会话？切换账号/会话后，旧异步响应能否继续修改当前页面？ |
| ② 上传请求 | [chatAttachments.ts](../../../apps/web/src/api/chatAttachments.ts)：`uploadChatAttachment` → [chat_attachments.py](../../../apps/api/app/api/chat_attachments.py)：`upload_chat_attachment` | 前端传文件和 session_id；后端用可信 principal 决定 actor，不信客户端自报所有者 |
| ③ 附件落地 | [chat_attachment_service.py](../../../apps/api/app/application/chat_attachment_service.py)：`ChatAttachmentService.upload` → [chat_attachment_store.py](../../../apps/api/app/infrastructure/storage/chat_attachment_store.py) | 校验、选解析器、提取文本、记录截断情况、构建 analysis manifest、保存原文件与派生内容；没有在这里生成最终回答 |
| ④ 发送问题 | `DialogueView.submitWithAttachments` → [dialogue.ts](../../../apps/web/src/stores/dialogue.ts)：`sendMessage` → [business.ts](../../../apps/web/src/api/business.ts)：`runBusinessTurn → runChatTurn` → [chat.ts](../../../apps/web/src/api/chat.ts)：`streamChat` | attachmentRefs 转成 attachment_refs；根据会话能力携带 correlation/revision；名称含 Business 也仍然走 /api/chat，不能凭名字判定它直接查销售库 |
| ⑤ 可信入口 | [chat.py](../../../apps/api/app/api/chat.py)：`chat` | 身份与授权上下文、运行快照、QueryEnvelope、会话版本冲突、运行对象注入；附件全文主路径不先把旧截断预览拼进问题 |
| ⑥ 路由与选能力 | [chat_service.py](../../../apps/api/app/application/chat_service.py)：`run_chat_stream` 的 `governed_attachment_request` 分支；[route_plan_service.py](../../../apps/api/app/application/route_plan_service.py)；[attachment_primary_dispatcher.py](../../../apps/api/app/application/attachment_primary_dispatcher.py)：`dispatch` | 路由生成计划与范围，dispatcher 只按已校验 Goal 选一次能力；没有资格重新理解问题或扩大范围 |
| ⑦ 执行到交付 | [attachment_full_text_primary_runtime.py](../../../apps/api/app/application/attachment_full_text_primary_runtime.py)：`run` | 校验路由/范围/版本关联 → compile → execution_evidence.run → analyze → deliver；每次跨边界的输入与输出是什么 |
| ⑧ SSE 与会话保存 | [delivery_view_stream_v1.py](../../../apps/api/app/application/delivery_view_stream_v1.py)：`wrap_stream`；[server_memory_service.py](../../../apps/api/app/application/server_memory_service.py)：`prepare / wrap_stream` | 先让结构化视图进入事件流，再由记忆包装器收集；遇到 done 完成本轮持久化，异常与中断不能当成功 |
| ⑨ 页面展示 | [sseParser.ts](../../../apps/web/src/utils/sseParser.ts) → `dialogue.applyChatEvent` 的 `answer_view` 分支 → [MessageBubble.vue](../../../apps/web/src/components/MessageBubble.vue) → [AnswerViewRenderer.vue](../../../apps/web/src/components/delivery/AnswerViewRenderer.vue) | 网络字节变事件、事件更新状态、组件展示已有结构；不从自由文本重新猜业务事实 |
| ⑩ 历史恢复 | [sessions.py](../../../apps/api/app/api/sessions.py)：`list_messages / get_session_message_service` → [session_message_service.py](../../../apps/api/app/application/session_message_service.py)；前端 `dialogue` 历史映射 → [messageStructuredResult.ts](../../../apps/web/src/utils/messageStructuredResult.ts)：`answerViewFromStructuredResult` | primary/owned 模式按 actor 和 session 读存储；从 structured_result 恢复视图，不重新调用模型生成答案 |

**装配是贯穿这张表的另一条线：** 在 [container.py](../../../apps/api/app/application/container.py) 搜索 `chat_attachment_service`、`attachment_full_text_primary`、`attachment_primary_dispatcher`，查看具体对象、依赖与开关如何连接。定义一个类、把类装配起来、开关允许使用、真实请求走到它，是四件不同的事。当前配置须另行核对，不因测试打开开关而修改本机配置。

初读只追这十个站点；第二遍展开 ⑥⑦ 的范围、执行、证据与核验合同。每次深入先指出在完整图中的位置，不能又退回脱离上下文逐个讲 helper。

## 4. 数据在边界上怎样变化

大型项目难点往往不在某一行语法，而在同一份信息经过几个模块后，谁还有资格修改它。

| 数据形态 | 由谁形成 | 下游可以做什么，不能做什么 |
| --- | --- | --- |
| 上传文件 + session_id | 客户端提交 | 后端验证身份与会话归属；session_id 是请求目标，不是访问凭证 |
| attachment_ref + 附件记录/分析清单 | 上传服务与存储 | 后续携带引用、受控读内容；知道引用值不等于获得所有权 |
| ChatRequest | 前端请求适配器 | 表达问题和请求资源；不能直接规定已授权范围 |
| QueryEnvelope + 共享上下文 | 服务端可信入口及路由上下文处理 | 绑定身份、会话、版本与规范化请求；后续消费同一上下文，不各自另读一套记忆 |
| RoutePlan + ScopeGrant | 路由与授权相关服务 | 执行选定 Goal 并守住范围；dispatcher 和重试都不能扩大范围 |
| ExecutionPlan / 工具结果 | 执行编译器与执行能力 | 记录步骤、预算、结果及来源；工具返回的文本还不等于已验证结论 |
| Evidence bundle + 充分性决定 | Evidence | Analysis 只基于受控证据解释与核验；不足不允许暗中另查数据库 |
| verified analysis artifact | Analysis | Delivery 组织已有事实、计算、限制与引用；不能自行补造数字 |
| AnswerView + compatibility_text | Delivery 与其兼容投影 | 前端展示结构化视图；兼容文字服务既有文本消费者，不是另一轮分析 |
| structured_result.answer_view_model | primary 模式下的服务端消息保存 | 历史页恢复已有结构；不能只存正文却期待引用与区块自动还原 |

`session_id` 关联会话，`attachment_ref` 关联附件，`request_id/trace_id` 关联一次运行，`client_correlation_id` 与会话 revision 用于对应本轮提交及并发/重试控制。它们作用不同，不能找个“统一 ID”全部替代；也不要把请求 ID 当成授权凭证。

## 5. 这条链路里，最值得理解的工程设计

### 5.1 上传成功，不等于回答已经成功

上传服务完成的是资料准备：包括解析与保存，并非单纯收文件；回答服务随后才执行路由、证据与分析。

所以用户看到“附件已上传”，只能说明准备请求成功。问题可能根本未发出，也可能在会话版本检查、范围授权、分析核验、Delivery 或前端接收处失败。必须先确定哪个请求/阶段完成，不能直接把所有症状归因于模型。

### 5.2 SSE 是传输方式，不保证这个分支逐 token 展示

当前核对的附件主分支先等待 `dispatch/run` 完成并接收 Delivery 视图，之后才发出该分支的 `StartEvent`、路由事件与兼容文字等事件。不能因为函数叫 `run_chat_stream` 就认定每个计算步骤都会实时推送，或把长时间没有文字直接判成前端故障。

这是阅读现状的结论，不是本课获准修改流式体验。若要优化首个事件时延，应先测量并核对既有 SSE 合同。

### 5.3 引用存在两种合同，不能只盯着旧事件

附件使用的来源身份由结构化 AnswerView 携带。该主分支明确发送空的旧 `CitationsEvent(items=[])`，因为旧合同不能表达同样的临时附件类型。

因此，“旧 citations 为空”不等于“引用丢了”。应继续看 `answer_view.view_model.citations`、组件使用的视图、以及历史保存的 `answer_view_model`。不能为了让旧字段看起来有值，在前端再制造一套引用映射。

### 5.4 实时正确和刷新后正确，是两个验收点

后端先用 `DeliveryViewCollectorV1.wrap_stream` 把 AnswerView 放在最终 done 之前，再用 `ServerMemoryService.wrap_stream` 收集并保存。这个顺序使 primary 模式的历史记录包含结构化视图。

如果实时正常、刷新后丢区块，应沿“事件 → 保存 → 历史响应 → 恢复映射 → 展示”检查。不能直接重跑分析掩盖存储问题。已有错误事件、保存失败和流中断也要分别识别，done 本身不代表所有业务步骤都成功。

### 5.5 “全文”和“定点”是同一主链的不同能力

当前 dispatcher 接受 `knowledge.attachment_full_text_analysis` 和 `knowledge.attachment_targeted_question`。定点路径见 [attachment_targeted_primary_runtime.py](../../../apps/api/app/application/attachment_targeted_primary_runtime.py)。

选择定点后不能因未命中或没有装配实现而偷偷改为全文扫描；附件主路径失败也不能回退到旧截断预览并假装成功。先掌握全文成功路径，再对照定点的输入、证据范围、限制和失败出口，不同时读两套全部实现。

## 6. 把原来的“空标题”放回故障链路

原第一课的案例仍然有价值，但应该这样学：

**现象：** 上传和分析已有结果，最终回答却失败。

**定位思路：** 查看已验证分析结果是否形成、Delivery 视图是否存在，再看 [answer_view_projector_v1.py](../../../apps/api/app/application/answer_view_projector_v1.py) 的 `attachment_compatibility_text`。合同允许摘要标题为空，兼容投影必须能处理，而不能反过来要求 Analysis 编造一个标题。

**修改边界：** 复用已有展示转换，保持正文、事实、来源和原视图不变；不能删掉整个分析校验、改写事实合同或另开回答流水线。现有修复已存在，本课不重复改一次。

**验证层次：** 小测试固定标题与正文规则；跨模块回归检查“真实上传处理 → 主路径 → SSE → 会话存储”仍能贯通。这比单独知道空值怎么写，更接近大型项目维护。

## 7. 用隔离测试验证整段，而不是凭流程图相信它

### 先读一个贯穿多个模块的测试

打开 [test_attachment_upload_answer_regression.py](../../../apps/api/app/tests/test_attachment_upload_answer_regression.py)，定位：

`test_uploaded_text_with_semantic_summary_reaches_sse_and_history`

按以下顺序读，不用先钻进全部 fixture：

1. 准备属于测试用户的会话和临时存储。
2. 通过真实 `ChatAttachmentService.upload` 解析/保存合成文本。
3. 准备本轮会话、路由/授权结果与 runtime。
4. 调用 `run_chat_stream`，套上 Delivery 和记忆包装器。
5. 核对无错误、AnswerView 在 done 前、正文保留、临时附件引用正确。
6. 从会话存储读回消息，确认持久化结构与输出视图一致。

这不是浏览器端到端测试：路由/共享上下文与模型输入输出使用替身，未经过完整 HTTP 上传入口；下游范围/hash/来源关联等检查、文本解析、主路径、事件对象和测试会话存储仍实际执行。测试内的 `_ForbiddenTool` 还能约束不应调用的旧路径。不要把它的通过等同于“线上模型效果、所有上传鉴权、浏览器展示全部已验收”。

### 验证命令与记录

在项目已有 Python 环境中：

```powershell
Set-Location 'E:/TraeWorkStation/enterprise-rag-v2/apps/api'
python -m pytest app/tests/test_attachment_upload_answer_regression.py app/tests/test_attachment_compatibility_text.py app/tests/test_chat_delivery_view_sse_v1.py -ra -p no:cacheprovider
```

预期三个测试文件的用例通过。2026-09-07 本轮运行同一组文件：20 项通过、进程退出码 0；当次未关闭 pytest 缓存，出现一条缓存目录写入权限警告。上面的复跑命令禁用可选缓存，不需要提权或修改项目权限。该警告不是业务断言失败。

前端关联检查：

```powershell
Set-Location 'E:/TraeWorkStation/enterprise-rag-v2/apps/web'
npm.cmd test -- src/stores/dialogue.business.test.ts src/utils/sseParser.test.ts src/views/DialogueView.test.ts
```

2026-09-07 本轮结果：3 个文件、58 项通过。这是前端代码/状态/解析相关自动检查，不是本轮实际打开浏览器点击上传。其他上传 HTTP 权限测试、全文/定点全部回归、真实模型与刷新交互，本轮未全面执行；需要时按接下来讨论的边界选择，不虚报全覆盖。

换环境无法执行时，先核对项目解释器和既有依赖，不盲目全局安装包，不为跑课例连接业务库。

## 8. 第一轮实践：你来做一张故障定位表

先尝试写出检查顺序，再对照参考。不必修改代码，也不做语法填空。

| 症状 | 应先检查的边界与证据 |
| --- | --- |
| 上传完成，但点击发送后没有回答 | 是否真的发出第二个 /api/chat 请求；请求是否携带正确引用和 session；入口是否返回 401/404/409/503，或事件流报告阶段错误 |
| 回答有文字但看不到引用 | answer_view 是否到达、视图中的 citations 是否存在、状态与渲染组件是否收到同一视图；不能只看旧 citations |
| 当前页面正常，重新打开丢了区块 | primary 模式是否保存 structured_result；历史响应是否带回 answer_view_model；前端恢复与渲染是否消费它 |
| 切换会话后出现上一会话的上传结果 | DialogueView 的当前工作区/身份校验、AbortController 与异步回包落点；不能简单删掉这些判断来减少代码 |

本单元完成标准：

- 能沿同一个附件引用，从页面上传追到回答显示，再追到历史恢复。
- 能说明哪里只是准备资料、哪里实际取证、哪里核验、哪里只负责展示。
- 能用代码/测试指出至少一个范围检查、一个状态一致性保护和一个失败出口。
- 能区分源码已定位、测试替身验证与真实运行验证。
- 能先列修改的上下游、必须保留的行为和应跑测试，再提出一个范围明确的小改进；允许结论是暂时不改。

**下一次合作从 ① 到 ⑤ 开始深入，但每一步都回看完整图。** 然后展开 ⑥⑦ 与既有集成测试，最后由你先提出排查或改进方案，我核对边界与证据。不是重新按语法进度从头上课。
