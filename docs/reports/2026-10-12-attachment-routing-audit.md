# 附件分析路由失败排查（2026-10-12）

## 已确认坏例

- 请求 `e4d745b5-1954-4ab4-8ea0-7d599c501899` 在 10:24 返回
  `MULTI_GOAL_CANDIDATE_INVALID`，现有诊断为 `goal_candidates:extra_forbidden`。
- 原问题要求分析附件并按结论、概览、发现和建议交付。这是已支持的单附件分析路径。
- 本次 `execution_invoked=false`，没有此次 OCR 调用证据；原件任务 ready 仅证明
  文件上传与原件处理成功，不能据此判定 OCR 模型失效或成功。
- 现有日志没有模型正文和额外子字段名，不能推断模型添加了哪个字段。

## 共享契约缺口

V1 语义提示明确嵌套目标“只允许”合同字段。V2 提示仅要求嵌套目标
“必须含”合同字段，虽有完整示例，却没有禁止增加其它字段；解析器仍使用
`extra="forbid"`。同一缺口影响附件、知识、业务和复合目标，不是文件名特例。

修复保留严格解析、完整需求覆盖和后续权限校验，在共同 V2 提示中补齐嵌套
对象字段边界。诊断仅输出固定 schema 字段路径、数组位置和 Pydantic 错误类型，
未知字段名、值和模型正文均不进入普通日志。

## 验证

离线回归：165 项通过（27.23 秒）。覆盖严格嵌套 schema、私密日志、附件单目标恢复、
不完整或非法候选的终止行为，以及两组冻结查询理解/多目标路由评估。

```powershell
$env:PYTHONPATH='apps/api'
E:/python3.12.8/python.exe -m pytest `
  apps/api/app/tests/test_multi_goal_understanding_contract.py `
  apps/api/app/tests/test_multi_goal_candidate_failure.py `
  apps/api/app/tests/test_p6_attachment_single_goal_recovery.py `
  tests/evaluation/test_query_understanding_v1.py `
  tests/evaluation/test_multi_goal_routing_v1.py `
  -o addopts='' -q --disable-warnings --basetemp .tmp-att-20261012-schema-02
```

该修复沿用现有 V2 语义理解和附件选择开关，不增加运行时能力、不改变 DTO 或 SSE。
API 需要重启才能加载提示词和诊断。回退对应提示词/诊断补丁后重启即可；权限和
严格解析始终保持。真实合成附件复测由主代理在统一重启后执行，尚不能据离线结果
声称原私有附件的 OCR 已成功。

主代理重启后真实合成附件复测成功：`c9bf1dc6-68c9-4a72-8753-82bd80da3839`，34172 ms，`DELIVERY_PLAN_READY`；识别 A=17、B=25、合计=42，正式视图保留附件引用。原私有失败请求未到 OCR，所以不能归因为 OCR 模型失效。

随后所有者明确批准精确版本、原 GLM 接收方的 15 分钟续签。私有“考勤4.png”原问题复测 `75014ef5-979f-4927-88a6-4d4a2fd88a83` 已完成交付，75172 ms，1261 字符，一条正式引用。AnswerView 为 partial：缺少证据或不满足证据约束的候选内容被移除（`ANALYSIS_CANDIDATE_CLAIMS_REJECTED`）。证明本次原文件路由、解析、分析和交付链可用，不代表全部候选内容或系统整体准确率已通过验收。授权窗口和环境恢复记录见同日 `attachment-sse-audit` 报告。
