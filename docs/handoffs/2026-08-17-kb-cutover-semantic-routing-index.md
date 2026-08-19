# 知识库收口与语义自动选库：新会话执行索引

## 入口

新会话按顺序完整读取：

1. 仓库根 `AGENTS.md`
2. `docs/handoffs/2026-08-17-kb-cutover-semantic-routing-index.md`
3. `docs/plans/2026-08-18-kb-semantic-mainline-first.md`
4. `docs/plans/2026-08-17-kb-cutover-semantic-auto-routing.md`（Batch 0–2 历史依据）
5. `docs/decisions/2026-08-15-knowledge-base-release-snapshot-v1.md`

## 当前执行位置

- 原计划 Batch 0–2 已完成：发布基线、显式构建入口和隔离 `xlsx` Release 试点已形成事实记录。
- 原计划 Batch 3 的请求中切换、撤权/墓碑/应急、rollback 和 flag-off 演练已按 Owner 指示取消。
- 当前下一批是新计划 **Batch 3：安全 Profile 语义索引**。
- 当前阶段只做主功能开发；真实切流、第二个真实 KB、Shadow/Canary、旁路演练、灾备和全量验收统一延期。
- “延期验证”不删除鉴权、ScopeGrant 子集、固定逻辑版本、Evidence/Citation 单一来源和物理引用不外泄等强制合同。

## 工作区保护

- 当前分支预期：`codex/batch-knowledge-base-release-snapshot`。
- 当前有大量未提交实现，禁止 reset、stash、checkout、clean 或用空 worktree 覆盖现有状态。
- 默认不提交；每批结束交给 Owner 审查。
- 只使用仓库内明确 basetemp；不修改默认数据库、真实 artifact 或根 Feature Flag 的运行意图。

## 主功能优先批次

| 批次 | 内容 | 本批不做 |
|---|---|---|
| 0–2 | 已完成的历史基线、构建入口、`xlsx` 隔离 Release | 不重做 |
| 3 | 安全 Profile 语义索引 | 真实模型/真实第二 KB |
| 4 | 授权语义召回与 GLM 结构化重排 | Shadow/Comparison/Canary |
| 5 | Top 1–3 并行跨库检索与 RRF Evidence 融合 | 压测/故障注入 |
| 6 | 主聊天链、基础 UX 和开发态双库贯通 | 生产切流/回滚/全量验收 |
| Deferred | 回滚、撤权/墓碑/应急演练、Worker、灾备、GC、真实第二 KB、冻结评测 | 功能完成后另立计划 |

## 新会话启动指令

```text
请执行“知识库语义选库主功能优先计划”的 Batch 3。

开始前完整读取：
1. AGENTS.md
2. docs/handoffs/2026-08-17-kb-cutover-semantic-routing-index.md
3. docs/plans/2026-08-18-kb-semantic-mainline-first.md
4. docs/plans/2026-08-17-kb-cutover-semantic-auto-routing.md（只把 Batch 0–2 当作历史依据）

本轮限制：
- 只执行新计划 Batch 3；
- 只开发安全 Profile 语义索引；
- 使用 Fake Embedding 和临时测试数据，不调用真实模型、不迁移真实 KB；
- 不执行回滚、Shadow、Comparison、Canary、旁路、灾备或全量验收；
- 不修改默认数据库、真实 artifact 或生产 Feature Flag；
- 不提交、stash、reset、checkout 或 clean；
- 完成最小定向测试后停止，不进入 Batch 4。
```
