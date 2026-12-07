# 附件 Analysis 分层真实验证

2026-11-05，授权窗口 12:10:16–12:55:16 UTC。实际请求均在窗口内结束。
最终累计 **6 个独立任务、19 次真实模型请求、58,165 provider tokens**；未决预留 0，
未出现未知 usage。窗口已关闭，账本标记 `AUTHORIZED_WINDOW_CLOSED`；
所有真实请求进程已退出，未修改共享服务、发布配置或共享权限。

## 验证路径和边界

使用既有发布 `e3578b4a24df420c88859b92e95814ca` 的默认模型和 attachment_analysis
绑定（均为 `deepseek-flash`）。发布元数据与密文凭据复制到新建私有空 SQLite；
原控制库以 SQLite mode=ro 和 query_only 打开，未复制企业正文、业务行或原用户授权。
NetworkPolicyService 正常创建隔离会话和 turn admission；ModelRequestRuntime、
GovernedHttpClient 的目的地检查与 source authorization 仍生效。每个 HTTP 请求先预留
保守输入上界和最多 4,096 输出 token，不改发布配置；缺失 usage 会保留预留并停机。

**本轮真实验证范围是附件语义 Strategy → ClaimVerifierV2/语义核验 → Delivery。**
身份和 Evidence 是明确的本地合成 fixture，Evidence 仍经过现有 normalization/admission。
合成 ScopeGrant 使用 fixture 固定逻辑时钟；外发身份、预算和截止时间使用真实 UTC。
材料按用户输入来源登记，不验证上传附件授权接口。
未验证真实 KB 发布、真实检索质量、在线 Chat、GoalSelection 主循环或业务查询入口。
没有调用 embedding、rerank、联网搜索、Office 文件生成或 analytics summary。

仅使用两份已批准合成正文：

- 采购说明：验收期限为到货后五天。资料缺失时暂停验收。
- 排班说明：交接期限为换班前十分钟。记录缺失时暂停交接。

## 实际结果

| 请求 | 采购材料实际结果 | 排班材料实际结果 | 判断 |
| --- | --- | --- | --- |
| 期限是什么？直接回答，不要表格，不要生成文件。 | 验收期限为到货后五天；资料缺失时暂停验收。 | 交接期限为换班前十分钟；记录缺失时应暂停交接。 | 两例 ready；正文简短，各 1 个原引用，无表格或文件 |
| 总结这份材料，只要三句话，不用提出建议。 | 仅生成 1 句话总结；核验明确标记句数不足 | 仅生成 2 句话总结；核验明确标记句数约束未满足 | **两例未满足用户句数要求**；View 为 partial，并展示缺口和限制，无建议或文件 |
| 请用表格列出要求，不要生成文件。 | “验收期限/到货后五天”“资料缺失处理/暂停验收”两行 | “交接期限/换班前十分钟”“记录缺失处理/暂停交接”两行 | 两例 ready；原生 data_table + 引用，无文件 |

总结的两次失败未做无变化重刷，也未用截图、返回状态或测试数量替代业务通过。
核验识别需求缺口并部分交付属于安全降级证据，**不等于句数要求已实现**。

## 一致性与限制

6 份实际返回的 canonical View 均在本地通过 JSON 序列化/恢复等价、兼容复制文本等价、
delivery-stream.v2 完整块与引用等价检查；每份均无 artifact/actions 文件入口。
这些是传输投影和 DTO 恢复检查，**不是浏览器或持久会话历史验收**。
验证前后 Analysis/Verifier/Delivery 生产源文件 hash 相同。

另有既有表现：6 份 AnalysisOutput 都带 `ANALYSIS_DATA_AS_OF_UNKNOWN`；
事实和表格 View 为 ready 且不显示该时间限制，摘要 View 显示实际需求缺口。
本轮未修改该展示规则，也不据此宣称所有限制都已完整展示。
未验证诊断、详细报告、显式技能、取消、恢复和模型事实误判的总体解决情况。

## 证据

- `real-analysis-budget.json`：逐请求真实 usage、预留、时间和模型 ID；不含 prompt、URL 或凭据。
- `real-analysis-preflight.json`：发布身份、两份材料 hash、生产源 hash 和隔离边界。
- `real-analysis-summary.json`：6 例原始已核验结果、canonical View 和实际正文。
- `real-analysis-local-result-checks.json`：本地流式、复制、DTO 恢复核对结果。
- `real-analysis-<task>.json`：各独立案例完整结果。

私有 `tests/.react-a6-real/control.db` 及 SQLite sidecars 已在无活跃连接、可取得独占锁后删除，
未归档、提交或上传。最小无秘密 runner/budget 保留在 `real-validation/`，仅运行时创建
`tests/.react-a6-real` 隔离资产；默认 preflight 硬禁外发，过期授权在创建控制资产前即停止。

## 三句话缺口的只读定位

原始请求“总结这份材料，只要三句话，不用提出建议。”完整保留在
`AnalysisDirective.resolved_query`。`AttachmentSemanticAnalysisStrategy._propose`
直接把该字段传给 `_map_prompt`；其公共指引明确要求保留句数、区分精确数量与上限。
两份材料都只有一个 map group，不经过 reduce。无外发重建的两份 proposal prompt
包含完整请求和精确合成正文，按原 provider protocol 重建的请求字节预留上界也与
实际账本分别相同；详见 `real-analysis-summary-constraint-probe.json`。
这是**本地确定性重建证据**，本次没有保存真实 HTTP 请求正文或其 hash，不能冒充 wire capture。

真实已核验结果分别只有 1、2 句话，CoverageVerifier 将该要求标为未满足。
本次分层 runner 的 `AttachmentFullTextAnalysisCoordinator` 执行 propose → verify → build，
没有把 coverage 结果回送给 Strategy 重提案。因此观察支持“模型未遵守已传递的句数要求，
该分层入口直接部分交付”；不能归因于丢失用户要求，也不能据此证明在线 Agent 修订失败。

在线 Agent 另有一次 `draft_review → revise_attachment_analysis → 再核验` 入口。
本地受控图检查最初被旧测试 `View` 假对象缺少 `citations` 阻断；仅补齐该 canonical
字段后，两个需求缺口和四个正文修订案例全部通过。该模块另一个历史复用测试的假设置
缺少 `flags`，仅补齐默认关闭的 `bounded_goal_selection_v1` 后独立通过。
这些修复属于测试 fixture 接缝，**不算真实模型改正句数的验收**。

本轮不覆盖原 A12 中 62 条表格等既存业务缺口，也不据此宣称整个附件能力已验收。
