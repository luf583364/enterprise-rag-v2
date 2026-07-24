# EvidenceIngressPort v1

状态：EE-06 已实现；仅作为非权威合同接缝接入容器，正式主链切换仍需后续 owner Gate。

## 目的与边界

`EvidenceIngressPort` 是 Execution 进入 Evidence 的唯一合同入口：

```text
ExecutionResultBatch v1
  -> EvidenceIngressContext v1
  -> EvidenceIngressPort
  -> EvidenceProcessingResult v1
       └─ EvidenceCandidate v1[]
```

入口只接收已经封口并通过 Execution 校验的合同对象。它不接收 query、会话历史、memory、数据库连接、向量库、LLM、Executor、工具实例或客户 Adapter，也不会再次调用数据源。

EE-06 只负责合同重验、上下文绑定和标准化。`EvidenceCandidate` 是“等待 Evidence 接收门处理的候选项”，不表示已经被采纳，更不表示 requirement 已覆盖或证据充分。EE-07 已通过 `EvidenceAdmissionGate` 实现接收/拒绝、Freshness 策略、Provenance 决策和 payload-free Audit；去重、冲突、覆盖率与 Bundle revision 仍属于 EE-08。

## EvidenceIngressContext v1

调用方必须同时提供不可变的期望上下文：

- `request_ref`
- `plan_ref`
- `scope_grant_ref`
- `runtime_ref`
- `expected_batch_id`
- `expected_batch_revision`
- `expected_batch_hash`

入口会重新验证整个 `ExecutionResultBatch`，再逐项精确比对上述引用。任何 request、plan、Grant、runtime、revision 或 hash 混装都 fail closed，不进入 Normalizer。

`EvidenceProcessingResult v1` 继续保留 `batch_ref`、`request_ref`、`plan_ref`、`scope_grant_ref` 和 `runtime_ref`。因此即使只有 empty/failed/denied 调用、没有候选内容，后续治理仍能确定它属于哪个请求、授权和运行版本。

## Normalizer Registry

Normalizer 只按照 `(payload family, schema version)` 选择：

| Registry key | 输入合同 | 候选内容 |
|---|---|---|
| `business_records@v1` | `business_records.v1` | `business_record` |
| `aggregate_metrics@v1` | `aggregate_metrics.v1` | `metric_observation` |
| `document_excerpts@v1` | `document_excerpts.v1` | `document_support` |
| `conversation_context@v1` | `conversation_context.v1` | `context_reference` |

禁止按 capability、tool name、MCP/Oracle/SQLite、客户名称、调度框架或 provider 分支。新增执行实现必须先通过其边缘 Adapter 产生已注册 payload 合同；Evidence 不理解实现方的私有返回值。

Registry 不接受：

- 非 `ok` 状态；
- 非 `inline_ephemeral` 或没有内联 payload 的结果；
- 没有 `RequirementBinding` 的成功结果；
- 格式非法或未注册的 payload 合同版本；
- 产生零个候选项或返回错误 normalizer key 的实现。

`empty` 结果进入 `empty_tool_call_ids`；失败、拒绝、超时、取消和跳过结果进入 `non_candidate_tool_call_ids`。EE-06 不静默丢失调用身份；EE-07 为实际候选项生成 admission decision/Audit，而没有内容的执行结果继续由 Execution Trace/Audit 负责，不伪造成 Evidence。

## EvidenceCandidate v1

每个候选项保留：

- Batch、Tool Call、Node、Request、Plan、ScopeGrant 与 Runtime 引用；
- Requirement 与 subject/entity 绑定；
- `TemporalScope`、`Freshness`、`SourceProvenance` 和 PolicyProof hash；
- 数据分类、warning、limitation；
- 已类型化的标准内容；
- 稳定 `canonical_identity` 和来源实例级 `candidate_id`。

`canonical_identity` 用规范 JSON 计算，供后续 EE-08 判断同一内容；`candidate_id` 额外绑定 Tool Call、requirement 和原始 item identity，因此两个来源实例不会被误认为同一个调用。EE-06 本身不执行去重。

文档来源的 `Freshness(status="unknown")` 会原样保留，不能拿数据库式 cutoff 规则提前删除；unknown 也不能在本阶段冒充 covered。

## 失败与数据控制

入口只返回稳定安全错误码，不携带 SQL、堆栈、连接信息或原始客户 payload。普通 Trace 只应记录引用、hash、状态和安全 code；受限内容继续遵守 `PayloadDescriptor` 与 Restricted Replay 边界。

本批次没有新 `.env` 开关：EE-06 只建立非权威合同接缝，没有切换线上回答链或新增数据访问能力。真实主链 rollout 仍按计划在 EE-11 添加 `FeatureFlags`、`.env`、`.env.example` 和两份 YAML 镜像，并覆盖启用、关闭和回滚测试。

## 兼容和迁移

容器公开 `evidence_ingress`，并暂时保留 `evidence_assembler` 同实例别名，避免尚未迁移的容器引用立即中断。历史 `assemble(plan, PlanExecutionResult, dict payload)` 接口已经移除，因为它要求 Evidence import 执行器 DTO、按工具名分支并解析任意字典；当前仓库没有权威运行链调用该旧接口。

未来切换 LangGraph、MCP、Oracle 或其他 RAG 引擎时，只允许新增/替换边缘 Adapter，使其输出现有 payload 合同；`EvidenceIngressPort` 与 Evidence 下游不导入框架类型。
