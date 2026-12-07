# Integrated 16 最终配置真实验证

相对 15 仅后端 generator.py 显式禁用工具请求 thinking，前端 AnswerViewRenderer.vue 修复 primary 概览刷新默认折叠。4 个语法恢复模块、generator、6 个摘要模块与 UI 共 12 个源码 hash 已核对；11 个后端模块实际导入证明在 `evidence/dsh-comparison-integrated16-loaded-proof.json`。独立 API PID 26120，5128；前端 5198。模型、连接、用途绑定、授权、3 主调用及 300 秒上限未变。

15 原会话只读刷新证明 UI 修复独立成立：概览正文可见、details 列表为空，目标视口图 `dsh-comparison-integrated15-1-ui-fixed-viewport-overview-visible.png`；未新增模型请求。

| 用例 | 实际用户结果 | 秒 | 主 / 全部模型请求 | tokens |
| --- | --- | ---: | ---: | ---: |
| 原 R1 真 UI | partial，概览实时/刷新可见；语义修订后仍移除部分发现和建议 | 59.475 | 3 / 21 | 85908 |
| 原 R2 同会话 API | partial Excel 9/10 行；不是全部上轮建议完整转换 | 36.847 | 3 / 13 | 66646 |
| 原 R3 真 UI | 失败，无文件：新增值矩阵两次形状错误，预算耗尽 | 16.992 | 3 / 3 | 32487 |
| 固定长文补读真 UI | 成功完成所问数字比较，明确只覆盖已读范围 | 25.342 | 3 / 4 | 40725 |
| 同长文缺失停止真 UI | stopped/limited，但最终只有原文片段，没有交付直接缺失结论 | 28.080 | 3 / 4 | 40444 |

五条各一次，共 45 个底层模型请求、266210 tokens。全部主工具请求的实际 wire 均显式 `thinking={type:disabled}`，全批 reasoning token 计数为 0；见 `-protocol-cost-summary.json`。没有非法 JSON 响应，因此新增语法恢复在本批未在线触发；不以离线测试或普通 schema 纠错代替这个事实。费用金额未提供。

R1 同次核验短摘要确实进入 typed review 和第三次主模型输入，修订执行后独立核验，最终只一次 answer_view；证据 `-1-protocol-review-proof.json`。部分内容删去且仍有概括范围疑点，不能把状态 completed 当成整篇合格。

R2 普通 schema 纠错修正来源类型与 statement_kind 不一致，然后导出部分表。实际员工页面下载 SHA 与 API 一致：`27c781c72e44cea132edee4754ec4fdfebfd369e23b5315a790980aab90cd445`，刷新前后各 1 个链接、浏览器错误 0。R3 明确选择原数据行 5、6，增加 1 列，但第一次 new_values 为 1×2、第二次为 2×2，均不符合 2×1。无实际 revise 写入、无新文件、未越过预算；具体反馈与原参数见 `-3-shape-failure-proof.json`。不借 R2 或旧批文件冒充 R3。

两条长文保持旧源 sha `62fd10eebe0ebea7eb4c2733aec8d4b4ca7fe17f1f988a695715de6d389289ec` 与原提示完全一致。首读含索引仍没有末尾 2024 实际 92 次；模型根据四字段 gap 补读 chunk 25，第三次模型输入真实含该数值，manifest 稳定。各自 `-runtime-proof.json` 记录范围、原响应、最终 view 与页面。

补读回答正确区分 2023 实际 80、2024 计划 100、2024 实际 92，以及同比 +12、目标差 -8，未声称通读全文。缺失用例主候选先说不能确认 2025，却同时断言全文完全没有 2025 记录/计划；核验以缺全文覆盖拒绝这一扩张断言。最终回退为大段已核验原文片段，用户没有得到明确缺失结论，故该用户结果不通过。没有继续重复搜索。

UI 真实运行/完成或失败、展开、冻结时长、刷新过程均保留。R3 上滚位置保持；新会话首读时没有可滚动距离的用例注明不可用，不冒称上滚测试通过。终态临时分段正文清除，原失败证据未覆盖。

另按父任务只读核对当前发布库存与员工实际会话选择列表：deepseek-v4-pro 已配置并包含在当前 release，普通员工 cloud answer_model_options 允许选择。它没有独立用途绑定。现有普通模型选择只替换 answer 用途，attachment_analysis 等仍由当前发布绑定决定，所以选择 pro 不能称为 pro 核验。未探针、未切换、未发布或调用 pro；证据 `-model-inventory.json` 与 `-employee-model-options.json`。

本批结束后没有请求运行。未重跑冻结 holdout 12、DSH 或其他控制，也未自动开始下一模型版本。
