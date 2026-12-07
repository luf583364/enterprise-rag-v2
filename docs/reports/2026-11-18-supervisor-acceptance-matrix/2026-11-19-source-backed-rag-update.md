# Supervisor 主任务：2026-11-19 来源配对验收增量

本批只推进主任务验收证据，不修改生产编排，不修复外围系统 Bug，不安装依赖，不调用真实模型、embedding、网络、销售或物流系统。

## 已取得证据

- 当前活动 Release：`pdf / release-17784424f9d447e4b5a584732ce29954`。
- 当前活动文档索引：`document-index-4ec17929c7c344b2a7a2264e92e1b95f`，活动 collection 为 `kb_release_1d3a910e7373a0ad1e5f663609ddc08211a209d5bcbe2e99ce324b41a0e1871d`，索引包含 `2748` 个 chunk。
- 原文绑定：文档 `764aacb42cef45ad8eb1651caa534e02`，revision `baseline-revision-0d687300959fc4ccf20c8455be3ddc8382b924865b3310c7`，content hash `491051a6a7d6c5361536e4c665bcb642c47112b598f422766b0dc4e0dcf8e55b`。
- parent chunk `764aacb42cef45ad8eb1651caa534e02:prose:0` 覆盖项目工艺路线和已有产业化验证案例。
- supplement chunk `764aacb42cef45ad8eb1651caa534e02:prose:1` 补齐万吨级放大时的聚合工段风险、`2.5m³` 到 `8m³` 的放大条件，以及投料试车稳定运行 `30` 天的验证窗口。
- 两次读取均来自同一活动 Release、同一文档和同一 revision；parent 与 supplement 的 chunk 不同，补查只执行一批后停止。

原始收据：

`.tmp/verification/supervisor-mainline/real-source-supplement-paired/receipt.json`

收据 hash：

`81a0eb22fe8ac6d6f77fc62dafd38ac43c99905c4b08511b4f56967473105154`

复核命令：

```text
apps/api/.venv/Scripts/python.exe scripts/evaluation/audit_chunk_reading.py --kb pdf --document 764aacb42cef45ad8eb1651caa534e02 --raw-document data/.raw_documents_r/c35b21d6ca39aa7cc3b79a705d989f1a6e88b99ab43988d74048799e3db926a3/491051a6a7d6c5361536e4c665bcb642c47112b598f422766b0dc4e0dcf8e55b --term 项目 --output .tmp/verification/supervisor-mainline/real-source-audit-764-current.json
```

结果：`offline_review_only`；活动索引 `2748` chunks，目标文档 `13` chunks，原文 `109` blocks。来源配对收据记录 `retrieval_calls=2`、`model_calls=0`、`embedding_calls=0`、`network_calls=0`、`business_system_calls=0`。

## 证据等级和影响

本批把原先“没有同一来源 parent/supplement 配对材料”的缺口推进为“已有同一活动 Release 的离线来源配对”。这证明受控补查能够补进原文支持的关键事实，并避免重新取证 parent 已覆盖的工艺案例。

以下结论仍保持未证明：

- 收据没有由运行时实际 materialize `GoalDocumentEvidenceViewV8`、`GoalAnalysisRequestV8`、`GoalDeliveryRequestV7`，因此不能替代完整 Supervisor 运行收据。
- 没有真实模型或 embedding 调用，因此不能证明模型质量收益、Token、正式延迟或正式成本。
- 没有浏览器和正式部署端到端收据，因此不改变人工切换门槛。

当前总体进度仍按约 **84%** 保守记录，目标保持 `active`，建议保持 **保留试验入口**。下一步只剩把该来源配对接入一条完整运行时 Evidence → Analysis → Delivery 收据，或在取得授权后进行真实模型/embedding/来源成本验证；不再为此新增平行编排或外围 Bug 修复。
