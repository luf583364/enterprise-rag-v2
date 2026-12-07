# enterprise-rag-v2 实际架构调查｜2026-11-12

本轮已停止追加功能修复，保留工作区既有修改。交付的是一份从页面、API、Container/registry到工具、状态、数据与交付的可导航地图；不是系统稳定性证明，也不是新一轮重构计划。

交互浏览（2026-11-13 补充）：[打开可点击的架构关系页面](2026-11-13-architecture-explorer.html)。三个视图包含 36 个模块；点击查看职责、上下游、71 张函数卡片及 109 处源码定位，展开可读审计保存片段。页面离线可用，当前源码与快照的差异单独标记；不代表重新执行了业务链路。[页面验证记录](2026-11-13-architecture-explorer-check.json)。

验收评审（2026-11-13 补充）：[《验收架构取证包 v1》](2026-11-13-acceptance-architecture-evidence-v1.md)，按0—7节组织部署、四条时序、契约、权限、状态/存储、真实日志与差距，附96张表和152个开关。它保留未验证项，不代替当前实例端到端验收。

目前最重要的三个结果：

1. **发现并隔离复现一个共享SSE合同缺陷。** 后端注释心跳`: keep-alive`会被前端当成“缺少event字段”拒绝，完成事件可能到不了页面。源码与纯parser运行一致；尚未将它绑定到用户某次真实失败。试检索用JSON，不经过该parser。
2. **当前词法只读回放没有复现原问的旧失败。** 同一pdf发布的2748条索引、原件hash与目标片段均核对；三问回放保留母公司/子公司原句。缺当前登录页面请求与DOM证据，因此当前试检索故障诊断仍未完成，不能沿用旧报告100/100或据回放宣称修好。
3. **系统有多个不同的“完成”判定。** run completed、内容limited、Office后台succeeded、artifact ready和前端done各属不同责任方。上传成功也只产生候选内容，最终发布另经索引构建和CAS。多处症状不能只改一个状态标签。

## 先读哪里

|顺序|文档|能回答什么|
|---|---|---|
|1|[实际架构](02-actual-architecture.md)|现在有哪些运行组件、真实装配关系和业务路径|
|2|[试检索样板](functions/retrieval-preview.md)|原件→发布→候选→排序/摘录→引用→页面在哪一步变化|
|3|[核心链路总入口](03-core-chains.md)|P1～P8分别到哪张步骤表、函数卡片和证据|
|4|[合同、状态、配置](04-contracts-state-config.md)|哪些字段/版本被传递，谁判断完成，取消和错误如何传播|
|5|[问题与三个工作包](05-issues-and-work-packages.md)|已证实什么、哪里仍未知、下一步最小修复/验证是什么|
|6|[清单与基线](01-inventory-baseline.md)|覆盖分母、源码漂移、运行身份、排除范围与工具限制|

建议先看函数：`run_retrieval_preview`、`RetrievalService.retrieve_raw`、`RetrievalPlanner.plan`、`rank_preview_candidates`；再看`bounded_agent_online.observe/execute`与`SseParser.feed/parseBlock`；最后看`publish_pending_content/activate_release_cas`。具体行号和hash都在卡片/符号索引，避免只凭函数名称判断行为。

## 证据与统计

* [baseline.json](baseline.json)：31,523项初始工作区状态、9,560份文件摘要；原分支/HEAD与既有删除均保留。另见[结束漂移核对](evidence/source-drift.json)。
* [inventory.json](inventory.json) / [CSV](inventory.csv)：全仓入口与分工目录；[relations.json](relations.json) / [CSV](relations.csv)区分导入、装配、调用、数据与事件关系。
* [coverage.json](coverage.json)：309/309公开API操作匹配源码handler；30/30叶子路由静态导航；90组核心函数卡片。上述数字不等于每条功能运行过。
* [scenarios.json](scenarios.json) / [CSV](scenarios.csv)：12个冻结场景，4个有本地受控运行，当前认证端到端0/12；剩余状态与阻塞逐项列明。
* [证据索引](evidence/index.json)：每份证据的用途、来源、hash及历史/本轮区分。源片段完整文本只在忽略的本机验证目录，报告保留必要身份和摘要。

细节附录：[普通对话/知识回答/附件/文件](functions/chat-artifacts.md)、[摄入发布/数据库/装配](functions/runtime-data.md)、[前端历史与SSE](functions/frontend-state-stream.md)、[试检索](functions/retrieval-preview.md)。

## 真实连接与边界

试检索与正式问答共用SQLite召回、固定发布、权限复核、来源lineage和部分HTTP传输；试检索的简称优先/摘录不等于正式问答的Evidence/Analysis。对话发送与恢复共用SseParser，心跳修复应落共享机制。附件、Office与报告都能交付文件，但下载授权/版本/终态并不相同，不能机械合并。

工作台端口与公开schema已确认；后端完整加载身份未确认。审计期间其它会话仍在写源码/运行请求，已单独标出，不把这些请求算成本轮执行。未读密钥、未更改配置、未重启、未发布、未重建索引、未运行无关全套测试。

**状态分别是：清单已交付；核心静态地图已交付且保留外围未知；运行核对部分完成；SSE缺陷已证，当前试检索根因未完成。** 后续仅建议三个包：共享SSE注释处理、当前登录实例试检索闭环、同一长任务的内容/文件/恢复终态核对。本轮到此停止调查范围内的新增工作，不自动进入修复。
