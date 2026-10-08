# 附件分析再次失败：真实请求定位

## 已确认的事实

两次截图请求均来自 `logs/query_log/queries.jsonl`：

| 北京时间 | 账号 | request_id | 耗时 | 失败阶段 |
|---|---|---|---|---|
| 2026-09-11 14:41:06 | 张三 / dhe00001 | 9e99ccad-e1e9-45da-a48e-51ce025681f9 | 67,889 ms | Analysis |
| 2026-09-11 14:42:43 | admin | 207cab6a-4008-41fa-834f-103cf49e465c | 68,702 ms | Analysis |

两者 `authorization_outcome=full`，`execution_invoked=true`，`retrieval_invoked=true`。共同原因为 `ATTACHMENT_PRIMARY_ANALYSIS_NOT_DELIVERABLE`、`ATTACHMENT_SEMANTIC_PROPOSAL_PROVIDER_UNAVAILABLE`。这是附件分析生成调用失败，不是这两个请求的账号授权拒绝。页面文字来自 chat_service 的统一异常投影，不能据此判断底层故障。

## 代码与已有诊断证据

- `AttachmentSemanticAnalysisStrategy._complete` 调用专用 GLM completion，捕获所有异常后统一投影为上述 PROVIDER_UNAVAILABLE。日志只记录外层异常类型，没有持久化区分超时、连接失败、HTTP 状态等安全诊断信息。
- 当前专用模型配置为 `glm-5.1`，请求采用 JSON 输出、禁用 thinking；单次 provider timeout 为 60 秒。
- `AttachmentFullTextPrimaryRuntime` 的默认 Analysis 总预算也为 60 秒，`AttachmentFullTextAnalysisCoordinator` 将相同截止时间交给后续 claim verification。生成阶段能占尽整段预算，没有为后续语义核验预留时间。
- 既有 `logs/attachment-fixed-template-20260910/summary.json` 记录同一附件 743 字符、首次 proposal_map 耗时 60.093 秒后 PROVIDER_UNAVAILABLE。这支持超时嫌疑，但不能替代本次底层异常证据。
- 既有 `logs/attachment-template-20260910/summary.json` 的成功结果明确标记 `reused_proposal=true`，仅核验阶段耗时 17.844 秒。该结果不能证明从零生成的整条链路已恢复。
- 上一轮 `2026-09-11-attachment-reuse-audit-repair.md` 验证的是缓存、审计、权限与兼容性测试，明确未访问真实模型。其通过不等于首次附件分析的真实 GLM 调用通过。

## 本轮复现状态

新增本地诊断入口 `logs/diagnose_attachment_incident.py`：沿用现存有效身份与会话、通过原 API 执行拥有者附件，强制重新分析，沿用现有独立诊断日志与不写聊天历史的设置。采集调用操作、耗时、模型、预算与安全异常类型；不输出密钥。

本轮沙箱调用在约 0.063 秒返回 URLError。它与用户两次约 68 秒的线上故障不是同一时间特征，不能用它宣布本次线上根因。外部网络复现被自动审批拒绝：此前授权未被认定覆盖这份真实附件向 GLM 外发。需 Owner 明确授权附件外发后继续。

## 尚未证明及下一步

目前可以确定故障边界为附件 Analysis 的生成 provider 调用；超时是有证据支持的首要嫌疑。尚不能区分模型响应慢、连接超时或其他 provider 错误，不应宣称最终修复完成。

获授权后需重跑 admin 与张三各自拥有的附件，记录底层安全异常事实；按结果修复预算或调用缺陷，并验证首次生成、证据核验与最终交付完整链路，同时保持权限、引用与审计校验。不能仅重放旧 proposal 或改大单次 timeout 就宣布恢复。
