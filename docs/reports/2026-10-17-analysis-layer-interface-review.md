# 分析层与执行结果接口审查

日期：2026-10-17。目标是公司内部真实用户稳定使用。负责人说明执行层由另一窗口继续优化；
初审阶段仅审查本地源码、合同和上游公开维护文档，运行隔离回归，未修改运行时代码、开关或服务。
原始审查结论是建议及接口对齐清单，不代表批准发布。下方实施记录区分随后已完成的本地修改与待办；
执行层未提交修改仍可能继续变化。

## 18:19 最终接续：内容与时效分离已实施并完成指定 Word 验收

负责人明确批准后，复用原五层链、语义理解器、全文工具、日期限制、分析核验及交付。
没有新增编排/记忆/依赖，没有修改资料、日期审核、权限、全局 registry 或发布版本。

真实原问题经已登录页面、现有智谱 AI glm-5.1 验证：

| 请求 | 实际结果 |
| --- | --- |
| c29421d2-dce1-4868-b59d-b3a74a04d868：宣传页完整归纳 | Delivery、refused=false、GOAL_COMPOSITE_DELIVERY_PARTIAL；10 个原文引用，保留业务日期未审核说明 |
| 576e9cb9-62e9-499f-935b-6b9bb27b2d5a：原双 Word 用途/内容/重点比较 | 同上；16 个引用，宣传页 9 个、协议建议 7 个，均为原文身份 |
| 7e80f815-4772-4f9e-822d-43c1a671d69c：要求反映当前实际情况 | business_validity，保留正式时间条件并澄清，未作为内容问题直接回答 |
| 47493ec4-ff45-4089-be79-5552915ad13e：补 2026-10-17 后 | 原时效目标继续到 Evidence，以 DOCUMENT_BUSINESS_DATE_UNKNOWN 拒绝；查询日期不能替代资料日期审核 |

成功回答的正常会话持久化接口也保留日期限制、原文引用和原 request_id。
delivery_status=complete 只表示消息传输/保存完毕；业务结果由上述 partial 及正文限制说明，不代表当前有效。
先前成功归纳的 8 个引文已在引用侧栏逐项核对同一 revision，含 2 处表格位置，生产线数值及产品等级对应原文。
最终两条请求再核对到 Delivery/partial，不用早期失败、scripted model 或第一次 ready 记录充当最终证明。

根因修复包括：用途字段在紧凑及兼容提示词中一致；原文来源名称片段不再误当时间/版本/业务标识；
全文 proof V3 的业务日期保持 unknown；所引完整文件名数字与正文数值区分，后者仍严格核验；
提示词 JSON 无损压缩，保持原 16000 输入上限；Analysis/Composite/报告依赖共用日期限制判断。
实现、合同和历史失败记录见原分析质量 ADR 的“已批准增量”。

最终受影响后端按 classname/name 去重 556 项通过、0 失败/错误/跳过；采用最后结果，
证据为 content-final.xml、content-literal-final.xml、content-composite-final.xml、content-guards-final.xml，
以及随后通过的 content-serializer-final.xml（均在 logs/binary-document-comparison-20261017/，重叠不累加）。
覆盖类型/兼容、真实 resolver、混合日期、PDF/DOCX 完整性与位置、权限/版本/取消、关闭回退、
日期限制防篡改、普通业务兼容、报告前提及冻结路由/理解/执行证据评估。
前端 SSE/业务聊天/澄清/气泡 119 项通过；Ruff、git diff --check 通过（仅既有 CRLF 提示）。
这是受影响模块验证，不是全仓发布门禁，也不是所有文件和模型输入的准确率声明。

FF_V2_KNOWLEDGE_UNDATED_CONTENT_V1 根 .env=true，typed default/example=false，四面注释已同步；
全文另需原全文/二进制/文档综合能力及精确授权、活动版本、完整解析证明。
18:12:36 API 已加载最终业务逻辑并完成上述真实验收；随后仅将条件省略序列化改为项目既有 wrap serializer，
避免依赖 Pydantic 2.12 的 exclude_if（项目声明最低 2.7）。None/显式用途的新旧候选和 Goal 哈希逐字一致，
记录 serializer-compatibility-baseline.json；不增依赖、不改业务 JSON。18:23:12 再次加载兼容写法，
健康状态与目标布尔值记入 runtime-health-content-final.json；序列化相关自动闭环另存 content-serializer-final.xml。
回退：该内容开关改 false 后重启，恢复原日期准入；不删除迁移、资料或审核记录。

本批完成的是获准完整版本内容归纳/比较及两个指定 Word 的真实闭环。
含图片 PDF/OCR、复杂 Word/图表、临时多附件、目录→全文、数值计算口径和真实 PDF 模型验收继续在原计划留待办。
基础能力完成不代表 A2 整体或认证加固完成；未提交、合并或切换生产流量。
负责人已确认业务边界；尚未确认能独立定位代码/判断失败原因。待理解点：
“补查询日期”为什么不能变成“资料日期已审核”；下次可核对上述否定请求的同一 trace。

## 复核后的实施顺序与当前边界

负责人已要求按修订清单执行。顺序为：复核 A0 在途实现 → A1 完整性与 A5 预算/取消前提 →
A3 有界格式修正；A6 的用例随各批执行，不放到最后。A2/A4 必须按实际已支持的接口接入，
不得将其它路径的类型存在等同于主聊天链已具备该能力。

- A0：复用另一窗口的目录依赖 v5 与测试。首次复核发现空目录无载荷终态在治理时抛错，
  连带阻止独立目标交付；已在原目录治理器补充明确的无结果终态，仍不签发目录身份。
  目录依赖套件修复后 15 项通过，未改旧 v1 规则。
- A1：新增 `FF_V2_GOAL_ANALYSIS_QUALITY_V1`，显式维度先做确定性检查，再用已核验 Claim
  判断原问题是否答全。复用 strict/allow_limited；严格缺项不交付事实，有限回答附限制，
  汇总终态为 partial。纯缺项不再连带隐藏独立成功目标；其它安全/核验失败保持原规则。
- A5 前提：每个原预算片的生成/修正/核验/覆盖检查共用 token、期限和四次调用上限，
  调用前后检查取消，ContextVar 在 finally 清理。未增加上下文裁剪或新的记忆。
- A3：只修正一次 JSON/schema，继续验证证据 ID、主体、数字和来源；不修正事实核验拒绝，
  不因完整性失败反复生成直到模型给出 complete。
- A2：负责人选择已选文档内容比较与归纳。已复用全文读取及 v4 证据接线，新增
  `FF_V2_GOAL_DOCUMENT_SYNTHESIS_V1`；按已授权完整文本版本联合分析并核对逐文档覆盖，
  开关关闭恢复旧 summary/不支持 comparison。后续 A2.1 已补齐基础 PDF/DOCX 解析，细节见下方实施状态；
  数值比较、临时多附件及目录→全文仍未接入。
- A4 待执行接口：原 Delta 只能重选父计划节点、保持输入，且禁止重跑已成功/空/拒绝调用。
  因此成功检索后的缺项目前明确终止，不声称已实现改写检索补证；不启动第二工具循环。
- A6：随批运行隔离故障用例与相邻回归；真实模型覆盖判断、误拒绝率及真实业务体验仍需单独验收。

实施约束、原因码、取消限制、配置及回退见
[分析质量 ADR](../decisions/2026-10-17-analysis-quality-and-bounded-calls-v1.md)。
原报告下面的源码行号和 52 项测试记录属于初审时点，不作为并行修改后的最新进度证明。

### 本批验证与交接（实施后）

后续 A2.1：基础 PDF/DOCX 解析与版本化完整性证据已实现，新开关
`FF_V2_KB_DOCUMENT_BINARY_FULL_TEXT_V1` 本地 true（依赖原全文能力，关闭并重启恢复纯文本）。
本地 API 已于 14:07 重启，healthz/readyz 均 200。PDF↔PDF、Word↔Word、跨格式比较及归纳
隔离接线通过；两份实际 Word 可完整解析，一份 PDF 需 OCR、一份 Word 有未支持结构。
页眉脚/原生矩形合并范围不再被忽略，未知异常不进入用户回答；加密等已注册原因在原 Evidence 状态入口安全投影。
测试与只读解析产物位于 `logs/binary-document-comparison-20261017/`；该目录为本阶段记录，
下方 `analysis-quality-20261017` 为先前阶段记录。负责人已登录并明确允许两份指定 Word 发往智谱 AI（glm-5.1），
随后真实聊天仍失败：普通入口缺文件名绑定条件已局部补齐，但当前库级 QUERY Grant 尚无请求内逐文档派生合同。
全局 registry 投影实验被现有逐库守卫拒绝后已完整撤回；不放宽授权、不把活动目录变化混入全局权限。
14:54 已重启恢复原 registry，健康/就绪均 200。最终保留代码 `restored-final.xml` 160 项通过、0 失败/跳过；
这是范围合同批准前的受影响套件回归，不能关闭真实回答/引用验收。
[具体合同](../decisions/2026-10-17-analysis-quality-and-bounded-calls-v1.md#负责人已批准请求内文档范围派生合同)
随后已获负责人批准并接入：父 KB QUERY Grant 和目录快照、精确 source/KB/document 版本证明
仅存在本次子 Grant，参与哈希；全局注册表、权限与实时守卫不变。
Execution 编译/工具和全文 Evidence 各自复核，原显式过滤和关闭路径保留。
真实请求 `24e54801-74ba-4258-aeaa-8d2d6540a197` 已跨过范围授权并到达 Evidence，
进一步暴露单文档模型主体为内容主题时的 `GOAL_FULLTEXT_SUBJECT_COVERAGE_INCOMPLETE`。
共享提示词补齐文档原名与内容焦点的区别，单文档归纳也使用原逐主体绑定/续答，
匹配不上先澄清；不放宽 Evidence 的覆盖规则。真实交付仍独立验收。
共享候选另将原文书名号内的完整 PDF/DOCX/TXT/Markdown 文件名作为确定性文档槽位，
保留内容目标/输出形式，并按唯一原文位置校正模型省略或计数错误；不授予文档 ID/权限。
原双文档问题 `f7fbfb64-6840-4019-9510-1de3820f9bb2` 现已执行至 Evidence，
当前 `DOCUMENT_BUSINESS_DATE_UNKNOWN`，尚未形成结论/引用。
文档 v4/v5 续答已接原历史预检，真实 `55059385-2a6a-4c87-b1a1-324bbc158ed9`
为 pending_subject、history_turns=0，不先调用通用历史模型。
随后负责人已明确批准完整版本内容/时效分离，实施完成；最新真实结果见下方最终接续记录。
没有关闭日期门禁、修改日期问法或创建审核记录。
最终受影响集成回归 254 项、候选/冻结路由 141 项通过（有重叠不累加），前端兼容 82 项通过。
API 17:23 加载本批功能，healthz/readyz 200；单文档原问题
`e8a4236f-6a51-4d47-89d1-b257ea8d451c` 同样执行后停在 DOCUMENT_BUSINESS_DATE_UNKNOWN。
原日期规则保持，不将两条实际终态称为完整回答/引用通过；详见原 ADR 的本次验证与回退。
另已复现文档内容比较误选 `business.comparison` 的真实请求，补齐共享语义规则及紧凑菜单；
15:00 已加载，健康/就绪 200。`document-comparison-intent.xml` 145 项通过，与上述最终回归去重为 292 项，
不含已撤回目录实验的完成声明；真实分类与完整业务交付分别核对。
本阶段最终 `final-status.xml` 为 127 项通过、0 失败/跳过，包含受影响冻结路由评估；
前端兼容 78 项通过。14:18 再次加载安全原因投影后，healthz/readyz 均 200。

- `logs/analysis-quality-20261017/final2.xml`：206 项受影响后端回归通过，覆盖完整性、预算/取消、
  格式修正、全文归纳/比较、主体澄清、记录、原结构化策略和执行能力选择。
- `logs/analysis-quality-20261017/synthesis-review.xml`：40 项分析质量/全文聊天检查通过，属于上述回归的
  局部重跑，不累加。比较与归纳用例走真实授权、原全文执行、Evidence、Analysis、Delivery、SSE 代码，
  外部存储/模型使用隔离 fake；这不证明真实 LLM 的理解或完整性判断准确率。
- 前端 `sseParser.test.ts`、`sseParser.progress.test.ts`、`MessageBubble.test.ts`：76 项通过。
  本批没有修改前端代码或公开事件字段；保留另一窗口的前端修改。
- `adjacent-final.xml`：70 项相邻执行/目录依赖及 `tests/evaluation/test_multi_goal_routing_v1.py`
  回归通过；`final-guard.xml`：最终守卫和文档聊天 18 项通过（局部重跑，不累加）。
- Ruff 检查及 `git diff --check` 通过。未运行仓库全量发布门禁，不据此合并/发布或推进阶段门。
- 两个新开关及前提在本地 `.env` 均 true，安全模板 false；本窗口未重启 API，未做真实模型/真实文档验收。
  执行窗口仍在修改共享代码；本次看到的订单载荷类型未解析问题已随对方补齐 import 消失，未改其实现。
- A4 的新输入补证不在现有 Delta 合同内，保留待办；A5 的上下文压缩/按复杂度动态预算也未实施，
  当前超长输入明确停止，不宣称全文都能在任意模型预算内分析。

本次解决：有事实就误判答全、模型调用预算不共享、格式错误直接终止，以及已选文档归纳/比较缺接线。
负责人已确认 A2 业务范围；其是否能独立解释“事实有依据”与“问题答完整”的区别尚未确认。
仍依赖 AI 的点是语义覆盖判断：下一步在已重启的服务上，以两份获准文本检验共同点/差异、漏一份文档、
原文无对应内容和冲突四类真实任务，逐条核对引用及终态；不使用对照组，不改冻结标签。

## 结论

现有分析层已有企业级基础：密封证据输入、结论到证据绑定、精确摘录与语义核验、确定性记录投影、
预算、主体隔离及部分交付。优先完善执行新能力到分析入口的接线，以及任务完整性、分析策略和受控反馈。
不需要移植第二套会话或工具循环，不应由 Analysis 直接读取 ToolResult 或自行检索。

## 当前真实接口

```text
Execution：GoalExecutionBatchV1/V2 + GoalToolResultV1
        ↓ 仍保留 Membership / revision read receipts 等准入证明
Evidence：processing / admission / governance / sufficiency
        ↓ GoalEvidenceStatusBatch + GoalDocumentEvidenceView（版本分派）
Analysis：GoalAnalysisRequestV1～V4
        → 候选结论 → 精确/语义核验 → GoalAnalysisBatchV1～V3
        ↓
Delivery：受验证的结论、限制、目标状态和既有 Citation 身份
```

销售物流等受治理分析另有 AnalysisInputV2 → VerifiedAnalysisSnapshotV3 →
AnalysisOutputEnvelopeV2 合同。它们属于同一五层架构内的业务适配，不能把这些类型的存在
当成已经接通所有聊天 Goal；两份 API 文档也明确提示其传输/聊天接入限制。

关键实现与证据：

- `application/chat_service.py:1357`：按全文/部分状态选择不同 Analysis request builder。
- `application/goal_analysis_handoff.py:39`：重新验证身份、Grant、状态和证据视图，不启动工具。
- `domain/agent_run/goal_analysis_request.py:234,325`：v2/v3 部分交付合同拒绝带依赖的分析条目。
- `application/goal_document_analysis.py:69,162,259`：按目标分析，记录行走确定性投影，知识回答走候选及核验。
- `application/knowledge_semantic_analysis.py:395,843`：已有生成与批量语义核验；低风险精确摘录有确定性路径。
- `domain/agent_run/analysis_candidates.py`：已有 fact、interpretation 等结论种类及 calculation、comparison 的引用结构。

## 给执行层窗口对齐的接口内容

下面区分已有字段与尚需统一的语义。它们先交给 Evidence；Analysis 只接收获准投影。

| 内容 | 当前已有 | 需要对齐的规则与责任 |
| --- | --- | --- |
| 请求与权限身份 | request/trace/actor/release、Grant hash、node scope hash、content hash | 每次转换保持闭包；错误或恢复不能换身份/扩大范围 |
| 目标与步骤 | goal/requirement/node/capability/tool 身份 | 区分“提供上下文的上游步骤”和“用户要求回答的目标”，避免目录步骤被当成最终回答 |
| 工具状态 | ok/empty/failed/timeout/cancelled/blocked/denied | ok 只表示调用成功；Evidence 准入、Analysis 核验及任务完成分别判断 |
| 类型化载荷 | document excerpts、document catalog、business records 等 | 按 payload_kind 使用已注册 normalizer；不把不同 DTO 先拼成大段文本 |
| 来源与时间 | source_versions、执行时间、部分 freshness/业务日期证明 | 执行时间不是订单日期或资料事实日期；保留来源 Release/revision 和业务时间角色 |
| 数据范围完整性 | 原授权和过滤绑定已有；通用结果层没有统一的查询全集完整性声明 | Execution 说明实际应用的受管参数、返回数量及截断/分页事实；Evidence 判断足够回答什么；Analysis 不把 TopK 命中说成全部订单或完整统计 |
| 请求字段与维度 | 原 Goal/Directive、业务载荷 columns/missing_fields；各路径消费程度不同 | Query Routing 提供已确认要求；Execution 实际消费并返回，Evidence 保留缺项，Analysis 核对回答覆盖，不能再靠猜 Query 扩大任务 |
| 错误与限制 | error_code、limitation_codes、typed status | 固定安全原因码进入后续层；权限失败不作为可修复的普通内容缺失 |

接口接收方复用当前 `AnalysisInput` / `GoalAnalysisRequest`，先统一语义和适配测试，
不强行将所有版本或业务对象合并成一个庞大的 DTO。若确需修改两个层的合同，按既有 ADR/owner review 边界推进。

## 上游对标：哪些机制值得借鉴

以下依据本次成功读取的公开维护文档，不宣称完整逆向了同一个固定 commit。

| 项目 | 核对到的机制 | 本项目的取舍 |
| --- | --- | --- |
| DSH | 工具 canonical value 有输出 schema；模型内容和展示投影分离；loop 将工具结果接入后续模型请求 | 保留类型化结果与模型输入投影的分离，学习输入输出和结果关联；接入 Evidence 后再供分析，不把普通工具文本当已验证结论 |
| OpenClaw | 会话循环组织上下文、模型、工具、流式事件和终态；重试/压缩有对应生命周期处理 | 保留分析所需上下文和状态，但不把助手流式文本当可交付证明；取消/超时、工具完成、分析通过和交付完成分别记录 |
| LangChain / LangGraph | provider 原生结构化输出或工具策略、schema 错误反馈，以及 generator/evaluator 工作流 | 现有候选/核验已能复用；补有限修正和策略调度，不引入第二套编排。schema 合法不等于事实或任务完整 |
| Microsoft Foundry | 将 task completion、groundedness、intent resolution、tool output utilization 分开评估 | 分别衡量“答得有依据”“答全了”“正确使用执行结果”，不能以工具成功率或 JSON 合法率代替回答质量 |

一手资料：

- [DSH tools subsystem](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/subsystems/tools.md)
- [DSH agent-loop package](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/core/agent-loop/README.md)
- [OpenClaw agent loop](https://docs.openclaw.ai/concepts/agent-loop)
- [LangChain structured output](https://docs.langchain.com/oss/python/langchain/structured-output)
- [LangGraph workflows / evaluator-optimizer](https://docs.langchain.com/oss/python/langgraph/workflows-agents#evaluator-optimizer)
- [Microsoft Foundry agent evaluators](https://learn.microsoft.com/en-us/azure/foundry/concepts/evaluation-evaluators/agent-evaluators)

这些框架的通用循环文档不能证明其具备本项目全部逐结论证据、业务字段权限及数值核验。
下列优先级和移植方式是结合本项目源码作出的设计判断，不是上游保证。

## 优先级与验收

| 批次 | 优化项 | 代码依据 / 当前限制 | 可观察的完成标准 |
| --- | --- | --- | --- |
| A0 / P0 | 执行结果与分析入口对齐，覆盖依赖和部分成功 | Execution 新目录依赖已存在；Analysis v2/v3 仍限制依赖条目。不能只删除限制 | 合法目录→检索→证据→分析→交付通过；上游失败阻止依赖，独立成功目标交付，目录本身不冒充业务答案 |
| A1 / P0 | 回答完整性与任务完成判定 | `_analyze_goal_entry` 有 verified claims 即可形成 verified outcome；已有主体覆盖与记录字段严格检查，通用字段/维度覆盖还需补齐 | 每个请求维度有 supported/missing/conflicted 等明确状态；仅答中一个维度不能宣称完整完成，缺项也不抹掉独立可信内容 |
| A2 / P1 | 按分析任务复用策略 | 当前 GoalAnalysisEntry 主要接受知识问答/文件订单的 grounded_answer；数值分析和比较结构在其它模块已有 | 问答、记录、比较、汇总分别进入已支持策略；数值来自已审核计算，单位/时间/分母可比，缺业务映射则明确不支持 |
| A3 / P1 | 同一证据内的有限候选修正 | 知识模型有 JSON 解析投影，但该策略没有一轮显式 schema 修正；事实核验失败也不返回可执行修正集合 | 仅格式或可定位的表达问题最多修正一次，共享原预算、范围和证据；持续失败停止；不能通过修改数字或移除限制迎合核验 |
| A4 / P1 | 缺证据的类型化反馈 | 仓库已有 Evidence sufficiency/delta 协议；不代表 Goal 主链都已接通 | 仅表达缺少哪项证据，经 Evidence/协调器交 Execution；权限、缺条件、不可用来源不盲重试；同 fingerprint 无增益停止 |
| A5 / P1 | 上下文、预算与取消一致性 | 已有输入 token 限制、每 Goal 分片及 provider timeout；按目标均分，超长输入直接停止；生成和核验复用同一 completion | Evidence 层保留完整原证据；模型侧在预算内选择必要内容，生成/修正/核验共享总期限；小目标不因复杂目标预算不足全部失败；不另读历史 |
| A6 / P1 | 分析质量回归与决策诊断 | 当前已有 reason codes 和回归，但通过代码测试不代表真实模型任务完成率 | 分开统计依据、完整性、错误拒绝、冲突保留、数值准确、执行结果利用及延迟；日志仅记录 IDs/安全原因，敏感正文沿原受限回放 |

执行顺序以上方复核后的清单为准；A5 预算/取消是 A3 的前提，A6 随批验收。评估反馈并非无条件批准多模型：
当前生成与核验共用 completion，两次调用仍可能相关失误；优先保持确定性数值/引用核验和独立质量评估，
高风险问题有证据表明需要时再配置不同核验器，不默认增加所有请求成本。

“介绍公司”可用精简可信事实；“产品优势”应区分资料明确声称的优势与对竞争对手的比较结论。
没有竞争基准不能升级为行业领先。分析层负责这些事实/解释边界，语气、段落、气泡和卡片布局归 Delivery。

## 当前验证与协作边界

本轮运行 `test_knowledge_semantic_analysis.py`、`test_goal_partial_delivery_v3.py`、
`test_analysis_handoff_service_v2.py`、`test_structural_analysis_strategy_v1.py` 的现有隔离测试。
初次临时目录父路径缺失造成环境错误，后用独立目录完整复跑；最终结果见
`logs/analysis-layer-review-20261017/verified.xml`。测试不是新建议的验收，也不等于线上进程已加载。
该次最终结果为 52 通过、0 失败、0 错误、0 跳过；所审查的三个分析核心文件在收尾时仍无工作区修改。

执行窗口需优先提供结果载荷/状态/完整性定义及依赖样例；本窗口负责分析边界建议，未代为修改执行代码。
负责人已确认的目标是企业内部稳定使用、保持五层架构；其对分析事实核验与任务完整性区别的独立判断尚未确认。
下一步用“同一目标三个维度只支持两个”和“上游失败、独立目标成功”两例核对终态与最终回答。
