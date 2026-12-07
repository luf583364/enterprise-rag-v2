# Supervisor source-backed RAG runtime evidence

本批只推进 Supervisor 主任务验收证据，不修复外围系统或共享环境问题。

- 命令：`UDP_TEST_MODE=source_backed .tmp/verification/sv-b/env/Scripts/python.exe .tmp/verification/supervisor-async-env-research-20261118/run_udp_pytest_short.py`
- 结果：`2 passed`；原始日志：`.tmp/verification/sv-short/pytest.log`
- 隔离只读索引副本：`.tmp/verification/sv-short/actual-index/app.db`
- 收据：`.tmp/verification/supervisor-mainline/real-source-supplement-runtime/receipt.json`
- 同一活动 Release、文档、revision 和 source binding 下，实际 `SqliteVectorStore` 命中 parent `b0` 与 supplement `b10`。
- 收据已绑定 parent Evidence、supplement Evidence、累计 Evidence V8、Analysis V8、Delivery V7、Delivery projection 和 finalization hash。
- `parent_evidence_immutable=true`、`delivery_uses_cumulative_evidence=true`、`formal_real_rag_benefit_proven=false`。
- `production_assembly_runtime_proven=false`：验收夹具替换了检索器、快照源和 Scope Registry，没有用同一个生产 `Container` 实例运行。
- 调用边界：本地索引读取；无真实模型、embedding、网络、销售或物流系统调用。
- 该批次证明的是离线 source-backed contract：真实本地索引命中、补查后的 Evidence/Analysis/Delivery/finalization 绑定和父 Evidence 不可变。由于检索器由验收夹具装配，且未使用真实模型或 embedding，不能把它写成正式生产 RAG 收益证据。

这份证据证明了同一 Goal 的真实本地 source-backed 补查能够补齐 parent 未覆盖的原文事实，并贯通补查后的 Evidence → Analysis → Delivery。它不证明真实模型质量、正式部署端到端运行、外部系统成本或人工切换条件。
