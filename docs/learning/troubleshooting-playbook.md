# 排错与交付执行手册

## 2026-12-16｜删除完成但活动发布仍含已删除原件

- 现象：制度库已授权，却在排序前被整库排除；旧可读目录仍显示可用。
- 根因：删除作业生成候选，活动发布未切换，旧清单含已删除原件；相同文档数量不能证明成员相同。资格拒绝符合设计，目录投影与其不一致。
- 修复：目录与路由共用 `includes_deleted_documents`；正式恢复须核对候选差异并完整构建、验证、激活，不降低检索阈值或读失败构建的部分向量。
- 验证：根因报告及 `si/53b6ce/r.xml` 等隔离回归；只证明资格/目录边界修复。制度库后续Embedding超时，活动发布未恢复，OCR已暂停。
- 下次检查：授权→活动Release成员/删除状态→目录与资格一致性→画像→检索；关联 `docs/reports/supervisor-baseline/2026-12-16-knowledge-root-causes.md`。
- 12/17合同续修：全库查询过滤失效成员，最后无成员才排除整库；本地检索12/13份和fa去重414通过，只证明新隔离边界，不表示新候选已发布或真实账号全链成功。见 `2026-12-17-file-archive-isolation.md`。

## 2026-12-16｜文件主名与行标识误入数值缺证校验

- 现象：两个已有来源的型号行被拒，重提后标题不同导致拆表；公司简介同证据出现不同结构。
- 根因：已绑定文件名、同组行标识与指标数值未正确区分；自由草稿再次选择结构放大差异。
- 修复：在原分析链保留逐行来源，对满足唯一绑定、字段完整的单主体事实确定性提取；Delivery复用同一行分组。歧义/缺项保留语义路径，不按列名强合并，不补原件没有的单位。
- 验证：`numbers/e92012/r.xml`154项、`numbers/fcb464/r.xml`103项分别通过且重叠不相加；原题与稳定性报告保留失败/分进程边界，非全部知识问答验收。
- 下次检查：原文件身份→原始行/字段→核验输入数字→流式与最终表格/引用；关联 `docs/reports/supervisor-baseline/2026-12-16-knowledge-stability.md`。

## 2026-12-17｜图节点取消被包装成普通失败

- 现象：图节点主动取消后进入普通异常处理，已有成功操作可能被尝试交付。
- 根因：固定LangGraph 1.2.20将 `asyncio.CancelledError` 包为 `NodeCancelledError`，原分支未识别直接原因。
- 修复：只对图调用返回的该包装且直接原因为取消恢复取消信号；普通超时/不可用结果不改，不能交付取消后的残留成功结果。
- 验证：调度报告记录原70765dd0失败及162236de复现，5ecb5291/a61b1dd0/13aea209隔离5/15/107项通过；最终版本未单次跑完571项，也非真实模型验收。
- 下次检查：原取消信号→框架异常链→保留结果分支；关联 `docs/reports/supervisor-baseline/2026-12-17-supervisor-dispatch-latency.md`。

## 2026-12-17｜语序与候选删词改变核算范围

- 现象：句首基期误作本期；错误候选可把未知筛选当客套话移除，得到整表核算目标。
- 根因：按日期出现顺序判断角色，以及仅检查少量业务黑名单，无法证明移除引文不影响范围。
- 修复：共享候选提示和纯解析，逐字定位本期/基期并独立校验方向；引文唯一、完整、无交叠且可证明无业务含义才移除。保留未处理原文，无法确认退出专项，不默算整表。
- 验证：原399项12失败与后1002隔离通过保留；替身候选216/216不证明真实提取率，无候选迁移题仍3/16，不把陌生表达缺口写成已解决。
- 下次检查：原问→原候选→独立槽位→剩余约束→公式及引用；关联 `2026-12-17-semantic-operand-binding.md` 和 `2026-12-17-routing-rule-audit.md`。

## 修复与交付执行规则

2026-10-27 整理，依据 [AGENTS 执行规则](../../AGENTS.md)及[十五天复盘](../reports/2026-10-26-fifteen-day-engineering-retrospective.md)。本节是默认读取的当前执行区；历史案例和[工程记忆主题索引](engineering-memory.md#主题索引)按任务查阅，已读且仍适用的材料无需重复读取。咨询、只读盘点和限定结项不自动转成开发；无需新增计划、台账或填写模板。

### 1. 先固定用户要拿到的结果

开始时由执行者从用户目标提炼验收锚点：实际入口、关键操作、应得到的内容或行为及边界。普通任务一句话，复杂任务通常两三项，复用任务记录，不让用户填写表格。标准依据用户意图、批准口径和独立来源，不能从当前实现输出反推；“正常”“非空”“verified”“文件存在”都不足以单独定义成功。例如上传分析应核对结论与原文件、覆盖所要求的章节，不能收尾时改成只看标题。旧测试预期确有错误可凭依据纠正并保留记录；冻结评测仍按原批准变更程序，不为迎合实现改答案。无关架构升级和功能扩建不自动加入。

按任务需要查相关历史条目、有效报告、实际入口及当前改动。不要把已有能力列为从零开发，也不要把批准限制当故障或用正确拒绝掩盖本应可用的路径。

### 2. 根因必须落在一次真实流程的首次偏离上

运行行为问题先保留可用的 request/run、时间、角色、入口、相关版本、预期与实际；身份缺失先查已有记录，不先让用户重传。源码、发布配置、实际加载分别核对，不用 HEAD 或健康 200 替代加载证明。文档、文案等低影响任务按第5节做直接内容检查，不强找运行请求或新增服务验收。

按相关路径对照输入输出：用户原话/文件 → 上下文与路由 → 执行/解析 → Evidence → Analysis 候选及核验 → Delivery → 实时界面/历史恢复/产物。只追本问题涉及的接缝，不开展全仓逐函数审计。明确哪一处首次偏离、下游为何表现为当前症状；“超时”“拒绝”“空白”“记录不完整”只是观察，未必是根因。

记录当前假设、支持证据及能推翻它的检查。优先用纯解析、已有保存响应、依赖替身或受控回放复现；随机模型请求不作为默认诊断方法。原始候选未获准保存或已经缺失时明确留空，不从 AssertionError 或最终错误码编造模型输出。

### 3. 改共享原因，检查实际调用方

每次排查缺陷，先定位本项目首次偏离预期的环节，再对照 [DSH](https://github.com/deepseek-ai/deepseek-harness) 和 [RAGFlow](https://github.com/infiniflow/ragflow) 如何处理同类输入、约束、失败与恢复。优先读对应版本的调用方、关键实现和测试，结合相关用户反馈核对已知局限。已有溯源仍适用时可复用。两者没有对应路径、源码不可得或证据不足时，再到 GitHub 找处理同类问题的开源项目。检索使用抽象问题，保留企业原文、数据和凭据在授权范围内。

在现有修复说明中简记来源版本和入口、可复用机制、与本项目的差异及验证办法。区分上游已实现、用户报告和本地已验证。优先复用本项目已有能力，保留五层职责、权限、证据与预算边界。没有合适参照时说明缺口和本地依据。用原例防复发，用未参与修改的新表达、新数据及相邻反例检查泛化。看过并据此改动的题转作回归，单个解析器的命中率与用户最终拿到的结果分开报告。

共同机制修改前搜索实际调用方，明确受影响入口、合同/类型、夹具、配置、加载与回退。一个可信复现或足以定位的请求链证据即可支持修复，不必等多个路径失败。有条件时先建立修前失败的有意义回归；间歇性缺陷保留实际证据和验证局限，不把构造候选称为原失败。验证深度按第5节决定。

同类边界按影响选择：路由的否定与连续修改、会话的切换与迟到结果、文件的格式与权限、模型的共同请求构造等，不机械全测。禁止针对问句、文件名或任务ID硬编码；有合同与证据依据的业务、版本或协议分支仍可使用。

实现取舍遵循 [AGENTS 的复杂度与必要防护规则](../../AGENTS.md#控制实现复杂度保留必要防护)：复用已验证且未变化的条件，保留信任边界及权限、版本、状态变化处的检查；普通取舍不新增审批。

诊断增强与产品修复分别判断：准确解释失败有价值，但不等于原功能恢复。对事实、推断、建议采用既有合同的不同验证语义；不能因空章节就绕过 Evidence，也不能把所有建议当已发生事实后全部删除。

### 4. 复发时先推翻旧假设的可能性

用户反馈“仍然不行”时，先回读上次修复范围、成功证据、实际版本和原验收遗漏，再关联新请求。明确属于：旧修复未加载、同根因漏掉调用方、同一流程的新断点、后续改动回归、环境/许可变化，或尚不确定。不能凭相同提示推定同根因，也不能默认旧补丁正确而继续叠补丁。

同一用户流程已有反复返工时，暂停无证据的下一次补丁和模型重试，补齐这条流程的输入输出对照；不要求因此重审全仓或重做五层架构。已授权且不依赖阻塞项的工作继续。修复后保留原失败及首次复验失败，不挑选最好的一次当稳定性证明。

### 5. 验收必须覆盖用户结果及内容正确性

按风险决定深度，不新增审批等级：

- **低影响、可逆修改**（文案、样式、文档）：相关内容或视觉核对，构建/定向检查按需；不机械增加测试、模型调用或全仓回归。
- **行为或共同机制修改**：原失败、实际受影响调用方和代表性用户流程。
- **权限、数据迁移、发布等高影响修改**：遵守适用的隔离、兼容、回退及既有发布要求。

以下是用户流程验收的检查线索，按本轮锚点和授权裁剪，不要求局部文案修改跑完整产品。日常检查与合并/发布门禁分开；无关失败记录关联及影响，不自动扩大为全面整改。

| 本次工作 | 必须观察的结果（按授权范围执行） | 不能替代它的证据 |
| --- | --- | --- |
| 聊天/路由 | 原入口原问题、必要澄清与恢复、实际工具调用或禁止调用、最终回答；同类表达不丢条件 | 单个解析函数返回值、HTTP 200、scheduled/proceed |
| 附件分析 | 上传及就绪、实际发送引用、用户要求的内容与原文件核对；刷新/切换后的状态一致 | 有文字、非空标题、verified 标记、另一份文件通过 |
| 表格/办公 | 正确操作类型、字段/选区/键、冲突处理、产物实际字节与内容、预览/下载/历史；按本轮任务裁剪 | run succeeded、文件存在、扩展名正确、另一 run 的预览 |
| 模型接入 | 批准地址→账号目录→草稿→探针→发布→用途/员工入口；用户只授权其中一段时清楚限定结论 | 目录列出模型、固定 OK 探针推导复杂生成成功 |
| 启动/加载 | 用户实际启动入口能连接正确服务，核对进程归属、复用还是重载、相关源码/配置及行为证据 | 端口存在、readyz 成功、“点击重启”字样 |
| UI/SSE/诊断 | 真实页面的加载、变化中及终态、整条消息/滚动容器、刷新恢复；状态与原请求一致 | 单个组件快照、正文高度稳定、多个 SSE 事件、改好提示语 |

内容检查优先做可确定断言：合并前后行数/键值/来源、金额与单位、引用位置、文件列和公式、计划与已完成时态、已知缺失项。结论和建议还要对照原文检查重要性、推导依据及语气，不由同一个生成模型给自己打分作为唯一证明。模型输出具有随机性，不能承诺零缺陷；也不能把温度 0 当确定性。

核心成功流程需有连贯说明同一任务从入口到结果的证据；权限拒绝、异常输入和其它变体可用独立用例验证，不挤进同一个 run。证据可复用，注明版本、角色、输入、能力范围及仍适用的理由；不混用不同运行冒充一次完整成功。步骤成功、文件存在、测试通过、服务健康或子任务完成均不足以单独证明用户结果。

管理员成功不代表员工成功，独立环境成功不代表共享生效。优先验证受影响集合，复用仍有效的结果；冻结评测和既有发布门禁不因精简而降低。

### 6. 并行、授权和验证设施由执行者负责管理

- 共享工作树先记录相关文件的基线和本轮增量，编辑前再核对并发变化；优先按模块/文件划清责任，冲突时顺序整合。获准使用子 agent 时，主 agent 负责接缝和最终验收，不能把分工报告相加当整链成功。无需为了每次修复新建工作区或大型平台。
- 验收开始和结束核对相关源码/配置/运行身份；发生漂移只重验受影响结果，无法归属则标明。临时服务使用独立缓存、数据库、端口及目录，避免污染用户正在使用的 Vite/服务。
- 复用有效的会话授权，明确材料、接收方、用途、次数/预算及是否保存诊断。已有授权足够时不重复询问；次数用完、换接收方或扩大范围不能擅自继续。审批拒绝要指出具体动作和原因，同时完成不受影响的本地调查。权限不足不能解释已授权工作未做完。
- 按**诊断实验或验收批次**记录目的：新增诊断说明要区分的原因、观察量和停止条件；验收批次说明预期结果。正常Agent内部调用沿用既有预算和追踪，不逐调用重新申请或写解释。无新诊断依据不反复重试，不自动加预算。测试替身接实际传输边界，不放开真实网络来“修测试”。
- 不把用户当循环测试工具：能自主完成的日志定位、隔离验证、浏览器检查自行完成。必须由用户操作时给一次明确步骤和原因，不不断让其重传、刷新、重启来代替调查。

### 7. 收尾用证据判断，不能靠措辞收口

复用既有任务记录，按实际适用范围保留以下证据；不适用的项目无需制造流程，必要但未完成的部分说明“未验证/待加载/待批准”及原因。无需每次向用户输出七大段，也不强制新建报告：

1. 原始问题与约定完成标准。
2. 首次偏离及根因证据；哪些仍是假设。
3. 本轮实际补丁、调用方影响与回退方式。
4. 定向回归和失败保留位置，独立用例与重复请求分别统计。
5. 核心任务从入口到结果的连贯证据、内容核对；独立边界用例和复用证据的适用范围。
6. 源码完成、配置发布、服务加载、用户验收分别是什么状态及版本。
7. 剩余限制和明确未做事项。按用户本次要求或已确认的长期学习偏好提供简短讲解；学习互动不属于工程完成或发布门禁，不强制评价负责人能力，也不阻塞紧急诊断及授权内止损。

**仅当约定的用户结果在约定环境中有证据时，才能无保留地说“该问题已解决”。** 否则直接说“本地修复完成，用户验收未完成”等准确状态，不能用长篇测试数字盖过未完成结果。不要拼接不同 request/run、源码版本或账号的证据冒充一次全流程通过；历史回答不自动补写，也不把未测/阻塞当失败或通过。

负责人接受限定范围结项后按约定结束，例如“现有合同内修复与独立验收完成；共享服务部署待安排”，不自动追加下一轮“有限收口”。与原目标相关的新证据可重新打开对应问题：真实回归或间歇性失败、验收版本错误、标准答案/范围/完成判断错误、承诺交付遗漏。稳定复现不是唯一条件，无关优化也不是重开理由。最终回复只需说明结果、关键证据和确有剩余事项；五层合同、权限、外发、共享重启、发布和冻结评测边界不变。

## 2026-11-05｜协议恢复的单调用时限与上游总截止
- 11月6日补核第55轮真实计时：C01首调32.531秒、修复43.375秒，各获60秒且均返回。合计超过60秒证明单调用时限未再误作共享上限；修复回包仍无效，不证明内容恢复。见 integrated52-fact-recovery.md 第55节。
- 现象：首调43秒后，一次格式修复仅剩约17秒；恢复执行不等于内容恢复成功。
- 已证原因：发布单次60秒被再次当作首调与修复总预算；部分调用/修复未携带完整DTO schema，真实回包出现枚举/结构错误。
- 修复：原verifier统一从响应DTO发送schema；分别执行单调用时限、上游总截止，保留最多一次协议修复和legacy显式总预算；最终预算失败不被首个格式错误遮盖。
- 验证：seams54-integrated-local 122、isolated-candidate 99、gap-isolated 20项均0失败；集合重叠。本轮只读XML；真实GLM本批无超时，不能声称真实超时改善已测。
- 下次检查：实际请求schema→首次返回→剩余上游时间→修复载荷→最终错误；70秒上游、43秒首调时修复仍最多27秒。取消/权限/真实服务超时不新增重试。
- 关联：`docs/reports/agent-comprehensive-20261102/integrated52-fact-recovery.md`第54节。语义误判仍在，不用协议修复或探针成功证明准确性。

## 2026-11-09｜修订后终态被旧轮次limited污染
- 现象：修前最终视图ready，任务进度仍limited。
- 根因：delegate_limited跨核验轮次累计，首轮部分结果污染修订后终态。
- 修复：每次实际核验重置本轮标记，仍结合最终视图与独立子任务状态；未修订/修订失败不提升完成，不改历史。
- 验证：有效修前8项中2项失败，progress-green.xml 62项通过；本次回读。最新真实partial属于内容缺项，不能用本修复改成completed。
- 下次检查：同run的轮次标记→最终视图→子任务状态→进度事件，不拼不同版本。
- 关联：`docs/reports/step-modeling-20261109/report.md`；`application/orchestration/bounded_chat_agent.py`。

## 2026-11-09｜验收账本在确定未发送时误扣预占
- 现象：一次请求被传输前授权回调拒绝，账本仍保守扣424386估算token，随后5次本地预算拒绝。
- 根因：验收脚本在进入客户端时过早标记可能已发送；网络审计证明拒绝发生在请求写出前。
- 修复：只在证据明确原授权回调未通过时释放预占和调用槽；发送状态未知的超时仍保守记录，授权和截止不放宽。
- 验证：报告记10项本地账本回归通过，包括两次授权检查及发出后usage未知；最后脚本修复尚未真实复验，不改历史账本。
- 下次检查：实际wire→授权审计时间→传输启动边界→usage/估算/预占，再判断硬余额或临时预占；不得把未外发当供应商限额。
- 关联：`docs/reports/step-modeling-20261109/report.md`“授权后的真实预算对照”；真实完整业务仍未通过。

## 2026-11-10｜混合目标的技术失败与文件副作用约束
- 现象：G02仅聊天仍写Excel；C02查询异常导致独立附件也未交付。
- 根因：文件禁止判断漏聊天排他语义；直达查询技术异常未转工具回执，循环提前退出。
- 修复：复用同一file_generation_forbidden到参数和导出；仅技术故障转failed回执，Delivery重建未解决失败，独立目标继续且整体limited。权限/版本/预算/取消不降级。
- 验证：原场景11项、交付循环50项、共享接缝195项XML全通过；8源文件哈希匹配。受控模型，不代表真实业务通过。
- 下次检查：原话约束→真实工具参数→副作用→失败回执→独立结果→终态与限制；技术失败不能写成零记录。
- 关联：`docs/reports/2026-11-10-three-batch-functional-acceptance/2026-11-10-functional-defect-repairs.md`及repair-evidence.json。

## 2026-11-10｜普通附件公式与多轮条件投影丢失
- 现象：O06无缓存公式消失；M02追加分组丢原条件；R03无对象动作未澄清。
- 根因：仅data_only读取遗漏表达式；编辑折叠未覆盖追加/只按替换；孤立代词规则未覆盖无历史动作句。
- 修复：聊天XLSX显式保留公式/缓存/文本且不执行；默认知识库解析不改；编辑沿原用户任务折叠，含糊约束或无对象请求进入原澄清。
- 验证：解析上下文92项及原场景11项XML通过；含零缓存、默认矩阵、上传下载hash和连续更正。真实模型变体未验。
- 下次检查：原件单元格类型/缓存→解析投影；用户历史→追加与替换→时间指标及副作用限制，不用助手答案补业务条件。
- 关联：同目录修复报告；`domain/ingestion/parsers/xlsx_parser.py`、`domain/context/resolver.py`、`domain/context/agent.py`。

## 2026-11-11｜非附件摘要与要点重复同一事实
- 现象：同一已核验事实在摘要及要点再次展示。
- 根因：两个呈现区域重复选择同一Claim ID。
- 修复：要点排除摘要实际已展示的ID，保留摘要上限之外结论；多条摘要用空行分段，不改变事实/引用。附件专用分支保持独立。
- 验证：收口报告记6条按4+2各一次，最终Delivery/语义组XML153项通过；当前planner已有后续hash漂移，不追认当前候选全部通过。
- 下次检查：同一verified analysis→摘要实际截取ID→要点剩余ID→引用与正文，而非按相似文字删事实。
- 关联：`docs/reports/2026-11-11-final-output-closeout.md`、`application/delivery/delivery_planner_v1.py`。

## 2026-11-12｜资料交接后误重放原知识计划
- 现象：新增主Agent资料交接中，禁止额外查询后原知识检索执行两次。
- 根因：受阻操作被误记为业务不可用，触发composite分支，已保存知识材料未传入续接。
- 修复：保持replay_blocked语义，知识续接参数独立于composite分支装配；原计划/结果复用，候选仍经原核验。
- 验证：知识交接报告保留core-01/handoff-02失败；本次回读最终相关28项、入口107项均通过，报告去重498通过。没有真实模型/共享服务验证。
- 下次检查：禁止原因→分支选择→原材料及计划身份→续接检索计数→已生成文件与引用，不靠隐藏第二执行补结果。
- 关联：`docs/reports/2026-11-12-main-agent-knowledge-materials.md`；`application/orchestration/knowledge_agent_exchange.py`与`conversation/chat_service.py`。

## 2026-11-12｜结构分块合规但最终向量输入超本地预算
- 现象：表格加标题/表头后，2条最终记录超本轮本地字节预算；不能推定供应商原本必然拒绝。
- 根因：原字符尾部保护未绑定当前模型，结构后的上下文未完整计入，标题预先截短另有信息损失风险。
- 修复：冻结模型作用域→最终序列化文本预算→完整单元格/句子拆分→同内容持久化→发送前整批检查；超长上下文本身明确拒绝。
- 验证：同9原件超本地预算2→0、384事实不变；回读129/20项通过，6获准云端样本均接受。字节不是token，真实极限与完整新索引未验。
- 下次检查：实际送出文本而非单独正文长度；标题、表头、单位、0/否定、Unicode、来源与短尾段均核对。
- 关联：`docs/reports/2026-11-12-chunking-embedding-budget.md`；`domain/tokens/embedding_budget.py`。OCR列错位尚未修好，不用预算合规掩盖结构错误。

## 2026-11-13｜合法 SSE 注释心跳被当作非法业务帧
- 现象：HTTP 已收到 done，客户端仅交付 start 后报 sse_contract_invalid。
- 根因：共享 parser 未区分合法注释/无数据块与必须校验的业务事件。
- 修复：在共享 SseParser 跳过非业务块，streamChat/postChat 共用；业务事件 schema、引用、终态完整性继续校验。
- 验证：同 fixture 修前失败；回读202项通过，隔离HTTP静默15.209秒后心跳→done、目标Electron parser通过；目标服务端慢流待验。
- 下次检查：原始网络字节→块边界→注释/data→业务事件→客户端终态，不能只看HTTP200或扩大超时。
- 关联：`apps/web/src/utils/sseParser.ts`；`docs/reports/architecture-audit-2026-11-12/2026-11-13-acceptance-architecture-evidence-v2.md`。

## 历史案例

以下保留当时的失败、修复和验证结论，不是当前配置、授权或完成状态；按条目适用说明及关联合同/证据使用，不要求通读。旧学习建议可选，不作为日常收尾要求。

## 2026-07-03 Gate placeholder tests cannot be fixed by removing skip only

- Observation: some skipped phase-gate tests contained only `raise AssertionError("spec placeholder ...")`; removing skip alone makes them fail immediately.
- Root cause: gate files mix contract pins and acceptance specs. A pure placeholder body is not an executable assertion.
- Fix: apply the 2026-07-02 ruling: replace pure placeholder bodies with real flows implementing the docstring; for contract pins with executable assertions, only remove skip and do not edit assertions.
- Verification: P1-P4, P7, and P8 gates reached zero fail; the ruling is recorded in `docs/reports/BLOCKERS.md`.
- Next check first: classify each skipped test as "pure placeholder body" or "executable contract pin" before editing.
- Related: `docs/reports/BLOCKERS.md` / `apps/api/app/tests/test_gate_p*.py`

## 2026-07-03 Windows console CJK JSON body can break curl parsing

- Observation: `curl -d '...'` with Chinese JSON body returned a body parsing error, while ASCII payloads on the same endpoint worked.
- Root cause: Git-Bash/Windows console argument encoding, not FastAPI business logic.
- Fix: write the JSON body to a file and send it with `curl --data-binary @file.json`.
- Verification: P1 manual validation completed CJK payload requests using this method.
- Next check first: when only Chinese request bodies fail on Windows, retry with `--data-binary @file.json` before debugging backend parsing.
- Related: `docs/reports/p1_report.md`

## 2026-07-06 Tests inherited root .env and touched the real SQLite demo DB

- Observation: document API tests unexpectedly returned duplicate KB conflicts and used `SqliteKnowledgeRegistry` during a test run.
- Root cause: `conftest.py` pinned `APP_ENV=test` and FF flags, but did not override `PERSISTENCE_BACKEND` / `DATABASE_URL`, so root `.env` could still route tests to `data/app.db`.
- Fix: in `apps/api/app/tests/conftest.py`, force `PERSISTENCE_BACKEND=memory` and `DATABASE_URL=sqlite:///:memory:` for every test.
- Verification: D0-D3 focused tests reached `28 passed`; backend full suite reached `250 passed, 8 skipped`.
- Next check first: when test state leaks across cases or KB creation is unexpectedly duplicate, inspect persistence backend and database URL before changing application code.
- Related: `apps/api/app/tests/conftest.py` / `apps/api/app/tests/test_documents_api.py`

## 2026-07-07 Database exception bypasses audit recording

- Phenomenon: Full-system smoke test on a fresh DB ran 70 PASS / 2 FAIL; one failure was a real defect: when a database query hit a real connection failure (not a handled business error), the system returned a refusal but wrote no audit row. No trace, latency 16ms, then the query disappeared.
- Root cause: Real Oracle/MySQL executors let raw driver exceptions escape. `db_service.execute()` only caught `SqlExecutionError`, so a live driver.connect() failure bypassed `_record_audit()` entirely. InMemory executor never raised driver exceptions, so this latent defect was invisible in unit tests.
- Fix: Two layers—executors wrap any driver exception into `SqlExecutionError` (oracle_execution_failed / mysql_execution_failed); db_service adds a final audit-boundary except block that logs the stack, writes outcome=error reason=executor_failure, and returns standard refusal text.
- Verification: Same order query after fix writes audit row (outcome=error, reason=oracle_execution_failed, slot_keys=[order_no], release_id stamped) and returns real refusal text. Smoke verify-restart: 7/7 PASS.
- Next check first: If a query returns a refusal but audit.jsonl has no row for it, check if executors are catching all driver exceptions (Oracle socket timeout? MySQL auth failure?). If audit is empty for a failed query, the problem is audit-boundary bypass, not business logic.
- Related: `apps/api/app/application/db_service.py` / `apps/api/app/infrastructure/db/oracle_executor.py` / `apps/api/app/infrastructure/db/mysql_executor.py` / `apps/api/app/tests/test_db_and_routing.py`

## 2026-07-07 Offline experiment behavioral tracks pollute live audit logs

- Phenomenon: Full-system smoke test showed 36 of 37 audit rows in the live audit.jsonl belonged to experiment runs (offline behavioral tracking). The live system had no pollution gate; experiments and production audits shared the same outbox and logger.
- Root cause: `ExperimentService.run_offline()` swapped the sink to `NullSink` AFTER `Container.__init__()` had already handed the real sink and outbox to `DbService`. The container initialization happened before "offline mode" was known, so the real sink was already in flight in DbService.
- Fix: New `_offline_container()` method rebuilds the entire service layer with `NullSink` and `outbox=None`, so every offline audit path (db_service.execute → audit record → outbox) is a dead end. The real sink is never handed to offline db_service.
- Verification: Full experiment run leaves audit.jsonl byte-identical (38 -> 38 lines). Smoke verify-restart: 7/7 PASS. No pollution.
- Next check first: If live audit.jsonl contains rows you did not expect, grep for `experiment` in the code path. Check if the audit sink was set *after* the service was initialized. Audit isolation must be structural (rebuild the container), not syntactic (swap a flag).
- Related: `apps/api/app/application/experiment_service.py` / `apps/api/app/tests/test_retrieval_experiments.py`

## 2026-07-08 Multi-turn follow-up loses topic — evidence found but answer is empty or off-topic

> 适用性（2026-10-27 整理）：下文为7月旧链路经验，不再作为“拼接历史总有益”或由 chat_service 绕过五层直接答复的实现规则。当前边界见 [QueryEnvelope](../api/query_envelope_v1.md)与[五层ADR](../decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md)；上下文后续修复见[语义任务上下文](../reports/2026-10-15-semantic-task-context-integration.md)。原失败与验证保留。

- Phenomenon: A terse follow-up ("分别有哪些型号") after a substantive turn returned an empty/wrong answer with citations still attached. A first fix (topic inheritance in `resolve_context`) was applied and verified with unit tests, but the user reported it was still broken on the next similar question ("分别有哪些牌号").
- Root cause: three independent bottlenecks in the same pipeline, not one — (1) `resolve_context` only inherited topic for four narrow regex patterns; a subject-less follow-up fell through to `new_question` with no inheritance; (2) once topic inheritance was fixed, the retrieval evidence builder (`planner.py._evidence_from_fact`) assembled text from `company+product_model+specification` and silently dropped `row_text`, the only field carrying the "牌号" the user actually asked about; (3) the LLM intermittently generated empty text for table-heavy grounded prompts regardless of (1)/(2), a wrong-inputs symptom that superficially looked identical to a wrong-retrieval symptom.
- Fix: layered — deterministic subject-less-follow-up detector in the resolver (folds prior topic + company into the query); prefer `row_text` in evidence assembly; add a deterministic table-aggregation path in `chat_service.py` that answers "list model/grade" questions directly from full evidence instead of trusting the generator.
- Verification: new resolver unit tests (screenshot case + variants + a regression guard for self-contained questions); cross-checked evidence assembly and the aggregated answer against the real `data/app.db` table facts, output matched the source spreadsheet exactly.
- Next check first: when a multi-turn answer is empty/wrong but citations exist, don't assume it's one bug — check independently whether (a) `standalone_query` actually contains the prior topic, (b) the evidence text actually contains the field being asked about, and (c) the generator's raw output for that exact grounded prompt is non-empty. A "second fix that doesn't work" after a real first fix is often bottleneck #2 or #3, not a failed #1.
- Related: `apps/api/app/domain/context/resolver.py` / `apps/api/app/domain/retrieval/planner.py` / `apps/api/app/application/chat_service.py` / `apps/api/app/tests/test_context_resolver.py`

## 2026-07-09 GLM thinking mode silently eats max_tokens and truncates the answer

> 适用性（2026-10-27 整理）：仅为当时型号、协议和预算下的结果，不是所有GLM关闭thinking的通则，也不自动授权新A/B。后续 [GLM-5.3兼容报告](../reports/model-addition-20261026/REPORT.md)确认其需 enabled/low，旧型号保持原适配；读取已有证据优先，新实验按当前批次授权执行。探针通过不替代业务或发布验收。

- Phenomenon: grounded doc answers cut off mid-sentence ("介绍一下东华能源" stopped at ~150 chars) after a ~35s wait; retrieval was correct (route=doc, right docs cited), not refused, no error. User suspected top_k / retrieval.
- Root cause: `GLM_MODEL=glm-5.1` is a thinking model. It streams `reasoning_content` (thinking) that our SSE delta parser (`_extract_glm_delta_text`) ignores — but those reasoning tokens still count against `max_tokens`. On an open-ended answer, thinking consumed most of the 1500-token budget and the visible answer hit the cap mid-content. The 35s was the thinking time.
- Diagnosis method (do this, don't guess): fire a live A/B with the configured key+model, measuring reasoning_content chars vs content chars vs finish_reason. Prompt "用200字介绍北京", max_tokens=1500: thinking ON → 23.3s, reasoning=1605, content=200; `thinking:{type:disabled}` → 11.1s, reasoning=0, content=252. The tell in the query log: truncation length varied per request (151 vs 240 chars) ⇒ dynamic budget drain, not a fixed max_tokens cutoff (which truncates at a constant token count) and not a stream drop (that would raise).
- Fix: `GLMConfig.thinking_type` + `_apply_thinking(body, type)` sending `{"thinking":{"type":"disabled"}}`; set `thinking_type: disabled` + `max_tokens 1500→2048` on the glm config. NOT just raising max_tokens (that keeps the 35s think). Verified end-to-end: same query 35s/~150 chars truncated → 22s/1292 chars ending in 。
- Next check first: answer short/slow/mid-sentence with retrieval fine → check if the model is a reasoning/thinking model and whether reasoning_content is present; measure its token share before touching max_tokens or top_k. `thinking:disabled` is accepted by glm-5.1 and glm-4-flash. Requires backend restart.
- Related: `apps/api/app/infrastructure/llm/generator.py` (`_apply_thinking`, `_extract_glm_delta_text`) / `factory.py` / `config/application.local.yaml` / `app/tests/test_llm_streaming.py`

## 2026-07-09 Oracle thin-mode incompatibility masquerades as "未查到匹配记录"

- Phenomenon: every order query (route=db, slot extracted correctly) returned "未查到匹配记录" as if the order didn't exist. But the audit log showed `outcome=error, reason=oracle_execution_failed` for the same requests — never a zero-row success.
- Root cause (two layers): (1) the dev Oracle servers (diss2 / dheexp) are too old for python-oracledb *thin* mode — connect fails with `DPY-3010`; thick mode needs an Instant Client dir via `oracle_client_lib_dir`, which was unset. (2) `chat_service._db_answer_text` had no branch for executor-failure warning codes, so `oracle_execution_failed` fell through to the empty-rows text — a connection failure shown as "no data".
- Fix: `_has_execution_failure(warnings)` → honest "数据库查询失败（连接或执行错误）…" instead of the no-rows text; added `oracle_client_lib_dir: ${ORACLE_CLIENT_LIB_DIR}` to both DB slots (empty=thin, set=thick). Display half verified by test; thick-mode connect needs a user-side Instant Client download.
- Next check first: order query says "未查到匹配记录" → grep `logs/query_log/audit.jsonl` for that request's `reason`. `oracle_execution_failed`/`*_execution_failed` = the DB never executed (connection/driver), NOT an empty result; check thin-vs-thick and DPY error codes before suspecting the data.
- Related: `apps/api/app/application/chat_service.py` (`_db_answer_text`, `_has_execution_failure`) / `apps/api/app/infrastructure/db/oracle_executor.py` / `config/application.local.yaml`
## 2026-07-10｜Reranker 覆写 score 导致覆盖阈值语义漂移

- 现象：来源覆盖选择使用相对分数门槛时，接入 cross-encoder 后候选来源可能被异常放大或过滤，排序本身看似正常。
- 根因：reranker 把 `EvidenceItem.score` 从原始检索相似度覆写为 logit；CoverageSelector 又把同一字段当原始相关度做覆盖资格判断，一个字段承担了两个分数语义。
- 修复：新增并保留 `retrieval_score`；覆盖资格使用原始检索分数，最终排序继续使用 rerank 后的 `score`。
- 验证：Batch 3 的 retrieval coverage 专项与全量 API 回归通过，提交 `e2e1033`。
- 下次优先检查：接入新 reranker 后若来源覆盖变化，先核对分数字段是否被覆写，以及阈值比较使用的是哪一阶段的分数。
- 关联：`domain/retrieval/evidence.py` / `planner.py` / `selection.py` / `test_retrieval_coverage.py`
## 2026-07-14—远距离历史追问不能只依赖最近窗口

- 现象：用户询问“第一个问题是什么”“上一个问题问了什么”时，早期轮次滑出最近五轮窗口，回答为空、错误或被误路由到检索。
- 根因：元问题未被 resolver/rewriter/router 作为独立意图处理；普通对话窗口本身并不保存全量会话。
- 修复：由 `ConversationQueryAgent` 生成 `QueryPlan`，history recall 交给 `ConversationHistoryExecutor` 在全量 `request.history` 中按 first/previous/ordinal 定位，并显式跳过 router/retrieval。
- 验证：`test_history_recall_uses_full_history_and_skips_router_and_retrieval` 等回归通过；真实服务三类元问题返回原始历史文本、零检索命中和空 citations。
- 下次优先检查：多轮回答异常时，先区分是“历史记录定位”还是“需要事实检索”；前者不应送入 RAG。
- 关联：`apps/api/app/domain/context/history_executor.py` / `apps/api/app/domain/context/agent.py` / `apps/api/app/tests/test_history_executor.py`

## 2026-07-15｜登录路由空白：异步认证探测异常中断导航

- 现象：浏览器已进入 `/login`，主框架正常，但登录正文完全空白。
- 根因：异步路由守卫等待 `auth.initialize()`；`/api/auth/me` 网络异常被继续抛出，导航未完成，登录组件没有挂载。
- 修复：会话探测失败转为“未登录 + 可见连接错误”，初始化 Promise 正常完成；真实登录动作仍保留错误抛出。
- 验证：新增网络失败回归测试；前端全量测试、typecheck、ESLint 和 build 通过，后续截图显示登录表单已恢复。
- 下次优先检查：URL 正确但路由正文不渲染时，先检查异步 `beforeEach` Promise 是否 rejected，不要先猜 CSS。
- 关联：`apps/web/src/stores/auth.ts` / `apps/web/src/stores/auth.test.ts` / `apps/web/src/router/index.ts`

## 2026-07-15｜登录 HTTP 500：create_all 已建表但 Alembic 版本滞后

- 现象：正确/错误密码都返回 HTTP 500；`/api/auth/me` 的未登录 401 正常。
- 根因：真实 `app.db` 的 Alembic 版本停在 0001，但 ORM 已读取 0010 的用户字段；`create_all()` 建出了部分新表，却不会为已有 `users` 表补列，形成半升级结构。
- 修复：先用 SQLite backup API 备份并 `quick_check`，将 0003–0005 改为可跳过已有对象，再完整执行 Alembic 到 0010。
- 验证：用户/Workspace/报告/知识元数据字段齐全，数据库 `quick_check=ok`；不存在账号登录返回 401，管理员记录启用且失败次数未增加。
- 下次优先检查：ORM 登录或查询突然 500 且模型刚加字段时，先对比 `alembic_version`、`PRAGMA table_info` 和模型，不要用 `create_all()` 代替迁移。
- 关联：`apps/api/alembic/versions/20260714_0003_report_service.py` 至 `20260715_0010_user_profile_fields.py` / `data/backups/app_pre_alembic_0010_20260715_194447.db`

## 2026-07-16｜检索命中但模型声称未找到，且 Bad Case 漏收集

- 现象：知识库检索已返回相关文档和引用，回答却显示“未在知识库中找到”；管理端 Pending Bad Case 仍为空。
- 根因：grounded prompt 不能保证模型服从；旧候选规则只识别拒绝、零命中、截断等状态，没有 Evidence/Answer 矛盾原因码，错误答案和治理回流同时漏检。
- 修复：确定性识别“有 Evidence 却否认存在”，输出前回退 extractive answer；Query Log 写 `EVIDENCE_ANSWER_CONTRADICTION`，ChatService 自动捕获为 pending `evidence_answer_conflict`，必须人工审核。
- 验证：`test_answer_service_replaces_false_no_answer_when_evidence_exists`、`test_evidence_answer_conflict_is_auto_captured_as_pending_review` 通过；后端全量 721 passed / 8 skipped。
- 下次优先检查：出现“未找到”但页面有引用时，依次核对 EvidencePack、原始模型文本、Query Log `reason_codes` 和 Pending BadCaseStore，不要先调 Top-K 或补特殊问句。
- 关联：`apps/api/app/application/answer_service.py` / `chat_service.py` / `api/observability.py` / `test_retrieval_answer.py` / `test_observability.py`

## 2026-07-20｜Windows Pytest 临时目录 ACL 导致 tmp_path 全部 setup 失败

- 现象：Replay/SQLite 测试在业务断言前报 `PermissionError [WinError 5]`，目标为默认 `%TEMP%\pytest-of-<user>` 或遗留 `.pytest-*` 目录；不使用 `tmp_path` 的同组测试正常。
- 根因：当前受控 Windows 环境对 Pytest 默认临时根和部分遗留测试目录拒绝访问，失败发生在 fixture setup，不是 SQLite、Replay 或业务代码。
- 修复：把 `--basetemp` 显式指向本次任务已授权、隔离且可写的目录；不要通过删除未知遗留目录或放宽全局 ACL 绕过。
- 验证：Restricted Replay/Access/Ingress 专项 15 项通过；随后同一策略下后端全量 `975 passed, 39 skipped`。
- 下次优先检查：大量 `tmp_path` 用例同时 setup 失败时，先看异常路径和权限；若无临时目录用例仍绿，先切换受控 `--basetemp`，再判断业务回归。
- 关联：`test_restricted_replay_store.py` / `test_replay_access_service.py` / `test_restricted_replay_runtime.py` / QR-08 全量回归记录
- 2026-08-15 复发补充：Knowledge Base Release Batch 0 合并使用遗留 `.tmp/pytest-kb-release-audit` 时，在 fixture setup 出现 `36 errors, 18 passed`；改为五个新隔离 `--basetemp` 后 `15 + 5 + 18 + 4 + 12 = 54 passed`。Batch 1 继续使用三个新目录，合同/迁移/store 共 `39 passed`。三组仍有 `.pytest_cache` 无写权限 warning，但退出码为 0；因此应分别记录“basetemp 可用”和“cache warning 未清”，不要把警告升级成业务失败，也不要把通过包装成环境问题已根治。
- 2026-09-03 复发补充：P4-A1 首次完整后端回归再次在 `C:\Users\19161\AppData\Local\Temp\pytest-of-19161` 的目录枚举阶段失败；新的仓库内隔离 `--basetemp` 完整重跑至 `3,634` 项、exit 0。测试期间若工作树配置镜像被并发修改，另行固定修订后复跑，不能把混合快照的配置失败归因于业务代码。
- 2026-08-25 复发补充：统一 Query Routing 的两个 registry 用例再次在宿主 Pytest 临时根因 ACL 拒绝而阻断；切换到项目内新的隔离 `--basetemp` 后可继续执行，并进一步暴露当前全量后端 12 项真实失败。判断顺序必须是“先消除 fixture 环境阻断，再读取业务断言结果”；不能把后续真实失败继续归类为 ACL，也不能删除无权限遗留目录来制造表面干净。

## 2026-07-21｜持久化模式与已开启会话能力不匹配导致 404/503

- 现象：改成 `PERSISTENCE_BACKEND=memory` 后，`POST /api/sessions/dialogue-default/messages` 持续 404，随后 `/api/chat` 返回 503/404；生成 release manifest 后仍不恢复。
- 根因：server session memory、Restricted Replay 和 PendingRouteState 已开启，但 memory 模式不创建 actor-owned SQLite session/replay/pending store；`dialogue-default` 也不是服务端拥有的真实会话。release manifest 只记录 provenance，不负责启动服务或建会话。
- 修复：恢复 `PERSISTENCE_BACKEND=sqlite`，确认 `DATABASE_URL` 后重启 API，通过会话 API 创建 `session-<uuid>`，再使用该 ID 写消息和聊天。
- 验证：运行日志由 session 404/chat 503 变为 session message `201 Created`、chat `200 OK`，前端产生真实会话条目。
- 下次优先检查：session/chat 同时失败时先核对 persistence、server-memory/replay/pending 依赖和 session ownership；不要先创建 release 快照或把 404 当成 RAG 检索失败。
- 关联：`apps/api/app/application/container.py` / `apps/api/app/api/sessions.py` / `.env` / session-memory 与 rollback tests

## 2026-07-21｜活动/暂存集合语义缺失导致 Chunk 误报为 0

- 现象：文件任务显示 100%/已解析，但文件列表文本切片为 0；任务中心没有失败原因。
- 根因：旧管理投影只统计活动集合；目标文件的物理 Chunk 最初只在 `kb_pdf_staging`，后续又在 `kb_default` 与 staging 同时存在。job 状态、物理存储、active index 和 retrievable 被错误合并成一个数。
- 修复：新增只读 runtime snapshot，分别输出 `activeChunkCount`、`storedChunkCount`、`uniqueChunkCount` 和 `collectionStats`，由后端统一派生 staged_only/multi_collection/retrievable。
- 验证：专项后端 5 passed、管理端回归 24 passed、前端专项 4 passed；TestClient 200 并返回目标文件 active=13、stored=26、unique=13。
- 下次优先检查：看到 job ready + chunk 0 时，依次核对 active index version、collection role、按 file_id 的物理行和跨集合去重；不要直接判定文件没解析或只改前端数字。
- 关联：`knowledge_base_runtime_service.py` / `knowledge_base_runtime_snapshot_v1.md` / `test_knowledge_base_runtime_console.py` / `KnowledgeBasesPage.test.ts`

## 2026-07-21｜数据库结果在临时表与最终证据中重复渲染

- 现象：同一订单查询返回一条记录，但页面连续出现两张内容相同的 `sales_order` 表。
- 根因：执行阶段的 raw/provisional table event 与最终 evidence/result 都被当作 answer-facing 结果渲染，前端缺少唯一投影选择；不是数据库返回了两行。
- 修复：表格展示统一消费 `apply_result_policy` 后的最终 `DbResultDTO`，Catalog 提供标题/字段/格式；前端只保留最终结构化表，optional presentation 缺失时兼容旧事件。
- 验证：`test_table_presentation_v1.py`、`test_evidence_table_answer.py`、DynamicResultTable/MessageBubble 相关回归及前端全量 134 tests 通过。
- 下次优先检查：页面重复但表内 row count 正常时，先按 SSE event/answer projection 追踪是否同一 result_id 被两个 renderer 消费，不要先查 SQL join 或做行去重。
- 关联：`apps/api/app/domain/db/table_presentation.py` / `domain/generation/evidence_table.py` / `apps/web/src/components/DynamicResultTable.vue`

## 2026-07-22｜Chunk 已生成但摄取任务仍停在 uploaded / 5%

- 现象：文件已有 active Chunk，任务中心也像是执行完成，但持久化记录和管理页仍显示 `uploaded / 5%`。
- 根因：同步流程先把初始 job 写入 SQLite，后续只更新另一份内存 job；执行器返回的最终 `result.job` 没有回写。异步路径也缺少统一的最终幂等收口。
- 修复：同步和异步路径都持久化 final job；增加默认 dry-run 的 reconciliation，只处理超过宽限期、无 error/failure 且已有 active Chunk 的 stale 工作态，staging-only 不改成 ready，并追加审计记录。
- 验证：`test_ingestion_status_reconciliation.py` 3 个用例通过，并纳入最终后端全量 `1158 passed`。
- 下次优先检查：先对比初始 job、执行器返回的 final job、SQLite 当前记录和 active/staging Chunk；不要只改前端进度，也不要把 staging-only 当成可检索完成。
- 关联：`apps/api/app/application/ingestion_status_reconciliation.py` / `scripts/migration/reconcile_ingestion_statuses.py` / `docs/plans/2026-07-22-ingestion-status-reconciliation-design.md`

## 2026-07-22｜实时表格正常但刷新会话后结构化结果消失

- 现象：本轮 SSE/页面能显示数据库表格，刷新或重新进入会话后只剩文本，表格消失。
- 根因：SSE 和 Pinia 保存的是瞬时展示状态；durable message 只保存 text/citations/request id，没有保存最终结构化结果。
- 修复：消息增加 nullable、版本化的 `structured_result`，使用有序 typed blocks 保存最终水合快照；实时流、当前页面状态和持久化恢复各自承担单一职责。
- 验证：相关 session/store/chat 用例纳入最终后端全量回归；旧消息因字段可空保持兼容。
- 下次优先检查：确认 final message 写入与读取是否都携带相同合同版本的 structured blocks；不要用重放 SSE 或前端缓存代替持久化。
- 关联：`docs/api/message_structured_result_v1.md` / `apps/api/alembic/versions/20260722_0017_message_structured_result.py` / `docs/plans/2026-07-22-structured-message-persistence-design.md`
## 2026-07-23 相对时间问答命中文档日期错误

- 现象：用户问“昨天的知识总结”，回答却引用 `2026-07-20` 等相似旧文档。
- 根因：相对时间只在理解/回答层被解释，没有稳定进入知识检索过滤；文件名日期没有作为执行层约束。
- 修复：新增知识检索时间范围解析，检索前按文件名日期受控过滤；目标日期无文档时 fail-closed。
- 验证：相对时间知识检索 focused `51 passed in 10.71s`。
- 下次优先检查：看 Trace 中 reference date、period_start/period_end、retrieval filter 和命中文件名，而不是先怀疑系统时钟。
- 关联：`apps/api/app/domain/retrieval/time_scope.py` / `apps/api/app/application/retrieval_service.py` / `apps/api/app/tests/test_retrieval_answer.py`

## 2026-07-23 Windows 缺少 tzdata 导致 RoutePlan 构建失败

- 现象：后端日志抛 `ZoneInfoNotFoundError: No time zone found with key Asia/Shanghai`，前端显示“当前请求无法通过受治理路由校验”。
- 根因：Windows Python 环境缺少 IANA timezone 数据包 `tzdata`；路由规划在 `_time_reference_date` 取用户时区时崩溃。
- 修复：补齐 `tzdata` 依赖并增加 timezone fallback，避免环境缺失变成业务路由失败。
- 验证：重启后 route plan 不再因 `Asia/Shanghai` 抛异常；相关路由/时间回归通过。
- 下次优先检查：Windows 上出现时区相关 RoutePlan build failed 时，先检查 `tzdata` 和 ZoneInfo fallback。
- 关联：`apps/api/pyproject.toml` / `apps/api/app/application/goal_routing_service.py`

## 2026-07-23 旧知识库选择残留拦截 business-only 查询

- 现象：精确订单号查询被拒绝为“无法进入受治理执行范围”，即使用户切到经营数据。
- 根因：legacy execution intent adapter 把旧 KB 选择当作必须满足的资源 intent，拿它校验 business route grant，产生 `SCOPE_GRANT_RESOURCE_MISMATCH`。
- 修复：资源 intent equality 继续用于审计；KB/doc/attachment grant 子集校验只在 knowledge question answering 被请求时执行，business-only 目标忽略无关知识选择。
- 验证：精确订单号 + 旧 KB 选择可进入 db route；相关 routing 组合 `77 passed`。
- 下次优先检查：route=db 但执行前被拒绝时，核对 selected KB、requested capabilities、ScopeGrant 和 legacy adapter reason code。
- 关联：`apps/api/app/application/legacy_execution_intent_adapter.py` / `apps/api/app/tests/test_goal_routing_service.py`

## 2026-07-23 Analytics 预检截停精确业务查询

- 现象：切到经营数据后，精确订单查询仍提示“请补充业务问题”，没有进入 `/api/chat` 的 db route。
- 根因：前端 `runAnalyticsTurn` 把 analytics service 的 `general_chat/no_analytics_signal` 澄清建议当成权威终态，没有 handoff 到 governed chat。
- 修复：analytics response 仅在 `descriptive_analytics` 和 `clarify` 时权威；`general_chat/business_lookup/report_generation` 等继续转交主链路。
- 验证：前端 business 相关测试覆盖 exact order + stale KB + analytics preflight handoff。
- 下次优先检查：经营数据无结果时先看浏览器是否真的发了 `/api/chat`，还是被 workspace analytics probe 截停。
- 关联：`apps/web/src/api/business.ts` / `apps/web/src/api/business.test.ts`

### 2026-08-13 最终收口：删除交互式聊天的第二路由器

- 后续结论：即使预检只在部分结果时 handoff，只要它能在 `/api/chat` 前澄清或终止请求，就仍会与服务端 QueryEnvelope/GoalRouting 产生权威冲突。
- 通用修复：交互式 UI 每次提问只提交一次 `/api/chat`；`workspace_mode` 和知识范围只表达偏好/请求上界，最终 Goal、授权与 Execution 由同一服务端主链决定。
- 回滚边界：`FF_V2_UNIFIED_CHAT_INGRESS_V1=false` 后重启 API；旧兼容 API 可保留，但统一 UI 不得静默恢复双预检。
- 验证：Query Understanding/RoutePlan 组合 `76 passed`、受影响后端 `188 passed`，前端生产构建通过；实现提交 `46dffd2`。
- 下次优先检查：若 UI 与后端 Trace 的 route/clarification 不一致，先数一次用户提交触发了多少个分类 API；任何能截停主请求的客户端 probe 都应按第二权威处理。

## 2026-07-23 DB 路由 Trace 步骤一直显示“数据查询：等待”

- 现象：DB 查询已经返回表格和答案，但 Trace 抽屉中“数据查询”步骤仍显示等待。
- 根因：前端用 `trace.retrieval` 判断第三步完成，这只适合 doc/RAG；DB route 的完成信号是 table/done 或非流式终态。
- 修复：ChatEvidencePanel 按 route 建模执行状态；DB 使用 table/done/terminal latency，doc 继续使用 retrieval，失败态明确显示失败。
- 验证：Trace 抽屉 focused `5 passed`；前端全量 `174 passed`。
- 下次优先检查：过程面板异常时先核对 route 类型和 SSE 事件种类，不要把 UI “等待”直接解释成后端未执行。
- 关联：`apps/web/src/components/chat-home/ChatEvidencePanel.vue` / `apps/web/src/components/chat-home/ChatEvidencePanel.test.ts`

## 2026-07-24 复合请求被确定性业务槽位吞成单一订单查询

- 现象：用户问“查询订单 RD3601803140042 并解释该产品对应的技术标准”，系统只返回订单表，技术标准目标消失。
- 根因：`GoalRoutingService` 在识别到业务标识后用 deterministic order lookup 替换了整个 semantic candidate；确定性槽位优先级被误实现为“覆盖全部用户意图”。
- 修复：业务标识只约束或补充 `business.order.lookup` goal；若语义不可用且 query 明显含复合意图，则拒绝静默部分执行并澄清。
- 验证：`test_goal_routing_service.py` 覆盖保留 knowledge goal 和复合意图澄清；聊天兼容相关组合回归通过。
- 下次优先检查：凡是“查 A 并解释/分析/总结 B”只完成了第一段，先看 RoutePlan goals 是否被 deterministic fallback 覆盖。
- 关联：`apps/api/app/application/goal_routing_service.py` / `apps/api/app/domain/context/resolver.py`

## 2026-07-24 局部证据限制被误判为全局无答案

- 现象：答案里提到“没有提供某部分内容”时，被 Evidence/Answer conflict 捕获为“有证据却说没找到”，触发错误兜底或 Bad Case。
- 根因：冲突正则不区分全局拒答和局部 limitation，宽泛匹配任意位置的“没有提供/包含信息”。
- 修复：冲突检测只匹配回答开头的全局否定；prompt 明确要求先回答已覆盖部分，再列未覆盖范围。
- 验证：`test_retrieval_answer.py` 增加 partial coverage 不触发全局 conflict 的回归。
- 下次优先检查：看到“未找到”类 Bad Case 时先判断否定是全局答案结论，还是某个字段/日期/范围的局部限制。
- 关联：`apps/api/app/application/answer_service.py` / `apps/api/app/domain/generation/grounded_prompt.py`

## 2026-07-25｜README 版本历史遗漏导致发布元数据漂移

- 现象：已发布 `v0.2.3`，但 GitHub 仓库首页 README 仍只显示 `v0.1.0`，用户无法从主页面判断当前版本。
- 根因：发布步骤只同步 CHANGELOG、API/Web 版本和 tag，没有把 README 的当前版本与连续历史纳入同一自动一致性检查。
- 修复：README 改为“当前版本 + v0.1.0 至当前版本的连续历史”，新增测试同时校验 README、CHANGELOG、API/Web 版本。
- 验证：提交 `f3f0346` 完成修复；2026-07-26 聚焦测试包含 `test_release_metadata_consistency.py`，总计 `55 passed`。
- 下次优先检查：切 tag 前同时核对 README、CHANGELOG、API/Web 版本、package lock 和 tag；不要只看 commit message。
- 关联：`README.md` / `CHANGELOG.md` / `apps/api/app/tests/test_release_metadata_consistency.py`

### 2026-08-14 补充案例：v0.2.4 README 与 lockfile 再次漂移
- 复发：API/Web package/CHANGELOG 已为 `0.2.4`，README 与 `package-lock.json` 仍为 `0.2.3`，后端全量出现 2 个一致性失败。
- 修复：在 `05cff93` 同步 README 与 lockfile；收尾重跑 `test_release_metadata_consistency.py` 为 `2 passed`。
- 防复发检查集：tag、CHANGELOG、README、API version、Web package、lockfile 六项必须同一提交校验。

## 2026-07-28｜每日收尾漏写方法论和长期记忆

- 现象：每日收尾能生成日报，但用户沉淀的方法论、能力整合、`engineering-memory.md` 和 `troubleshooting-playbook.md` 容易被忽略。
- 根因：skill 只要求“生成日报并按条件分流”，但没有把长期文件检索、方法论路由、E:\ 镜像和求职表达做成不可跳过的检查项。
- 修复：强化 `daily-project-retrospective`，新增固定日报模板和镜像脚本；要求先检查长期文件，再决定工程记忆、排错手册、Obsidian 和 E:\ 镜像路由。
- 验证：skill 校验通过；模板关键章节存在；E:\ 日报模板和 2026-07-25 至 2026-07-27 日报 SHA-256 镜像一致。
- 下次优先检查：执行每日收尾时先问“今天形成了什么可复用方法论和能力整合”，再写日报；不要只按 Git diff 罗列完成事项。
- 关联：`.agents/skills/daily-project-retrospective/SKILL.md` / `docs/learning/daily/DAILY_TEMPLATE.md` / `.agents/skills/daily-project-retrospective/scripts/sync_daily_mirror.py`

### 2026-08-14 补充案例：日报/决策已入 Vault，但 06 工程知识缺卡
- 复发：最近日报、issue 和 decision 已同步，但 8 月 11～13 日阶段工程正文没有全部生成 `06_工程知识` 独立入口。
- 修复：以 `engineering-memory.md` 的阶段条目为事实源补齐知识卡，daily 只保留摘要与链接；原 issue/decision 目录继续承担各自职责。
- 防复发检查集：每次收尾在回读 daily 后，额外核对当日满足工程记忆条件的主题是否在 `06_工程知识` 存在或已增量更新。

## 2026-07-28｜GLM-OCR 不接受本地 PDF raw base64

- 现象：向 layout parsing endpoint 提交本地 PDF raw/base64 返回 provider error `1214`，整份 PDF 无法按图片 data URI 的方式直接解析。
- 根因：该 endpoint 已验证的本地二进制输入合同是图片 data URI；“支持 base64 图片”不代表支持 PDF base64。
- 修复：只把 Text-First 标记的扫描/低质量 PDF 页渲染成 PNG，按一基页码逐页调用；限制 10 MB/页和最多 100 页。
- 验证：`test_glm_ocr_engine.py` 覆盖非连续选页、干净页不发送、页码保持、大小/页数上限和 provider 错误脱敏；2026-07-28 后端聚焦组合 `89 passed, 2 skipped`。真实 provider 回归今天未重跑。
- 下次优先检查：遇到 provider `1214` 时先核对输入 MIME/transport，不要先改 OCR 模型或业务映射；PDF 应先按需渲染为图片。
- 关联：`apps/api/app/infrastructure/ocr/glm_ocr_engine.py` / `apps/api/app/tests/test_glm_ocr_engine.py` / `docs/decisions/2026-07-28-demand-driven-glm-ocr-ingestion.md`

## 2026-07-29｜有 Citation 但文档 Evidence 全被 Provenance 拒收

- 现象：`knowledge_search` 正常返回答案、Citation 和 EvidencePack，但 EE-13 Bundle 为空，Analysis Shadow 无法生成 Claim。
- 根因：`SourceProvenance.index_version` 固定为 `None`；文档 Evidence 必须绑定不可变索引版本，Policy 的拒收是正确行为。
- 修复：检索前原子解析实际 collection + active index ID，查询与 EvidencePack 共享 request-local binding；EE-13 只传播真实 ID，无版本 Legacy 继续失败关闭。
- 验证：聚焦 `49 passed`、后端全量 `1339 passed, 8 skipped`；`xlsx-v2` 真实请求接收 4 项 Evidence 并生成 4 个 verified Claims。
- 下次优先检查：有引用但 Governed Bundle 为空时，先核对 active index、embedding fingerprint、EvidencePack 与 SourceProvenance 的同一版本链，不要先放宽 Admission。
- 关联：`planner.py` / `legacy_capability_projector.py` / `execution_evidence_shadow.py` / `2026-07-29-analysis-shadow-index-provenance.md`

## 2026-07-29｜报告名词把知识文档误路由为报表生成

- 现象：“聚丙烯20250316周报的内容”“总结2025年销售周报”被当成经营报表生成，而不是读取已有知识文档。
- 根因：后端与前端都把“周报/月报/报告”名词当作单一强信号，没有区分阅读对象与生成动作，形成重复路由判定。
- 修复：报告生成只在“生成/导出/编制”等动作与报告词同时出现时成立；阅读/总结报告标题进入 knowledge，前端不再覆盖后端决定。
- 验证：workspace/business routing 聚焦测试纳入 `49 passed`；前端全量 `220 passed`，生产构建通过。
- 下次优先检查：报告类 query 路由异常时先拆“对象名词 + 用户动作”，再检查前端是否存在第二个关键词路由器。
- 关联：`intent_router.py` / `business_service.py` / `business.ts` / `2026-07-15-unified-dialogue-intent-routing.md`

## 2026-08-11｜SSE 已发 ErrorEvent 却显示完成态空答案

- 现象：授权资源全部检索失败，后端日志与 SSE 有 error，但页面最终显示“请求完成但没有答案”。
- 根因：后端在 error 后按协议发送 done，前端把最后到达的 done 当成业务成功；同时全资源失败被折叠为空结果。
- 修复：全部失败抛稳定类型化错误；前端 ErrorEvent 一旦进入 failed，DoneEvent 只关闭流、不覆盖业务终态；部分失败继续交付剩余 Evidence。
- 验证：修复聚焦后端 `44 passed`、前端 `45 passed`；收尾全量后端 `1542 passed, 7 skipped`、前端 `253 passed`。
- 下次优先检查：按顺序核对服务异常类型、SSE 事件序列、Pinia 终态转移和最终消息持久化；不要把 done 直接解释为成功。
- 关联：`answer_service.py` / `chat_service.py` / `dialogue.ts` / `2026-08-10-live-document-retrieval-recovery-handoff.md`

## 2026-08-11｜知识库已授权但真实文档仍不可回答

- 现象：账号能看到知识库，查询仍失败或返回空答案；切换 embedding 后旧索引也无法稳定命中。
- 根因：授权只给访问上界，不证明存在 active index；当前 PDF 无活动版本，且旧智谱向量为 2048 维、本地 BGE 为 512 维，不能复用。
- 修复：Document Primary 候选必须绑定 active `index_version` 和实际 fingerprint；未就绪范围 fail closed，禁止用 Legacy fallback 或混维索引掩盖。
- 验证：当前仅 `xlsx-v2` active（91 chunks）；PDF 问题明确返回未就绪/检索不可用，正常 XLSX 与 Citation 路径回归通过。
- 下次优先检查：依次看授权 Grant、Catalog、active index、chunk count、embedding provider/model/dimension、Evidence lineage；最后才调整 Top-K。
- 关联：`authorized_resource_catalog.py` / `retrieval_service.py` / `docs/migration/2026-08-10-live-document-retrieval-recovery-handoff.md`

## 2026-08-17｜可选参数为 None 仍破坏旧 Port 调用形状

- 现象：Knowledge Base Snapshot 聚焦测试通过，但后端全量中 Answer Budget 与 Context Assembly 共 10 项在业务断言前报 `unexpected keyword argument 'snapshot_ref'`。
- 根因：`AnswerService` 在没有实际 snapshot 时仍向旧 Retrieval adapter/fake 传入 `snapshot_ref=None`；值是可选的，不代表 Python 调用签名没有改变。
- 修复：统一通过 `_retrieve_one` 构造调用参数；legacy/flag-off 路径只传旧 kwargs，只有存在 pinned snapshot 时才附加 snapshot、scope、source binding、auth session 和 identity version。
- 验证：原失败文件组合现为 `25 passed`；较早的后端全量为 `2187 passed, 5 skipped, 3 failed`，剩余 3 项均是 root `.env=false` 与 local-on 配置断言漂移，昨日 10 项兼容失败已消失。
- 下次优先检查：扩展 Port 参数时同时覆盖旧 fake/adapter、flag-off、无值和 enabled/pinned 四条路径；不要把“默认值为 None”当成调用形状兼容证明。
- 关联：`apps/api/app/application/answer_service.py` / `apps/api/app/tests/test_answer_budget_foundations.py` / `apps/api/app/tests/test_context_assembly_v1.py`

## 2026-08-19｜FeatureFlag 依赖测试被未来开关抢先失败

- 现象：被测 snapshot 依赖明明缺失，测试却先收到 chat attachment 或 semantic routing 的另一条 validator 错误；另有配置测试要求 private root `.env` 固定为 local-on。
- 根因：helper 遍历 `FeatureFlags.model_fields` 并把所有未来开关设为 true，测试前置会随新字段非局部变化；同时 safe template、private runtime source 和 intended-on audit mirror 的职责被混在一起。
- 修复：root `.env` 只验证当前真实 intended-off，example 始终验证 false，local YAML 单独验证 intended-on；`_snapshot_pinning_runtime_values()` 只启用 snapshot 及其声明的传递依赖。
- 验证：相关配置组合 `25 passed`；此前全量中的 6 个配置失败全部消失，2370 项全量只剩 1 个与 0026 备份 fixture/0028 ORM 相关的独立失败；该文件随后对齐 0028 后 `2 passed`，全量尚未重跑。
- 下次优先检查：新 Flag 导致旧依赖测试改报其他错误时，先搜索“全部 flags=true”或字段全集遍历；每个依赖测试应构造最小显式前置，不应依赖 validator 的偶然顺序。
- 关联：`apps/api/app/tests/test_knowledge_base_snapshot_config.py` / `apps/api/app/tests/test_governed_report_narratives_config.py` / `apps/api/app/application/container.py`
- 2026-08-26 复发补充：Batch 5 新增枚举型 `FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE` 后，通用 fixture 仍把所有 `FF_V2_*` 统一写成布尔字符串，导致运行模式在目标断言前校验失败；修复为对该枚举显式使用 `legacy`，其余测试只设置最小依赖。收尾 Department/Resource Authorization/Explain/Review 聚焦 `30 passed`。这进一步证明 FeatureFlags 不能按名称前缀假设为同构布尔集合，配置测试必须按字段类型和能力依赖建模。

## 2026-08-20｜冻结验收 NodeID 随测试重命名失效

- 现象：知识库 Release Snapshot 功能聚焦用例通过，但冻结外部验收连续三天固定为 `8 passed, 2 failed`，失败内容是 JSONL 引用的 pytest NodeID 不存在。
- 根因：Builder 测试函数被重命名，版本化验收清单仍引用原 NodeID；测试名称在这里已经成为外部验收合同的一部分。
- 修复：恢复原测试函数名 `test_builder_persists_ready_candidate_without_moving_active_pointer`，不修改冻结 JSONL 来迁就实现漂移。
- 验证：提交 `3206d26` 后 `tests/evaluation/test_knowledge_base_release_snapshot_acceptance_v1.py` 为 `10 passed in 43.44s`。
- 下次优先检查：冻结验收报“NodeID 不存在”时，先比较版本化清单与测试收集结果；若行为合同未变，优先恢复公开测试名，不要静默改写冻结验收资产。
- 关联：`tests/evaluation/test_knowledge_base_release_snapshot_acceptance_v1.py` / `apps/api/app/tests/test_knowledge_base_release_snapshot.py` / `3206d26`

## 2026-08-21｜Oracle 11g 聚合限行与执行别名不兼容
- 现象：销售聚合 SQL 使用公共逻辑字段作为 provider alias，并采用 `FETCH FIRST`，在 Oracle 11g/30 字节标识符边界下不可执行或不可稳定映射。
- 根因：公共合同字段与数据库执行形状未分离，同时把较新 Oracle 限行语法当作通用能力。
- 修复：生成固定短别名（如 `p0_month`、`p0_m01`～`p0_m06`），校验执行映射后再还原逻辑字段；只在 GROUP/ORDER 外层使用唯一 `ROWNUM <= 120`，禁止 `FETCH`、`LIMIT` 和 inner ROWNUM。
- 验证：覆盖别名长度/顺序/泄漏、限行位置、Oracle int→Decimal 与篡改拒绝；销售切片聚焦 `221 passed / 2 skipped`，提交 `2605401`。
- 下次优先检查：遇到 Oracle 聚合语法或字段映射异常时，依次核对数据库版本、alias 长度、逻辑字段到执行别名映射、ROWNUM 所在层级和结果反投影。
- 关联：`apps/api/app/infrastructure/oracle/query_catalog.py` / `apps/api/app/tests/test_oracle_executor.py` / `2605401`

## 2026-08-21｜取消后的 provider 异常被误判为执行失败
- 现象：provider 调用已开始后收到取消，随后抛出的异常被包装为 provider failure，覆盖了用户取消的权威终态。
- 根因：异常处理分支先归类 provider error，没有在包装前再次读取 cancellation token。
- 修复：捕获异常后先重查取消状态；若已取消，则执行预算取消、返回权威取消原因并释放资源；只有仍未取消时才归类 provider failure，且不泄漏 provider 私有错误文本。
- 验证：回归 `test_execute_v2_normalizes_provider_error_after_inflight_cancel` 覆盖 `OWNER_CANCELLED`、回调、资源释放与错误文本隔离；提交 `cc9551d`。
- 下次优先检查：异步执行终态冲突时，按“授权/取消等权威状态 -> provider 返回或异常 -> 对外 envelope”的顺序裁决，禁止迟到异常反转已成立的取消。
- 关联：`apps/api/app/application/execution_v2.py` / `apps/api/app/tests/test_execution_v2.py` / `cc9551d`

## 2026-08-24｜受治理 Analytics 状态未知时静默退回 Legacy 数据画像
- 现象：销售物流开关目标为受治理 Primary，但配置读取失败、字段缺失、RoutePlan 缺失或 runner 未装配时，旧逻辑可能把状态当作 false 并继续 BusinessService/旧数据画像。
- 根因：`getattr(..., False)` 和异常返回 false 把“显式关闭”与“状态未知”折叠成同一状态；旧 interlock 又依赖完整 RoutePlan 才会阻断。
- 修复：只有显式 false 允许兼容路径；配置异常、字段缺失、目标计划不完整、Primary 缺失或执行失败均返回稳定终态并禁止 Legacy fallback，非目标 goal 不受影响。
- 验证：`test_governed_sales_primary_chat_gate.py` 覆盖 flag-off、missing/unreadable flag、无 RoutePlan、runner 缺失、Primary failure 与非目标 goal；当前 LF 聚焦组合 `59 passed`，提交 `3c963b0`、`6980cad`、`741cf3e`。
- 下次优先检查：新 Primary 意外落回旧路径时，依次区分显式 off、配置未知、路由不完整、runner 未装配和执行失败；不要用布尔默认值吞掉未知状态。
- 关联：`apps/api/app/application/chat_service.py` / `apps/api/app/tests/test_governed_sales_primary_chat_gate.py` / `3c963b0` / `6980cad`

## 2026-08-25｜FastAPI 授权依赖重构破坏 dependency_overrides 兼容

- 现象：Formal RBAC Batch 1 的功能能力检查已经正确，但首次后端全量仍有 8 项 Operation API 测试失败；旧测试通过 `app.dependency_overrides[require_admin]` 注入管理员上下文，重构后覆盖不再命中。
- 根因：把稳定的 FastAPI dependency 对象或调用形状一起替换成了新的 capability guard；依赖对象本身不仅是内部实现，也是测试替身和集成扩展使用的接缝。授权语义迁移正确，不代表依赖注入合同可以静默改变。
- 修复：保留 `require_admin` 的依赖身份和签名，在内部委托给 `system.platform.manage`；只在请求 AuthorizationContext 解析处提供受限兼容，不恢复 `users.role` 作为功能授权事实源。
- 验证：相关 Operation API/能力控制 36 项通过；随后一次后端全量退出码为 0、2 skipped。最新工作树后续出现的 12 项失败属于另一验证快照，不能混写为本问题未修复或仍全绿。
- 下次优先检查：安全依赖重构后若业务断言前大量 401/403 或 override 未生效，先比较路由 `Depends(...)` 引用的对象身份、签名和 override key；在保持稳定注入接缝的前提下迁移内部能力判断，不要让兼容层重新成为权限事实源。
- 关联：Formal RBAC Batch 1、Operation API dependency overrides、`system.platform.manage`、`docs/security/authorization_model_v1.md`

## 2026-08-27｜SQLite 时区朴素值导致角色成员接口 500

- 现象：`GET /api/admin/roles/{role_id}/users` 在判断角色 assignment 有效期时返回 500，异常为 `can't compare offset-naive and offset-aware datetimes`。
- 根因：SQLite 即使面对 `DateTime(timezone=True)` 也可能读回没有 `tzinfo` 的 datetime；应用层重复实现 `_is_effective`，直接拿该值与 aware UTC now 比较，绕开了领域层已有的规范化谓词。
- 修复：在 `RoleStore._assignment` 持久化读取边界把 `valid_from` / `valid_until` 统一规范为 UTC-aware；角色管理和预览删除重复谓词，统一复用领域层 `assignment_is_effective`。
- 验证：role management API 4 项 + role store 13 项，共 `17 passed`；没有数据库迁移、Feature Flag 或 API 合同变化。
- 下次优先检查：遇到跨数据库时间比较异常时，先检查驱动实际读回的 `tzinfo`，再核对规范化是否位于 persistence adapter、所有消费者是否复用 canonical domain predicate；不要在 API/application 层逐处补 `replace(tzinfo=...)`。
- 关联：`apps/api/app/infrastructure/role_store.py`、角色管理/预览 application service、领域层 `assignment_is_effective`、`.planning/2026-08-27-role-member-timezone-fix/`

## 2026-08-28｜知识库基线预检被 orphan raw 文件阻断

- 现象：`pdf` 知识库的 10 个 legacy ingestion job 已全部恢复为 ready，但首次 baseline preview 仍被完整性预检阻断，无法进入 Profile 审核与发布流程。
- 根因：`data/raw_documents/pdf/` 直属目录存在 12 个没有任何 `ingestion_jobs` 行引用的历史 raw file ID；基线预检不能确认它们属于哪个受治理文档，因此按设计 fail closed。
- 修复：先回填两条经显式重处理确认的历史 content hash，再把 12 个 orphan 文件精确移动到 `data/quarantine/kb-pdf-legacy-orphans-20260828/`，并写入恢复清单；没有删除文件，也没有把它们伪造为 ingestion record。
- 验证：quarantine README 列出 12 个原路径/目标；之后 legacy preview 对 10 个文件返回 ready，总大小 18,945,875 bytes，baseline import 成功生成 `baseline-content-e27326b2c8965f2350760306627790d46e21f4f8bad9fb19`，readiness 进入 `profile_required`。
- 下次优先检查：baseline integrity 报 orphan raw 时，逐一比对直属 raw 文件名、`ingestion_jobs.file_id` 与版本化 Document/Revision；不要直接删除、不自动补数据库行。只有找到合法 ingestion 归属才能恢复，否则保持 quarantine。
- 关联：`data/quarantine/kb-pdf-legacy-orphans-20260828/README.md`、`docs/plans/2026-08-28-knowledge-base-legacy-reprocess-design.md`、`.planning/2026-08-28-kb-legacy-reprocess-release/`

## 2026-08-31｜历史 ReportSnapshotV3 被新增默认字段误判为哈希损坏

- 现象：一条 `ReportSnapshotV3 content hash mismatch` 会让 `/api/reports` 列表整体 500；详情、预览和导出还可能在所有权判断前先暴露内部完整性异常。
- 根因：历史 V3 payload 缺少后来加入 `ScopeGrantRef` 的 `authorization_revision` 与 `authorization_revalidate_at`；当前 Pydantic 模型读入时补默认值，再用新序列化形状重算 hash，合法历史内容被误判为损坏。
- 修复：为精确缺字段且原始 canonical hash 一致的记录增加只读历史 V3 验证分支；列表逐条隔离，先以无 payload 元数据完成授权/所有权判断，异常详情/预览/导出统一返回安全 `409 / REPORT_SNAPSHOT_INTEGRITY_FAILED`，审计不记录正文或 hash。
- 验证：SQLite 只读复扫 26 条快照＝24 条合法 legacy、2 条合法历史 V3、0 条无效；报告测试 101 项、鉴权/安全 84 项、前端 10 项、构建与 Ruff 通过。运行服务重启/认证 smoke 尚在计划中。
- 下次优先检查：版本化哈希异常先比较冻结时原始 JSON 与当前模型是否新增默认字段；不要关闭校验、重写旧 hash 或让单行解析失败中断整个列表。
- 关联：`apps/api/app/domain/reporting/snapshot_v3.py`、`apps/api/app/infrastructure/persistence/sqlite_report_store.py`、`apps/api/app/tests/test_report_integrity_isolation.py`、`.planning/2026-08-31-report-snapshot-integrity-isolation/`

## 2026-09-02｜P3 真实链路暴露 V1/V2 handoff 与 CitationCatalog 属性假设失配

- 现象：P3 首个真实 `PlanExecutor -> Evidence -> Analysis -> Delivery` 正向测试在 Analysis handoff 和 Delivery 指纹阶段失败。
- 根因：初稿把 V1 handoff 传给只接收 `AnalysisHandoffResultV2` 的 adapter，并假定不可变 `CitationCatalogV1` 存在 `content_hash` 属性。
- 修复：将 Routing-owned Directive/Decision 封入 P3 context，通过 `AnalysisHandoffServiceV2` 交接；Delivery 使用 canonical catalog hash。
- 验证：P3 合同/相邻层、完整后端和评测 Gate 通过；scope/stale-plan 负例仍零 Tool 调用。
- 下次优先检查：新增跨层主路径先运行一次真实唯一执行器；逐项核对 handoff 的版本、拥有层、实际字段和 canonical hash API，不能以“对象不可变”推断字段存在。
- 关联：`fixed_e0_primary_runtime.py` / `test_fixed_e0_primary_contract.py` / `docs/reports/skill-runtime/p3-prerequisite-gate-2026-09-02.md`
## 2026-09-08｜系统 Python 通过不等于桌面启动 venv 就绪

- 现象：桌面启动器的 API 进程 `/healthz=200`，但容器装配新宏观运行时时抛出 `ModuleNotFoundError: langgraph`，`/readyz=503` 且启动超时。
- 根因：初轮测试使用系统 Python；真实启动脚本使用 `apps/api/.venv/Scripts/python.exe`，该 venv 未安装 LangGraph 及相邻运行依赖。
- 修复：在启动脚本实际使用的 venv 安装锁定依赖并执行 `pip check`；不以系统环境的包或测试结果替代运行环境验证。
- 验证：同一 venv 的健康、宏观运行时、进度和真实容器选择共 20 项定向测试通过；`/readyz=200`、`/login=200`、启动事件为 `READY/success`。
- 下次优先检查：先读取启动脚本的解释器，再依次检查 venv 包、容器装配、readiness 与启动器日志；`healthz=200` 不能代替这些检查。
- 关联：`docs/reports/2026-09-08-task-6-execution-baseline.md`。

## 2026-09-09｜报表 SQLite 迁移须在原库升级前演练并保全回滚证据

- 现象：报告状态库需连续升级到新的唯一 Alembic head；直接对默认库升级会同时承担迁移错误与既有数据变化的风险。
- 处理：先用 SQLite backup API 建一致性备份，在副本执行 upgrade head；复核原库与备份的既有表 hash/计数后才升级原库，并检查 `PRAGMA quick_check`、`alembic current` 与启动 schema guard。
- 验证：本地 `data/app.db` 从 `20260908_0037` 升级至 `20260909_0042`；58 张既有表不变、仅新增 9 张报表表，`quick_check=ok`。
- 边界：迁移通过不能写成 API 已重启、worker 已启动、真实账号已授权或正式流量已启用；这些是单独的 Owner rollout 门禁。
- 关联：`docs/reports/2026-09-09-governed-reporting-local-migration.md`。

## 2026-09-10｜真实模型 proposal 超时不能被本地模板 Gate 掩盖

- 现象：附件固定模板和复用的定向/合成验证通过，但用授权解析文本调用 GLM 两次均约 60 秒超时，未得到 proposal。
- 根因：单次 provider 请求仍受配置的 60 秒上限约束；增大总预算不改变该单次上限。
- 处理：保留 `ATTACHMENT_SEMANTIC_PROPOSAL_PROVIDER_UNAVAILABLE` 的 fail-closed 结果，不关闭核验、不增加未授权重试、不填充硬编码内容；将真实 E2E 单列为未通过。
- 验证：本地定向 Gate 与真实 probe 分别记录在附件模板/复用验收报告，后者无成功 proposal。
- 下次优先检查：先区分 provider 单次超时、总预算、proposal 是否产生、核验是否执行；本地 stub/合成渲染成功不能替代真实 provider 证据。
- 关联：`docs/reports/2026-09-10-attachment-fixed-template-and-reuse-v2.md`。

## 2026-09-11｜迁移测试不能将当前 Alembic head 写死

- 现象：备份、知识发布和会话迁移用例把“升级至 head”固定为 `0042`，后续 revision 出现后产生错误的回归失败。
- 根因：当前 schema head 与需要长期保留的历史回滚版本被混为同一断言。
- 修复：升级断言读取 Alembic 脚本目录唯一 head；历史 `0042` 的升级、回滚和恢复断言继续精确保留。
- 验证：三个完整相关测试文件 23 项通过；验证使用临时 SQLite，未访问真实授权数据库。
- 下次优先检查：区分“当前 head 演进”与“历史兼容锚点”，不要用更新硬编码掩盖历史回滚语义。
- 关联：`docs/reports/2026-09-11-migration-audit-regression-repair.md`。

## 2026-09-14｜模型配置菜单消失时先分离页面能力与运行开关

- 现象：模型配置页已经实现，但当前 admin 的侧栏看不到“模型配置”；同时开启配置管理后，部分旧模型路径被误认为应切换到新运行链。
- 根因：导航改为校验独立 `model_access.read`，现有 admin 没有该新能力；配置管理开关与网络运行切换边界此前未完全分离。
- 修复：通过既有 RoleStore 为当前账号分配独立自定义模型管理角色，保留内置角色不变；模型工厂、聊天、附件与旧出口只在 network mode 或已有受控绑定要求时切换/拒绝，配置页开关本身不改变运行模型。
- 验证：真实 OpenAPI 注册配置接口，开发服务 health/readyz 为 200；管理/运行隔离相关后端聚焦回归、前端 49 项、类型检查和 Ruff 通过。完整发布 Gate 与当前用户浏览器登录后截图未验证。
- 下次优先检查：按“路由存在 → capability 目录 → 当前账号有效角色 → 菜单可见性 → 配置开关 → 运行绑定”顺序排查；不要用扩大 admin 内置权限或打开 network mode 来修复单纯的页面可见性。
- 关联：`docs/reports/2026-09-14-model-access-implementation-status.md`。

## 2026-09-17｜Codex 沙箱被旧 cua_node staging 阻断

- 现象：所有普通命令在创建进程前失败，统一报 `helper_unknown_error: setup refresh had errors`；同一只读命令在沙箱外正常。
- 根因：Windows 沙箱 refresh 校验旧 `cua_node/.staging-f24ab...` 副本时，在深层 pnpm 链接处 `CreateFileW` 失败，导致 setup helper 整体退出；正式活动运行时本身完整。
- 修复：逐项核对暂存目录的绝对路径、日期、重解析点、进程占用和活动 runtime 后，将 12 个旧目录移动到精确临时隔离区，不修改当前 `fcf5d08964516500`。
- 验证：普通 PowerShell、`rg`、Git 和仓库读取连续成功；修复后两次日志均为 `setup refresh ... errors=[]`、`setup binary completed`。
- 下次优先检查：先用同命令对比默认沙箱与沙箱外；再读 `.codex/.sandbox/setup_error.json` 和当日日志，定位具体 runtime 路径；不要先修改项目或 Shell 配置。
- 关联：`C:\Users\19161\.codex\.sandbox\sandbox.2026-09-17.log`；隔离区 `C:\Users\19161\AppData\Local\Temp\codex-runtime-staging-quarantine-20260917T1635`。

## 2026-09-18｜长时索引重建让连接探针过期

- 现象：5 个知识库候选重建完成后，第一次冻结 Embedding 快照激活在模型 CAS 前被拒绝。
- 根因：构建开始前已通过的连接测试在长时重建结束时超过 15 分钟有效期；候选索引本身并非不兼容。
- 修复：激活服务在最终 artifact/fingerprint 复核与 CAS 前重跑固定用途探针；任一步失败恢复全部旧 KB 指针，不留下部分切流。
- 验证：模型访问审计记录 `activate_frozen / succeeded / revision 4`；SQLite 回读 5 个活动 Release 均 ready 且使用同一真实 fingerprint，ADR 记录 health/readiness 与 T03 19 行/19 引用通过。
- 下次优先检查：长时切流先比较探针时间与有效期，再查候选 artifact；把连接可用性当成提交时条件，不要复用构建开始前的通过结果。
- 关联：`docs/decisions/2026-09-18-kb-candidate-embedding-snapshot-activation.md` / `model_access_audit` / `knowledge_base_releases` / `index_versions`。

## 2026-09-20｜模型生成的 finding 数字索引导致附件 repair 超时

- 现象：真实附件首次生成后出现 `premise_finding_index_out_of_range`；finding 数量、顺序或表格形状变化时，整份结构化响应进入 repair，并在剩余预算内再次超时。
- 根因：把数组位置当成了跨模型、跨规范化步骤的稳定合同；过滤、去重以及正文/表格互斥都会改变位置，模型无法可靠维护数字下标。
- 修复：模型只输出内容和 Evidence ID；完整响应通过结构校验后，由服务端按解释/建议与事实 finding 共享的 Evidence ID 建立保守依赖。所有事实仍先独立核验，依赖内容再次核验，旧提示返回的索引只作兼容输入并忽略。
- 验证：正式报告记录从零真实请求生成 39.906 秒，完成 9 次独立核验，7 个候选获支持、2 个建议被剔除并形成 `partial` 交付；附件相关 64 项定向测试通过，未运行全量测试。
- 下次优先检查：先判断失败字段是稳定 ID 还是序列位置；若位置随过滤、排序或去重变化，应把关系推导收回服务端，而不是继续增加 repair 提示或放宽核验。
- 关联：`docs/reports/2026-09-20-attachment-live-template-repair.md`、`apps/api/app/application/attachment_semantic_analysis_strategy.py`。

## 2026-09-21｜知识问答 Execution 预算早于云 Embedding 超时

- 现象：多知识库检索节点统一返回 `TOOL_TIMEOUT`，但底层云 Embedding 调用仍处于已发布配置允许的 60 秒范围；同步工作线程取消屏蔽使结果在数十秒后才统一返回。
- 根因：`knowledge.answer-policy@1.1.0` 的共享 Execution 预算只有 10 秒，短于当前云 Embedding 的最大受控超时。上层调度先取消，并不证明 provider 已超过自己的上限。
- 处理：Owner 授权发布 `knowledge.answer-policy@1.2.0` / Catalog revision 3，把最多 3 个授权知识库的共享预算调整为 60 秒；权限、库范围、调用次数、失败关闭、证据与交付规则不变。
- 验证：ADR、Skill Catalog 和合同测试差异已经写入当前工作树；本次收尾没有找到可核验的 9 月 21 日完整测试计数，完整 Gate 状态仍为未验证。
- 下次优先检查：按 provider 单调用上限 → Execution 节点/共享预算 → 线程取消语义 → 端到端交付预算的顺序定位；不要把上层提前取消误写成供应商超时，也不要用无限预算或扩大重试解决。
- 关联：`docs/decisions/2026-09-21-knowledge-skill-cloud-latency-budget-v1.md`、`apps/api/app/application/skill_catalog_provider.py`、`apps/api/app/application/plan_executor.py`。

## 2026-09-22｜prepared vector 重构提前调用 legacy Embedder

- 现象：请求级向量复用接入后，scoped backend 达到 `5902 passed, 39 skipped, 5 failed`；5 项都指向 legacy vector-store 的失败顺序变化。
- 根因：legacy `query(text)` 在数据库/来源过滤和 embedding-space 校验之前调用 Embedder；空集合、错误范围或不兼容空间本应先返回/拒绝，却产生了不必要的模型调用。
- 修复：legacy 路径先读取并过滤范围内可用记录，校验保存的 embedding fingerprint；只有存在兼容候选时才调用 `embed_query`。新 `query_prepared` 接缝继续消费请求级向量。
- 验证：受影响的 vector、failure-order、global-rerank 与 evaluation 套件 `28 passed`；没有完整重跑 scoped backend，因此完整 Gate 未宣告全绿。
- 下次优先检查：引入预计算或缓存时，先冻结旧适配器的“权限/来源过滤 → 空结果短路 → 空间/版本校验 → 外部模型调用”顺序；调用次数下降不能改变失败语义。
- 关联：`docs/reports/2026-09-22-multi-kb-retrieval-performance-batch.md`、`apps/api/app/infrastructure/vector/sqlite_store.py`。

## 2026-09-23｜开关启用但正式问答链未经过策略边界

- 现象：交互式正式聊天成功，配置和健康信息显示 Global 已开启，但 retrieval 事件没有策略/资源选择，Trace 的 rerank/embedding 计数为零，无法形成有效 A/B。
- 根因：正式 Fixed E0 先于兼容 document RAG 分支接管请求，并按库调用 `RetrievalService.retrieve()`；Global 开关只由后面的 `AnswerService` 多库编排消费。
- 修复：在既有 `knowledge_search` 扩展点增加 sealed 请求级多库节点；编译、Tool、PlanExecutor 和 Evidence 都校验精确 source/KB pair、ranking stage 与逐项 lineage。首次 guard 拒绝再修正为“规范排序校验、路由顺序执行”。
- 验证：相关 149 个测试节点和 Ruff 通过；真实登录请求为 3 库、1 个 Tool、1 次全局 CrossEncoder、Retrieval `12,898 ms`，但单样本不作为 A/B/P95/质量结论。
- 下次优先检查：按“正式入口 → feature interlock → compiler/Tool 调用者 → 策略消费点 → Trace 实际计数”核对；不要用开关值、健康页或成功响应代替路径证明。
- 关联：`docs/reports/2026-09-22-multi-kb-retrieval-phase7-ab-acceptance.md`、`docs/decisions/2026-09-23-fixed-e0-request-level-multi-kb-retrieval-v1.md`、`docs/reports/2026-09-23-multi-kb-global-live-diagnostic.md`。

## 2026-09-24｜多文档澄清误用请求级资源并集

- 现象：某个目标缺少文档身份时，旧单目标思路可能用请求级资源并集补齐，导致参数串漏、错误恢复或授权扩面。
- 根因：把 request、goal、subject 和 execution node 的身份混用；澄清前状态又错误承载了可执行授权含义。
- 处理：逐 goal 求解资源身份；未完成目标只持有不可执行授权上界证明、确认过的身份摘要与 scope seal，恢复时重新核验 ACL/Release 并 CAS 推进。
- 验证：多目标 P0 基线约 223 个节点退出码 0，P4w 五文件 `58 passed`；尚未接默认 chat/Execution，不能宣称线上修复完成。
- 下次优先检查：先对照 requirement/goal/subject/node ID，再检查 unresolved goal 是否携带最终 ScopeGrant；任何不确定或 seal 不一致都应继续澄清或拒绝。
- 关联：`docs/api/multi_goal_routing_v1.md`、`docs/plans/2026-09-24-multi-goal-routing-execution-plan.md`。

## 2026-09-24｜资料目录多主题串题与引用错配

- 现象：一个资料清单问题包含 PP、碳纤维和差旅制度时，回答出现跨主题合并、重复总括或文件/页码引用错配。
- 根因：Evidence requirement 过于通用，Analysis claim 没有主题身份，Delivery 再按哈希排序并重复生成摘要。
- 处理：把请求定义为一个目录用途加 2–5 个有序 dimension；claim 绑定 `dimension_id`，每条 claim 只引用同一 KB/Release/文档修订，Delivery 只投影同一 Citation catalog。
- 验证：`test_knowledge_inventory_facets.py` 本次收尾重跑 `7 passed`；完整 backend、真实模型和在线目录未验证。
- 下次优先检查：按“主题维度 → claim → evidence ID → Citation → 文件/version/page/location”逐段核对，禁止前端或 Delivery 二次推断主题归属。
- 关联：`docs/decisions/2026-09-24-knowledge-inventory-facet-answer.md`。

## 2026-09-29｜从仓库根运行 Vitest 被无权限测试临时目录阻断

- 现象：受影响前端定向测试从仓库根启动时，在进入目标测试前被既存、无读取权限的测试临时目录阻断；这不是 `KnowledgeView` 断言失败。
- 根因 / 判断：测试发现范围落在包含历史临时输出的仓库根，而目标前端工程已有更窄的 `apps/web` 工作目录。无权限目录应继续按 ACL 规则保留，不能为跑测试而改权限、取得所有权或强删。
- 处理：保持测试文件和临时目录不变，从 `apps/web` 使用同一前端测试配置重跑目标文件。
- 验证：`KnowledgeView.test.ts` 39 项通过，`vue-tsc --noEmit` 通过；未运行全量 Vitest，也未把根目录发现失败记为产品回归失败。
- 下次优先检查：先确认命令工作目录、配置根与发现范围，再区分“测试用例失败”和“收集阶段访问失败”；只收窄到项目原生工作目录，不用排除规则隐藏真实目标测试。
- 关联：`docs/plans/2026-09-24-multi-goal-routing-execution-plan.md` 的 2026-09-29 P6 批次记录。

## 2026-10-08｜worktreeConfig 缺少主工作树绑定导致 Git 状态命令失效

- 现象：`git log`、`rev-parse` 和 `ls-files` 可读，但 `git status`、`git diff`、`update-index --refresh` 均报 `this operation must be run in a work tree`。
- 根因：`.git/config` 启用了 `extensions.worktreeConfig=true`，主工作树却没有自己的 `.git/config.worktree` 绑定；对象库与索引仍可读，需要刷新工作树的命令无法建立完整上下文。
- 修复：使用 `git config --worktree core.bare false` 和 `git config --worktree core.worktree <仓库绝对路径>` 写入主工作树专属配置；不改仓库文件、分支或索引。
- 验证：沙箱外 `git status --short` 与 `git diff --stat` 恢复，得到 77 条状态和 49-file diff；受限沙箱因绝对路径重入仍需授权执行，不应误判为 Git 再次损坏。
- 下次优先检查：先看 `extensions.worktreeConfig`、主/linked worktree 的 `config.worktree`、`core.bare/core.worktree` 和 `GIT_TRACE_SETUP`；不要重建索引、改 ACL 或 clone 覆盖工作区。
- 关联：[Git worktreeConfig 文档](https://git-scm.com/docs/git-config/2.54.0#Documentation/git-config.txt-worktreeConfig)、`.git/config`、`.git/config.worktree`。

## 2026-10-09｜目的地拒绝被普通模型降级吞掉

- 现象：真实知识问答和订单查询在模型调用前被拒绝，却被记录为 `SEMANTIC_UNDERSTANDING_UNAVAILABLE` / 路由失败，后续检索与 SQL 均未发生。
- 根因：`DestinationDenied` 只继承 `ValueError`，理解层和 RoutePlan 普通异常出口把控制面拒绝当成可降级模型失败；实际 DNS 又把批准域名解析为代理 Fake-IP `198.18.0.110`。
- 修复：让拒绝同时继承 `EgressPolicyDenied` 与 `ValueError`，在理解、路由、聊天出口优先透传；复用 `egress_destination_denied`，只记录异常类型、受限原因码和 HTTP 状态。
- 验证：修复后无业务探针在真实聊天入口返回原原因码，QueryLog 为 authorization、985 ms、未执行/未检索；相关 296 个不同后端用例、Ruff 和 diff 检查通过。
- 下次优先检查：按 DNS/IP → 控制面异常类型 → fallback 捕获顺序 → SSE 原因码 → QueryLog 阶段检查；不要加白 Fake-IP、关闭审核或用 `/readyz` 代替真实请求。
- 关联：`docs/reports/2026-10-09-assistant-availability-audit.md` / `domain/network_policy/targets.py` / `domain/agent_run/understanding.py` / `application/chat_service.py`。

## 2026-10-12｜严格解析器拒绝模型新增嵌套字段

- 现象：已支持的附件分析在路由阶段返回 `MULTI_GOAL_CANDIDATE_INVALID` / `goal_candidates:extra_forbidden`，Execution 和 OCR 均未调用。
- 根因：V2 提示只说嵌套对象“必须含”合同字段，Pydantic 合同却是 `extra="forbid"`；模型可能添加排版或自定义元数据，形成提示与 parser 的共享契约缺口。
- 处理：在共同理解提示中逐个列出 Goal、未映射需求、共享条件、span、subject、constraint、slot 和 deliverable 对象的允许字段；保持严格解析、需求覆盖、授权和后续核验不变。安全诊断只记录固定字段路径、数组位置和错误类型。
- 验证：附件/理解/冻结评估 165 项通过；合成附件成功，私有附件在精确续签许可后完成交付。不能从该结果推导所有模型格式错误已消失。
- 下次优先检查：先确认失败发生在路由、Execution 还是 OCR，再对照提示允许字段与 Pydantic `extra` 策略；不要为恢复一次请求而放宽 parser 或记录模型原文。

## 2026-10-12｜SSE 多帧在一次网络读取中被同步消费

- 现象：后端能看到多个 `answer_delta`，页面仍在长时间等待后一次显示完整正文。
- 根因：多个 SSE 帧可被网络合并到一个 `reader.read()`；前端在同一任务中同步调用所有 `onEvent` 并立即处理 `done`，Vue 没有获得实际绘制机会。
- 处理：服务端唯一出口对已核验正文做可逆分帧；前端跨读取累计字符，在继续消费正文/终态前等待真实 animation frame，Abort 和隐藏页立即解除等待。
- 验证：附件单个 2001-byte read 中形成 67→141→177 字符 streaming 绘制；普通聊天 10 个增量、9 次中间绘制；收尾定向前端 9 passed。
- 下次优先检查：分别记录事件类型/长度/到达时间、`reader.read()` 批次和页面状态绘制；不要用 sleep、随机 typing timer 或未核验模型 token 伪造流式体验。

## 2026-10-12｜并行 Vite 临时服务覆盖日常依赖缓存

- 现象：总览 API 有 7 个趋势点和非空 routeShare，独立临时服务能绘图，但原 5173 页面两张 ECharts 图同时空白并报模块注册/数据 provider/xAxis 错误。
- 根因：多个视觉脚本以不同配置启动 Vite，却共用 `apps/web/node_modules/.vite`；临时服务覆盖运行中服务的预构建依赖，注册模块与消费模块不是同一实例。
- 处理：只在 `server.port === 0` 且调用方未显式设置 `cacheDir` 时使用 `node_modules/.vite-fixtures/<pid>`；日常服务继续使用原缓存，随后强制重建并重启前端。
- 验证：隔离视觉脚本与现有 5173 服务均通过 1920/390、首次/刷新/路由往返检查；前端 131 files / 833 passed，生产构建通过。
- 下次优先检查：先比较 API 数据、canvas 像素和浏览器异常，再核对依赖模块实例与 cacheDir；“代码已注册组件”不能证明运行实例共享同一注册表。

## 2026-10-13｜历史依赖预判复用了完整 RoutePlan 合同

- 现象：独立问候或常识题在当前输入预判后仍进入携带旧历史的 `query_rewrite`，最终显示来源用途拒绝；另一些请求在正式理解阶段因额外字段或类别形状不合法失败。
- 根因：只需判断“是否依赖历史”的模型调用被要求输出完整 QueryPlan；无关字段扩大了格式失败面，失败回退又重新夹带旧资料。
- 处理：预判只输出严格的 `needs_history/confidence`；高置信独立才同步裁剪正文与来源，格式无效/低置信明确终止，正式 RoutePlan 继续由原理解链产生。
- 验证：原账号问候与牛顿问题完成且只携带当前来源；旧图片追问继续保留父来源并正确拒绝。最终分类/映射等多批回归通过，未测分类准确率和长期延迟。
- 下次优先检查：比较模型调用的“实际决定”与输出 schema；若只需布尔判断，不要让它生成下游完整合同，也不要把失败降级成重新发送敏感历史。

## 2026-10-13｜会话绑定在模型回答期间变化导致来源失效

- 现象：已经正确识别为独立问候、零工具直答的请求仍在 `purpose=answer` 阶段返回 `egress_source_denied`。
- 根因：请求开始后会话 answer method/recipient revision 被前端切换；已准入来源与当前绑定不一致，但旧投影把它混为普通来源身份错误。
- 处理：当前会话运行时禁止原地切换方式/模型；服务端在读取来源事实前重核绑定 revision，把竞态明确为 `network_context_changed`，不自动重试、换服务或补发许可。
- 验证：后端相关竞态、HTTP/SSE、QueryLog 和冻结评估 132 项通过；前端锁与生命周期 61 项通过，生产构建、Ruff 与 diff check 通过。
- 下次优先检查：按准入时 binding/recipient → 请求中的 revision → provider 调用前复核 → Error/QueryLog 原因检查；不要把所有出网拒绝都归因于旧附件权限。

## 2026-10-13｜Vite 更新 store 后页面仍持有旧 Pinia 实例

- 现象：窗口已经加载新组件，但运行时诊断仍没有新 `drafts/runs` 状态；普通刷新后跨会话能力看似没有生效。
- 根因：store 模块热更新后，页面继续持有旧 Pinia 实例；组件源码新旧与运行状态实例新旧不一致。
- 处理：store 模块更新触发 Vite 原生完整重载；普通组件更新仍使用 HMR，不迁移运行中请求闭包。
- 验证：独立 Vite 实验修复前复现、修复后通过；重建窗口后诊断为新状态，真实 A/B 会话交错请求均完成并归属正确。
- 下次优先检查：先区分源码模块版本、store 实例版本和页面组件版本；不要把旧实例误判为浏览器刷新键失效，也不要尝试热迁移进行中的请求。

## 2026-10-14｜主体 pending 在普通历史预判前未恢复

- 现象：系统已发出补全公司全称的澄清，但用户只回复全称后，历史预判失败或被当成独立社交问题，原“法人是谁”目标丢失。
- 根因：经过验证的 V6 pending 回复在普通历史预判之后处理；前端又在任意请求返回后清理已提交凭据，路由前失败也会失去续接入口。
- 修复：先验证账号/会话/版本/授权上界，再处理 V6 选项或自由文本回复；路由前失败保留未消费凭据，只有成功恢复或明确关闭才推进状态。
- 验证：真实 `8752bbb9…` → `bcdadace…` 恢复同一 pending/Goal，补全名称后继续原法人问题并完成交付；跨会话、过期、重复和权限变化由回归覆盖。
- 下次优先检查：按 pending 是否 open → 回复分类位置 → 历史预判顺序 → 消费 CAS → 前端清理时机逐项核对；不要把全称文本直接当新问题。
- 关联：`docs/reports/2026-10-12-assistant-availability-audit.md`、`route_clarification_service.py`、`chat_service.py`、`dialogue.ts`。

## 2026-10-14｜单主体恢复文本触发列表意图并放大检索预算

- 现象：单主体法人续答本应使用 15/8/4，恢复后却进入 40/30/30 的列表/介绍预算。
- 根因：主体恢复对所有选择统一追加“分别核验”，共享 classifier 把“分别”识别为 list；纯函数复现从 15/8/4 变为 40/30/30。
- 修复：单主体只追加中立名称说明，多主体才保留分别语义；`RetrievalProfile.effective_limits` 统一部署上限和 Query budget。
- 验证：法人、成立时间、介绍和真实列表/完整表格回归通过；真实续答 QueryLog 为 60/8/4，仍保持 single_fact。
- 下次优先检查：先比较恢复前后 canonical query、query_type 和 effective budget；不要只看最终上下文块数，也不要删除正常的“分别”用户意图关键词。
- 关联：`docs/reports/2026-10-14-simple-fact-budget.md`、`original_goal_context.py`、`retrieval/policy.py`。

## 2026-10-14｜年份误作牌号且显式主体更正被旧历史覆盖

- 现象：`那2024年呢` 被提取为牌号“那2024”；“我说的是宝武碳业”仍继承旧公司的法人问题；模型 pass-through 还可能把成立年份改成公司介绍。
- 根因：共享牌号边界未排除日期后缀；Resolver 没有区分显式替换与答案反馈；模型候选只验形状，没有 canonical raw 原意复核。
- 修复：共享槽位终止边界排除年/月/日，单主体/年份按字面替换旧值；模型输出 canonical 后重走 typed 保真校验，pass-through 只允许首尾空白。
- 验证：年份变体、订单/中文牌号、连续主体切换、答案反馈、相对主体和 invalid typed/JSON/legacy 等 109 项定向通过。
- 下次优先检查：按原始槽位 → 历史继承 → rewrite candidate → canonical raw → typed validation 对比；不要在单一聊天入口补关键词特例。
- 关联：`docs/reports/2026-10-14-query-router-fidelity.md`、`domain/db/slots.py`、`domain/context/resolver.py`、`rewriter.py`。
## 2026-10-15｜HTTP 200 与 retrieval 事件不等于实际检索

- 现象：T03 查询返回 HTTP 200，事件流包含 retrieval，却只有通用路由失败提示和零引用。
- 根因：请求在 `RoutePlanService._build_v3_candidate` 因 `STRUCTURED_FILE_BINDING_UNAVAILABLE` 终止；原外层曾把具体原因压成澄清不可用，实际 `execution_invoked=false`、`retrieval_invoked=false`。
- 修复：保留底层计划组合原因码，增加不含正文的阶段/异常类型诊断；业务补丁继续在独立开关后接入，不能用事件名伪造检索成功。
- 验证：真实桌面请求 `ea5e21bf…` 为 routing reject，0 Execution、0 Retrieval；来源原因码回归 91/91 通过。
- 下次优先检查：业务终态与 reason code → execution/retrieval 实际调用位 → Citation/结果 → HTTP/SSE 外壳；不要先看状态码或事件名。
- 关联：`docs/reports/2026-10-15-chat-avatars.md`、`route_plan_service.py`、`logs/t03-live-retest-20261015/`。

## 2026-10-15｜Windows 长 pytest 临时路径制造存储用例假失败

- 现象：Query/Router 分片全量初跑 7026 项中有 42 项失败，多数集中在硬链接/修订存储，不同业务模块同时报 `WinError 3`。
- 根因：pytest 临时目录层级过长，Windows 硬链接目标路径不可用；另有 1 项 CTX03 是真实共享谓词边界回归，不能把全部失败都归为环境。
- 修复：用短 `basetemp` 原样复核存储失败，按 JUnit class/name 对齐；真实 CTX03 单独修复共享边界并运行相关/evaluation 集，不改存储实现或测试预期。
- 验证：短路径存储相关失败全部通过；最终相关/evaluation 472 项为 441 passed、31 skipped、0 failed/errors。
- 下次优先检查：先按失败簇、异常类型和路径长度分组 → 短路径同用例复核 → 逐项对齐 JUnit → 剩余失败再判代码回归；不能用一次短路径通过代替完整最终 Gate。
- 关联：`docs/reports/2026-10-14-query-router-fidelity.md`、`logs/query-router-fidelity-20261014/verification-summary-20261015.json`。
- 2026-10-21 补证：原全量尝试 2032 项中该存储用例失败，硬链接隔离对照 259 字符成功、260 失败；短 TEMP/TMP 与 basetemp 下原模块 52 项通过。WinError 3 长路径与沙箱 WinError 5 权限分别处理，不改存储实现/断言；见 `logs/dynamic-b0-revision-storage-short.xml`、综合方案 §18.2。

## 2026-10-16｜结构化 Prompt 混入请求身份导致重复提问漂移

- 现象：同一账号连续提问相同内容，发布和预算相同，结构化回答或引用集合仍变化。
- 根因：Prompt 包含每次变化的 request/evidence/subject/claim ID，且结构化模型调用未显式固定温度；另有 source set 本身不一致。
- 修复：结构化调用使用 `temperature=0`，模型侧改用局部稳定别名；解析后回映真实 ID 并重新校验，不能因此放宽 Evidence 边界。
- 验证：核心 153 项、调用方 94 项通过；历史三次请求确有来源集合差异，修复后的真实三次复测尚未完成。
- 下次优先检查：发布/快照 → source set → Prompt 语义输入 → 模型参数 → ID 回映与 Evidence 校验；不要把温度 0 当绝对确定性保证。
- 2026-10-26 补充：附件按随机canonical hash分配别名后再排序仍漂移；先按可信内容/阅读顺序排序再分配E/G、移除非语义附件引用，回映校验不变。verifier联合184/proposer最终170项通过；最新真实内容仍partial，不能追认为全部语义错误根因。关联：docs/reports/attachment-preauth-20261025/REPORT.md。

## 2026-10-16｜SSE 突发批次需要显式让出浏览器绘制机会

- 现象：服务端多帧和网络分块都存在，短回答仍一次性出现在页面。
- 根因：多个 SSE frame 落在同一次 `reader.read()`，前端在一个任务内同步消费并立即处理 `done`，浏览器没有绘制机会。
- 修复：在既有读取循环按累计字符让出 animation frame；不增加 sleep、随机打字计时器、依赖或新事件。
- 验证：合成 HTTP SSE 约 0.5 秒内记录 32 个绘制样本，最终文本逐字一致；真实慢模型体验仍待账号复核。
- 下次优先检查：事件帧 → 网络 read 批次 → 状态更新 → paint 时间；不要只看服务端 chunk 数。

## 2026-10-16｜表格边框对齐不代表表头与内容对齐

- 现象：人员表网格线一致，但姓名内容偏约 41 px，操作列中心偏约 112 px。
- 根因：此前只比较列宽和边框，没有测量非空表头、头像后文字与按钮组的实际坐标。
- 修复：复用共享 padding/avatar-gap 变量并统一操作列居中；断言真实非空行的内容中心，而非空态或骨架屏。
- 验证：1440/1680/1920/390 px、4 条记录、24 个位置均小于 1 px 且无横向溢出；真实账号写操作未验证。
- 下次优先检查：列网格 → 表头内容坐标 → 非空单元格坐标 → 操作组中心 → 窄屏溢出；不要只凭截图边框判断。

## 2026-10-19｜页面全屏背景层遮住 AppShell 主题

- 现象：聊天页和销售 BI 的配色、渐变或装饰与系统其他页面不一致，切换主题后页面仍像独立画布。
- 根因：页面根容器用 `--c-bg` 铺满可视区，覆盖了 AppShell 的 `--app-canvas` 和装饰层；卡片自身表面并没有问题。
- 修复：只把页面级根背景改为透明，让 AppShell 继续拥有画布；消息、输入框、卡片、边框和布局保持原 token，不重建主题系统。
- 验证：两页四套主题、390px、reduced-motion、相关 110 项 Vitest 和生产构建通过；使用模拟 API，真实登录取数未验证。
- 下次优先检查：computed background → 页面根层叠 → AppShell canvas/装饰层 → 卡片表面；不要先复制颜色或新增页面专属主题变量。
- 关联：`docs/reports/2026-10-19-controlled-data-platform-implementation.md`。

## 2026-10-19｜pytest 系统临时根 ACL 造成 setup 假失败

- 现象：角色归档聚焦套 38 项中出现 16 个 setup error，均在业务 fixture 前因 `C:\Users\19161\AppData\Local\Temp\pytest-of-19161` 拒绝访问；另有本地开关意图断言失败。
- 根因：pytest 默认系统临时根被历史 ACL 阻断，测试尚未进入目标逻辑；本地 `.env` 又未显式打开新能力，属于配置意图与实现状态不一致。
- 处理：不改 ACL、不取得所有权、不强删目录；改用仓库作用域的可读 basetemp，并同步明确的本地开关值后原样重跑同一身份和相邻回归。
- 验证：聚焦 61/61、相邻授权/迁移/持久化 115/115；配置、迁移、生命周期和回退断言均进入实际测试。
- 下次优先检查：setup/call 阶段 → basetemp 绝对路径与 ACL → 配置源/镜像 → JUnit test identity；只有同一用例在可读临时根进入 call 阶段后，才讨论产品回归。
- 关联：`logs/role-archive/backend-final.xml`、`backend-verified.xml`、`backend-adjacent.xml`。

## 2026-10-19｜完整分组回归后的失败必须按身份复验

- 现象：单进程完整后端在约 39% 意外退出；三个不重叠分组得到 7561 passed、9 failed、10 skipped。修复九项后，容易误把 85 项复验累加到完整测试总数或写成一次全绿运行。
- 根因：完整覆盖、失败身份消除和最终单快照 Gate 是三种不同证据；复验整文件与原分组存在重叠，工作树又可能继续变化。
- 处理：冻结收集清单和分组顺序，保留每组 XML；按 `classname::testname` 将原九个失败逐一映射到修复后的通过记录，并单独声明复验重叠和当前快照边界。
- 验证：7580 项均有原始结果，九个失败身份未解决数为 0；仍明确标注“不是一次从头到尾零失败的完整执行”。
- 下次优先检查：收集总数 → 分组互斥性 → 原失败身份 → 修复复验身份 → 代码是否再变化；不要把通过次数相加，也不要用局部复验替代发布 Gate。
- 关联：`docs/reports/2026-10-19-controlled-data-platform-implementation.md`、`logs/data-platform-fix/backend-verification-summary.json`。

### 2026-12-11 补充案例：工作簿夹具的保存时刻

- 合法编辑夹具经 openpyxl 保存会自动变更 `docProps/core.xml` 的修改时间，干扰只允许批准单元格变化的包级对照。
- `810804fd` 在测试夹具中复用原件元数据；新增真实修改文档标题应拒绝的反例，生产核验未放宽。`e5ca3301:CHANGELOG.md` 记载该修复点位 API/Web/E2E 通过；本轮未回读原始 CI，且该修复不在 v0.5.2 候选 SHA 的祖先中。
- 复验先定位变动的包部件，再区分测试保存扰动与越权内容，不通配忽略元数据。

## 2026-10-20｜SSE done 已到达但页面仍等待 HTTP EOF

- 现象：服务端已发 done，页面仍显示流式生成；静默连接可能持续等待，失败气泡也迟迟不收尾。
- 根因：共享读取循环仅依赖 EOF 结束，缺少无数据时限；部分失败/拒绝状态未立即映射到 UI 非 streaming。
- 修复：有效 done 后取消 reader；读取设置 90 秒静默计时、来数据重置；failed/refused/error 结束气泡状态，不自动重试。停止按钮阻止表单误提交。
- 验证：前端 147 files / 1140 tests、构建及真实组件合成浏览器通过；真实模型和业务会话未验收。
- 下次优先检查：原始终态事件 → reader 是否退出 → 静默计时 → store/气泡终态 → 按钮是否误触发表单。
- 关联：`apps/web/src/api/chat.ts`、`stores/dialogue.ts`、`docs/plans/2026-10-19-conversation-experience.md`、`logs/chat-stream-frontend-tests-20261020.log`。

## 2026-10-20｜标准报表 sidecar 拒绝网络 QueryEnvelope V3

- 现象：真实标准报告请求在创建报告任务前报 ValidationError：sidecar requires a QueryEnvelope schema。
- 根因：实际网络入口已用 V3，标准 sidecar 和 report-window 执行输入仍限旧版本；不是来源不可用或用户缺槽。
- 修复：按 Owner 批准仅扩大标准 sidecar/report-window 的 V3 接受集合；原 schema、ID、revision、hash、network context 全保留，ad-hoc/inline V3 继续拒绝。
- 验证：边界 55 项、完整合成链 98 项通过；真实探针首次发送前失败，第二次发送 1 次仍在 execution 拒绝、任务 failed，深层原因待确认，业务验收未通过。
- 下次优先检查：入口 envelope 版本 → sidecar 白名单 → report-window 条件 → 全链引用一致性 → 实际请求是否发送；不得重标 V1 绕过。
- 关联：`docs/decisions/2026-10-20-standard-report-network-v3-compatibility-proposal.md`、`logs/integrated-agent-20261020/`。

## 2026-12-09｜澄清续接已保留期间，却在节点凭据结构校验失败

- 现象：销售额续答已保留年份，但预期按来源覆盖判断，原路径在查询凭据校验提前失败。
- 根因：整份 V3 授权上界交给 V1 查询凭据校验，混淆授权范围与单次执行凭据。
- 修复：用节点的授权来源、规则/指标与策略签发窄凭据，再核对已发布来源覆盖；把经校验的诊断码送到 Evidence/Delivery，不降级权限。
- 验证：报告记录 2019 页面续答保留指标并显示覆盖不足，隔离回归覆盖越界无探查/业务 SQL；`sales-provider/final-handoff.xml` 191 项通过。2024 预检超时和后续 Oracle 登录失败是不同观察，正式金额仍未验证。
- 下次先查：已保存条件 → 凭据 schema/节点范围 → 来源覆盖 → 运行回执 → 页面终态。参见 `docs/reports/2026-12-09-conversation-clarification-verification.md`。

## 2026-10-20｜标准报告金额选择器回落到旧版币种定义

- 现象：LF 当前金额指标已经确认 CNY，标准报告仍取到 v1/UNCONFIRMED 定义。
- 根因：报告使用通用 `governed_metric_by_id`，未复用 LF 当前版本的选择规则。
- 修复：调用已有 `lf_governed_metric_by_id`，保留指标版本、币种及 definition hash 绑定，不复制一套选择谓词。
- 验证：聚焦 38、兼容 46、物流探针 2 和编译 6 项通过；这些套件存在重叠，不累加，也不替代财务业务金样。
- 下次优先检查：实际 selector 调用方 → 当前发布版本 → 币种确认状态 → definition hash → 报告消费的指标引用。
- 关联：`governed_standard_report_coordinator.py`、`test_lf_sales_currency_confirmation.py`、`docs/plans/2026-10-19-enterprise-agent-integrated-execution-plan.md`。

## 2026-10-21｜连续执行重新取得完整预算

- 现象：多步 Loop 若每次 dispatch 都进入原调度器新建预算，单个 Step 合法也可能跨 Step 超过 Run 上限。
- 根因：调度器原来按单次执行创建 ExecutionBudgetController，跨次调用没有统一注入原预算权威。
- 修复：在原 PlanExecutor/runtime 接缝注入同一个 Controller/deadline/cancellation，child Batch 保留本次用量、Loop 记录累计，规划调用单独计 Step；终态禁止恢复执行。
- 验证：B4 本地 282 项、相邻 203 项及完整替身传输循环 2 场景通过；真实规划模型未绑定，不计业务动态性验收。
- 下次优先检查：Controller 对象身份 → Anchor/deadline/取消 → 两次 dispatch 用量 → Loop 累计值 → 失败/复用/迟到结果。
- 关联：`execution_loop_budget.py`、`plan_executor.py`、`logs/dynamic-analysis-b4/local-final.xml`、`logs/dynamic-b4-model-loop.xml`。

## 2026-10-21｜半年比较已解析期间但仍缺比较基准

- 现象：明确年份的上下半年已得到全年窗口，却被 comparison_basis 缺失澄清。
- 根因：V1/V2 共用判定只识别独立比较窗口、同比/环比，漏掉原确定性 calendar_half_comparison_year。
- 修复：共享 `_has_resolved_comparison_basis` 复用原时间谓词，不捏造比较窗口、不让模型覆盖时间槽。
- 验证：17 项修前 5 失败、修后全通过；相邻 392、冻结 99 passed/31 skipped。真实入口另缺工具装配，当前未闭环，不能称半年业务已修完。
- 下次优先检查：确定性时间解析 → 基准谓词 → route handoff 优先级 → Goal capability 注册 → 实际工具调用。
- 关联：`resolver.py`、`logs/dynamic-analysis-b0-b1/comparison-basis-after.xml`、综合方案 §18.2。

## 2026-10-22｜OCR 固定图连接探针过早超时

- 现象：回答/结构化探针成功，OCR 固定图在 30 秒 MODEL_PROVIDER_TIMEOUT。
- 根因：ModelAccessProbe 的 OCR 上限写死 30 秒；保留原身份/传输的 60 秒诊断实际 41.469 秒返回精确测试文字，证实时限不匹配。
- 修复：仅 OCR 固定图探针改为有界 60 秒，原精确文字/权限/目的地校验和不自动重试保持；前端按超时错误码提示，不改实际文档预算。
- 验证：修前红例、后端相邻 77 通过；重载后原 connection-tests 固定合成图 passed、765ms、release 未变。不是业务文件/完整发布验收；超过 60 秒仍应按超时拒绝，不保证以后每次都能通过。
- 下次优先检查：具体 purpose/error_code → 探针实际时限 → 同身份单变量有界诊断 → 原 API 正式复验 → 发布记录/有效期。
- 关联：`model_access_probe.py`、`logs/ocr-probe-repair/{red,green}.xml`、`live-after.json`。

## 2026-10-22｜目的地安全拒绝被误报为账号无权限

- 现象：超级管理员模型连接测试显示无权限，失败后还残留“正在检查连接”。
- 根因：审计已通过角色复核后记录 connection_test/started，再 egress_destination_denied；前端把所有 403 映成账号权限。DNS 当时解析到 198.18.0.18，被原非公网策略拒绝，具体代理产品未确认。
- 修复：原页面优先按错误码显示地址/DNS/代理安全拒绝并清除过期进度；真正权限拒绝提示不变，不放宽地址策略或改 DNS/代理。
- 验证：两项发布失败回归先红后绿，原文件 26 项通过、草稿保留且不发布。只确认误报修复，不确认实际网络已恢复。
- 下次优先检查：error_code → 审计 operation/outcome → 当前角色 → DNS/IP 类别 → 目的地策略；不要因 403 直接加权限或重试发布。
- 关联：`ModelConfigPage.vue::displayError/perform`、综合执行方案 §18.15。

## 2026-10-24｜资料报告标签标题与实际正文覆盖

- 现象：10月23日真实source_report引用/hash均通过，Analysis仍报 OFFICE_DOCUMENT_CONTENT_UNCOVERED。
- 根因：实际归一化正文44字、blocks40字，遗漏4字报告标题；任务标签与文档标题职责混用，不是来源事实失配。
- 修复：task_label仅标识任务，document_heading取共享允许标题；标题和正文同从blocks生成，实际内容覆盖门禁不放宽。
- 验证：失败对照保留；source-report-heading真实管理员/员工各9轮，文件/下载/9项拒绝/历史通过，仅合成隔离库。
- 下次优先检查：实际字节提取→规范化全文与blocks差分→允许标题→source/hash/quote，不先扩白名单。
- 关联：`office_dsh_executor.py::authoring_prompt`、`phase1-20261023-source-report-{content-check,heading}/verification.json`。

## 2026-10-24｜Worker断管的可证超时归类

- 现象：Worker等待模型期间退出，宿主stdin write/drain先抛ConnectionResetError/BrokenPipeError，可能绕过EOF退出分类。
- 根因：原exit=124判断只在stdout EOF后执行；未留exit的旧真实失败不能仅凭接近预算追认为超时。
- 修复：仅两类断管有界等待最多1秒，确证124才TOOL_TIMEOUT；取消优先，其他exit/未知保留原异常，finally清理保持。
- 验证：16参数化对照覆盖两阶段/两异常/124/其他exit/未退出/取消，executor60项通过；新真实分类验收未确认。
- 下次优先检查：原始exit与取消信号→断管发生阶段→有界等待→正式清理；不泛化所有异常或增加任务预算。
- 关联：`office_dsh_executor.py::DshOfficeExecutor.execute`、`test_office_dsh_executor.py`、`runtime_baseline_2026-10-23.md`。

## 2026-10-24｜异步历史空态误触发欢迎收栏

- 现象：展开侧栏后切换未缓存历史会话，两级栏意外收起。
- 根因：session ID先更新，消息异步恢复前暂为空；把暂态消息空误当真正欢迎页，不是用户新建动作。
- 修复：只由首次欢迎初始化/成功新建发明确事件收栏，历史切换和草稿编辑保持原状态；不改发送链。
- 验证：延迟历史浏览器修前复现、修后通过；报告记录159文件1412项前端与构建通过，浏览器业务API被拦截，非真实Agent验收。
- 下次优先检查：用户意图事件→异步加载中间态→历史失败/恢复/新建失败，不根据数组为空触发全局界面副作用。
- 关联：`DialogueView.vue`、`AppShell.vue`、`docs/reports/2026-10-23-dialogue-entry-ui.md`。

## 2026-10-26｜新型号不接受旧的 thinking 参数意图
- 现象：glm-5.3 接入受旧的统一 disabled 参数影响；早期供应商拒绝正文未保存，不能重建其唯一根因。
- 根因：共享请求构造无型号兼容分支，探针、已发布生成与 legacy/stream 均沿用 disabled；红例证明兼容缺口。
- 修复：仅 glm-5.3+disabled 转 enabled/low，原预算、权限、TLS、发布控制与其他型号行为不变，不增加通用开关。
- 验证：后端238、evaluation71通过，获准重载后6固定回答/2JSON探针通过；不是发布或业务质量验收。
- 下次优先检查：实际型号/发送体→共享构造调用者→最小红例→加载manifest→原探针，不用旧型号经验覆盖新协议。
- 关联：`generator.py::_apply_thinking`、`docs/reports/model-addition-20261026/REPORT.md`。

## 2026-10-26｜桌面启动误判维护 API 或复用未加载补丁
- 现象：已ready维护Python被判端口占用；桌面“重启”后仍是旧PID，补丁未加载。
- 根因：原识别只认开发venv，后续cache目录前缀也过窄；合法复用no-reload进程本身不重载源码。
- 修复：复用前核验manifest/hash/路径/模块参数/监听树，cache路径限制在批准根下的安全单目录；不强杀、不把维护进程当开发重启对象。
- 验证：同startLauncherProcess重启调用READY/exit0且PID不变，PS回归通过，desktop26与后续10为不同批次；不是用户真实窗口点击。
- 下次优先检查：PID与启动方式→manifest和运行源码→复用还是重载；traceback显示的新磁盘行不证明内存代码已更新。
- 关联：`docs/reports/2026-10-25-desktop-api-reuse.md`、`2026-10-25-attachment-source-dedup.md`。

## 2026-10-26｜Skill 切换后试跑指令串用前一技能
- 现象：切到报告技能仍显示表格默认指令，placeholder也误导输入。
- 根因：共享trial.message与单向默认watch不能区分精确技能版本和用户已清空的草稿。
- 修复：按身份+skill id/revision/hash隔离草稿，同版本刷新不覆盖，清空保留、身份切换清理；未知技能不编造默认指令。
- 验证：57项/3文件、类型与拦截API的Vue浏览器请求捕获通过；没有创建真实Agent任务。
- 下次优先检查：草稿owner/key→空值是否用户编辑→异步刷新→技能/版本/身份切换，不按空字符串反复灌默认值。
- 关联：`docs/reports/2026-10-26-skill-trial-instructions.md`。

## 2026-10-27｜短问句在语义分类前被长度规则误拒绝
- 现象：“你是谁”等不足6字的独立问题直接CLARIFY，无语义调用；真实请求与本地红例一致。
- 根因：context resolver把字符长度当信息完整性，提前阻断真实RoutePlan入口。
- 修复：移除长度拒绝，保留空输入、缺少替换对象/业务槽位及指代规则；独立确定性业务意图仍保留订单号优先级，非空输入不保证能执行。
- 验证：315项隔离回归0失败/错误/跳过；共享加载及企业问题真实检索引用未确认，不能以提示修正冒充业务成功。
- 下次优先检查：原request→context结果→实际语义调用→route→执行/检索/引用；短不是不完整，通用知识回答不自动覆盖受管企业事实。
- 关联：`docs/reports/2026-10-26-short-query-and-enterprise-source-routing.md`、`artifacts/routing-source-boundary-20261026/regression.xml`。

## 2026-10-27｜动态配置开启不等于规划输入已获准
- 现象：销售会话84报DYNAMIC_PLANNING_INPUT_UNAVAILABLE，执行/检索均未调用，不是SQL空数据。
- 根因：dynamic_analysis_execution_v1与business_planning_inputs_v1配置true，但BusinessPlanningInputAuthority未装配，cloud模式也不满足业务规划准入；批准方案要求false，拒绝机制不应拆除。
- 修复：恢复根.env与local YAML两项false；不改数据许可、不回退legacy、不把聊天模型许可借给analysis_planning。
- 验证：最新118项定向通过，与历史50/123有交集不累加；另一启动窗口已加载false的只读取样、独立启动通过。真实销售结果未复验，本轮收尾没有重启。
- 下次优先检查：批准启用条件→提供器及用途授权→根.env→实际进程继承环境；仅改.env不足，健康也不证明业务结果，旧PID维护许可不适用于新进程。
- 关联：`docs/reports/sales-query-session84-20261026/README.md`、同目录`shared-loaded-by-startup-repair.json`。

## 2026-11-02｜附件许可通过后结构化响应仍不完整
- 现象：14:20 请求审计允许外发，文件读取成功，随后 ATTACHMENT_SEMANTIC_PROPOSAL_RESPONSE_INCOMPLETE；许可成功不是分析成功。
- 已证实缺口：共享适配器未处理指定 DeepSeek V4 JSON 请求参数，且空正文判断先于 length 分类；原响应未保留，不能认定网络断流或预算耗尽是原请求唯一根因。
- 修复记录：限定 deepseek-flash/deepseek-v4-pro 的 JSON 模式关闭 thinking；先识别 length 再判断空正文，保留预算与截断拒绝，区分公开提示。
- 验证：报告中修前6项失败、修后199项定向通过；补丁待服务加载和原附件复验，不能称共享故障已解决。收尾未调用模型或重发附件。
- 下次检查：外发审计→读取结果→请求模式/参数→finish_reason与正文→Evidence/Analysis拒绝→实际加载；不凭错误名推断传输断流。
- 关联：`docs/reports/attachment-deepseek-preauth-20261102.md`；精确回退协议补丁不应删除已有外发许可。

## 2026-11-04｜供应商拒绝不能伪装语义不支持
- 现象：47两项覆盖任务无模型判定，原映射却归RESPONSE_INVALID；另一个形式拒绝掩盖了语义误支持。
- 已证缺口：覆盖请求缺显式JSON指令，供应商拒绝未单独分类；原错误正文缺失，不认定指令缺失是唯一根因。
- 修复：补原提示JSON指令，保留PROVIDER_REJECTED；协议修复仅传服务端可信窄校验文本，技术失败不开放内容修订。
- 验证：协议234及反馈127项本地通过，真实复验未做；未声称期间关系漏判修复。原失败和冻结预期保留。
- 下次检查：实际请求→供应商原响应/缺失→协议判定→语义判定→覆盖→实际展示；不能只读最终状态码。
- 关联：`docs/reports/agent-comprehensive-20261102/integrated47-independent-review.md`、`integrated46-coverage-repair.md`。

## 2026-11-03｜工具参数纠错不能代替操作类型纠错
- 现象：37 R2将全新清单送入旧表筛选/追加列工具；修正类型数量后仍列冲突，无新文件。
- 已证实机制：原诊断只给首个参数错误，模型未改变不合适的工具；不能断言这就是全部模型失误的唯一根因。
- 修复：observe_tool保留原诊断/JSON/消息身份，附已有工具合同及条件性下一步；合法编辑继续修参，重建走受控候选核验，不自动改坏参数或放松权限。
- 验证：generated-tool-feedback-37-portable.xml的9个匿名同类用例通过；38集成53通过，真实模型尚未复验，原失败不改判成功。
- 下次检查：用户操作目的→所选工具合同→首次参数偏离→错误反馈→剩余执行边界→实际文件与内容；新建和编辑不能只按文件扩展名归类。
- 关联：`docs/reports/agent-comprehensive-20261102/integrated37-runtime-handoff.md`；预算另按当前合同，不以历史三次限制推断当前源码。

## 2026-11-18｜Windows异步验证设施与产品状态分开
- 现象：默认/Selector/Proactor及socketpair/TCP/AF_UNIX变体无法稳定跑异步Supervisor验证；过长pytest临时路径在状态临时文件写入处失败。
- 根因：验证回执定位到Windows asyncio自管道/IOCP设施限制与路径长度干扰；不是已证实的产品存储或业务根因。
- 修复：仅验证进程替换自管道为连接UDP对并以IOCP完成写回，保持审计钩子；所有`--basetemp`和输出根使用短路径。
- 验证：`verification-receipt.json`记录1 passed/11 deselected；未改生产文件、共享环境、依赖或服务。
- 下次优先检查：先确认环境launcher、路径长度和事件循环，再判断产品链路；不要把事件done或回放当作真实业务验收。
- 关联：`.tmp/verification/supervisor-async-env-research-20261118/`、`.tmp/verification/sv-short/pytest.log`。

## 2026-11-30｜协调阶段误作业务完成与失联状态投影
- 现象：协调器analysis操作期间Evidence被显示completed；进程失联后原journal仍running。
- 已证实局部原因：投影把计划协调阶段的analysis操作当成业务Analysis；持久原状态不能单独证明任务仍有执行者。
- 修复记录：按规划operation归属投影planning；失联读取视图interrupted、未观察业务stage pending，保留原journal和已有失败/取消，不伪造业务完成。
- 验证：repair的projection/final2.xml 21项、async-check.xml 4项均0失败/错误/跳过；对应两源码hash匹配启动记录；本轮仅回读。
- 下次优先检查：原journal→执行者/读取视图→协调operation身份→实际业务stage证据→最终结果，readiness不等于原问题恢复。
- 边界：同次0xc0000005仍native_crash_fixed=false，源码frame不可恢复；最后retrieval.fusion span不是已证实根因，未重发真实问题。
- 关联：`.tmp/verification/supervisor-local-crash/fix-2026-11-30/repair-receipt.json`、`application/orchestration/supervisor_task_plan.py::_supervisor_stage_statuses`。

## 2026-12-03｜持久内部字段进入公开历史DTO导致500
- 现象：共享历史接口连续500，原登录页面历史无法读取。
- 已证根因：sessions._to_message_dto将structured_result内部presentation_access_binding传入严格公开DTO。
- 修复记录：加入既有公开字段过滤集合，保留服务端存储及访问重验，不删历史、不放宽公开合同。
- 验证：报告逐条检查14条真实记录均可生成DTO，记载用户原页面恢复；后续读取/交付回归及原会话刷新一致。本次收尾仅回读，未重启或读DB。
- 下次检查：原接口trace→存储字段与公开schema→过滤边界→完整历史DTO→原登录刷新；历史呈现兼容另在Delivery做窄格式只读投影。
- 关联：`docs/reports/2026-12-03-chat-history-and-output-repair.md`、`api/sessions.py::_to_message_dto`。

## 2026-12-21｜摘要与复制来源超出已展示事实
- 现象：摘要显示4条却带6条来源；筛选后复制全部来源，中断内容附未收到表格来源；部分指标单位重复。
- 已证机制：展示截取与绑定未同步；复制强展并附全catalog；旧格式数值已带单位而渲染再次叠加。原失败保留，未推断其他产品根因。
- 修复记录：planner按所选Claim绑定Evidence；旧plan只读投影选中来源；复制按已交付块/可见单元格引用保留原编号、限制和截止时间；单位仅在渲染入口处理，不改原值/封存快照。
- 验证：delivery-consistency/20261221-a的501后端、367前端、3模拟E2E、2合成实际导出各自通过；两份快照四格式验证，不累加重叠批次。
- 下次检查：核验Claim→节绑定→可见块/单元格→catalog身份→复制/导出；分别覆盖旧计划、隐藏/中断、越界和单位，真实账号/业务/下载另验。
- 关联：docs/reports/supervisor-baseline/2026-12-21-delivery-consistency.md；delivery_planner_v1/answer_view_projector_v1、copyPlainText、report_render_model_builder。

## 2026-12-03｜模型可见材料与候选提交范围漂移
- 现象：10条可见Evidence中1条不属当前单主体，模型反复引用，通用越界反馈后AGENT_NO_PROGRESS；随后组合断言仍被事实核验拒绝。
- 已证原因：观察未复用提交的任务匹配规则；原概况要求未传到主Agent取材入口；主体名称条件也仅在下游暴露。
- 修复记录：观察/提交共用_evidence_matches_task，主体共用subject_label_is_bound，反馈候选序号/引用ID；两个生成入口共用原概况常量，独立事实核验不放宽。
- 验证：报告最终原会话重发3段/1引用、消息complete且日期partial保留，刷新内容/引用/AnswerView一致；最后112项组合回归通过，组间不相加，完整Gate未验。
- 下次检查：原材料/主体绑定→模型实际观察→候选引用/提示→核验拒绝→最终正文/刷新；旧checkpoint不改，重启中断与恢复上下文拒绝另判断。
- 关联：`docs/reports/2026-12-03-chat-history-and-output-repair.md`、`application/orchestration/knowledge_agent_exchange.py`。
