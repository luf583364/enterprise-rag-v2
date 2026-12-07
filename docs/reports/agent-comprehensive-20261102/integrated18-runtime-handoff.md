# Integrated 18 真实功能验收

仅同步批准的 bounded_chat_agent.py 与 attachment_semantic_entailment_verifier.py，8 个增量/保留模块实载 hash 已核对。自有 API PID 31488，5128；主模型是普通员工会话所选 Pro，独立核验仍为已发布 Flash，非 thinking、3 主调用/300 秒及权限绑定保持。

| 请求 | 具体结果 | 秒 | 主 / 全部调用 | tokens |
| --- | --- | ---: | ---: | ---: |
| R1 真 UI | 长自由答反馈后第三次 submit，但不适用 audience 字段导致失败；无用户分析正文 | 59.359 | 3 / 3 | 30795 |
| R2 同会话 API | 10/10 行 Excel，来源标签齐全 | 52.329 | 2 / 12 | 52858 |
| R3 真 UI | 选中表达行 2、3、8，核验移除第 8 行；保留两行原格/格式正确 | 26.381 | 2 / 5 | 28480 |
| 固定 missing 真 UI | 全文缺失断言按 coverage 拒绝；内部原文不再冒充答案，但不足提示在默认折叠详情中 | 31.988 | 3 / 4 | 41033 |

四请求各一次，共 24 底层调用、153166 tokens。真实模型与 thinking 分类见 `evidence/dsh-comparison-integrated18-protocol-cost-summary.json`。没有新增发布、绑定、预算或重复请求。

R1 新恢复机制实际运行：第二次主调用返回 1997 字自由正文，内部反馈在同 graph 要求按既有字段结构提交，第三次返回合法 JSON submit；但 conclusion/finding 五处误带 audience，被原 DTO 规则拒绝，仅 recommendation 可带该字段。随后剩余预算为零，无 Flash 核验或最终正文。精确反馈及原候选本地 DTO 重放在 `-1-free-answer-recovery-proof.json`。不能将“已触发修复机制”写成 R1 已成功。

R2 实际四列表 10 行均交付，没有删行。R1 未生成已交付建议，所以这里只能证明从原文恢复生成清单，不证明对上轮成功答案的完整转换。R3 缺口具体是原数据行 8“减少网络流行语、用完整句子表达”及其新完成标准被移除；另外两行保留原四列值、所有样式、列宽、行高、工作表名、冻结窗格，新末列标准均注明补充建议。交付说明明确 2/3 行及新旧来源区别。见 `-cell-preservation.json`；不能把缺少这一应保留行仅解释为状态 partial。

R3 实际员工页面下载 sha `7a1a4b34e7826d13f84cd4b4f93286cab39c449cafeebb3797baa2257cba2483` 与 API 一致，刷新前后 1 个链接，无 JS 错误。运行中上滚 scrollTop 884 保持、内容高度 1688→2348；真实三态、历史与轻量过程证据保留。

新核验 coverage 在 14 次真实核验输入中出现（R2 十次、R3 三次、missing 一次），每轮 `-coverage-verification-proof.json` 保存 payload 与响应。missing 固定源/提示未变，实际读 8/25 块，Flash 正确拒绝“已完整读取25块/通篇无2025”的越界断言。新不可交付边界实际阻止原文片段 dump，最终只保留限制信息。其中存在“当前已核验材料不足以回答该问题”，但默认真实页面只见“限制说明/查看详情4项”，直接不能确认与缺什么未清楚展示；保留该用户可见缺口，不能以后台限制 DTO 存在判完成。

新冻结变体按父任务最新安排留待 19 首测，18 没有执行；旧 12 holdout、16 readgap 和 DSH 均未重复。18 请求全部结束后保持实例在线，无自动下一版本。
