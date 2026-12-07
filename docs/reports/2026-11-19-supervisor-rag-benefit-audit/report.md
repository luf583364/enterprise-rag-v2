# 同一 Goal 补查收益证据审查

审查日期：2026-11-19  
范围：现有冻结材料、离线验证材料和已保存收据  
执行方式：只读检查；未启动应用，未调用网络、真实模型、embedding、销售或物流系统  
代码变更：无

## 结论

当前没有可直接用于证明“同一 Goal 补查前后真实原文收益”的证据。

现有材料可以证明一条**合成合同链**：

`parent Evidence → typed gap → bounded supplement → cumulative Evidence → Analysis → Delivery`

其中同一 Goal、缺项、Evidence/Analysis/Delivery 哈希和 parent 不可变字段都出现过；但该收据明确标为 `offline_synthetic`，补查原文由测试夹具生成，不能证明真实来源材料补齐了关键事实，也不能证明减少了重复取证。

现有冻结 RAG 指标可以证明固定材料上的检索排名和调用记录，但没有绑定同一 Goal 的 supplement、累计 Evidence revision、补查前后事实差异和最终交付。因此排名变化、状态变化和调用次数不能计为补查收益。

## 可复用材料

| 文件 | 当前可证明内容 | 证据等级 | 限制 |
| --- | --- | --- | --- |
| `.tmp/verification/supervisor-rag-supplement-paired/offline-receipt.json` | Goal `goal:5b96dda9229fabf325c93d9a`、缺项“例外条件”、parent/supplement/cumulative Evidence 哈希、Analysis/Delivery 哈希、parent 不可变和累计 Evidence 使用 | 合成合同证据 | `execution_mode=offline_synthetic`、`formal_real_rag_benefit_proven=false`；当前文件 JSON 解析失败 |
| `docs/reports/2026-11-18-supervisor-rag-supplement-paired/report.md` | 对上述合成链的文字说明和边界声明 | 文字交接材料 | 依赖的原始收据不可直接机器解析，不能单独升级为真实来源证据 |
| `.tmp/verification/supervisor-mainline/supplement-cross-exit/supervisor-supplement-replay.json` | 同一补查事件的 parent/cumulative Evidence、Analysis、Delivery、finalization 哈希和 `start → done` 事件序列 | 离线回放证据 | 当前 JSON 解析失败；属于事件回放，不是真实来源收益测量 |
| `docs/reports/2026-11-10-rag-relevance-metrics.json` | 固定 release/index 下 6 个查询的 before/after 排名 | 冻结检索基线 | 没有 Goal、typed gap、supplement 或 post-supplement Delivery 绑定 |
| `docs/reports/2026-11-10-rag-relevance-real-metrics.json` | 6 次受控指标尝试、selector replay、provider call 计数 | 冻结指标材料 | selector replay 明确不是完整聊天执行；没有同一 Goal 补查配对 |
| `.tmp/verification/rag-real/before-results.json` / `after-results.json` | before/after Agent 结果、运行标识和状态差异 | 受限 before/after 材料 | 两个文件当前 JSON 解析失败；即使按文本读取，也没有 supplement/Evidence revision 绑定，且改变了更广泛的运行条件 |
| `docs/reports/2026-11-18-supervisor-rag-gap-baseline/report.md` | 已有审查结论：没有可复用的同一 Goal 补查收益对照 | 既有审查结论 | 其配套 `audit-result.json` 当前 JSON 解析失败 |

## 关键判断

### 合成链可以保留，但不能作为收益

离线收据中出现了同一 Goal 和同一 requirement，并记录了：

- parent Evidence hash；
- supplement Evidence hash；
- cumulative Evidence hash；
- Analysis request hash；
- Delivery request/projection hash；
- `parent_evidence_immutable=true`；
- `delivery_uses_cumulative_evidence=true`；
- `formal_real_rag_benefit_proven=false`。

这足以支持合同接缝、绑定关系和停止边界的复核。它不能证明“补查得到的文本来自真实冻结原文”，因为当前收据标为合成执行，source content hash 使用测试夹具值，且补查文本在测试运行中由替身构造。

### 固定检索排名不构成补查收益

`docs/reports/2026-11-10-rag-relevance-metrics.json` 绑定了固定 `release_id` 和 `index_id`，但记录的是查询排名 before/after。材料没有同一 Goal 的 parent Evidence、typed gap 或补查后的 Analysis/Delivery 绑定，因此只能作为检索基线，不能回答“补查是否补齐了关键事实”。

### Agent before/after 不构成补查收益

`rag-real` 材料中的 before/after 使用不同的 run/request 标识，记录了更广泛的运行结果和状态变化，没有证明唯一变量是一次 bounded supplement。状态由 `failed` 变为 `refused` 或答案前缀变化，都不能单独归因于补查，更不能替代原文引用核对。

### 原始收据的可审查性还不足

本次只读解析结果：

- `.tmp/verification/supervisor-rag-supplement-paired/offline-receipt.json`：JSON 解析失败；
- `.tmp/verification/supervisor-mainline/supplement-cross-exit/supervisor-supplement-replay.json`：JSON 解析失败；
- `.tmp/verification/supervisor-mainline/rag-paired-receipt/.../state.json`：JSON 解析失败；
- `.tmp/verification/rag-real/before-results.json`：JSON 解析失败；
- `.tmp/verification/rag-real/after-results.json`：JSON 解析失败；
- `docs/reports/2026-11-18-supervisor-rag-gap-baseline/audit-result.json`：JSON 解析失败；
- `docs/reports/2026-11-10-rag-relevance-metrics.json`：JSON 可解析；
- `docs/reports/2026-11-10-rag-relevance-real-metrics.json`：JSON 可解析。

因此，部分材料目前只能按文字报告和已知运行记录引用，不能作为可重放的机器收据。

## 缺口

要形成可接受的同一 Goal 真实原文收益配对，至少还缺一份**有效、可解析、来源可核对**的收据，必须同时包含：

1. 同一 `goal_id`、`requirement_id`、`request_id`、actor/session、Grant、release、source binding 和 source version；
2. 补查前 parent Evidence 的原文、引用位置、document revision/content hash、Analysis/Delivery 结果；
3. 明确的 typed gap，说明补查要解决的具体事实；
4. 一次 bounded supplement 的原文片段，来自批准的冻结来源范围，并带独立 source/document/chunk 绑定；
5. 补查后的 cumulative Evidence revision、Analysis hash、Delivery hash 和 citation catalog；
6. 前后答案对同一关键事实的差异，以及该事实在补查原文中的直接支持位置；
7. 同一来源约束下的重复取证计数、停止原因和 no-progress/duplicate stop 记录；
8. 可解析的原始 JSON/JSONL 和 SHA-256，避免只留下无法复核的摘要。

在这些材料出现前，正式结论应保持：

`benefit_claim=not established`

人工建议保持：**保留试验入口**。本审查不把目标标为完成，也不触发真实模型、embedding、网络或业务系统授权申请。

