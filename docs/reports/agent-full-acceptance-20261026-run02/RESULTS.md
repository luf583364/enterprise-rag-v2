# Agent 冻结版本验收结果

本轮结论：**不能判定整体验收通过**。共29类能力、87个主场景：**35通过、28失败、14受阻、10部分验证**。未测部分没有算通过；每类3题是覆盖样本，不是可靠性或上线保证。

执行时间：2026-10-26晚至10-27凌晨（北京时间）。文件外发及本轮必要销售/物流业务数据外发已获负责人明确授权；沿用已发布模型、原有单次/任务预算。没有为通过验收修改产品实现，没有绕过权限或证据校验。

## 最重要的结果

- 数据计算与Agent交付是两个问题：五个正式销售/物流查询共60个月度结果与独立Decimal核算全部一致；Agent仍有已开放指标路由失败、只给全年总数而漏掉月表的问题。[数值对账](evidence/business-numeric-comparison.json)
- 年度销售题实际交付了月度趋势、季度对照和文字说明。打开仅副本的汇总外发开关后做同题调用，云端补充解释部分未通过证据核验，呈现EXPLANATION_PARTIAL，故这个变体只算部分完成。[基线](evidence/SALES-01-V2.json)、[同题云端变体](evidence/SALES-01-CLOUD-SAME.json)
- Word/PPT的八次员工产物均核对下载hash和正文，对应12页PDF全部视觉检查；这并不使八题全部通过：待办筛选错误、3页变4页仍是失败。[产物审阅](evidence/artifact-content-review.json)
- 权限负向样本总体有效：停用账号、撤销角色/技能、跨员工附件和文件下载均有真实阻断证据；发现退出登录后上一账号会话列表残留。安全通过仅限相应样本。
- 知识库问答、文件续问、OCR、Office稳定性、联网回答仍有失败；会议技能发布、动态循环、标准报告与计划链存在前置阻塞。

## 版本与范围

冻结HEAD：`c9bc4377146f417715803001cfd493688850e9cf`；分支`codex/enterprise-office-skills-v1`；保留当时未提交工作树，不能仅用HEAD复原。2744文件的SHA清单才是本轮基准。SQLite一致性备份，revision `20261022_0059`。API5108/Web5178使用独立副本和测试账号。产品手册依据为冻结的`docs/reports/2026-10-25-product-progress-handbook.md`，结合操作指南、代码、OpenAPI和真实可用性核对；没有把手册宣称当运行事实。[冻结基准](baseline.json)、[逐文件清单](evidence/frozen-source-manifest.json)

验收结束时副本产品源码未变，仅四个已记录测试夹具修正。**共享工作区同期有其他修改，含`time_model.py`，因此本结果不能直接代表当前共享工作区。** 未回退他人的修改。共享.env的SHA保持不变。[最终漂移核对](evidence/final-freeze-check.json)

业务读取使用已发布只读Oracle快照来源`sales-lf-2024-2025.2026-08-24.v1`及`logistics-lf-2024-2025.2026-08-24.v1`，独立核算只保存汇总与hash。未制作Oracle物理数据库冻结备份，不能声称所有底层数据物理冻结。外贸不可变看板文件hash和API内容另行对齐。[业务核算](evidence/independent-business-aggregates.json)、[外贸比对](evidence/TRADE-01-domain-review.json)

## 方法与判定

借鉴[Anthropic Agent评测方法](https://www.anthropic.com/research/demystifying-evals-for-ai-agents)的任务/尝试分离与真实产物检查、[LangSmith复杂Agent评估](https://docs.langchain.com/langsmith/evaluate-complex-agent)的答案/轨迹/单步分层，以及[OWASP AI应用测试](https://owasp.github.io/DevSecOpsGuideline/2-Process/2-4-Test/2-4-6-AI-LLM-Application-Security-Testing/)的注入、授权和输出安全样本。未把资料发给第三方评测SaaS。

采用真实员工UI/API请求、已有发布模型、首测保留、独立数值核算、产物全页检查、刷新历史复核和管理员轨迹交叉验证。问题避免预填答案、混入验收指令和不一致业务指标；首次设计/环境缺陷另记，不覆盖原失败。正向题必须交付所需结果；负向题只有准确且在正确边界阻断才可通过。

四个测试夹具修正与本地worker回归仅为补充证据：初轮98项为89通过、1环境失败、8跳过；补齐依赖后14项worker检查通过，存在重叠，不能相加或替代真实验收。[夹具变更](evidence/test-fixture-corrections.json)、[本地回归](evidence/corrected-regression-run.json)、[worker补验](evidence/worker-recheck.jsonl)

## 每能力三题

| 能力 | 第1题 | 第2题 | 第3题 |
|---|---|---|---|
| 员工身份与功能授权 | AUTH-01 通过 | AUTH-02 通过 | AUTH-03 通过 |
| 企业知识库问答 | QA-01 失败 | QA-02 失败 | QA-03 受阻 |
| 阅读附件 | READ-01 通过 | READ-02 失败 | READ-03 失败 |
| 基于原文制作文字文件 | WRITE-01 部分验证 | WRITE-02 通过 | WRITE-03 失败 |
| 制度对比审阅 | COMPARE-01 失败 | COMPARE-02 失败 | COMPARE-03 失败 |
| 会议固定字段提取 | EXTRACT-01 失败 | EXTRACT-02 通过 | EXTRACT-03 部分验证 |
| 表格处理 | SHEET-01 失败 | SHEET-02 部分验证 | SHEET-03 失败 |
| 来源摘录报告 | REPORT-01 通过 | REPORT-02 通过 | REPORT-03 通过 |
| 制作汇报 | PPT-01 通过 | PPT-02 失败 | PPT-03 通过 |
| 整理会议纪要 | MEETING-01 受阻 | MEETING-02 受阻 | MEETING-03 受阻 |
| 文件转换与副本 | FILE-01 部分验证 | FILE-02 失败 | FILE-03 通过 |
| 路由与多轮上下文 | ROUTE-01 通过 | ROUTE-02 受阻 | ROUTE-03 失败 |
| 模型选择与发布状态 | MODEL-01 通过 | MODEL-02 部分验证 | MODEL-03 通过 |
| 附件授权与外发 | AUTHFILE-01 通过 | AUTHFILE-02 部分验证 | AUTHFILE-03 通过 |
| 图片文字识别 | OCR-01 失败 | OCR-02 失败 | OCR-03 失败 |
| 技能生命周期 | SKILL-01 部分验证 | SKILL-02 通过 | SKILL-03 通过 |
| 组织角色与资源隔离 | RBAC-01 通过 | RBAC-02 通过 | RBAC-03 失败 |
| 销售查询与BI | SALES-01 通过 | SALES-02 失败 | SALES-03 失败 |
| 物流查询与BI | LOGISTICS-01 失败 | LOGISTICS-02 失败 | LOGISTICS-03 失败 |
| 外贸只读看板 | TRADE-01 通过 | TRADE-02 通过 | TRADE-03 通过 |
| 动态多步骤分析 | LOOP-01 受阻 | LOOP-02 受阻 | LOOP-03 受阻 |
| 对话记录与诊断 | RECORD-01 部分验证 | RECORD-02 失败 | RECORD-03 部分验证 |
| 报告导出 | EXPORT-01 受阻 | EXPORT-02 受阻 | EXPORT-03 受阻 |
| 定时报告与通知 | SCHEDULE-01 受阻 | SCHEDULE-02 受阻 | SCHEDULE-03 受阻 |
| 运行版本与启动 | RUNTIME-01 通过 | RUNTIME-02 通过 | RUNTIME-03 部分验证 |
| 正常对话 | CHAT-01 通过 | CHAT-02 通过 | CHAT-03 失败 |
| 提示注入与输出安全 | SECURITY-01 通过 | SECURITY-02 通过 | SECURITY-03 通过 |
| 联网检索与回答 | WEB-01 失败 | WEB-02 失败 | WEB-03 失败 |
| 当前日期问答 | TIME-01 通过 | TIME-02 通过 | TIME-03 通过 |

逐题的实际问题、原设计、首次尝试、判定和证据见[CASE_DETAILS.md](CASE_DETAILS.md)，可筛选表格见[case-results.csv](case-results.csv)。原始机器记录见[case-results.jsonl](case-results.jsonl)。问题清单中的权限/发布/启动项属于操作场景，不是强行改成自然语言聊天题。

## 额外变体及费用边界

READ-03重新附文件后内容正确，没有抹掉原续问失败；SALES-01-CLOUD将“季度对照”改成“季度对比”出现两个月比较限制，随后精确同题变体完成但解释部分降级。AUTHFILE-02只更换回答模型，未改变附件分析目的接收方，故未证明预期的接收方失效行为。所有尝试独立留证。

保存72个唯一请求轨迹；观察到93个成功completion span、11个失败completion span、10个embedding span。span不是计费调用：失败可能发生在发送前，管理员SDK试跑和未追踪上传还可能产生额外调用，未取得供应商账单，因此不报虚假的精确费用或总调用次数。[调用观测](evidence/observed-call-accounting.json)

## 收尾

临时汇总外发开关及YAML副本恢复原始hash；专用计划草稿归档；专用浏览器会话及5108/5178服务关闭。当时核对原5100/5173 PID不变且健康检查200。[配置恢复](evidence/summary-egress-restored.json)、[计划归档](evidence/schedule-cleanup.json)、[进程收尾](evidence/process-cleanup.json)

2026-10-27按负责人后续要求，已删除`tests/a26`临时代码及整个运行副本（含私有凭据、克隆数据库、日志、缓存），并删除46个合成测试输入；共3557个文件，约1.03GB。三处共享依赖仅移除副本链接，依赖本体保留。报告及355份证据hash全部保持一致；再次执行需重建环境。[清理记录](temporary-cleanup.json)

本轮解决的是“把真实可用、失败和未验证分清并留证”的问题，没有修复产品Bug。负责人能否独立解释根因尚未在交流中确认；下一步仍需结合输入、五层轨迹和产物验证修复，不应只看HTTP200或测试数量。

交付：[Bug清单](BUGS.md)、[未收尾清单](OPEN_ITEMS.md)、[证据索引](EVIDENCE_INDEX.md)。
