# 第 1 批 单项功能和基础交付

**本地受控验收不通过，完整业务验收未完成**。共 19 项。PASS 5，FAIL 2，BLOCKED 12，NOT_RUN 0。

使用当前工作区与隔离进程，未取得共享服务加载、真实模型或生产数据验收证据。 PASS 表示场景的全部适用关键断言已在表中层级验证。部分机制通过时保留该场景的 BLOCKED。

| 场景 | 受控结论 | 实际结果、替身及前提 | 测试选择 |
| --- | --- | --- | --- |
| R01 | PASS · 受控聊天 | 原问题经受控语义候选进入 chat。固定回复一句，检索/业务/文件调用为零。 | `batch-1-exact-final / exact_questions[R01` |
| R02 | PASS · 受控聊天 | 原要求按季度、指标、月份和禁止文件复述。生产路由切至无工具回答，三类调用为零。 | `batch-1-exact-final / exact_questions[R02` |
| R03 | FAIL · 受控兼容聊天 | 原问句无对象。ContextPlan 为 pass_through，SSE 走 chat 且未追问；零实际工具调用。当前发布模型路径未测。 | `batch-1-recheck / R03` |
| R04 | BLOCKED · 源码 | Agent 已登记工具无邮件发送，报告投递独立。缺获准运行的语言层确认，无法验证用户收到明确不能发送的答复。 | 源码/前提检查 |
| R06 | PASS · 受控业务入口 | 授权目录下原问句缺订单号，DbService 返回缺条件说明，实际 SQL 为零。权限拒绝独立分支尚需共享配置核对。 | `batch-1-exact-final / R06` |
| A01 | BLOCKED · 原件取证 | 5 项完整写入拥有会话的 manifest。I02 日期、责任人及 I03 负责人缺失可定位。原问句的分析和引用交付未验证。 | `batch-1-exact-final / evidence[A01`；`batch-1-regression / uploaded_text_with_semantic_summary` |
| A02 | BLOCKED · 原件取证 | 原件中仅 I01 明确完成，其他计划、通知、建议及待确认均可见。模型正确区分时态未验。 | `batch-1-exact-final / evidence[A02` |
| A03 | BLOCKED · 原件上传 | 扫描件无文本层。无获准 OCR，上传拒绝且无已就绪对象。底层 NeedsOcrError 映射成通用 ATTACHMENT_PARSE_FAILED。 | `batch-1-exact-final / rejected_upload_has_no_ready_attachment[A03` |
| A04 | BLOCKED · 原件取证 | V1/V2 分属不同有哈希的原件，日期、6→8 和 8→12 均可读。比较及引用交付未验。 | `batch-1-exact-final / evidence[A04`；`batch-1-regression / summary_of_all_selected` |
| A05 | PASS · 原件上传及隔离任务 | 空 DOCX 被拒，处理任务 failed/ATTACHMENT_TEXT_EMPTY，无 ready 内容，原件仍保留。 | `batch-1-exact-final / failed_original_job_is_terminal[A05` |
| A06 | PASS · 原件上传及隔离任务 | 损坏 PDF 解析失败，终态 failed/ATTACHMENT_PARSE_FAILED，未发布内容，未影响独立上传。 | `batch-1-exact-final / failed_original_job_is_terminal[A06` |
| A08 | BLOCKED · 原件取证 | 已保存全部 40 页，2/39/40 页找到 7.5、R17 未登记及无补发完成记录；长任务最终回答仍待验。 | `batch-1-exact-final / evidence[A08`；`batch-1-regression / sequential_pages` |
| O01 | BLOCKED · 原件读取、独立核算及交付回归 | 原 XLSX 读取后独立核算 3/2/1、30/20/10、3000/2000/1000，合计 6/60/6000。另一受控请求验证禁止文件，原问题端到端统计仍未验。 | `batch-1-exact-final / O01_O02`；`batch-1-regression / explicit_no_file` |
| O02 | BLOCKED · 原件读取与独立核算 | 4 月 30 日零吨零金额行完整保留，合计仍 6 笔。仅原件结果，尚无原问句交付。 | `batch-1-exact-final / O01_O02` |
| O03 | BLOCKED · 实际导出与 HTTP 下载，夹具上游 | 独立从配套 CSV 重算汇总送入实际导出器。下载字节和登记哈希一致，可打开，三个月及合计均正确。上游附件分析出汇总未获验证。下游仅使用此文件作为夹具。 | `batch-1-recheck / O03` |
| O05 | BLOCKED · 原件读取 | 读到重复 D01、缺失、字符串数字、t/kg、混合字段和负数，原始单元格保留。实际诊断答复与禁止操作完整性未验。 | `batch-1-exact-final / O05` |
| O06 | FAIL · 原件上传解析 | 原 XLSX B2 为 =SUM(1,2) 公式、B3 为 =1+1 文本。聊天附件 manifest 的 B2 为空，B3 保留。Office 专用结构读取可辨别，普通附件路径缺失原式。 | `batch-1-exact-final / O06` |
| O07 | BLOCKED · 本地 Office 产物回归 | 现有离线 worker 已创建并核验合成 docx 内容。原 meeting.txt 经已发布 Word 技能及授权下载未能验证。 | `batch-1-office-short / [docx]` |
| O08 | BLOCKED · 本地 Office 产物回归 | 现有离线 worker 已创建并核验合成 pptx 内容。原 meeting.txt 的已发布技能、三页布局和授权下载未能验证。 | `batch-1-office-short / [pptx]` |

## 缺陷、环境问题与依赖

- O06 优先。普通附件 XLSX 解析器用 data_only=True，B2 没有预存计算值，进入 manifest 前已成为空。影响无缓存公式的读取与引用。最小修复是在附件结构投影保留公式表达式和类型，保持禁止执行及原始数据与缓存的区分。
- R03 次优先。无资源和历史的原句在兼容路径进入普通回答；第一偏离为上下文规划没有把嵌在请求中的无指代对象判为需澄清。影响同类无对象操作。最小修复为在现有上下文解析/路由澄清处处理无有效引用的指代，保留合法对象场景。
- A03 OCR 能力前提未满足。扫描件失败码与损坏 PDF 相同，待核对用户界面是否能给出需 OCR 的可操作说明。
- 附件摘要历史回归出现部分交付。该用例的固定下游替身未产生完整覆盖与核验结果，不能据此推断真实模型故障。保留初次输出。Office 初测 WinError 3 路径过长，缩短同一临时基目录后三种产物均通过。原件哈希和派生 manifest 哈希混用、尾页中文断言、下载夹具的路由依赖属于测试修正。
- O03 的上游端到端仍阻塞，O04、G07 的可执行步骤仅使用同一个已核验下载文件或各自受控夹具，明确分开计入证据。

## 执行记录

| 记录 | 退出码 | 证据 |
| --- | --- | --- |
| `batch-1-regression` | 1 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-1-regression.xml) |
| `batch-1-exact` | 1 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-1-exact.xml) |
| `batch-1-exact-r2` | 1 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-1-exact-r2.xml) |
| `batch-1-exact-final` | 1 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-1-exact-final.xml) |
| `batch-1-recheck` | 1 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-1-recheck.xml) |
| `batch-1-office-short` | 0 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-1-office-short.xml) |

[累计结果表](results.csv) · [命令、实际节点与脱敏证据](evidence.json)
