# 当前运行架构审计（2026-07-24）

> **SUPERSEDED CURRENT-STATE SNAPSHOT.** 本文只记录 2026-07-24 当时的 Shadow/Legacy
> 接线，不再代表当前运行真值。当前运行状态见
> [`system_operating_guide.md`](system_operating_guide.md)；当前架构权威为
> [`2026-07-26-five-layer-runtime-delivery-boundary-v1.md`](../decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md)：
> `Query Routing -> Execution -> Evidence -> Analysis -> Delivery`。

## 第五批后的真实运行链路

```mermaid
flowchart LR
    UI["Vue 智能对话"] --> API["FastAPI /api/chat"]
    API --> CHAT["ChatService.run_chat_stream<br/>当前总编排器"]

    CHAT --> INGRESS["QueryEnvelope v1"]
    INGRESS --> CONTEXT["共享 ContextPacket"]
    CONTEXT --> ROUTING["GoalRouting + RoutePlan v1"]
    ROUTING --> DECISION["AnalysisDirectiveDecision v1"]
    DECISION -->|ready| DIRECTIVE["AnalysisDirective v1<br/>请求内完整制品"]
    DECISION -->|clarify / rejected| STOP["类型化停止<br/>禁止 fallback"]
    ROUTING --> LEGACY_ADAPTER["LegacyExecutionIntentAdapter"]

    LEGACY_ADAPTER --> BUSINESS["Legacy BusinessService"]
    LEGACY_ADAPTER --> DOCUMENT["Legacy AnswerService"]
    LEGACY_ADAPTER --> DATABASE["Legacy DbService / Query Catalog"]

    BUSINESS --> LEGACY_ANSWER["Legacy Table / Answer"]
    DATABASE --> LEGACY_ANSWER
    DOCUMENT --> RETRIEVAL["RetrievalService"]
    RETRIEVAL --> TABLE_FACT["TableFact"]
    RETRIEVAL --> VECTOR["Vector Store"]
    DOCUMENT --> GENERATION["Prompt + Generator"]
    GENERATION --> LEGACY_ANSWER
    LEGACY_ANSWER --> SSE["现有 SSE + Citations"]
    SSE --> UI

    BUSINESS -. "复用同一次已授权结果" .-> CAPTURE["CapturedCapabilityResult"]
    DATABASE -. "复用同一次已授权结果" .-> CAPTURE
    RETRIEVAL -. "复用同一次已授权结果" .-> CAPTURE

    CAPTURE -. "EE-13 Shadow" .-> EXEC_EVIDENCE["Execution / Evidence Shadow"]
    EXEC_EVIDENCE --> NORMALIZE["Normalize + Admission"]
    NORMALIZE --> BUNDLE["GovernedEvidenceBundle"]
    BUNDLE --> SUFFICIENCY["SufficiencyDecision"]

    DIRECTIVE -. "AN-05 Shadow 输入" .-> ANALYSIS_RUNNER["Analysis Shadow Runner"]
    SUFFICIENCY -. "AN-04 Shadow 输入" .-> ANALYSIS_RUNNER
    ROUTING -. "仅在 AN-05 无输出时" .-> FALLBACK["显式 legacy_fallback<br/>非权威兼容解析"]
    FALLBACK -.-> ANALYSIS_RUNNER

    ANALYSIS_RUNNER --> HANDOFF["Analysis Handoff"]
    HANDOFF --> CANDIDATE["Structural Candidate Strategy"]
    CANDIDATE --> VERIFY["ClaimVerifierV2"]
    VERIFY --> SNAPSHOT["VerifiedAnalysisSnapshotV2"]

    EXEC_EVIDENCE --> EE_STORE["EE Comparison Store"]
    SNAPSHOT --> ANALYSIS_STORE["Analysis Shadow Store"]
    EE_STORE --> ADMIN_API["Admin Comparison APIs"]
    ANALYSIS_STORE --> ADMIN_API
    ADMIN_API --> ADMIN_UI["线上 Trace<br/>能力对比 / Analysis Shadow"]

    SAFE_STATE["未来图状态只保存<br/>ref / hash / count / reason"]
    DECISION -.-> SAFE_STATE
    HANDOFF -.-> SAFE_STATE
    SNAPSHOT -.-> SAFE_STATE

    CONTROL["Cross-cutting controls<br/>Auth / RBAC / ScopeGrant / Read-only DB<br/>Audit / Trace / Release / Data Profile"]
    CONTROL -.-> CHAT
    CONTROL -.-> EXEC_EVIDENCE
    CONTROL -.-> ANALYSIS_RUNNER

    classDef main fill:#fff4e8,stroke:#b96b22,color:#5a3415;
    classDef shadow fill:#eef7f2,stroke:#2f6d55,color:#173d2e;
    classDef contract fill:#edf3ff,stroke:#496b9e,color:#203651;
    classDef stop fill:#fff0ed,stroke:#c95845,color:#5b2118;

    class CHAT,LEGACY_ADAPTER,LEGACY_ANSWER main;
    class EXEC_EVIDENCE,NORMALIZE,BUNDLE,SUFFICIENCY,ANALYSIS_RUNNER,HANDOFF,CANDIDATE,VERIFY,SNAPSHOT,EE_STORE,ANALYSIS_STORE shadow;
    class INGRESS,ROUTING,DECISION,DIRECTIVE,SAFE_STATE contract;
    class STOP,FALLBACK stop;
```

实线主路径仍由 Legacy 生成唯一用户答案；虚线是复用同一次执行结果的被动
Shadow。`AnalysisDirective v1` 已经成为正式的 Routing 邻接制品，但尚未获得
执行或交付控制权。

## 第五批解决了什么

### Routing 不再把分析意图交给 Evidence 猜

`AnalysisDirectiveDecision v1` 明确给出 `ready / clarify / rejected /
not_required`。只有 `ready` 才附带完整 Directive 的安全引用和哈希。完整
Directive 保留分析类型、受治理对象、维度选择策略、时间范围、输出形态、完整性
策略和预算引用。

通用比较请求使用 `shared_available`，含义是“比较所有请求对象都具备的类型化
共同维度”。这是 Routing 发布的选择策略；Analysis 只在已准入 Evidence 上求
交集，不得添加对象、猜测原始问题或重新检索。

### RoutePlan v1 没有被静默修改

RoutePlan v1 是冻结兼容合同。第五批将 Directive 作为
`RoutePlanningResult` 的邻接制品发布，因此关闭
`FF_V2_ANALYSIS_DIRECTIVE_V1` 后，RoutePlan 的序列化内容、哈希和现有执行行为
保持不变。

### fallback 被限定为可诊断的兼容路径

只有旧 Routing 根本没有产生 `AnalysisDirectiveDecision` 时，AN-04 才能进入
明确标记的 `legacy_fallback`。正式 decision 为 `clarify` 或 `rejected` 时必须
停止，禁止悄悄退回旧推断。管理页面同时展示 Routing Directive、Evidence 实际
维度和 Analysis 输出，能够区分路由缺口、证据缺口与分析缺口。

### 已满足未来 LangGraph 迁移的边界

合同和服务不导入 LangGraph、数据库、向量库或 provider 类型。未来图节点应包装
现有纯服务，并在 checkpoint 中仅保存
`analysis-directive-state.v1`、Handoff/Analysis 安全投影及制品哈希；完整
Directive 和 Evidence 继续由请求内受控制品边界解析。

## 仍然存在的架构问题

### P0：新 Analysis 尚未成为用户答案权威路径

Legacy AnswerService、BusinessService 和 DbService 仍直接产生用户可见答案。
Governed Evidence、ClaimVerifierV2 和 VerifiedAnalysisSnapshotV2 当前只进入
管理员 Shadow。

后续方向：先用真实样本比较 Routing、Evidence、Analysis 三类缺口，由 Owner
签署 Gate 后，再让 Delivery 只消费 Verified Snapshot；未验证事实不得进入答案。

### P1：Execution 仍有多条事实执行路径

BusinessService、DbService、AnswerService/RetrievalService 和 PlanExecutor
分别拥有部分执行语义，ExecutionPlan 尚未成为唯一调度入口。

后续方向：把 DB、RAG、analytics、report capability 收敛到同一个
Execution registry/DAG，统一预算、超时、重试、取消和部分失败语义。

### P1：ChatService 承担过多编排职责

`run_chat_stream` 同时处理入口、上下文、路由、旧链适配、执行分支、SSE、日志、
Replay、Bad Case 和多个 Shadow 回调。

后续方向：保留 HTTP/SSE adapter，把每层服务包装成只接受/返回版本化合同的
节点；由单一 orchestrator 维护状态和失败转移。

### P1：Delivery 合同仍然分裂

系统同时存在 Legacy 文本生成、旧 Snapshot 和
`VerifiedAnalysisSnapshotV2`。动态 token、续写、表格和报告分页仍位于旧
Answer/Generator 路径，无法基于新 Snapshot 的完整性统一决策。

后续方向：统一 Verified Snapshot v2 后再设计 DeliveryPlan v2。动态 token、
续写、表格、报告分页属于 Delivery，不应回流污染 Analysis。

### P2：观测数据仍然分散

Query Log、Execution/Evidence Comparison、Analysis Shadow Comparison 和
Restricted Replay 分别存储。它们能通过 request/trace ID 关联，但尚无统一的
只读 `AgentRunView`。

后续方向：提供聚合读取 API，底层 Store 保持分离，不新建承载全部敏感状态的
巨型运行表。

## 建议后续批次顺序

1. 用第五批的 Routing/Evidence/Analysis 对照数据建立真实样本 Gate。
2. 将能力收敛到唯一 Execution registry/DAG。
3. 让 GovernedEvidenceBundle 成为唯一 Evidence 出口。
4. 经 Owner 审核后，将 V2 Analysis 切入主链。
5. 统一 Verified Snapshot v2 和 DeliveryPlan v2。
6. 最后将 ChatService 编排替换为 LangGraph adapter。
# 2026-07-25 增量：AN-06 Shadow Evaluation

第六批在既有 `AnalysisShadowComparisonRecord` 之后增加三个严格分离的控制节点：

```text
Analysis Shadow Comparison (不可变安全投影)
              |
              v
Deterministic Evaluation (纯函数、无 IO、无 LLM)
              |
       +------+------+
       |             |
       v             v
Admin Human Review   Offline Pilot Gate
(控制库+审计)        (只读控制库)
```

该增量不进入目标
`Query Routing -> Execution -> Evidence -> Analysis -> Delivery` 用户主链，不查询
任何数据源，不创建第二个 Analysis orchestrator。未来迁移 LangGraph 时，这三个
边界可分别成为消费/产出版本化状态的 node；现有 DTO 即 graph state 的稳定端口。
