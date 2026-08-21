# 知识库 Release 与请求快照计划：新对话执行索引

> **治理更新（2026-08-21）：** Gate 0.5 已确认五层 ADR 为正式主链，根 `AGENTS.md`、
> README 与当前运行手册已完成同步。下文关于“四层/五层冲突”的内容只记录当时的启动
> 条件，不再是当前阻塞项。

## 用途

本文件用于在新的 Codex 对话中恢复任务上下文。它只提供执行入口和边界，不替代完整实施计划，也不表示 Batch 0 已经开始。

## 权威入口

新对话必须按以下顺序读取：

1. 仓库根目录 `AGENTS.md`。
2. `docs/plans/2026-08-15-knowledge-base-release-snapshot-sync.md`。
3. `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`。
4. Batch 0 完成后新增的 `docs/architecture/knowledge_base_release_snapshot_audit.md`。

本索引创建时若发现根 `AGENTS.md` 的四层表述与五层 ADR 冲突，只允许记录到 Batch 0 审计和 Owner 决策清单；该冲突后来已由 Owner 确认并完成文档治理。

## 当前状态

- 当前分支：`feature/entity-registry-v1`。
- 完整实施计划已经生成，但尚未执行任何 Batch。
- 尚未创建知识库 Release migration，尚未修改运行时代码。
- 默认不提交代码；每批结束后保留 diff 给 Owner 审查。
- 以下是用户已有改动，必须保留，不得覆盖、stash、reset 或顺带提交：
  - `docs/learning/engineering-memory.md`
  - `docs/learning/troubleshooting-playbook.md`
  - `docs/learning/daily/2026-08-13.md`
  - `docs/learning/daily/2026-08-14.md`
- 本次新增但尚未提交的计划文件：
  - `docs/plans/2026-08-15-knowledge-base-release-snapshot-sync.md`
  - `docs/handoffs/2026-08-15-knowledge-base-release-snapshot-execution-index.md`

## 执行索引

| 批次 | 内容 | 开始条件 | 完成后动作 |
|---|---|---|---|
| Batch 0 | 只读事实审计和 Owner Gate | 读取入口文件、保护工作区 | 只生成审计文档，然后停止 |
| Gate 0.5 | 五层治理、Shadow 退役和分支策略对齐 | Owner 审阅 Batch 0 | 独立处理，不混入运行时代码 |
| Batch 1 | 合同、状态机、持久化和 migration | Owner 决策全部确认 | 运行 migration/合同 Gate，然后停止 |
| Batch 2 | Revision、ContentVersion、ChangeJob、tombstone | Batch 1 全绿 | 验证管理写路径和 Flag 回滚，然后停止 |
| Batch 3 | 文档/画像索引产物、Release Builder/Validator | Batch 2 全绿 | 只生成候选 Release，不激活，然后停止 |
| Batch 4 | CAS 激活、并发保护、回滚和 baseline | 候选 Release 完整性通过 | 验证原子切换，然后停止 |
| Batch 5 | Execution 授权目录快照和请求 pinning | 目标 KB 有合格 Release | 验证请求 A/B 版本一致性，然后停止 |
| Batch 6 | 实时安全复核、Evidence/Citation lineage | Batch 5 全绿 | 验证撤权/下线与交付闭包，然后停止 |
| Batch 7 | 运维、保留、GC 和最终验收 | Batch 6 全绿 | 全量 Gate 和 Owner 验收 |

## Batch 0 的唯一允许动作

1. 运行 `git status --short --branch`，记录现有改动。
2. 并行创建三个只读子代理：
   - 持久化、摄取、索引和 Alembic 审计。
   - 运行时、ScopeGrant、自动选库、正式检索和权限审计。
   - 五层合同、Evidence、Citation、Delivery、Trace 和测试审计。
3. 子代理不得修改文件；只有主代理合并结果。
4. 主代理仅新增：
   - `docs/architecture/knowledge_base_release_snapshot_audit.md`
5. 运行计划中列出的只读检查和现有定向测试。
6. 报告主要发现、Owner 决策、测试结果和 `git status`。
7. 停止，不执行 Batch 1，不创建 migration，不修改运行时代码。

## 每批统一代理模式

- 一个边界明确的实现子代理。
- 一个新的独立只读评审/测试子代理。
- 主代理负责共享文件、集成修复和最终 Gate。
- `tables.py`、Alembic、`container.py`、配置文件和跨端合同禁止多个代理同时编辑。
- 每批只处理计划中的当前范围；不得顺带重构或恢复 Shadow、Comparison、Canary。

## 全局红线

- 不建立第二条编排主链，不迁移为 LangGraph。
- 不把知识库 Release 写入现有应用级 `RuntimeRef.release_id`。
- 不让模型选择物理 collection、backend ref 或扩大 ScopeGrant。
- 不覆盖旧 Revision、Release、原始 Blob 或索引产物。
- Snapshot Flag 开启后禁止静默回退 `kb_default` 或无版本旧路径。
- 自动测试不调用真实 GLM-5.1、Embedding-3 或客户业务数据库。
- 不根据知识库名称自动生成并发布正式业务画像。
- 任何 Batch Gate 未通过都必须停止。

## 新对话启动指令

将下面内容直接粘贴到新对话：

```text
请执行“知识库版本、Release 与请求快照同步计划”的 Batch 0。

开始前请完整读取：
1. 仓库根 AGENTS.md
2. docs/handoffs/2026-08-15-knowledge-base-release-snapshot-execution-index.md
3. docs/plans/2026-08-15-knowledge-base-release-snapshot-sync.md
4. docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md

严格限制：
- 本轮只执行 Batch 0，只读审计；
- 可以并行调用三个只读子代理；
- 只有主代理可以新增 docs/architecture/knowledge_base_release_snapshot_audit.md；
- 不修改运行时代码、数据库模型或 migration；
- 保护当前所有未提交改动；
- 默认不提交代码；
- 审计完成后报告结果并停止，不进入 Batch 1。
```
