# 文档 RAG 五层 Primary 接管设计

## 目标

第一批只接管文档问答：

```text
Query Routing
  -> Execution
  -> Evidence
  -> Analysis
  -> Delivery
```

经营查询、描述性经营分析、原因诊断和报告审批不在本批范围内。

## 已确认方案

采用“单次检索结果桥接到五层 Primary”的增量方案：

1. Query Routing 继续产生权威 `RoutePlan`、`ScopeGrant` 和授权资源选择。
2. 现有 `AnswerService` 只执行一轮检索，每个选中知识库最多检索一次；Primary 不发起第二轮，也不再次读取记忆、向量库或文档库。
3. 检索结果按知识库和索引版本拆分为同一 `ExecutionResultBatch` 中的类型化结果，保证多知识库来源不被压成一个虚假索引版本。
4. Evidence 完成准入、来源绑定、去重、覆盖率和充分性判断。
5. Analysis 只在通过治理的 Evidence 上建立并验证 Claim。
6. Delivery 产生唯一权威 `AnswerViewModelV1`。兼容文本和旧 `CitationsEvent` 只能从同一个已验证 View/Citation Catalog 投影，不能重新解释原始检索结果。

## 失败与回滚

- 新增 `FF_V2_DOCUMENT_RAG_PRIMARY_V1`，默认关闭。
- 本地验证环境设置为 `true`；示例环境和示例 YAML 保持 `false`。
- 开关关闭时完整恢复当前文档回答、引用和 SSE 路径。
- 开关开启时，授权、Evidence 准入、Claim 验证或 Citation 闭包失败必须显式失败，不能静默使用未治理自由文本。
- 可选展示块不支持时允许显式降级，但不得新增事实、数字或引用。
- 回滚只需关闭该开关并重启 API，不删除旧实现、索引、消息或快照。

## 备选方案及取舍

### 直接启用现有 Shadow 开关

拒绝。现有开关只会旁路观察同一次结果，不能让新链路取得答案控制权。

### 由正式 `PlanExecutor` 重新执行知识检索

暂缓。它会在当前迁移阶段带来第二次检索或要求一次性替换整个调用入口，超出第一批边界。

### 只把 `AnswerViewEvent` 当作 Primary

拒绝。若 Evidence/Analysis 仍是 best-effort，或兼容文本继续由旧生成器独立决定，就会形成两个权威答案。

## 验收条件

1. 文档请求只发生一轮真实检索，每个选中知识库最多一次，Primary 不二次检索。
2. 单知识库和多知识库结果均保持知识库、索引版本和 ScopeGrant 绑定。
3. Primary 成功时，页面以 `AnswerViewModelV1` 为权威结果。
4. Primary 失败时不输出旧自由文本答案。
5. Primary 关闭时旧链路行为和 SSE 契约保持兼容。
6. 后端单元/集成测试、前端 Vitest 和受影响评测全部通过。
