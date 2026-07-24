# AgentRunState v1

状态：EE-02 合同已按 EE-05 标准重新审计；当前权威回答链尚未切换。

`AgentRunState v1` 是一次 AgentRun 的安全控制状态，不是会话记忆，也不是客户数据容器。它可以在未来映射到 LangGraph `State -> Partial<State>`，但领域合同不导入 LangGraph 类型。

## 允许保存的内容

- 请求、计划、ScopeGrant、运行时、Execution Batch、Evidence Bundle 和 checkpoint 的 `ref/hash/revision`。
- 当前生命周期、下一中立动作、预算消耗、执行轮次、superstep、取消标记和安全错误引用。
- revision 父链和已经应用的 patch 哈希，用于审计、幂等重放与并发冲突检测。

禁止保存原始 query、完整 history、数据库 rows、文档全文、SQL、凭据、完整 ScopeGrant、执行器私有 DTO 或 provider/framework 对象。`agent_run_id` 是一次请求的执行线程 ID，不得以会话 `session_id` 代替。

## 生命周期

`lifecycle` 仅允许：

```text
created -> plan_validated -> executing
executing -> execution_partial | execution_completed | cancelled | failed
execution_partial -> executing | evidence_processing | stopped_with_limitations | cancelled | failed
execution_completed -> evidence_processing | cancelled | failed
evidence_processing -> evidence_ready | delta_required | stopped_with_limitations | refused | failed
delta_required -> executing | stopped_with_limitations | refused | cancelled | failed
evidence_ready -> ready_for_analysis | stopped_with_limitations | refused | failed
```

`ready_for_analysis`、`stopped_with_limitations`、`refused`、`cancelled`、`failed` 是终态，终态禁止继续打 patch。非法跳转 fail closed。

## 下一动作

`NextAction` 只表达框架中立动作：

- `execute_ready_nodes`
- `seal_execution_batch`
- `process_evidence`
- `request_bounded_delta`
- `continue_to_analysis`
- `continue_to_analysis_limited`
- `stop_with_limitations`
- `refuse`
- `cancel`
- `fail`

它不得携带 SQL、工具参数、客户数据或 LangGraph `Command`。

## Revision、Patch 与幂等

- 所有模型 immutable、`extra=forbid`、显式版本；`state_hash` 与 `patch_hash` 使用 canonical JSON + SHA-256。
- revision 1 不得有父引用；后续 revision 必须引用同一 `state_id` 的紧邻上一版及其 hash。
- Patch 必须绑定 `agent_run_id`、`expected_revision`、`source_node`、`idempotency_key` 和有时区的 `updated_at`。
- 同一幂等键和同一 patch hash 重放时返回已存在 State，不增加 revision；同一键不同 hash 拒绝。
- Patch 只能追加 Batch/Error 引用；Evidence Bundle 引用不得被替换，历史 patch 不得改写。
- `max_calls`、`max_elapsed_ms` 只能保持或缩小；`used_calls`、`elapsed_ms`、round、superstep 只能保持或增加；取消标记不能清除。

## 回滚与框架迁移

EE-02 没有启用新主链，没有连接客户生产库，也不需要新增 `.env` 开关。当前 Service 和未来 LangGraph 都必须通过同一 State/Patch 合同；更换调度框架不得改变数据控制语义，也不得创建第二套对话记忆。
