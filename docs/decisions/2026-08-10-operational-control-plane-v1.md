# ADR：运营控制台安全投影与分批闭环 v1

## 状态

2026-08-10 Accepted for staged implementation，经 owner 批准按批次执行。
Batch A 的只读 Operation Snapshot 已实现并通过安全与兼容验收；Batch B/C/D 尚未开始，
验收事实与回滚说明见 `docs/migration/2026-08-10-operation-snapshot-v1-handoff.md`。

本决策只批准运营控制台 v1 的只读安全投影、人工复核关联和能力/配置只读目录。
生产配置审批、灰度切流、自动回滚和开放式 Agent/Skill/MCP 市场不在本批范围内，
后续必须通过独立 ADR、Feature Flag 和 Owner Gate。

## 背景

项目已经冻结唯一五层运行时：

```text
Query Routing -> Execution -> Evidence -> Analysis -> Delivery
```

现有系统已经记录 Query Log、Audit、Evidence Pack、Execution/Evidence Span、
Execution/Evidence Comparison、Analysis Shadow、Delivery Shadow 和 BadCase Review。
管理端也已有运行总览、请求诊断、问题闭环和评测中心。

当前主要缺口不是运行时能力，而是运营读取边界分散：请求诊断仍从 Query Log 聚合字段
推导部分时间线和 Evidence 摘要；不同 Shadow/Primary 记录没有统一的权威性标识；
运营人员需要跨页面手工关联 request、坏例和评测结果。

如果继续让前端聚合底层 DTO，会产生第二套状态推导、安全字段过滤和错误语义；如果直接
建设 AgentHub 或生产发布平台，又会在真实能力注册表和发布门禁尚未冻结时过度设计。

## 要求

### 功能要求

- 按 `request_id == trace_id` 展示一次请求的五层安全状态；
- 明确区分 Primary、Shadow、Legacy 和未记录数据；
- 复用现有 Query、Audit、Evidence、Span 和 Comparison/Shadow 数据；
- 支持从请求诊断进入现有 BadCase 人工闭环；
- 后续提供能力、配置和版本的只读运行目录；
- 旧请求、关闭功能和过期数据必须有显式兼容状态。

### 非功能要求

- 不改变聊天主链、SSE、消息持久化或 Citation 单一映射；
- 读取运营快照不得触发检索、SQL、模型、Analysis 或 Delivery；
- 普通运营 DTO 不携带 SQL、Prompt、客户原始行、凭证或 Restricted Replay 载荷；
- 管理端投影必须后端生成，前端不能重新推导事实、权限或引用；
- 可选数据源失败时允许显式部分视图，权限和白名单失败时 fail closed；
- 复用现有服务和存储，避免为只读投影新增数据库表和运行时开关。

## 决策

### 1. 运营控制台是控制面的只读消费端

运营控制台不增加第六个业务层，也不是新的 Orchestrator。它通过 Application Service
读取现有安全记录并生成版本化 `OperationSnapshotV1`：

```text
Query Log (request anchor)
  + Audit summary
  + allowlisted Span projection
  + Evidence counts/provenance summary
  + Execution/Evidence comparison state
  + Analysis/Delivery shadow state
  -> OperationSnapshotV1
```

快照是读取时投影，不是新的运行时 Artifact，不写回五层状态，也不替代 Trace、Evidence、
Comparison、Replay 或 Audit 的现有权威存储。

### 2. 后端拥有统一投影和安全白名单

新增独立领域合同和应用服务：

```text
domain/observability/operation_snapshot.py
application/operation_snapshot_service.py
api/operations.py
```

前端只能消费 `OperationSnapshotV1`。服务只识别合同列出的 span name、metric name、
artifact ref 和 reason code，不得把 `SpanRecord.attributes`、Evidence item、Comparison
内部 payload 或异常对象原样透传。

### 3. Query Log 是 Batch A 的请求锚点

Batch A 通过现有 Query Log 判断请求是否存在。未知或已离开 Query Log 读取窗口的
`request_id` 返回 404；已找到 Query Log 但可选 Span/Evidence/Shadow 缺失时返回 200
和 `partial`/`legacy_only`，不得伪造阶段成功。

Analysis Shadow 等保留周期更长的数据继续由各自管理页面独立读取。跨保留期统一查询需要
后续 Durable Operations Index 决策，不在 Batch A 中以线性扫描冒充实现。

### 4. 五层阶段携带权威性和可用性

每个阶段统一输出：

```text
layer
status
authority
source_kinds[]
duration_ms?
artifact_refs[]
metrics[]
reason_codes[]
```

其中：

- `authority` 为 `primary | shadow | legacy | none`；
- `status` 至少区分成功、受限、失败、拒绝、待澄清、仅 Shadow、未记录和不适用；
- Shadow 只能证明旁路执行结果，不能把用户实际收到的答案标记为新链 Primary；
- Legacy 聚合字段只能标记为 Legacy，不能生成不存在的 Artifact ref 或五层 span。

### 5. 管理员权限和最小披露

新 API 使用：

```text
FF_V2_UI
FF_V2_OBSERVABILITY
require_admin
```

不能只依赖普通 API Key。响应不返回原始 Query、答案正文、Evidence preview、数据库记录、
SQL、Prompt、连接信息、凭证、完整策略或 Replay payload。需要查看受限 Replay 时仍必须
走现有 capability-gated、purpose-bound、audited 读取服务。

### 6. 本批不新增 Feature Flag

`OperationSnapshotV1` 只读取已经存在的运营记录，不改变任何用户流量或运行时行为。
因此 Batch A 复用 `FF_V2_UI` 和 `FF_V2_OBSERVABILITY`，不新增只显示状态或仅控制空壳的
`FF_V2_*` 开关。

后续如果引入生产发布、能力启停、灰度或自动回滚，必须新增控制真实写边界的默认关闭
Feature Flag，并同步根 `.env`、`.env.example` 和两个 YAML 镜像。

### 7. 分批次实施

1. Batch A：只读 `OperationSnapshotV1`、管理员 API 和请求诊断消费；
2. Batch B：BadCase typed metadata 与现有 Analysis Review/评测引用关联；
3. Batch C：能力、配置和版本的只读运行目录；
4. Batch D：生产发布候选、审批、灰度和回滚，必须另行 Owner Gate。

每批只修改一个明确模块，先写合同和失败测试，再实现最小行为；前一批门禁未通过不得进入
下一批。

## 失败与兼容语义

| 条件 | 行为 |
|---|---|
| UI 或 Observability 关闭 | 现有 Feature Flag 语义拒绝管理读取，聊天链不变 |
| 非管理员访问 | fail closed，不返回请求是否存在 |
| Query Log 无 request | 404 `operation_snapshot_not_found` |
| Span/Evidence/Shadow 缺失 | 200，阶段标记 `not_recorded`/`partial` |
| 仅有 Legacy 聚合数据 | 200，快照标记 `legacy_only` |
| Shadow 存在而 Primary 未切流 | `authority=shadow`，不得标记 Primary 成功 |
| 可选存储不可用 | 200 部分视图并记录安全 availability reason |
| 字段/版本不符合白名单 | 拒绝该来源的投影，不原样回传 |
| 前端不支持新 DTO | 继续使用旧 QueryLog 诊断，不影响聊天和 SSE |

## 安全审查

- **访问控制：** API 必须使用 `require_admin`；测试匿名、普通用户、普通 API Key 和管理员。
- **数据泄漏：** 合同禁止自由 metadata；metric/source/reason/artifact type 均受白名单或格式限制。
- **注入：** `request_id` 仅作为存储查询键，不进入 SQL、shell、模板或路径拼接。
- **副作用：** Application Service 只接受 Reader/Store Protocol，不依赖检索器、LLM、数据库查询工具或 Delivery emitter。
- **错误披露：** 对外只返回稳定错误码和安全状态，不返回堆栈、存储路径或内部异常正文。

## 代价

- 多一个版本化 Admin DTO 和聚合服务需要维护；
- Query Log 保留窗口外不能提供统一快照；
- 不同批次迁移期间会同时看到 Legacy、Shadow 和 Primary；
- 安全白名单会牺牲部分临时调试便利，但避免把内部 payload 变成永久 API。

## 备选方案

### 前端直接并行调用所有底层接口

拒绝。会复制权限、缺失状态、时间线、Shadow/Primary 判断和字段过滤。

### 把 Operation Snapshot 写入新的持久化表

Batch A 拒绝。当前目标是只读收敛；复制五层状态会形成新的事实来源、保留策略和清理负担。

### 直接建设 AgentHub、MCPHub 和发布中心

延期。现有 Capability Registry 版本约束不等于完整资产目录，生产写操作也尚未完成独立门禁。

### 修改 SSE 发送完整运营状态

拒绝。运营读取不是用户聊天事件，不应触发铁律 #10 的全链 SSE 变更或增加客户端敏感载荷。

## 验收 Gate

Batch A 完成前必须满足：

1. 合同拒绝未知字段和非白名单数据；
2. 管理员 API 权限测试通过；
3. 完整、部分、Legacy、Shadow、未知请求路径通过；
4. 服务测试证明不会调用检索、SQL、LLM、Analysis 或 Delivery；
5. 前端不再为新请求伪造五层时间线，同时保留 Legacy 回退；
6. 后端、前端和受影响 evaluation 测试通过；
7. SSE、Citation 和聊天主链无变更。

## 参考

- `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`
- `docs/decisions/2026-07-31-langgraph-ready-runtime-foundation-v1.md`
- `docs/decisions/2026-07-20-restricted-replay-v1.md`
- `docs/architecture/system_operating_guide.md`
- `docs/api/agent_run_state_v2.md`
