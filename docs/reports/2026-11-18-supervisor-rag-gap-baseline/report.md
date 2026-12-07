# Supervisor 复杂 RAG 缺项补查与基线对照离线审查

- 生成日期：2026-11-18
- 执行模式：只读离线；未调用真实模型、网络或业务系统。
- 复核命令：`python docs/reports/2026-11-18-supervisor-rag-gap-baseline/audit_offline.py --check`。
- 原始日志：`.tmp/verification/supervisor-rag-gap-baseline-audit.log`。
- 覆盖边界：仅读取既有 JSON/XML/日志并计算 SHA-256；不启动应用、不写入生产代码。
- 当前结论：已有可复用的 gap 信号、复杂证据边界和检索前后对照；尚无可证明的同一 Goal 补查收益对照。
- 切换建议：保留试验入口。

## 已形成的可审查材料

| 材料 | 可证明内容 | 不能证明 |
| --- | --- | --- |
| 合成 gap-loop | 存在显式 gap 参数和多 Goal 继续执行痕迹 | 同一 Goal 补查、累计 Evidence、补查收益 |
| 检索 before/after | 固定材料上的候选排名变化、负例仍可能有弱匹配 | 最终答案正确性、补查收益、减少重复取证 |
| 复杂 RAG 合成链 | 缺证、冲突、时效和交付边界的失败/回归材料 | 补查后新证据闭合和真实收益 |
| Agent before/after | 冻结合成 Agent 的状态与交付差异 | 将变化归因于 supplement |

## 关键判定

- gap-loop 是否为同一 Goal 补查：`False`。
- 固定检索对照问题数：`6`。
- 可复用的同一 Goal 补查收益对照：`False`。
- 不计算收益百分比；排名改善不等于事实补齐，状态由 failed 变 refused 也不等于检索收益。

## 阻断

- `B1`：No existing artifact pairs the same original Goal before and after a bounded supplement with a new Evidence revision. Cannot prove supplement filled a concrete missing fact.
- `B2`：The available gap-loop trace uses a non-empty gap argument for another original Goal, so it is not same-Goal supplementation. Cannot use it as Supervisor supplement execution evidence.
- `B3`：The available retrieval and Agent before/after materials vary retrieval/index or runtime conditions, rather than supplement only. A ranking or status change cannot be attributed to the supplement path.
- `B4`：No paired post-supplement citation catalog, Analysis hash, and Delivery hash is present in the offline materials. Cannot prove end-to-end governed delivery after supplement.

## 后续所需授权或材料

- 离线优先：提供或批准一个同一 Goal 的冻结补查夹具，包含 parent Evidence、typed gap、一次补查、累计 Evidence、Analysis/Delivery 哈希和无进展控制。
- 正式收益：另行批准真实模型/embedding/网络和来源范围、请求/Token/时间预算；当前批次不沿用旧额度。

机器结果：`audit-result.json`。

本报告没有把已有检索排名变化、模型状态变化或测试通过数包装成复杂 RAG 收益。
