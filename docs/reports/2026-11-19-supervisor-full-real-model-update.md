# Supervisor 真实模型主链验收更新

日期为 2026-11-19。

## 当前结论

- 宿主目标当前为 `paused`；本轮未将未完成目标标记为完成。
- 工程完成度更新为约 **93%**。
- 人工建议为**保留试验入口**。
- `formal_real_rag_benefit_proven=false`。
- 同一生产 Container 的实时 GLM 完整主链尚未形成可由当前 raw receipt 校验的通过证据；现有可用证据是生产装配/路由边界、默认预算 fail closed 和受控 response replay 后半链。

## 已形成收据

目标收据为 `.tmp/verification/supervisor-mainline/real-model-parallel/full-supervisor-real-model-replay-receipt.json`；`.tmp/verification/supervisor-mainline/real-model-parallel/full-supervisor-real-model-live-container-receipt.json` 保留为待审计的汇总收据，不作为实时完整主链通过证据。

该收据绑定以下事实。

- 真实 GLM `knowledge_analysis` Completion 已成功，provider 为 `glm`，model 为 `glm-5.1`。
- 隔离模型访问版本为 `72d2582b168441fda9ad0193aa96741a`，模型调用次数为 `1`，耗时为 `2671 ms`，响应为合法 JSON。
- 认证 Container 已初始化并完成 `RoutePlanService.plan(...)`，结果为 `planned/full`。
- Goal 类型、route plan hash、grant hash、actor、session、release 和 source binding 已记录。
- 后续 source-backed 回放已通过 Retrieval、Evidence、Analysis、Delivery 和 finalization，收据记录 parent/supplement/cumulative Evidence、Analysis request、Delivery request、Delivery projection 和 finalization hash。
- 回放使用成功 GLM JSON 响应的规范化输入，`response_replay=true`。它证明响应可以进入现有主链合同，不能替代同一生产 Container 的实时模型运行。

## 阻断

Goal handoff 继续执行时，在 Windows asyncio/AnyIO `socketpair` 初始化处被验证环境阻断。原始记录为 `.tmp/verification/supervisor-mainline/full-knowledge-chain-fixed-blocked.json`。已有 IOCP/UDP runner 的命令记录保持在对应 `.tmp/verification/supervisor-mainline/source-backed-iocp-*` 目录中。

该阻断的产品结论为 `not_proven`。本批没有修改生产编排、共享配置、依赖、服务或数据库。

## 本批验证

```text
.tmp/verification/sv-b/env/Scripts/python.exe -m py_compile .tmp/verification/supervisor-mainline/real-model-parallel/run_full_supervisor_real_model_receipt.py
.tmp/verification/sv-b/env/Scripts/python.exe .tmp/verification/supervisor-mainline/real-model-parallel/run_full_supervisor_real_model_receipt.py
```

结果为探针编译通过，回放验证 `1 passed`，目标 JSON 收据生成成功。

## 2026-11-19 后半主链回放更新

- 命令 `UDP_TEST_MODE=source_backed .tmp/verification/sv-b/env/Scripts/python.exe .tmp/verification/supervisor-mainline/real-model-parallel/run_udp_replay_test.py` 返回 `1 passed`。
- 收据 `.tmp/verification/supervisor-mainline/real-model-parallel/full-supervisor-real-model-replay-receipt.json` 绑定真实 GLM 收据、同一活动 Release 的 source-backed parent/supplement、`SqliteVectorStore` 检索、Evidence V8、Analysis V8、Delivery V7 和 finalization。
- `single_container_full_chain_proven=false` 继续保留，原因是回放夹具替换了生产 Container 的 retrieval/scope 装配。正式活动模型发布版本也没有自动切换。

## 2026-11-19 Receipt correction: fixture-run evidence

The canonical receipt is now `.tmp/verification/supervisor-mainline/real-model-parallel/full-supervisor-real-model-receipt.json`. It supersedes the previous evidence-only join as the current fixture-run receipt. The previous replay receipt remains historical evidence.

The UDP/IOCP run returned `1 passed`. The validation adapter loaded the existing GLM JSON response, verified its hash and length against `live_model_call_receipt`, and used it as controlled Analysis input inside the existing `run_chat_stream` fixture. The receipt records `response_replay=true`, one live GLM call, zero replay external model calls, Retrieval trace, Evidence V8, Analysis V8, Delivery V7, and finalization hashes.

This does not prove a single production Container live loop or formal complex-RAG benefit. The goal remains `active` at approximately **93%**, with the recommendation to retain the experiment entry.

## 2026-11-19 Default Analysis Budget Verification

- The same isolated production `Container` executed the real Goal Retrieval path and produced 60 governed Evidence items.
- The production default Analysis adapter reported `16000` input tokens and failed closed with `KNOWLEDGE_SEMANTIC_INPUT_BUDGET_EXCEEDED`; model, embedding, network, sales, and logistics calls were all `0`.
- Receipt: `.tmp/verification/sv-budget-probe3/authenticated-container-route-receipt.json`. This proves the default guard, not successful delivery for a 60-item Evidence set.
- The live GLM receipt remains `.tmp/verification/supervisor-mainline/real-model-parallel/receipt.json`: one `glm-5.1` call, `6297 ms`, `107` response bytes, no token usage or monetary cost fields. Recommendation remains **retain the experiment entry**.


## 2026-11-19 生产 Container 汇总收据复核

- 汇总收据声称 `single_container_full_chain_proven=true`，但其引用的 raw receipt 当前为 `probe_failed`、`retrieval_entered=false`。
- raw receipt 当前 SHA256 为 `0f61783abe6e3ed620d94bdffa55f5ace3bc830c983ae281d2fa4c779be65223`，与汇总收据声明的 `a59ee40769ec2b70a39672d3799e7031c349e46ddf327eed1374e571cd66d35c` 不一致。
- 该汇总收据保留供审计，不作为实时完整主链通过证据；宿主目标当前为 `paused`，当前完成度约 **93%**，建议**保留试验入口**。
## 2026-11-20 失效汇总收据更正

旧的 `full-supervisor-real-model-live-container-receipt.json` 引用了 `probe_failed` raw receipt，且声明 SHA-256 与实际文件不一致，继续保留为历史审计材料。

当前有效收据改为：

- raw：`.tmp/verification/sv-mainline/r09/authenticated-container-route-receipt.json`
- summary：`.tmp/verification/sv-mainline/r09/full-supervisor-real-model-live-container-receipt.json`
- raw SHA-256：`add76abfb8a539d5ac7ca3f1657b808e92c4c59b91bb69f2fdf316ac77a8e859`

新 raw receipt 的状态为 `succeeded_with_response_replay`，并证明同一隔离生产 `Container` 完成 `Goal → Retrieval → Evidence → Analysis V8 → Delivery → finalization`。Retrieval 产生 60 条受控 Evidence，`goal_result_statuses=["ok"]`，最终事件包含 `done`，summary 已重新读取 raw 文件并校验 SHA-256。

主链使用已记录 GLM 响应的受控 replay，主链内实时模型调用为 `0`；真实 GLM Provider 的单次调用仍由独立模型收据记录。`formal_real_rag_benefit_proven=false`，成本、跨 HTTP/SSE/History/Frontend 出口和人工切换确认仍未闭合。建议继续**保留试验入口**，严格完成度约 **96%**。
