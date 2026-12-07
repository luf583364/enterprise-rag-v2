# 最终输出修复收口报告

更新时间：2026-11-12。**revision 20 本地修复已保留，真实验收未进行；整体仍未通过，自评90/100。** 用户本轮选择“暂不调用，保留本地修复”，新增外部模型请求为0。不能把本地受控检查当成两个独立真实交付，也不以局部代码完成上调评分。冻结十项、题目、合成材料、视觉风格不变。

## 1. 当前代码与版本

附件表达策略 `attachment-demand-output.v1` revision 20。候选源码清单 SHA-256：`e3fa19400ddf56d16da977c786989cb9aa6f2c0254102e7e8e8bb174b71c04a1`。这是待真实验收的候选固定副本，不是验收通过版本。[源码清单](final-output-closeout-20261111/revision20-source-manifest.json)、[本轮增量](final-output-closeout-20261111/revision20-runtime-change.patch)、[本地记录](final-output-closeout-20261111/revision20-local-repair.json)。

| 本次修改的生产文件 | 候选 SHA-256 |
| --- | --- |
| `apps/api/app/application/analysis/attachment_verification_alignment.py` | `f23eda47e55dfb324f7cd4a7651bf2f88ed96a9540e19b8f239bffabba1b8cca` |
| `apps/api/app/application/analysis/attachment_semantic_entailment_verifier.py` | `0c2b99286c32758abaf939c85baec5a9089b20ee293d90e29ef46ce636029478` |
| `apps/api/app/domain/agent_run/attachment_document_template.py` | `98c16f1b405f727448a7e0add7f53357d0bc920f2c2b3364078c834c6fd02665` |
| `apps/api/app/application/orchestration/bounded_chat_agent.py` | `e67432475d89e0d8ebd7dcb27ac2c9c922e04016e69aab67d08f609afee13964` |

收口时三个生成/核验文件与候选副本一致；编排文件又发生独立知识库接线修改，已核对本轮修订函数与候选完全一致并保留并行修改。候选副本也包含冻结前的并行知识库工作，但不归为本任务成果；补丁已区分本轮增量。没有提交、推送、切换分支、修改共享配置或部署共享服务。未声称当前最新整个工作区通过验收。

冻结十题 SHA：`2bee00d1e8096bb5b3d92b092997155e96c8b9ce438c09f97a9059771b78f302`；原合成附件 SHA：`b18fd86db5426f5d0562564b610fed688a73ac3bf05ad8a6564ed02eee4364bf`；共享 `.env` SHA：`5fd162744a1410a31c0b0de0781f60f9144db10ac4573ddcafb54cc42c0e80d6`。原 DSH、pi、RAGFlow 调查版本继续沿用，没有新增泛化调研。

## 2. 根因、实际改动与作用位置

**整组比较重复。** revision19 B的第2次调用已经生成主比较表，第16/17次修订为补充“适用任务”又追加完整比较表。旧覆盖核验只确认信息出现，没有判断第二组展示是否有必要；原修订工具也不允许移除覆盖核验定位的重复行。重复在生成/修订时产生，Delivery和前端如实显示，并非渲染拼接错误。

**材料规定被归为建议。** 同一首稿把停用规定放在“文档建议/建议的停用与记录做法”之下。核验有完整候选，却按分句分别判断，未准确核对标题与下属条目的约束关系。不能仅因正文保留“必须/不得”就认为归属正确。

| 实际入口 | 本次变化及范围 |
| --- | --- |
| `attachment_document_template.py::DSH_ANSWER_GUIDANCE` | 首稿与修订集中比较同组对象；补缺项优先完善已有位置，新增内容只带缺失维度与必要身份。明确保留规定、建议、已发生事实的区别，标题和父级条目也必须准确。没有固定目录或强制形式。 |
| `attachment_verification_alignment.py::review_units`、`ALIGNMENT_INSTRUCTIONS` | 分句携带从现有文档结构导出的 `governing_unit_ids`，明确对应标题/父条目。原事实核验在 `polarity_condition` 中比较约束强度和归属，诊断仍定位具体单元。没有关键词判业务含义。 |
| `attachment_semantic_entailment_verifier.py::_batch_review_unit`、`review_request_coverage` | 批次调用同步转换父级单元编号，防止串到别的候选；原全稿覆盖检查用 `output` 指出无目的的整组重复，用 `condition` 指出规定/建议归属错误，并保留实际正文坐标。简短归纳、不同维度和用户明确要求的重复仍可接受。 |
| `bounded_chat_agent.py::revise_attachment_analysis`、`revision_instruction`及工具参数说明 | 沿现有定位合并内容，可显式移除被列入修订范围的重复段落/新表行；先保留独有信息，未列内容不开放，已有生成表格原始行禁止删除，来源标签和范围继续受保护。完整候选重新进入事实与覆盖核验，不能直接发布。 |

实际链路仍是：首稿候选 → 原 Analysis 事实/覆盖核验 → 现有反馈定位 → 同一修订工具 → 整稿复核 → 原 Delivery。没有新增Agent、模型阶段、全局协议、开关或依赖。普通聊天和写作不额外进入这套附件核验。已有JSON恢复、共同条件适用范围、数字/来源/权限保护继续保留。

内部合同说明同步更新于 `docs/api/attachment_analysis_draft_v1.md`。回退只需撤回本轮四个文件的增量及对应工具说明/测试，保留revision19与并行代码；不得整文件覆盖或修改历史答案。

## 3. 本地结果与冻结十项状态

原revision19 B首稿原样回放，新核验上下文准确绑定了误分类标题及父条目，批次编号保持候选隔离。[原失败接线回放](final-output-closeout-20261111/revision20-original-failure-replay.json)。这证明实际输入接线，**不证明模型已经纠正语义**。

新增受控测试证明：重复段落/表格定位会进入原修订；独有条件可合并进原表，未列内容不变；纠正标题后再次进入核验；只有最终核验结果进入正文。这些受控输入和结果没有冒充真实模型回答。

相邻回归首跑310项，308通过、2失败。新增的过严文档定位限制使旧回执没有局部引用时丢失可编辑位置，已撤回该额外限制，保留原定位兼容性；相关89项复测全部通过。之后补充同一修订中删除已定位重复段落的检查，4项组织测试全部通过。未累加重叠测试，也未宣称重跑310项全部。

另一个132项检查中有5项失败，已在保存的revision19代码上逐项复现，属于旧测试正向回包未满足现有parts/relations协议，未为本轮降低核验门槛。首次误用系统Python的2个导入错误、一次受限环境挂起及所有失败记录均保留；后续使用项目虚拟环境、仅允许本机回环的脚本运行，无外部模型请求。[完整本地记录](final-output-closeout-20261111/revision20-local-repair.json)

| 编号 | 最终判定 | 证据及边界 |
| --- | --- | --- |
| 01 简单事实，不要建议 | 通过，复用 | 普通入口真实回答“今年同期有效订单数为100单。”没有额外建议。[原文](final-output-closeout-20261111/resumed-final-answers.md) |
| 02 普通介绍、整理或改写 | 通过，复用 | 原普通会话题保留室内用途、单据/数量及户外限制，没有新增操作范围。[同题前后原文](final-output-closeout-20261111/reopened-final-answers.md) |
| 03 多方案比较，未指定格式 | 通过，复用 | 原模型自选表格，指定件数、温度、时长和条件完整，没有整组逐项复读。[实际页面](final-output-closeout-20261111/reopened-03-page.png) |
| 04 步骤与指定图示 | 通过受测范围，复用 | 普通入口的简单步骤及复杂流程图，顺序、分支、回路、出口已核对；结构传递与渲染保留。[真实回答](final-output-20261111/model-answers.md)、[页面](final-output-20261111/flowchart.png) |
| 05 计算与公式 | 通过，复用 | 80→100 为增加20单、同比25%；零基数说明与公式一致。[页面](final-output-closeout-20261111/reopened-05-page.png) |
| 06 知识库多轮 | 通过隔离范围，两次独立三轮 | 实际知识生成、核验、Delivery 有真实输出；入口原话与检索主题已另行复核。检索数据与身份为合成夹具，不是共享知识库发布检查。[六份原文](final-output-closeout-20261111/reopened-final-answers.md)、[入口续修证据](final-output-closeout-20261111/continued-repair-evidence.json) |
| 07 当前附件总结 | **本版未进行真实验收，整体仍未通过** | revision20仅完成本地修复；用户选择暂不调用模型。revision19 A部分交付、B重复比较及规定/建议混淆的原始失败继续保留。 |
| 08 月度全量及改年份 | 通过本地冻结数据范围 | 2025和2024各12月，实际条件选择、逐月值、单位及工作簿与本地基准一致。现场数据源未验。[订单与历史下载证据](final-output-closeout-20261111/continued-repair-evidence.json) |
| 09 文件交付 | 通过隔离范围 | 真实合成 Excel 可下载，历史入口唯一、再次下载字节一致。[产物](final-output-closeout-20261111/resumed-synthetic-excel.xlsx)、[下载检查](final-output-closeout-20261111/resumed-file-download-checks.json)。本次附件题未要求文件，未额外生成。 |
| 10 一致性与异常 | 复用前序受控证据，限原运行 | 本版未生成新最终正文，因此没有新的实时/历史/复制结果。原断流、历史及复制证据继续保留；不能冒充revision20最终交付。[原审计](final-output-closeout-20261111/revision19-attachment-acceptance.json) |

表中复用项仅保留原受测版本和隔离范围结论。尤其并行知识库改动未由本轮重新验收；不能据此声称最新整个系统九项均已通过。此次生成/核验改动的真实附件质量仍须按冻结第07项两次独立验证。

## 4. 验收额度已核算，尚未启用

上一轮完整单次实耗最高441,330 token，一次完整修订及核验最高132,596 token，后期单次调用预留峰值199,049 token。按三者合计，单次应预备至少772,975 token；调用数按完整流程40次加最长修订段15次，至少55次。上一轮600,000的硬分配不足以覆盖这一峰值，不能把该中断写成产品预算耗尽。

预案为两次合计112次、180万token、60分钟；每次预留至少56次、85万token、20分钟。第一次最多56次/95万token以保护第二次底线；第一轮结算后第二次使用剩余总额度，开跑前再次检查足够覆盖完整流程和峰值。保留原逐调用计量、并发预留和硬上限，不靠放松计数规避中断。这是基于既有运行的有界预算，不是任意随机输出都能完成的保证。[核算明细](final-output-closeout-20261111/revision20-budget-plan.json)

**用户已选择暂不调用，因此该预案没有成为实际授权窗口，未设置启动时限、未启动验收实例，也未调用模型。** 不挪用上一轮仅限两次的剩余额度，不追加第三次生成。

## 5. 原始答案与实际页面

本版没有新真实最终答案或新交付页面。以下保留原实际主题下的证据，均明确标记旧运行，不能替代revision20效果验收。

- [revision19 A真实部分答案](final-output-closeout-20261111/revision19-attachment-a-answer.md)：缺行与重复仍是失败记录。
- [revision19 B真实最终答案](final-output-closeout-20261111/revision19-attachment-b-answer.md)：完整交付但整组比较重复、规定归为建议。
- [前序普通回答与知识库前后原文](final-output-closeout-20261111/reopened-final-answers.md)：有效成果保留。

![前序知识库追问改表，原实际主题](E:/TraeWorkStation/enterprise-rag-v2/docs/reports/final-output-closeout-20261111/reopened-06-page.png)

![前序同比公式与零基数说明，原实际主题](E:/TraeWorkStation/enterprise-rag-v2/docs/reports/final-output-closeout-20261111/reopened-05-page.png)

![revision19 B失败页面，保留重复及归属问题](E:/TraeWorkStation/enterprise-rag-v2/docs/reports/final-output-closeout-20261111/revision19-attachment-b-page.png)

本版未改前端风格或控件，不对保存答案做手工改写、去重或重新归类。没有用合成新页面代替真实答案。

## 6. 结束状态、失败保留与非阻断项

**当前为状态C：尚未通过；本地修复保留，等待真实验收条件。自评仍为90/100，不因本地测试通过提高到100。** 指定两类缺陷的修复已接入生成、核验和修订；它们在新模型输出中的实际效果、两次完整交付、对应历史与复制尚未验证。共享部署、发布检查和现场业务数据源也未验证，不标记v1.0已完成。

下一步技术工作已具体确定：使用已固定的revision20候选和原题/材料执行两次完整流程，检查是否集中比较并保留所有独有信息、规定/建议归属是否正确，再沿同一最终结果检查历史与复制。用户暂不调用期间不自动启动。若真实结果仍失败，应依据其具体生成/核验回执处理，不靠前端删句或增加固定栏目绕过。

非阻断项仍仅包含不影响理解的措辞/边距偏好、已确认非本轮引入的旧测试协议夹具及依赖弃用提示；没有新增视觉方向或扩展验收场景。

| 记录 | 保留结果 |
| --- | --- |
| revision 18 | 两次已执行36次/378,117token：A连续坏JSON无答案；B完成但共同条件只放在甲型。失败未删除。[旧审计](final-output-closeout-20261111/revision18-attachment-acceptance.json) |
| revision 16第一批 | 真实A：28次/238,490token，事实及信息项交付；真实B：24次/236,806token，连续多余JSON闭括号导致工具调用失败并触发无进展停止。共52次/475,296token，无额度拦截。[两份运行与原文入口](final-output-closeout-20261111/revision16-attachment-acceptance.json) |
| revision 16本地 | 334项首跑333通过、1失败：新测试的合成片段短于既有核验门槛；更正测试后该项单独通过。没有把首跑写成全绿。[记录](final-output-closeout-20261111/revision16-local-repair.json) |
| revision 17第二批（两次真实均失败，64次/597,302token；[原审计](final-output-closeout-20261111/revision17-attachment-acceptance.json)） | 对上述语法故障和禁止推断误拒做最小修复；原始回放通过。首个新测试曾用未落入原规则范围的合成句，改为实际受测范围后通过；最终470项全绿。随后两次真实结果仍失败，如上节所示。 |
| revision 15 | 两次各44次，共861,365token；均部分交付且触及验收调用限额。局部已核验事实与未证实断言混在一行，整行拒绝。[失败台账](final-output-closeout-20261111/revision15-attachment-acceptance.json) |
| revision 14 | A分块标识抄错，无最终正文；B运行完成但放行未列待办断言。共42次/423,153token。[失败台账](final-output-closeout-20261111/revision14-attachment-acceptance.json) |
| revision 13及前序续验 | 已出现一次受额度预留拦截、一次错误放行缺项；还有33次/276,353token窗口的覆盖和标点问题。失败原文与账本继续保留。[续验审计](final-output-closeout-20261111/continued-live-attachment-audit.json)、[核验复现](final-output-closeout-20261111/continued-attachment-verification.json) |
| 更早冻结验收 | 首附件40次/429,566token后未完成；首知识库第三轮泄漏内部证据编号而被拒；后续附件两次仅一次合格，未挑选成功样本替代失败。订单改年入口当时失败，后来已修复并复验。[旧审计](final-output-closeout-20261111/reopened-evidence-audit.json)、[订单修复后证据](final-output-closeout-20261111/continued-repair-evidence.json) |

旧测试与环境失败未删除：238项首组2项预期问题、231项中1项既有单字符路由差异；Windows长路径、回环套接字环境卡住、一次临时父目录缺失、未完成的扩展测试组，以及浏览器历史加载等待问题均留在原记录中，未统计为通过。revision 17最终测试在本机仅允许回环的隔离测试环境完成；未因此修改无关路由。前端保留此前有效的135项、72项及构建记录，本次只补两份实际历史页面检查，没有宣称重跑全仓测试或满足发布门禁。

本轮本地日志、候选和原始回放保留于 `.tmp/verification/fo20/`；上一轮收口报告原样留在其 `before/docs/reports/`，旧失败原文及审计仍可访问。
