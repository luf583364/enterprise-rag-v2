# ADR: Analysis Shadow Evaluation and Pilot Gate v1

日期：2026-07-25
状态：已实现，等待 Owner 设定 pilot 阈值与验收

## 背景

第五批已经可以在不改变现网答案的前提下展示 Legacy、Governed Evidence 和
Analysis Shadow 三方结果，但“看到差异”不等于“能够稳定判断问题属于哪一层”。
同时，若直接让另一个 LLM 给 Shadow 打分，会形成第二套不可审计语义判断，
掩盖 Evidence/Analysis 合同缺口。

## 决策

1. 新增纯确定性 `AnalysisShadowEvaluationEngine`，只消费 Comparison 安全投影。
2. Delivery 质量不做自动语义判断，固定等待人工复核。
3. 人工复核独立、版本化存储，保留 reviewer、revision、fault layers 和留存期。
4. 管理端在原 Shadow 页面显示自动层诊断、指标与人工 better/equivalent/worse；
   不创建第二个调试孤岛。
5. 新增离线只读 Gate。Gate 的样本下限和最大失败率必须由 Owner 显式传入；
   缺少阈值或样本不足返回 `INCOMPLETE`，绝不默认通过。
6. AN-06 全部由 `FF_V2_ANALYSIS_SHADOW_REVIEW_V1` 控制；关闭只移除评估能力。

## 为什么适合未来 LangGraph

评估器是 `Comparison DTO -> Evaluation DTO` 的无副作用纯节点；人工复核是
`Evaluation DTO + Review command -> Review DTO` 的控制面节点；Gate 是只读聚合
节点。三者没有导入检索、数据库工具、模型或现网 Chat Service，也没有反向回调
Evidence/Execution。未来可把它们分别注册为 graph node，状态键就是当前版本化
DTO，不需要重写业务判断。

## 明确不做

- 不用错误案例关键词编写特殊分支；
- 不自动生成“正确答案”；
- 不把 Review 自动提升到训练/评测集；
- 不把自动 blocked 当成用户答案拒绝；
- 不根据评估结果切换现网 Analysis；
- 不读取 Restricted Replay 或客户业务数据库。

## 失败语义

- 合同、哈希、Claim-Evidence 绑定、审计或复核 lineage 错误：`FAIL`；
- Owner 阈值未声明、样本量不足、必需分析类型未覆盖：`INCOMPLETE`；
- 声明后的 blocked/worse 比率超过阈值：`FAIL`；
- 全部安全检查和显式阈值满足：`PASS`。

## 回滚

设置 `FF_V2_ANALYSIS_SHADOW_REVIEW_V1=false` 并重启 API。保留迁移和历史复核
记录以便审计；不删除回滚脚本或表。第五批 Comparison 页面自动降级为只读模式。
