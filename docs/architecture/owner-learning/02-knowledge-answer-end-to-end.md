# 知识库问答：从发送到历史恢复

核验日期：2026-09-10。源码基线：`df349ae678c78ee334337310f7526cdd091c744a`，另读当前工作区。本文是当前实现的测绘，不是重构提案，也不是线上运行记录。

[打开交互主链图](E:/TraeWorkStation/enterprise-rag-v2/docs/architecture/diagrams/knowledge-answer-current.architecture.html) · [返回系统总览](E:/TraeWorkStation/enterprise-rag-v2/docs/architecture/diagrams/enterprise-rag-v2-current.architecture.html)

## 先读这六个结论

1. 普通聊天页面不提交知识库、文档集合选择；服务器先确定身份与请求，再在授权且就绪的知识库中选择。管理工具的显式资源范围不等于普通页面的请求合同。
2. 当前本地开关选择固定 E0 知识问答主路径：`knowledge.answer-policy`，Goal 为 `knowledge.question_answer`。同仓库存在的旧 document RAG 实现不代表这个请求会执行它。
3. 当前语义选库上限为 3，逐库编译 `knowledge_search` 节点，由同一个 PlanExecutor 执行；不能画成多个独立 RAG Agent。
4. 当前固定 E0 的充分性评估传入 `remaining_calls=0`，不会自动 Delta 补检索。五层 ADR 允许 bounded delta，另一条执行/证据协调实现也有这种能力，但不能移植到本图冒充已接线。
5. 当前默认分析端口是 `BatchFirstDocumentAnalysis`，内部使用 `StructuralAnalysisStrategy`。文档事实以 `exact_excerpt` 核验，不能把它标成“大模型综合推理生成”。路由、选库等环节仍可能使用模型。
6. 历史恢复读取已保存视图，不重新运行问答。已确认会话归属检查；没有在这条历史读取链看到逐条知识库最新 ACL 重校验。这是待 owner 决定语义并专项验证的边界，不应在图上宣称已经解决。

## 阅读顺序与架构归属

交互图按 01 → 11 蛇形阅读；12 是独立的历史读取入口。顶部四个视图可以聚焦阶段，节点“来源”定位关键实现。主图保留成功主线，下面的时序、分支图和步骤说明补足条件，不能把主线箭头理解成无条件执行。

| 图中步骤 | 运行时归属 | 最重要的边界 |
| --- | --- | --- |
| 01 页面发送 | 前端消费者 | 传递请求，不授予权限 |
| 02 请求与身份校验 | API 接入、控制面 | 可信身份、会话归属、请求版本 |
| 03 上下文与路由 | Query Routing | 单份上下文、Goal、RoutePlan、授权决策 |
| 04 授权资源绑定 | Execution 入口 | 只能缩小原始 ScopeGrant |
| 05 固定检索计划 | Execution | 编译固定节点，不新增模型规划链 |
| 06 召回与重排 | Execution | 只读被绑定的发布版本和资源 |
| 07 证据准入与充分性 | Evidence | 工具结果不直接等于可信事实 |
| 08 分析与 Claim 核验 | Analysis | 消费证据，不自行检索 |
| 09 交付与授权复核 | Delivery 加控制面 | 展示已有事实，发出前复核访问 |
| 10 事件与持久化 | 受控交付副作用 | 发布视图、保存终态、完成事件 |
| 11 同一视图展示 | 前端消费者 | 展示 DTO，不重建事实与引用 |
| 12 历史读取入口 | 会话持久化与前端 | 归属校验后读取，不重跑模型 |

唯一运行时仍是 `Query Routing → Execution → Evidence → Analysis → Delivery`。API/Application/Domain/Infrastructure 是代码组织，不是另一套运行时层数。

## 成功请求：调用与返回

```mermaid
sequenceDiagram
    actor U as 用户
    participant W as Vue/Pinia
    participant A as POST /api/chat
    participant M as ServerMemoryService
    participant Q as Context/RoutePlan
    participant X as 授权资源与固定 E0
    participant P as PlanExecutor/knowledge_search
    participant E as Evidence
    participant N as Analysis
    participant D as Delivery
    U->>W: 提问
    W->>A: 会话ID/问题/关联ID/预期版本
    A->>A: 可信身份、会话归属、运行快照、QueryEnvelope
    A->>M: prepare / begin_turn
    M-->>A: 服务端已完成历史、用户轮次版本
    A->>Q: build_packet / plan
    Q-->>A: RoutePlan + ScopeGrant + AnalysisDirective
    A->>X: select + bind / FixedE0ChatPrimary.run
    X->>X: 固定已选库快照与源、编译每库节点
    X->>P: 固定 ExecutionPlan
    P->>P: 当前授权检查、固定版本召回、重排、证据入口复核
    P-->>E: ExecutionResultBatch
    E->>E: 规范化、RRF、准入、充分性
    E-->>N: GovernedEvidenceBundle + SufficiencyDecision
    N->>N: 确定性候选 / ClaimVerifier / VerifiedSnapshot
    N-->>D: 可交付的 AnalysisOutputEnvelope
    D->>D: 引用目录 / DeliveryPlan / AnswerViewModel
    D-->>X: 交付产物
    X->>X: delivery 阶段当前授权重检
    X-->>A: 安全视图和引用
    A-->>W: 经 Collector 发出 answer_view
    A->>M: 收到内部 done 时 complete_turn
    M-->>A: 保存结构化结果成功或显式错误
    A->>A: QueryLogStream 完成日志处理
    A-->>W: done（错误状态不能被覆盖为成功）
    W-->>U: AnswerViewRenderer
```

这是职责级时序，宏运行时委派代码在调用栈中跨这些阶段；不是说这些对象都直接互相调用。执行进度事件可更早发出，受请求版本与开关共同控制。不能把整段流程标成逐 token 生成。

## 01 页面发送：为什么先问“会话是什么状态”

入口：[dialogue.sendMessage](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/stores/dialogue.ts:156)，经 [runBusinessTurn](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/api/business.ts:122) 到 [streamChat](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/api/chat.ts:29)。

- 输入：问题、当前会话、路由偏好；本图不展开附件、销售或报表请求。
- 先获取 `memory-capability`；primary 模式传 `client_correlation_id` 和 `expected_session_revision`，不由前端提供权威历史。
- 前端建立临时 user/assistant 消息，用 `identityRevision` 与 `AbortController` 防止退出登录、切换身份或旧请求回包污染当前状态。
- 普通请求类型显式排除 `kb_id/resource_ids/resource_scope_mode/collection_name`。页面不能通过自称选择某个集合获得读取权。
- 409 类入口拒绝会撤回临时轮次并重读服务端会话；只对符合条件的冲突做受控重试，不能无限重新发送。

调试问题：网络请求里真正发出的字段是什么？为什么临时 assistant 气泡出现，不代表服务器已经接纳了这一轮？

## 02 请求与身份校验：把不可信请求变成服务器合同

入口：[chat](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/chat.py:127)，合同构造见 [QueryEnvelopeService](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/query_envelope_service.py)。

- 输入：`ChatRequest`、服务端认证的 principal、角色、容器与设置。
- 冻结授权相关运行快照，生成 request_id/root_span，验证会话归属；构造 `QueryEnvelope`。actor 不能由请求正文冒充。
- `ServerMemoryService.prepare` 在 primary 模式通过 `begin_turn` 接纳轮次，返回服务端历史；当前用户问题不会再次混入历史造成重复。
- 401：缺少可信认证；404：不属于当前用户的会话；422：请求合同不满足；503：依赖快照或配置不可用。会话版本/并发写入冲突为 409，发生在正常 SSE 接纳之前。
- 输出：可信 `QueryEnvelope` 和带权威历史的 effective request。此时还没有读取知识文档。

源码：[prepare / wrap_stream](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/server_memory_service.py:64)。

## 03 上下文与路由：确定“做什么”，不是“开始找答案”

入口：[run_chat_stream 的共享上下文](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_service.py:395)、[RoutePlanService.plan](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/route_plan_service.py:131)、[GoalRoutingService.route](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/goal_routing_service.py:271)。

- `ConversationContextTool.build_packet` 处理本轮语义与历史，形成共享 `ContextPacket`，后续消费 effective_query，不再维护第二份独立问答记忆。
- `RoutePlanningResult` 携带计划、授权 grant、分析 directive 与决定；这些对象不同，不能都叫“路由结果”而丢掉绑定关系。
- `proceed` 才继续；`clarify` 返回安全澄清问题；`reject` 或计划构建失败终止。澄清恢复使用受控 continuation，不是绕过权限的新自由路径。
- 本图只展开单一 `knowledge.question_answer` Goal。业务查数、附件等从自己的已批准入口接入同一五层，但不是本图的隐式后备方案。

要理解的工程点：自然语言理解可以使用模型，但模型不能覆盖授权结果和确定性业务槽位。

## 04 授权资源绑定：先可访问，再可运行，最后选哪些库

入口：[AuthorizedResourceRoutingService.select](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/authorized_resource_routing_service.py:138)、[EligibleKnowledgeBaseResolver](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/eligible_knowledge_base_resolver.py:45)。

```text
ScopeGrant 内的知识库
  → 当前已确认、未紧急禁用、有激活发布
  → 发布及派生产物可以按版本重新打开
  → 捕获授权知识库快照
  → 当前配置下按知识库画像做语义选择/排序
  → 1～3 个已选库及各自 source/document/version 绑定
```

- 当前就绪集合上限 10，不等于最终选择 10 个；语义选库常量 `AUTO_MAX_SELECTED=3`。
- 普通主线使用服务端就绪集合；语义选库只能在这些候选中选。涉及显式 scope 的其他入口还要保持其硬边界。
- “选库重排”排序的是库画像；第 06 步“文段重排”排序的是召回文段，不能画成同一个模型调用。
- 快照包含内容、文档索引、表格事实索引和画像等版本绑定；一个请求不能前半段读旧发布、后半段自动漂到新发布。
- 缺少可用源、scope 过期、授权版本变化、快照无法闭合都不能偷偷扩大范围。

输出：`ResourceRoutingDecision`，包含 `ResourceSelectionPlan`、快照引用、选中 source 绑定、原始 grant 与精确身份会话绑定。

## 05 固定检索计划：Skill 在这里不是另一个 Agent

入口：[FixedE0ChatPrimary.run](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/fixed_e0_chat_primary.py:98)、[FixedE0SkillPlanCompiler._compile_plan](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/fixed_e0_skill_plan_compiler.py:178)。

- 验证 request/trace/hash、RoutePlan revision、ContextPacket、ScopeGrant、库与 source 绑定一致；锁定内置 catalog 中的 `knowledge.answer-policy` 版本。
- 当前 selected-scope 编译为 `KnowledgeSkillCompileRequestV2`，每个选中 source/KB 对应一个 `knowledge_search` 节点。
- 每个节点保留自己的库、源、文档限制；`max_calls = 节点数`，不能另加未审批调用。节点之间无依赖时可并发，由一个 [PlanExecutor](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/plan_executor.py:82) 管预算、超时与取消。
- LangGraph 只做层间宏调度；Query Routing 已在进入该宏图前完成。固定 E0 从 `route_ready` 开始，停止在 `persist_delivery` 之前，持久化/发送由 API 外层包装器完成。
- 关掉 LangGraph 可用现有 service 宏调度实现，不等于换业务合同；不使用 checkpoint 的宏适配器不代表系统没有会话存储。

对应接线：[Container](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py:1515)、[固定 E0 宏运行](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/fixed_e0_primary_runtime.py:619)。

## 06 召回与重排：真实读取在哪里发生

入口：[KnowledgeSearchTool.execute](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/agent_tools.py:408) → [RetrievalService.retrieve](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/retrieval_service.py:85) → [RetrievalPlanner.plan](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/retrieval/planner.py:70)。

- 工具先验证 node 授权，固定本节点 knowledge_base_id。当前该工具不能执行的显式 document/attachment 过滤会拒绝为 `DOCUMENT_FILTER_NOT_ENFORCED`，不会把过滤丢掉后检索整库。
- `backend_read` 阶段在打开物理产物前重检当前身份会话、授权与资源状态；按固定快照解析集合、文档 chunk 清单和 table facts。
- Planner 可先用确定性公司匹配取 table facts；精确标识匹配存在时使用标识结果，否则向量召回。不是这里默认已经存在通用 BM25 混合召回。
- 候选预算 → 文段重排输入 → reranker → 上下文选择。标识完整行逻辑在开关开启时保留确定性匹配，不让语义排序任意丢掉必要行。
- 当前 YAML 的文段 reranker 配置 `enabled=true, shadow=false`；工厂仍取决于非 test 环境和模型路径是否存在。不宣称本次已调用模型，也不把 `NoopReranker` 说成真实重排。
- 返回后核对 pack 与 snapshot、一致的引用成员关系；在 `evidence_ingress` 阶段再次复核当前授权。部分库失败不能冒充全部正常但“无资料”。

输出：`ToolResultEnvelope`（ok/empty/denied/error 等）与整体 `ExecutionResultBatch`；payload 中的文档片段经过类型化转换，数据新鲜度当前没有权威值时保留未知，不能拿请求时间替代。

## 07 证据准入与充分性：找到内容不等于可以回答

入口：[固定 E0 Evidence 节点](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/fixed_e0_primary_runtime.py:337)、[跨库 RRF](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/evidence/knowledge_skill_fusion.py:9)。

- selected-scope batch 中任意结果不是 `ok/empty`，拒绝为 `KNOWLEDGE_SKILL_RETRIEVAL_UNAVAILABLE`；区别“无命中”和“后端不可用”。
- `EvidenceAssembler.ingest` 校验入口绑定、规范化结果；RRF 按每库名次融合，不直接比较不同库的原始分数。选择保留原 candidate 身份、hash 和来源。
- `EvidenceAdmissionGate` 决定哪些候选可准入，再生成 `GovernedEvidenceBundle` 和充分性决定。
- 本固定模板的 evidence requirement 是至少一条 `document_support`；这是结构性门槛，不证明已回答用户问题的全部语义，也不证明资料永远正确。
- 此路径给 judge 的 `remaining_calls=0`。非 sufficient 进入 limited analysis/handoff；如不可接纳或不可交付，会被后续 handoff/Analysis 门禁拒绝。不能把所有非 sufficient 直接画成“成功有限回答”。

本图刻意不画 Evidence → 自动补检索的实线回路：那是其他协调实现/架构合同中的能力，不是这条固定 E0 的当前接线。

## 08 分析与核验：当前“分析”具体做了什么

入口：[BatchFirstDocumentAnalysis](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/fixed_e0_primary_runtime.py:103)、[StructuralAnalysisStrategy._facts](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/structural_analysis_strategy.py:341)。

```text
Evidence + SufficiencyDecision + AnalysisDirective
  → AnalysisHandoffServiceV2.prepare
  → StructuralAnalysisStrategy.propose
  → ClaimVerifierV2.verify
  → VerifiedSnapshotBuilderV2.build
  → AnalysisOutputAdapterV1.adapt
```

- 文档支持内容成为 `statement_kind=fact` 的候选，文本来自 `content.text`，绑定 evidence_ids，核验方式 `exact_excerpt`。
- 这能确保呈现与证据片段对应，但不等于开放式归纳、因果分析或对现实世界真伪的独立验证。
- 分析不读向量库、不访问 SQL，也没有本条路径上的自由生成 LLM；从图能看懂“为什么输出可能更像证据摘录”。
- 只有 `deliverable` / `deliverable_with_limitations` 可以进入 Delivery；无 snapshot、handoff 拒绝、无支持 claim、预算/绑定失败都不能包装成正常结论。

输出：已验证快照及 `AnalysisOutputEnvelope`，事实来源、限制和展示内容身份均保留。

## 09 交付与授权复核：可展示，不等于还能访问

入口：[BatchFirstDocumentDelivery](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/fixed_e0_primary_runtime.py:182)、[发出前 revalidate_snapshot_access](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/fixed_e0_chat_primary.py:236)。

- 使用 Evidence 的引用身份构造 catalog，要求知识库 lineage；不从生成文本重新解析引用。
- `DeterministicDeliveryPlannerV1` 规划 chat/view_model，`DeterministicAnswerViewProjectorV1` 生成 AnswerViewModel。不能在这里补新事实或自行查数。
- FixedE0ChatPrimary 在获得交付结果后做 `stage=delivery` 的当前授权检查：刚完成计算也可能因为权限撤销而不能发出。
- 正常激活新 Release 与紧急禁用/撤权不同：前者可继续固定请求的旧版本，后者必须阻断；相关 guard 测试覆盖了这个区别。
- Fixed E0 失败路径明确包含 `FIXED_E0_LEGACY_FALLBACK_BLOCKED`，不能为了“给个答案”回落旧链。

输出：安全 `AnswerViewModelV1` 和同源 citations；前端不是再做一遍 Analysis。

## 10 事件与持久化：done 前发生的事情很重要

入口：[API 包装顺序](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/chat.py:447)、[DeliveryViewCollectorV1](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/delivery_view_stream_v1.py:20)、[ServerMemoryService.wrap_stream](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/server_memory_service.py:109)。

```text
run_chat_stream
  → DeliveryViewCollector.wrap_stream
  → ServerMemoryService.wrap_stream
  → QueryLogStream.wrap_stream
  → HTTP SSE / JSON 适配
```

- Collector 接受唯一 request 对应的视图，在内部 done 前发布 `answer_view`。视图缺失或冲突有 warning，而不是静默冒充一份有效视图。
- primary memory 捕获 `answer_view`，在 done 时 `complete_turn`，保存 `message-structured-result.v2.answer_view_model` 与 request_id/引用。
- 持久化失败输出 `server_memory_write_failed`；中断标记 `stream_interrupted`。用户可能已经看到视图，但这不等于它已持久化成功。
- [QueryLogStream](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/query_log_stream.py:70) 在完成事件向客户端结束前处理请求日志；不能把收到 done 单独当作业务成功，仍要看 error/终态。
- 固定 E0 的兼容 `RetrievalEvent` 当前把几个命中计数写为 0；不能据此推断真实无命中。真实进度要看 `execution-task-progress.v2` 与实际执行证据。本次不修正该兼容统计。

## 11 展示：实时和历史为什么能够长得一样

入口：[SSE 消费](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/api/chat.ts:29)、[answer_view 分支](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/stores/dialogue.ts:607)、[AnswerViewRenderer](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/delivery/AnswerViewRenderer.vue)。

- SseParser 处理分块、结束与类型合同；Pinia 接受视图及事件并更新消息状态。
- MessageBubble 使用 AnswerViewRenderer 渲染 typed view。该文件已有别的工作区修改，本次没有编辑它，检查与测试基于当前工作区。
- UI 不通过 Markdown 猜测表格、图表或引用，不从标题字段自行推断业务结论。
- 身份变更或旧请求回包被客户端 guard 忽略；显示错误状态和“后端未返回内容”也不等于模型真的没有执行。

## 12 历史恢复：独立入口，不是断点续跑

入口：[hydrateMessages](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/stores/dialogue.ts:90) → [GET 会话 messages](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/sessions.py:295) → [SessionMessageService.list_messages](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/session_message_service.py:64) → [SqliteSessionMessageStore.list_messages](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/persistence/sqlite_session_message_store.py:105)。

- 当前 owned mode 使用可信 actor_id，先 `_scoped_session` 校验归属再取消息。
- DTO 返回已保存的 `structured_result`；前端 [toChatMessage](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/stores/dialogue.ts:734) 从其中恢复 answerView，交给同一个 renderer。
- 正常 hydrate 只在该会话无本地消息时填充，防止覆盖正在流式输出的内容；读取失败显示历史加载错误。
- 没有重新检索、重新分析或重新生成交付；这也不是恢复 LangGraph 中间节点。
- 该读取链没有逐条知识库最新授权过滤；`_to_message_dto` 也不是这类过滤器。历史语义究竟是“保留当时合法答案”还是“随当前知识库撤权隐藏”，需要 owner 决定，然后补专门测试。不能擅自把既有历史删除或认定已完成实时撤权回收。
- 服务端上下文历史也来自已存完成轮次；旧内容在后续上下文中的使用边界同样值得结合上述语义专项确认，不能仅凭新检索有 ScopeGrant 就认为历史问题已解决。

## 条件、失败与限制：完整分支视图

```mermaid
flowchart TD
    A[请求入口] --> B{身份 / 会话 / 版本通过?}
    B -->|否| H[HTTP 拒绝；不进入正常执行]
    B -->|是| C{RoutePlan disposition}
    C -->|clarify| Q[返回澄清；等待新输入]
    C -->|reject / build failed| R[显式拒绝]
    C -->|proceed + 知识问答| D{授权源 / 版本 / 固定编译闭合?}
    D -->|否| R
    D -->|是| E{每库执行结果}
    E -->|denied / timeout / error| R
    E -->|ok / empty| F[规范化 / 融合 / 准入 / 充分性]
    F --> G{Handoff 可进入分析?}
    G -->|否| R
    G -->|充分或允许受限| I{Claim 核验后可交付?}
    I -->|否| R
    I -->|是| J{交付绑定及当前授权通过?}
    J -->|否| R
    J -->|是| K[发布 answer_view]
    K --> L{保存成功?}
    L -->|否| M[显式持久化错误；不是成功历史]
    L -->|是| N[保存结构化结果 / 完成日志 / done]
```

这里没有 F → E 自动循环：固定 E0 当前无剩余调用额度。终止形状视发生位置区分 HTTP 拒绝、SSE 安全拒绝、warning 或 error；不是所有错误都返回同一个 HTTP 状态。正常空命中与依赖故障必须保持可区分。

## 三处当前知识库授权重检

| 位置 | 校验时刻 | 阻断什么 |
| --- | --- | --- |
| `backend_read` | 读取固定快照的物理产物之前 | 撤销身份会话、失效 grant、变更 source/policy、禁用资源 |
| `evidence_ingress` | 工具读取结束、结果进入证据之前 | 读取期间撤权、成员关系或版本不匹配 |
| `delivery` | 视图生成后、发出之前 | 已计算结果在当前权限下不可再发布 |

共同实现：[KnowledgeBaseAccessGuard](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/knowledge_base_access_guard.py:345)。其作用是验证原 grant 在当前事实下仍可用，不是续期、扩大授权或发一张新的 grant。历史 messages 读取不在这三处检查内。

## 用什么证据判断它真的这样运行

证据分四档：**源码接线已核对 / 隔离测试已运行 / 本地配置意图已核对 / 在线真实问答未验证**。前两档不替代第四档；下面的模型和检索 fakes 不是真实发布库。

| 测试文件（均在 apps/api/app/tests） | 证明范围 |
| --- | --- |
| `test_knowledge_skill_selected_scope.py` | 真 PlanExecutor + fake retrieval；1～3 库绑定、错误发布、文档过滤拒绝、撤权后禁止交付、RRF 身份保留 |
| `test_execution_planning_config.py` | 容器选择 service/LangGraph，开关依赖、默认关闭与镜像 |
| `test_fixed_e0_skill_plan_compiler.py` | 固定计划、catalog/授权闭合、预算 |
| `test_langgraph_five_layer_runtime.py` | 宏调度与现有五层状态合同；不证明实际模型调用 |
| `test_knowledge_base_realtime_security.py` | 三阶段撤权、失效身份会话、固定发布、资源停用、读取前检查 |
| `test_server_memory_primary.py` | 单写者、客户端历史不可信、409、失败轮次、结构化视图持久化恢复 |
| `test_query_log_stream.py` | 完成前日志、结构化答案、错误终态、SSE/JSON 接线 |
| `test_owned_session_message_store.py` | 持久化会话归属与写入合同；不证明 KB 历史 ACL 回收 |

前端：`dialogue.business.test.ts`（22）与 `sseParser.test.ts`（31）共 53 项通过。后端最终计数及图表回执记录在本节后附的验收记录中。

当前 `.env` 明确开启：`FF_V2_QUERY_ENVELOPE_V1`、`FF_V2_ROUTE_PLAN_V1`、`FF_V2_AUTHORIZED_RESOURCE_ROUTING`、`FF_V2_KNOWLEDGE_BASE_SNAPSHOT_PINNING`、`FF_V2_KNOWLEDGE_BASE_SEMANTIC_ROUTING_V1`、`FF_V2_IDENTIFIER_HYBRID_RETRIEVAL`、`FF_V2_SKILL_FIXED_E0_COMPILATION_V1`、`FF_V2_SKILL_FIXED_E0_PRIMARY_V1`、`FF_V2_SKILL_FIXED_E0_CHAT_PRIMARY_V1`、`FF_V2_SKILL_KNOWLEDGE_SELECTED_SCOPE_V1`、`FF_V2_EXECUTION_LANGGRAPH_V1`、`FF_V2_EXECUTION_PROGRESS_SSE_V1`、`FF_V2_DELIVERY_VIEW_MODEL_V1`、`FF_V2_DELIVERY_VIEW_SSE_V1`、`FF_V2_SERVER_SESSION_MEMORY`。`SERVER_SESSION_MEMORY_MODE=primary`。这不是完整依赖表；完整依赖由配置校验器/容器约束。当前进程可能有旧配置或环境覆盖，本次没有重启或切流。

## 下一次一起动手：只追一条真实请求

选一条你有权限的知识问题，在浏览器网络面板记录 request_id，然后依次核对：

1. 页面 payload：没有伪造资源范围；会话版本如何变化。
2. 路由：effective_query、Goal、disposition、授权范围分别是什么。
3. 执行：选了哪些库、对应发布版本、实际执行几个节点；不使用兼容计数 0 判断真实无命中。
4. 证据：哪些片段被准入，为什么充分或受限，哪些来源被保留。
5. 分析/交付：Claim 对应哪条 evidence，视图中对应哪个 block/citation。
6. 恢复：刷新后读取的 answer_view_model 是否与本次保存相同，是否发生新的 `/api/chat`。

这些步骤用真实授权数据时只在本机检查，不把正文、原始查询、内部策略或受限元数据放进可分享图表。本版图表只包含代码与通用合同信息，没有查询业务数据库或导出知识文档。

## 本次未实施的优化

- 没有新增分析模型、自动补检索、技能编排、第二套记忆或新的前端业务功能。
- 没有修改权限语义、历史数据、DTO、SSE、开关、数据库和模型配置。
- 历史授权语义、固定 E0 摘录式回答效果、兼容检索计数是后续评估项，不是本次偷偷实施的修复。

## 验收记录

本次后端两组独立测试合计 **152 项通过**，前端 **53 项通过**，不是全仓库回归：

```powershell
# 工作目录：E:/TraeWorkStation/enterprise-rag-v2/apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_knowledge_skill_selected_scope.py app/tests/test_execution_planning_config.py app/tests/test_server_memory_primary.py app/tests/test_query_log_stream.py app/tests/test_owned_session_message_store.py -o addopts='' -q -p no:cacheprovider
# 63 passed, 10 warnings：Starlette/httpx 与 Python 3.12 SQLite datetime 弃用提醒
.venv/Scripts/python.exe -m pytest app/tests/test_knowledge_base_realtime_security.py app/tests/test_fixed_e0_skill_plan_compiler.py app/tests/test_langgraph_five_layer_runtime.py -o addopts='' -q -p no:cacheprovider
# 89 passed
# 工作目录：E:/TraeWorkStation/enterprise-rag-v2/apps/web
node node_modules/vitest/vitest.mjs run src/stores/dialogue.business.test.ts src/utils/sseParser.test.ts
# 2 files / 53 tests passed
```

迁移测试只操作 pytest 临时 SQLite 数据库，不是业务数据库迁移。没有调用真实知识库问答、远程模型或运行中的服务来证明效果。

Archify 使用现有模板与 schema，没有新增绘图库、Skill 或维护第二套 Viewer。12 个节点的源码引用使用仓库 origin 和固定 commit；来源按钮指向 GitHub 时仍取决于你的仓库访问权限。本文的本机源码链接可独立使用。

```text
diagram_type: architecture
output: E:/TraeWorkStation/enterprise-rag-v2/docs/architecture/diagrams/knowledge-answer-current.architecture.html
specification_sha256: 8167926022d947199860c7d103be6726974fbcaae3a33f1aecbb5a2345d89d37
artifact_sha256: c5be8c521f71671346f7114d5d43f849bf52eef1848fffd90b05ffa275d42cd6
validation: 9/9 showcase, 0 errors, 0 warnings
source_references: 12 verified against local repository
visual_review: passed
correction_rounds: 1 (visual layout)
desktop_viewports: 1440x900, 1600x1000, 1920x1080, 2048x1320
```

四种尺寸自动无溢出；已人工查看最小/最大尺寸的深浅主题四张截图，未见节点遮挡、连线交叉或标签碰撞。自动 visual-check 回执保留 `visualReview=pending`，人工结论在本文单列，没有篡改自动回执。未逐项重测 Viewer 的全部导出与键盘功能。40 个本机文件链接检查通过。
