# Bug与失败原因清单

针对本轮冻结副本；没有自动修复。优先级是修复建议，不替代负责人发布判断。下列按现象归并，**归在一起不表示已证明同一个代码根因**。失败阶段由真实请求、日志或产物证明；未取得因果证据时明确标为待定位，不能笼统归咎于模型。

## 已复现的产品问题

| ID / 优先级 | 触发与预期 | 实际结果、原因证据及定位边界 | 证据 / 用例 |
|---|---|---|---|
| B01 / P1 路由拒绝正常请求 | 正常考勤/差旅问题、查询已授权订单数或配送吨数、上传前正常交流，应进入对应能力 | QA在Routing产生`REQUIREMENT_SPAN_MISMATCH`等校验失败；销售订单数/配送量提示无已批准能力，但同用户正式结构化接口成功；普通交流`NO_EXECUTABLE_GOAL`。证明上游语义/路由合同衔接问题，不是业务数据库无数据；具体候选生成与确定性校验责任待逐条定位。 | [QA-01](evidence/QA-01-V2.json)、[QA-02](evidence/QA-02-V2.json)、[订单](evidence/SALES-02-V2.json)、[配送](evidence/LOGISTICS-02-V2.json)、[直接接口](evidence/controlled-data-five-queries.json)、[CHAT-03](evidence/CHAT-03.json) |
| B02 / P1 附件续问失去上下文 | 上传工作计划后读取负责人，刷新后续问日期/完成情况，应沿用获准附件 | 首问正确，后两问转知识库并报`KNOWLEDGE_BASE_ELIGIBILITY_EMPTY`；重新明确附同文件后分析正确。故不是文件本身完全不可解析；缺失发生在续问上下文/来源选择链，尚未证明由前端还是服务端memory造成。 | [READ-01](evidence/READ-01.json)、[READ-02](evidence/READ-02.json)、[READ-03](evidence/READ-03.json)、[重新附文件](evidence/READ-03-V2.json) |
| B03 / P1 月度粒度未交付 | 请求每月实际应付、每月运单数，应给12个月结果 | 只返回全年总计；原始SSE交付块没有月表/图，同用户直接接口有12月且独立核算正确。不是页面折叠导致看不见，问题已发生在回答视图形成之前或当时；需继续比对Analysis输出与Delivery输入才能确定层归属。 | [实际应付](evidence/SALES-03-V2.json)、[运单数](evidence/LOGISTICS-01-V2.json)、[60项对账](evidence/business-numeric-comparison.json) |
| B04 / P1 刷新后引用投影缩水 | 同一答案重新打开应保留逐条依据和引用关系 | READ-03-V2流式页面有逐条依据/4项引用，刷新后只有1项聚合依据。正文持久化相同不代表引用UI一致；尚未证明引用身份在存储层丢失。 | [刷新前后文本及截图](evidence/READ-03-V2.json)、[截图](evidence/READ-03-V2.png) |
| B05 / P1 Office与附件分析不可稳定完成 | 简单制度比较、会议纪要和字段提取应在既定预算内交付 | COMPARE前两题真实员工运行超时，第三题`skill_primary_refused`；会议正式试跑120秒超时；EXTRACT-01附件分析超时。机制与预算不同，不能直接都归为供应商慢；当前证明超时/拒绝阶段，SDK内部停在哪一步尚未完整定位。 | [对比1](evidence/COMPARE-01.json)、[对比2](evidence/COMPARE-02.json)、[对比3](evidence/COMPARE-03.json)、[会议试跑](evidence/trial-office.meeting-minutes-result.json)、[提取](evidence/EXTRACT-01.json) |
| B06 / P1 表格准备/执行门禁失败 | 合并、对账及原格式副本应产生正确Excel | 合并准备409 `skill_workbook_goal_unreadable`；副本准备409 `skill_workbook_preparation_failed`；对账`skill_primary_refused`。补全试跑成功不能替代其余门禁，整技能未发布。已定位到正式准备/执行链，不能把它说成员工权限错误。 | [合并](evidence/table-trial-concat.json)、[副本](evidence/table-trial-copy.json)、[对账](evidence/table-trial-reconcile.json)、[成功补全对照](evidence/table-trial-enrich.json) |
| B07 / P2 待办范围筛选错误 | 仅将待办原文整理为Word | 结果同时包含已完成培训；文件生成成功而任务筛选未完成。原文信息足够，需核对技能选择/指令到产物的筛选责任。 | [WRITE-03](evidence/WRITE-03.json)、[产物审阅](evidence/artifact-content-review.json) |
| B08 / P2 PPT明确页数不服从 | 三份材料各一页，共3页 | 实际4页，额外生成封面；材料事实正确不能抵消版式数量约束失败。 | [PPT-02](evidence/PPT-02.json)、[全部产物](evidence/PPT-02-artifacts/) |
| B09 / P1 图片解析/字段交付失败 | 清晰图片提取事项/负责人/预算；表格图片识别；模糊图片说明不确定 | 清晰图V2只给事项；表格和模糊图上传阶段`ATTACHMENT_PARSE_FAILED`，未到问答。前两次首题设计含答案及一次旧会话复用为测试局限，不能从这些试验宣称OCR能力完全失效；但上传失败和当前结果缺字段已复现。 | [OCR-01-V2](evidence/OCR-01-V2.json)、[OCR-02](evidence/OCR-02.json)、[OCR-03](evidence/OCR-03.json)、[实际job状态](evidence/diagnostic-state-readonly.json) |
| B10 / P1 退出后个人页残留 | 退出登录后清除当前账号个人会话信息并进入未登录页面 | 页头未登录，但原个人页会话列表/登录时间仍可见。新账号资源API仍403/404，当前证据是前端可见状态未清理，不是已证明服务端越权。 | [退出截图](evidence/RBAC-03-after-logout.png)、[退出文本](evidence/RBAC-03-after-logout.txt)、[资源拒绝](evidence/role-resource-checks.json) |
| B11 / P1 联网只交付搜索片段 | 官方来源问答、两点概括、虚构认证核实 | 三题分别给第三方掘金/腾讯云/CSDN片段；没有完成官方来源、要求的概括和“无法确认”判断。`PUBLIC_WEB_SNIPPET_ONLY`限制明确，但不等于任务完成；没有证据证明会阅读全文，不能按完整联网研究能力通过。 | [WEB-01](evidence/WEB-01.json)、[WEB-02](evidence/WEB-02.json)、[WEB-03](evidence/WEB-03.json) |
| B12 / P2 澄清和不支持请求反馈不准确 | 补充年份/Excel后仍缺指标，应继续问指标；物流成本未开放应说明范围 | 路由校验错误代替可理解的澄清/边界解释。未观察到编造成本，但拒绝方式未达到任务预期。2027报告已给年月却仍要求补时间亦应核对。 | [ROUTE-03](evidence/ROUTE-03-T2.json)、[物流边界](evidence/LOGISTICS-03-V2.json)、[报告时间](evidence/EXPORT-03-Q.json) |
| B13 / P1 标准报告不能交付 | 生成2025年11月销售月报Excel | 日志显示工具结果在`_validate_monthly_metric_rows`被拒绝，之后Evidence报`unverified report failure cannot degrade into partial Evidence`；最终无报告。代码该处拒绝非list/空集/超限结果，但日志未保留具体rows，不能断言必然为空，也不能断言数据库无11月数据。 | [EXPORT-02-Q](evidence/EXPORT-02-Q.json)、[带请求ID日志](evidence/analytics-error-excerpts.json)、[校验源码](../../../apps/api/app/application/governed_analytics_tool_v2.py)、[Evidence源码](../../../apps/api/app/application/governed_sales_evidence_pipeline.py) |
| B14 / P2 输出覆盖不足 | 明确指出原文缺失日期/预算；区分决定、建议和讨论 | WRITE-01未说明请求字段缺失；EXTRACT-03只交付决定而遗漏建议类别。未编造不等于完整覆盖，需要同时验事实忠实度和需求覆盖。 | [WRITE-01](evidence/WRITE-01.json)、[EXTRACT-03](evidence/EXTRACT-03.json)、[产物审阅](evidence/artifact-content-review.json) |

## 需要进一步定性的3项

1. **D01：新知识库首次发布503，疑似先有发布才能建发布索引的循环前置。** 合成库文档导入成功但发布失败；冻结代码`FrozenSnapshotProfileIndexBuilderFactory.create`要求`active_release_id`非空且其profile与新member一致，初始库无active release，可能触发`source_version_changed`。模型快照解析已成功，既有库目录缺索引文件的环境问题已另行排除。尚缺这次503内部异常的完整因果绑定，因此列高可信待定位，不报成已确认根因。[发布结果](evidence/kb-publish.json)、[状态](evidence/diagnostic-state-readonly.json)、[快照解析](evidence/kb-publish-diagnosis.json)、[冻结后未改的工厂源码](../../../apps/api/app/application/knowledge_base_profile_model_scope.py)

2. **D02：12月报告被覆盖窗口拒绝，有明确配置/口径原因，是否Bug待确认。** DataProfile最大记录时间为2025-12-31 16:42:29；编译器要求报告的排他结束时刻不超过这个时间，因此12月结束2026-01-01 00:00被拒。它比较的是“记录最大时间”与“报告覆盖完成时间”；是否应提供独立覆盖截止定义，需要负责人确认，不能擅自放宽来通过验收。普通2025月度查询有数不证明完整标准月报所需覆盖条件成立。[错误](evidence/analytics-error-excerpts.json)、[profile文件hash](evidence/analytics-runtime-assets.json)、[覆盖判断源码](../../../apps/api/app/application/standard_sales_report_plan_compiler.py)

3. **D03：同义措辞与云端解释的交付不稳定。** “季度对比”触发`LF_ANALYTICS_COMPARISON_TWO_MONTHS_REQUIRED`；精确恢复基线“季度对照”后真实云端调用完成，但部分解释未通过证据核验。前者是任务支持/规划问题，后者体现证据守卫正确移除未验证解释；不能把守卫移除动作本身称为Bug。当前仍未达到完整云端解读验收。[措辞变体](evidence/SALES-01-CLOUD.json)、[同题变体](evidence/SALES-01-CLOUD-SAME.json)、[运行日志](evidence/analytics-error-excerpts.json)

## 不应误报为产品Bug的测试因素

- 隔离副本最初漏复制12个analytics运行资产及40个KB索引描述文件，造成规则不可用/目录503；补齐原文件、核验hash后恢复。原始失败保留，不记成产品计算或目录缺陷。
- 业务规则/知识库/联网与计划能力需给测试员工正式授权；未授权403不是模型能力失败。授权后才做对应真实用例。
- OCR首题泄漏预期答案、原业务题混用“应收/应付”、将独立核算要求混入提问，都已记录修正；不能事后把原题称为优质验收题。
- 部分请求422源于测试脚本漏schema version或错误session revision；409模型可用性版本变化发生在创建对话阶段。修正后另记V2，不作产品失败。
- BrowserAct新对话等待、编码、网络沙箱和HTTP客户端重复进入等属于工具/脚本问题，未据此降低产品评分。
- 动态循环开关关闭、缺生产授权提供器；会议/表格发布门禁未过；计划没有合格预览报告。这些目标场景受阻，不能算通过，也不能假设只要开权限就一定可用。

修复建议顺序：先排B01/B02/B03主对话链，再处理B10清理和B04引用；然后诊断Office/OCR及标准报告，最后才恢复被这些前置阻断的计划与动态能力验收。每项修复应沿对应真实请求对照复测，不直接放宽权限、时间/金额语义或证据守卫。
