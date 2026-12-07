# 企业助手最终输出修复与验收

本轮沿用上一轮对 DSH、pi、RAGFlow 的源码记录和已验证的呈现实现。共同表达规则接入现有生成入口。用户本轮原话保留篇幅、范围和形式要求。核验和交付沿用原有证据、权限和业务口径。

## 实际调用链与改动

| 路径 | 当前入口与修改 |
| --- | --- |
| 普通问答、介绍、解释、写作和改写 | `conversation/chat_service.py` 的 `_generate_reply` 和 `_plain_chat_prompt` 读取本轮原话和已选历史。`domain/generation/answer_presentation.py` 统一正文规则，明确支持的 Markdown、图示和公式。普通会话使用现有生成调用。代理路径只在相关任务中提供附件和文件工具。 |
| 多轮范围与呈现 | `domain/query_routing/semantic_task_context.py` 要求保留用户原话中的篇幅、形式和完整性限制，改写追问承接既有目标。知识库生成单独接收本轮原话，检索仍使用消歧问题。历史和权限沿现有会话上下文进入执行。 |
| 知识库旧入口和回退 | `_run_doc_answer`、`_run_hybrid_answer` 经 `_stream_answer_from_service` 到 `orchestration/answer_service.py` 的 `answer`、`stream_answer`、`_prepare_prompt`。`grounded_prompt.py` 使用共同原则，去除固定目录。长证据分治的最终汇总由 `_run_map_reduce_answer` 调用 `map_reduce.py`，同样接收本轮原话。已有证据不足提示继续走原分支。 |
| 知识候选与交付 | `analysis/knowledge_semantic_analysis.py` 的 `_propose` 从问题和治理证据写候选。独立核验仍按断言与证据执行。`delivery/goal_delivery_projection.py` 的 `project_goal_delivery` 保留候选正文与引用，单一结果去除额外问题标题与统一项目符号，多项结果仍可按目标分组。 |
| 附件首稿、核验与修订 | `orchestration/bounded_chat_agent.py` 的 `submit_attachment_analysis`、`revise_attachment_analysis` 使用原结构化草稿，经 `AttachmentFullTextAnalysisCoordinator.analyze` 做覆盖与证据核验，再由 `AttachmentFullTextDeliveryCoordinator.deliver` 组装。`attachment_analysis_draft.py` 的来源列 schema 提示使用从零开始的索引，发现唯一已存在的标签列时返回具体坐标。修订反馈给出剩余段落、表格行和缺失要求，证据齐备时可以一次提交，按原机制整体验证后交付。长总结可直接从证据充分的表或要点开始。 |
| 数据库查询、计算与业务说明 | 受控月度结果和历史回退由 `delivery/bounded_agent_delivery.py` 的 `operation_delivery` 投影。表格按要求保留全部已验证行，一句话可用分号连接，较长文字分段。治理分析的说明由 `analysis/analytics_explanation.py` 的 `enrich` 生成并核验，建议需符合请求且有依据。业务工作区 `data_services/business_service.py` 的 `_general_chat` 采用共同表达原则，流失败在状态事件表达。旧数据库兼容入口 `_run_db_answer` 输出查询状态与现有表格事件。旧分析的确定性 `NarrativeGenerator` 仍受旧合同和授权开关约束。 |
| 正文呈现、复制与文件 | `safeMarkdown.ts` 和 `SafeMarkdownList.vue` 保留嵌套层级及起始序号。`SafeMarkdownContent.vue` 复用原表格、代码、引用、KaTeX 和静态 Mermaid 呈现，识别已生成的附件分析文件入口。`copyPlainText.ts` 保留已渲染正文的原 Markdown，控制按钮由现有复制规则排除。Excel 沿原工具、已核验数据投影、产物存储与下载。 |

## 用户能看到的结果

- 同一个多分支答案，旧页面把父步骤与两项分支拆成平级块。当前页面保留编号和嵌套关系，复制结果与原 Markdown 相同。[修前页面](final-output-20261111/branch-previous.png) · [当前页面](final-output-20261111/branch-current.png)
- 新的真实模型成对调用使用同一发布的 DeepSeek Flash。修前和修后都保留库存、权限、审批及补货回路，也都按追问把三个会议方式缩短成三行表格，并保留适用条件。两个用例确认原有能力可用。[两版回答](final-output-20261111/model-answers.md) · [流程图页面](final-output-20261111/flowchart.png) · [追问页面](final-output-20261111/followup-table.png)
- 上轮真实模型答案回放到当前前端，覆盖简单事实、介绍与比较、编号步骤、数字与公式、总结、事实与建议、文件。实际页面保留三行比较、KaTeX 公式和唯一 Excel 入口。[此前的两版回答](answer-expression-20261111/model-answers.md) · [比较页面](final-output-20261111/comparison.png) · [公式页面](final-output-20261111/formula.png) · [合成 Excel](final-output-20261111/synthetic-excel.xlsx)
- 真实合成附件在隔离 API 读取 13 个片段，首稿收到明确的来源列纠正并成功提交。核验指出了两个批次行的具体证据问题。已核验的三类样品与一个批次行进入最终正文，流式内容与历史保存逐字一致。保修期限与负责人仍按材料记为无法确认。两个批次行未在这次交付中通过核验。[最终部分回答原文](final-output-20261111/attachment-final-partial.md) · [历史页面](final-output-20261111/attachment-history.png)
- 对同一合成附件，回放已经真实生成的首稿和逐项匹配的首轮事实核验输入，随后真实执行覆盖核验、合并修订和重新核验。模型一次提交两段、两行的修正，实际交付从六行中的四行增加到五行，流式正文和重新打开后的正文一致。`DEMO-A01` 已验收事实进入正文，但待办状态的表格行仍未通过，另有两段材料介绍仍显重复。最新修订指令针对这两类缺口补充了约束，已通过本地回归。[再次修订后的最终原文](final-output-20261111/attachment-after-batched-revision.md) · [历史表格页面](final-output-20261111/attachment-revised-history.png)
- 订单使用此前独立核实的历史计数回放。全量展示、导出、改年份、重开会话共三轮各保留 12 个月。两个实际生成的 Excel 重开后可下载，下载字节与工作簿一致。公开证据只保留行数和校验摘要。

## 预算和运行证据

- 上轮验收在 `query_understanding` 入场时拦截，位置早于覆盖核验。发布模型连接在未指定输出上限时曾按 `393216` 预留。`domain/context/rewriter.py` 和 `infrastructure/llm/factory.py` 为当前发布模型的语义解析指定 `8192`，实际同附件的两次语义调用均按该上限运行，覆盖和事实核验随后执行。
- 本轮首次真实附件请求中，原修订提示只指定一个坐标，模型分两次提交，尚未处理表格行。第三次请求在验收脚本尝试再预留 144,488 token 时触及该次子额度。以验收预算记录为准，此次未观察到产品自身的调用次数或时限耗尽。修订坐标可合并的代码改动另有单批、分批回归。
- 本轮累计 35 次真实请求、309,154 token。重新核验后继续修一行需要额外预留 155,310 token，余额为 70,846。保留已验证的交付及未完成说明。
- 后端第一组 159 通过，附件回归 128 通过、2 项既有历史核验回放失败。历史样本缺少当前核验输入中的 `proposed_action_unit_ids`，涉及的核验实现与本轮前快照一致。最后的修订规则、来源列和回答策略回归共 75 通过，包含部分重叠用例。前端相关回归 135 通过，最后调整图示尺寸后再验 72 通过。浏览器核对已恢复的两次附件结果、实渲染 Mermaid、表格完整列、Markdown 复制和历史下载。
- 隔离 API 的加载文件哈希、成对提示词哈希、浏览器实际加载组件、订单回放与文件摘要都在[验证记录](final-output-20261111/checks.json)。真实模型请求限于获批合成问题与材料。共享服务、共享模型配置与数据源未改动。

## 剩余验收

附件已核验部分交付和历史恢复完成，整份附件的全部要求仍有缺口。最后一处待办未知措辞和去除重复材料介绍仅验证了本地接线，尚无新的真实模型最终正文。知识库和业务解释修改通过隔离回归，本轮真实外部调用覆盖了普通对话和合成附件。订单验收使用历史证据与真实生成文件完成回放，尚缺本轮真实业务数据源复验。
