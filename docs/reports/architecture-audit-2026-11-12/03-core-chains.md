# 核心运行链路导图

[阅读入口](00-reading-guide.md) · [架构图](02-actual-architecture.md) · [合同/状态](04-contracts-state-config.md)

按用户要求先完成试检索样板，再沿相同格式扩展其它路径。每张卡说明输入、上游保证、关键分支、下游、正常/空/失败返回、状态/副作用、权限/预算和结束条件。共享函数只在一处详解，其它路径引用。**源码可导航不等于该路径已在真实账户下运行。**

|组|从哪条操作进入|完整步骤表及关键卡片|本轮证据/缺口|
|---|---|---|---|
|P1 普通对话/写作/追问|DialogueView发送 → POST /api/chat → submit/_chat → bounded工具选择或委派原runtime → plain chat|[chat-artifacts：P1](functions/chat-artifacts.md#p1普通对话写作追问)，F-CA-01～06；服务端历史见P7|源码存在空EvidencePack的普通生成分支；未新发模型请求，不能证明原故障走了哪支|
|P2a 试检索|KnowledgeView → preview组件 → GET index / POST retrieval-preview → scope/snapshot → retrieve_raw/planner/store → 选择/引用 → JSON|[试检索样板](functions/retrieval-preview.md)，F-P2-01～18|三条同发布只读回放完成；原件、索引、候选、排序已留证；本轮登录API/DOM未验|
|P2b 正式知识问答|agent知识工具 → raw召回/global finalize → Evidence → KnowledgeAgentExchange → Analysis → Delivery|[正式知识交接](functions/chat-artifacts.md)，F-CA-22～25|与P2a共用存储/发布/权限，但不是同一排序和回答过程；模型核验未运行|
|P3 文档到发布|upload → ChangeJob/content revision → publish_pending_content → parse/chunk/build pair → release ready → activate CAS → 新snapshot读取|[runtime-data：P3](functions/runtime-data.md)，F-RD-04～13|MCP/只读DB确认当前目录与发布；没有上传/发布/重建，历史Job不冒充当前实现运行|
|P4 附件/跨文件|原件上传/parse job → manifest/read_attachment → submit candidate → primary dispatch → evidence/analysis/coverage → 按坐标修订|[chat-artifacts：P4](functions/chat-artifacts.md#p4附件分析与跨文件任务)，F-CA-07～15|原件ready、候选submitted、verified和覆盖完整分别判断；没有新上传或模型运行|
|P5 数据问答/分析|聊天query工具/BI结构化入口 → data rule授权 → DbService/Analytics/LF → SQL → ToolResult → 核验/交付|[runtime-data：P5](functions/runtime-data.md)，F-RD-14～20、22|实际DB结果未重查；旧/business JSON接口与/sales-bi不同；MySQL类存在不等于已接通|
|P6 文件交付/修订|bounded export / managed Office / report renderer → 各自产物登记 → 验证/预览/下载|[chat-artifacts：P6](functions/chat-artifacts.md#p6文件生成预览下载与修订)，F-CA-16～21；F-FE-24/25|三族产物的完成/下载条件分开；未生成新文件或运行Office转换|
|P7 状态/多轮/恢复|router/auth → sessions hydration → primary revision协商 → send → history wrap → reopen/owned run recovery|[frontend-state-stream：P7](functions/frontend-state-stream.md#p7-逐步链路)，F-FE-01～09、17～21|primary history=[]与fallback成对历史不同；刷新可能建会话；本轮未登录重开真实会话|
|P8 流式/取消/部分交付|run journal → events → UTF8/SseParser → reducer → seal；取消另发run cancel，恢复读events|[frontend-state-stream：P8](functions/frontend-state-stream.md#p8-逐步链路)，F-FE-10～19；F-CA-02/19|标准心跳不兼容已隔离复现；未取消其它任务；具体用户run因果未知|

## 函数卡片与具体证据

* [P2样板](functions/retrieval-preview.md)：18组，共享检索/权限/排序/引用及UI。
* [P1/P2b/P4/P6](functions/chat-artifacts.md)：25组；31文件579登记符号，80详细映射、499仅登记；源码漂移与补核版本另列。
* [P3/P5与装配](functions/runtime-data.md)：22组；59选定符号中54主体深读、2部分、3仅导航；不要把这些数扩展为935登记项均理解。
* [P7/P8前端](functions/frontend-state-stream.md)：25组；30叶子路由静态导航、25组详细函数/协议卡；951模板事件没有逐项业务验收。

合计90组卡片；一组可含共享小函数，分组之间也可能引用同一个符号，**90不是90个互不重叠函数，更不是全仓函数覆盖率**。不同层次的分母分别保留在inventory及coverage，不相加制造百分比。

## 本轮运行与已有记录

冻结清单在 [scenarios.json](scenarios.json) / [scenarios.csv](scenarios.csv)，共12场景，最多16具体复现请求的边界未变。

|场景|结果|不能推出的结论|
|---|---|---|
|S01 原问词法回放|当前planner/SQLite/制品校验＋原函数体展示排序：20候选→8条；首项母公司bio，主句span有证据|不等于通过真实用户的session guard或当前DOM|
|S02 母公司全称|相同发布20→8，目标母公司片段保留|不等于所有改写、冲突或正式答案验证|
|S03 子公司全称|相同发布20→8，首项中子公司直接span保留|片段同时包含母公司不等于主体错配；需看focus/span|
|S04 混合|没有本轮登录会话；保留历史真实向量响应、模型次数与hash交叉检查|历史两次200均rerank failed；不叫本轮重排通过|
|S05/06 写作与正式问答|已定位真实源码分支，缺可使用的隔离会话/完整请求trace|没有用mock当真实模型/业务验收|
|S07 摄入与发布|只读目录/ChangeJob/DB/制品身份对照完成|旧成功Job只证明既有记录；本轮未执行状态转换|
|S08/09 附件产物与多轮|既有记录只有局部投影，核心链静态已映射，完整原文件→输出→修订→恢复受阻|没有制造文件或把日志的delivery-ready当内容完成|
|S10 心跳|正常start/done、空行对照通过；注释心跳与拆包心跳都抛sse_contract_invalid|已证协议缺陷；特定真实用户run是否被它中断仍未知|
|S11 数据问答|找到旧db/hybrid查询日志，最新所选记录亦非当前源码版本的完整行级证据|不证明当前业务库连通或数值正确|
|S12 取消|源码说明取消请求/协程/底层工作结束的区别|没有主动取消其它任务，运行语义未验|

本轮新业务网络请求与真实模型调用均为0；3个本地检索回放按场景登记，4个parser子例归S10；基础健康/schema/MCP/文件状态只读采集单独记录，没有把它们当成功业务请求。完整当前登录实例端到端轨迹为0/12，受控本地验证覆盖4/12场景；其余有历史/状态证据或真实缺口。

## 阅读时最值得跟住的交接

先沿 F-P2-04→06→09→11→17 看“正确内容进入候选后怎么变成页面片段”。随后沿 F-CA-02→04→19 与 F-FE-10→11→15 看“后台结束、SSE结束、页面结束如何分别判断”。最后看 F-RD-04～13，区分“文件上传完成、索引ready和发布指针切换”。这样能避免用一条局部成功证明整个用户目标完成。


过程偏差：S10纯parser探针在场景JSON冻结前执行，随后如实登记；S01～03在冻结后运行。4个parser输入和3个检索回放合计按7个输入保守记账，失败不扣除。初版场景JSON的中文经PowerShell管道损坏，已按记录的原场景恢复；实际回放脚本是UTF-8且执行了原问，未重跑以掩盖过程差异。
