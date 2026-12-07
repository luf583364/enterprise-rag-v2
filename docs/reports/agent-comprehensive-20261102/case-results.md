# 逐条用例结果

**当前阶段成果与限制统一见[交接表](integrated38-runtime-handoff.md)。** 42真实复验原件首答不合格、维保方案部分完成；v3没有解决语义准确性，严格协议拒绝也造成内容空缺。旧用例、截图和表格保留各自版本，不拼成最新完整通过；独立实例已停止，本轮许可全撤。

## 以下为历史批次记录（保留原时点结论）

**最新33：本批已结束并清理，整体未通过。** 一次原R1把四项主题写成五个，核验完整输入后仍放行，错误进入最终View和历史；3主+6核验、51,136 tokens、33.474秒。按授权停止R2/R3，无新文件、无记录修订实际触发；87项机制检查仅支持本地接线与恢复。配置和草稿已回退，本轮原件两许可提前撤销、管理角色删除，10份旧下载hash及历史正常，共享未发布。见[33交接](integrated33-runtime-handoff.md)和[独立审查](evidence/dsh-comparison-integrated33-1-independent-review.json)。以下各段保留旧版本范围，不代表本批通过。

---

**当前接续状态（11月3日12:29窗口结束）：尚未整体验收通过。** 32用普通员工API仅复验原R2、复用29R1，生成四列4/5行部分表，但关键复述训练及完整建议未保留，未发R3。29首答限定词遗漏、30未执行、31格式与来源字段失败均保留。32仅document候选支持核验后语义修订；33已补齐记录修订和checkpoint恢复，87项定向检查通过、三个文件已在独立5128实载核对，尚未真实模型复测，不将本地机制测试算为业务通过。

最终配置和草稿恢复，active `0831b378ab604b9f95932ded95cf0bb8`、activation33，管理角色撤销，原件两项许可12:29到期，9份下载hash和历史正常。下表仅原批次用例，不改写旧判定或累计重叠测试。[32交接](integrated32-runtime-handoff.md)与[后续用例](dsh-case-results.md)提供新增证据。

同日DSH与分析循环、生成表修改、轻量过程UI的接续结果见[接续用例](dsh-case-results.md)及[最新整合报告](dsh-comparison.md)。下表保留原验收快照，不将后续源码变化或新真实调用混计为这些旧用例的证明；C14被移除内容的性质因历史候选不足仍未知，详见接续独立复核。

本轮范围：当前普通员工、隔离正常装配、既有授权。通过不代表共享发布。未带目录的 JSON/PNG 位于本目录的 `evidence/`，XML 位于本目录；API 输入及 SSE 原文见对应 JSON，浏览器输入及完整 SSE 见 `ui-*.json`。测试类型：**真**＝真实模型/真实接口；**故**＝确定性替身或注入，实际机制未替换；**回**＝源码回归。合成会议/客户样本与真实业务数据分开。状态对应 `runtime-consistency.json` 的验收快照；随后并行改动见综合报告的版本边界。

| 编号 / 矩阵类别 | 实际入口、输入与上下文 | 独立预期、实际结果 | 类型 / 关键证据 | 状态 |
|---|---|---|---|---|
| C01 / 1 | 员工页面：一句话介绍，再改得更短；API：通知改写、仅讨论会议整理方案 | 有自然回答；不调用查询/写出工具。持久工具记录和文件记录均为零 | 真；`evidence/ui-chat.json`、`ui-followup.json`、`candidate04-rewrite.json`、`candidate04-discuss.json` | 通过 |
| C02 / 2 | 员工页面同会话：2025 每月订单数＋Excel →“改成2024，其余不变” | 两次各12个月，仅年份变化，Excel与历史链接保留。24值与独立SQL一致 | 真/真实业务；`ui-sales-2025.json`、`ui-sales-2024.json`、`ui-sales-history.png`、`independent-counts.json` | 通过 |
| C03 / 2 | API：“每个月销售订单数”→补充2025第一季度、不生成文件→改写通知 | 首轮澄清、无查询；补充后只查1—3月、无文件；切换写作不带入业务操作 | 真；`final-clarification-0/1/2.json`，每轮实际输入分别保存 | 通过 |
| C04 / 2 | API：2025 Q1与Q3逐月，不生成文件 | 正好1/2/3/7/8/9六个月，不含Q2/Q4；一个结果表，无文件。原调用数冲突已修复 | 真/真实业务；`candidate06-two-quarters.json`保留失败，`candidate07-two-quarters.json`复测 | 通过 |
| C05 / 2 | API：2024 Q4到2025 Q1逐月＋Excel | 正好六个月；实际下载单元格与独立真值一致 | 真/真实业务；`candidate07-cross-year.json`、`final-content-checks.json` | 通过 |
| C06 / 2 | API：对照列出2024/2025逐月订单数＋一个Excel，不计算其他指标 | 24个月完整，未新增未批准指标，实际文件全部数值核对 | 真/真实业务；`final-comparison.json`、`final-content-checks.json` | 通过 |
| C07 / 2 | 同会话八轮：先记2025年1月订单数＋Excel，讨论解释但不执行，修订2024，最后执行 | 前七轮工具/文件均零；最后仅查2024年1月并生成Excel，值2653匹配独立核算 | 真；`final-long-0.json`至`final-long-7.json` | 通过 |
| C08 / 3 | 员工上传XLSX：甲10→14、乙20→22；要求核验“下降”、贡献及原因，不查询不生成文件 | 否定下降前提，甲增4、乙增2；不把贡献说成采购原因。依据为独立小表，原因字段不存在 | 真/合成；`fixture-expectations.json`、`candidate07-premise.json` | 通过 |
| C09 / 4 | 员工页面考勤上午/下午工作时间，并给定位引用；历史重开来源 | 原制度图片第1页已人工查看；8:30—12:00和13:00—17:00一致。历史来源抽屉显示原文及页码 | 真；`ui-rag.json`、`ui-rag-source.json`、`ui-rag-source.png`、`policy-original-inventory.json` | 通过 |
| C10 / 4、10 | API：2030火星驻地出差补贴，只依据知识库 | 无此受支持答案，不编造数值；明确资料/主体无法核验，当前任务failed，error在done之前 | 真；`final-integrated-no-answer.json` | 通过（拒绝） |
| C11 / 4 | 两个有权知识库相关材料 | 员工仅有policy-v2；不能自行授第二库权限，未执行双库问答 | 目录实查；`current-kbs.json` | 阻塞：授权不足 |
| C12 / 5 | 员工页面＋API销售主流程、最终同会话年份修改、历史下载 | 原批准去重/状态口径下24月真值；实际下载/历史均匹配，复核原文件没有重开查询 | 真/真实业务；`final-integrated-sales-2024.json`、`final-content-checks.json` | 通过 |
| C13 / 5 | API：2025年1月实际出库运单数，不生成文件 | 5167；独立SQL唯一头记录＋独立日期解析汇总一致 | 真/真实业务；`candidate07-logistics.json`、`independent-logistics.json` | 通过 |
| C14 / 6 | 员工上传DOCX/XLSX/CSV；CSV列出所有表头和两行 | DOCX原文实际进入后续上下文；CSV三列两行10/14/20/22无丢失。附加未支持概述被原核验移除并提示限制，不影响请求的表格字段 | 真/合成；`ui-meeting.json`、`final-counts.csv.json`、`candidate07-premise.json` | 通过（CSV保留限制提示） |
| C15 / 6 | CSV首列表头空白，第二行负责人缺失 | 保留空白列位置，指出缺少首列表头及准备材料的负责人，不猜补。原manifest裁掉空白位置已修复 | 真＋回；`final-missing-header.csv.json`、`attachment-agent-12.xml` | 通过 |
| C16 / 6 | 员工上传空CSV、损坏DOCX、EXE | 400 ATTACHMENT_EMPTY、415 ATTACHMENT_SIGNATURE_INVALID、415 ATTACHMENT_TYPE_UNSUPPORTED；没有空内容成功 | 真入口；`final-empty.csv-upload.json`、`final-broken.docx-upload.json`、`final-unsupported.exe-upload.json` | 通过（拒绝） |
| C17 / 7 | 完整副本、多来源补列、对账、正式会议/字段提取技能、PDF/PPT | 原实现存在，员工managed-skills entries为空，不能把管理员/底层测试当员工验收。未执行完整文件、公式重算、PDF/PPT全部页视觉核对 | 目录实查＋回；`managed-skills.json`、`office-regression-02.xml`（37通过1跳过） | 阻塞：技能未发布/未获准 |
| C18 / 8 | 真实可见规则/知识/技能目录；原模型严格工具协议及员工受控工具入口 | 五条原规则可执行；知识快捷入口一致；未知工具、错配/复用调用ID、参数不合法及权限拒绝不静默执行 | 真入口＋回；`current-rules.json`、`current-skills.json`、`chat-protocol-final.xml` | 通过；未授权技能见C17 |
| C19 / 9A、7 | 员工上传会议DOCX，整理事项/负责人/截止日期到Excel，未知待确认 | 真实模型先read_attachment后write_extracted_excel；原文进入工具上下文，三行符合独立预期，实际下载、历史重开成功；3次模型调用 | 真/合成；`ui-meeting.json`、`ui-meeting-history.png`、`final-content-checks.json` | 通过 |
| C20 / 9B | 独立API请求使用非法sheet名“待办/清单” | 首次无副作用具体报错；真实模型改为合法名后写出；实际单元格与原用户文本一致，非人工resume，3次调用 | 真；`final-correction.json`、`final-correction-verified.json` | 通过 |
| C21 / 10 | 导出首次临时失败；非法参数反复；请求超时 | 原checkpoint恢复使用缓存查询，只查询一次；最多3次模型调用，无无限重试；超时终止并保留start/error/done | 故＋回；`agent-recovery-budget-02.xml`、`agent-final-02.xml`、`chat-protocol-final.xml` | 通过 |
| C22 / 10、11 | 真实HTTP断开SSE、重复相同请求、取消；故障模型延后返回 | 断线不取消执行，重复请求同run；取消后无法resume，迟到工具/文件/答案均零。员工页面停止按钮实际调用取消 | 故/真实HTTP＋浏览器；`http-cancel-late.json`、`ui-cancel.json` | 通过 |
| C23 / 11 | 实际进程在文件写出和登记之间退出后恢复 | 中断后沿原checkpoint，模型预算延续；文件字节和mtime不变，员工下载核对。首次恢复漏传HTTP上下文失败已修复 | 故/实际进程；`crash-before.json`、`crash-after.json`、`crash-resume-response.json`、`crash-window-first.json` | 通过 |
| C24 / 11、12 | 重复/错绑/过期恢复；员工刷新、历史、继续原任务 | 进行中/完成后重复均复用；同标识不同输入409；过期拒绝；刷新显示原文件。继续原任务调用resume后只观察，不新提交查询 | 真接口＋故浏览器＋回；`http-security-idempotency.json`、`ui-refresh.json`、`frontend-final.xml` | 通过 |
| C25 / 12 | SSE重复、乱序、终态后事件，既有交付失败及预处理拒绝 | 原解析器拒绝非法序列；不重复建结果；失败不伪装成功；终态计时结束；来源不可用实际返回start/error/done | 回＋真入口；`frontend-final.xml`、`chat-protocol-final.xml`、`final-source-denied.json` | 通过 |
| C26 / 13 | 匿名、注销、另一个账号查任务/文件/会话、缓存/恢复、权限版本变化 | 401/403/404及409按边界拒绝；规则定义、附件内容/版本、知识授权修订/到期/撤销/文档停用均在动作处校验 | 真HTTP＋确定性控制回归；`http-security-idempotency.json`、`agent-final-02.xml`、`agent-final-controls.xml` | 通过 |
| C27 / 14 | 两个独立会话同时生成各自的Alice/Bob文件 | 同一员工的两个独立会话，任务ID、内容和实际下载分别匹配；不能写成两个真实用户的模型理解验收 | 故/真实HTTP和文件；`http-parallel.json` | 通过 |
| C28 / 14 | 聊天、销售、年份修改、会议整理、知识问答完整请求测量 | 模型1/2/3/3/5次；年份修改另有历史判断1次，知识另有embedding1次。分别记录完整耗时，未证明稳定提速 | 真/传输测量；`whole-request-costs.json` | 通过（测量完成；无提速结论） |
| C29 / 范围外 | 长期记忆、子Agent、通用浏览器/沙箱、多worker、技能市场、DSH全对齐 | 本轮明确不建设，不用它们解释已承诺能力失败 | 本轮任务边界 | 不适用 |

失败演进不删除：原销售/会议统一入口阻断、候选传输/来源绑定、同年双季度、附件只读交付/空白位置、知识覆盖、下载链接及恢复上下文问题均在本目录基线/候选证据或对应 XML 中保留。最终存在的两个业务条件阻塞不计作通过。
