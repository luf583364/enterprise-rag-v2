# 问题地图与最多三个后续工作包

[阅读入口](00-reading-guide.md) · [试检索样板](functions/retrieval-preview.md) · [场景证据](scenarios.json)

本轮停止在诊断交付，不进入业务修改。已证缺陷、当前现象、历史证据和设计差异分别标记；共同机制按一组记录，不用多个症状凑缺陷数量。

## I-01：SSE注释心跳被解析为协议错误

**分类：已证实合同缺陷（源码＋隔离运行），具体用户故障归因待验证。**

* 现象与影响：正式聊天/owned run事件流如果出现只有注释的心跳块，前端会提前返回失败，后续done未被交付。它不是试检索普通JSON失败的原因。
* 预期依据：bounded_agent_online按15秒无业务事件发送合法注释心跳；接收器已跳过冒号内容，但不应把整个注释块当成缺event的业务事件。后端测试也期望该心跳。
* 首个偏离：`SseParser.feed`将comment-only块送入`parseEvent/parseBlock`；后者跳过注释后因eventName空抛`SSE block missing event field`。上游字节正确，偏离先发生在客户端块分类，不是模型输出。
* 传播：streamChat捕获契约失败→runChatTurn failed并保留已有文字→页面封为错误；后台run不必同时停止，可能造成“页面失败、服务端继续”的不同状态。
* 复现：本轮纯parser输入start→`: keep-alive\n\n`→done，以及心跳拆分跨网络chunk。两者失败；start/done与纯空行保活对照通过。未启动后端、未发HTTP/模型请求。
* 证据：[原始探针结果](evidence/frontend-parser-probe.json)、[可复现脚本](evidence/frontend-parser-probe.mjs)、F-FE-10～14、F-CA-02。探针记录了参与文件hash。
* 最小修复建议：共享parser按SSE规则忽略纯注释块，仍严格验证真正event/data；不在单页面catch中吞掉全部错误。
* 待补：一个发生至少15秒静默的真实聊天request/run的原始字节与UI结果，确认是否是用户当前某次失败的共因。

## I-02：原试检索故障的历史与当前结果不能混为一版

**分类：历史故障有证据；当前同症状根因诊断未完成。版本/加载一致性存在已证缺口。**

* 用户给定现象：原问“介绍一下东华能源？”试检索失败。附件未提供修后最近一次时间、模式、request_id和实际返回；本轮已提出一次精确澄清，调查没有等待而停止。
* 历史事实：11月11日报告及原始阶段追踪显示母公司资料存在于子公司项目文件、进入候选，词法相关性及同分摘录可把子公司/无关首段显示在前；混合曾超时。11月12日报告记修后两次真实向量200，但均rerank_status=failed，后来宣称工作台已加载。
* 当前事实：原件revision hash与manifest吻合；真实发布制品重验通过，2748条；S01～03本地回放同一release的20候选→8条，目标主体span可见。首条chunk `54a4365eb8d54729aa6e9e1cec612c1d:prose:6` 中包含双方介绍，主体必须按原句span判断，不能按文件名排除。
* 第一个当前异常位置：**没有证据确定**。本轮确认到了原件→发布索引→候选→当前排序/摘录函数；当前认证API/用户DOM之间未完成闭环。不能沿用旧阶段认定当前同根因仍在，也不能用回放宣称真实页面已修复。
* 版本差异：旧provider验收绑定的5份关键源码hash只有governed_http仍匹配当前字节；当前Vite确实提供新组件，后端公开schema匹配，但health版本0.0.0不是源码身份。审计期结束快照发现15个既有文件内容漂移（8生产、6测试、1合同）。这些差异不自动证明某补丁错误，却使旧“100/100”不足以验收当前实例。
* 已排除范围：在本轮固定pdf发布/这3问条件下，不支持“原件完全没有母公司资料”“资料没有进入发布索引”“当前词法候选完全召回不到”三种解释。未排除当前账号范围、实际加载、模式、前端缓存、向量/重排与并发预算差异。
* 证据：[回放](evidence/retrieval-readonly-replay.json)、[MCP目录](evidence/mcp-pdf-catalog.json)、[历史hash核对](evidence/historical-provider-crosscheck.json)、[HTTP加载](evidence/http-readonly-probes.json)、[历史报告](../2026-11-11-retrieval-preview-root-cause.md)、[修复记录](../2026-11-12-retrieval-preview-repair.md)。历史来源注明历史，不充当本轮运行。

## I-03：任务、内容、文件和页面有多种终态；当前长任务诊断需绑定同一run

**分类：源码确认的状态差异＋待验证运行假设，不是已证实的统一根因。**

* 事实：run completed可与view/task limited共存；Office聊天done可只表示创建后台任务；bounded已注册文件可在run失败后下载，Office必须succeeded，report须ready并匹配revision/hash。某些GET会恢复过期job或生成派生文件。
* 记录线索：已有日志中出现AGENT_NO_PROGRESS、REQUEST_OUTCOME_PENDING和DELIVERY_PLAN_READY；这些字段来自不同request和时点。本轮未据此认定用户任务失败或内容正确，也未把正在发生的其它运行计入审计请求。
* 控制事实：BoundedChatAgent图递归上限是sys.maxsize、新run deadline=None，仍有取消、无进展检测、具体模型调用预算和权限检查。是否满足批准的整任务消耗策略需合同与真实run核对，不能仅据“bounded”名称推定硬总时限，也不能擅加限额。
* 当前最早偏离：未定位。需要同一run的原要求、每次工具结果、修订轮、coverage、verified view、产物hash、journal终态和页面恢复共同判断。
* 共享影响：BoundedChatAgent、模型适配器、Memory/Delivery collector、run store和前端parser都服务多个业务目标；只修某个页面显示或强行把limited改completed会掩盖内容缺项。
* 证据：F-CA-02/04/14～21，F-FE-15～25，[选择性运行记录](evidence/runtime-logs-selected.json)。深层格式/模型provider未全验，不能断言系统稳定。

## 其它事实，不增加优先工作包

* `/business`当前走兼容JSON分析，企业授权条件开启时明确拒绝compatibility source；`/sales-bi`、`/logistics-bi`与聊天查询工具是不同入口。未取得用户预期与实测，列设计差异。
* Settings.flags与缓存Container刷新时点不同；源码表明有失配可能，无当前具体失配trace，列运行版本核对项。
* MySQL模块存在不代表当前受治理执行资格；本轮未访问外部业务库。不要以mock成功签收数据库问答。
* 依赖边、文件长、目录与五层不一一对应是结构事实，未被本轮证据证明为故障原因。

## 最多三个优先工作包

|优先级 / 工作包|最小变更或验证|影响范围与验收|停点/回退|
|---|---|---|---|
|1. 修复共享SSE注释块处理|依据I-01在共享parser修正纯注释/空data边界；保留其它契约错误拒绝|所有streamChat消费者及恢复events；正常、空行、注释、跨包、多注释/CRLF、错误业务事件、done前EOF；再一条真实15秒静默对照|未授权本轮修复；后续只回退parser及相应测试，不改模型、业务内容、后端终态|
|2. 闭合试检索当前实例证据|用已有授权登录会话固定账号/KB/release/源hash/当前配置，原问词法与混合各一次，保存请求→候选→返回→DOM；若通过就不追加排序修复|共享SQLite/发布/权限/HTTP路径与preview专属排序分开；母公司/子公司原句、两路rank、rerank状态、8条配额和引用同源均核对|先验证后决定是否改代码；不换发布、不重建索引、不追加无辨别力模型请求|
|3. 同一长任务的终态和修订核对|选一份已有授权附件/产物run，固定初始要求及版本，串起工具回执→coverage→verified view→文件hash→下载→重开会话；核对源码漂移后的加载身份|P1/P4/P6/P7/P8共享编排；内容正确/缺项、partial、cancel、download readiness分别验收，必要时只修首个已证明偏离|此时仍是验证包；没有同run证据不做重构，不统一不等价终态，不自动扩大到所有模型和格式|

本轮结论：架构地图与核心静态链路已交付；运行核对有明确范围；I-01已隔离证实；附件所指当前试检索故障仍为**诊断未完成/认证运行证据受阻**。这比把历史成功、当前源码和另一账号的输出拼成“全部完成”更准确。
