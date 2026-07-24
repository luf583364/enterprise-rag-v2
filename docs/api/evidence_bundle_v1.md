# Governed Evidence Bundle v1

状态：EE-08 implemented，EE-09 已补齐跨 Delta 的累积 revision；非权威运行时合同，等待 owner / Claude 复核。

## 1. 目的与边界

`GovernedEvidenceBundle v1` 是 Evidence 层在 admission 之后、sufficiency 之前的不可变快照。输入只能是：

```text
EvidenceAdmissionResult v1
+ EvidenceRequirementSpec v1[]
+ optional previous GovernedEvidenceBundle v1 revision
```

它不读取 `ExecutionPlan` 具体类、数据库、向量库、工具、LLM、会话记忆或 LangGraph State。调用方必须先把计划中的 requirement 翻译成中立 `EvidenceRequirementSpec`。Bundle 本身不判断充分性、不生成 Delta、不调用工具、不生成 Claim/Citation/最终答案；EE-09 的相邻编排器只把封口 Bundle 交给独立 Judge。

## 2. 处理顺序

```text
admitted GovernedEvidenceItem[]
  -> semantic deduplication
  -> conservative comparability/conflict detection
  -> exact Requirement Coverage
  -> immutable GovernedEvidenceBundle revision
```

顺序固定，不能绕过：Coverage 只对去重后的 admitted item 计算，并先读取冲突结果。

## 3. 去重规则

`EvidenceDuplicateGroup` 只合并同一 requirement、evidence kind、subject/entity、时间范围、freshness、来源/版本/snapshot、ScopeGrant、Runtime Data Profile 和标准化内容完全相同的 item。

- 相同执行结果重复投递：只保留一个 representative，其他 ID 进入 duplicate group，不重复计数。
- 相同数值但来源/版本不同：视为独立佐证，不合并，避免丢失 provenance。
- 相同内容服务不同 requirement：不合并。
- 去重结果必须让每个输入 ID 恰好落入 retained 或 duplicate 之一。

## 4. 可比性与冲突规则

只有落入同一个类型化 comparison key 的 item 才可能冲突：

| 类型 | 必须相同的可比字段 | 发生冲突的条件 |
|---|---|---|
| business record | requirement、subject/entity、期间、data profile、source/version/snapshot、record ID、columns、missing fields | 标准化字段值不同 |
| metric observation | requirement、subject/entity、期间、data profile、source/version/snapshot、metric ID、unit、source query refs | 指标值/前值/delta/缺失原因不同 |
| document support | requirement、subject/entity、期间、data profile、source/index version、KB/file/excerpt/页表行/span locator | 同一 locator 的文本不同 |
| context reference | requirement、subject/entity、期间、data profile、source/version、packet ID/revision | selected turn refs 不同 |

不同单位、不同期间、不同 subject、不同 record 或不同文档 locator 属于不可比，不得误报冲突。当前 metric payload 尚无独立 `granularity/aggregation definition version` 字段；在 owner 批准新业务语义前，v1 依靠 requirement binding、期间、单位与 source query refs 收紧可比范围，不猜测粒度。若后续需要跨粒度分析，升级合同版本，不能静默扩展 v1。

冲突记录只保存 item refs、comparison key hash 和安全 reason code，不复制原始客户值到审计/Trace 投影。

## 5. Coverage 规则

`EvidenceRequirementSpec` 明确携带：

- `requirement_id`
- `evidence_kind`
- `subject_refs`
- `minimum_distinct_items`

item 必须同时精确匹配前三项才属于该 requirement。Coverage 状态：

| 状态 | 含义 |
|---|---|
| `covered` | 无冲突，且无 admission limitation 的去重 item 数达到阈值 |
| `limited` | 有匹配 item，但存在 freshness/候选限制且合格数不足 |
| `insufficient` | 有合格 item，但去重后的 distinct 数不足 |
| `conflicted` | 存在未解决的可比冲突；无论数量多少都不得 covered |
| `missing` | 没有精确匹配 item；同 requirement 但 kind/subject 不符仅记为 mismatched |

unknown freshness 文档在 EE-07 可 admitted with limitation，但在 EE-08 只能得到 `limited`，不能成为 `covered`。

## 6. Bundle Revision

`GovernedEvidenceBundle` 是 Pydantic frozen contract，包含 request/plan/ScopeGrant/runtime/batch refs、admission hash、requirements、retained items、duplicate groups、conflicts、coverage 和 empty/non-candidate call refs。

- revision 1 无 parent。
- revision N 必须通过 `ArtifactRef(bundle_id, N-1, parent_hash)` 精确引用上一版。
- 构建新 revision 不修改、追加或重写旧对象。
- revision 1 接收首次 admission；后续 revision 以父 Bundle 的已治理 item 为基线，只追加当前 admission 中通过治理的新 item，再重新执行去重、冲突和 Coverage。旧 revision 与旧 item 永不修改。
- `execution_batch_refs` 与 `admission_result_hashes` 累积记录 lineage；顶层单数 `execution_batch_ref` / `admission_result_hash` 始终指向本 revision 新接收的批次。
- 只有同 request、ScopeGrant、runtime、RoutePlan、ExecutionPlan ID 且计划 revision 不倒退的输入可进入同一 lineage。EE-09 只允许经 `PlanValidator.validate_delta()` 证明的 `revision + 1` 受限计划追加；任意换计划、换授权或换数据配置仍 fail closed。
- bundle ID 由 request/agent run/route plan/execution plan 稳定标识生成，不含 provider 或编排框架字段。

## 7. 失败与开关

畸形 admission、父 revision、lineage 或 bundle 输入以稳定错误码 fail closed。EE-09 尚未进入权威主链，也不新增独立数据访问入口，因此本批不增加 `.env` 开关；权威 rollout 开关、四份配置镜像、旧链回滚和可视化比较仍在 EE-11 实施。关闭/未接入新链时，旧 RAG、DB、SSE、Citation、会话和日志行为不变。
