# Goal Execution Resolution v1

任务 5 的内部 Execution 绑定合同。现有 QueryEnvelope、RoutePlan、ScopeGrant 和 SSE 字段不变。

输入：已校验 RoutePlan、其完整 QueryEnvelope、同一 AuthorizedScopeGrant；固定时钟和 RoutePlanValidator 由容器注入。禁止以 route 字符串、模型 candidate 或任意客户端元数据替代。

输出：`schema_version = goal-execution-resolution.v1`，执行目标 `target`，按原始顺序保留的 `goal_ids`，以及旧执行绑定已有的请求/trace、actor/role/workspace、RoutePlan/grant hash、release、能力/来源/实体、KB/document/attachment、行列策略、profile/binding 版本、时间边界和安全原因码。输出不含 SQL、物理字段、凭据、文档正文。

目标是内部已存在服务的绑定 ID，不是新工具权限：conversation、document、record_lookup、business_analysis、legacy_hybrid。具体 capability allowlist 仍来自 grant，不能凭 target 签发权限。全文/定向附件和 fixed-E0 等原生 primary 继续在同一聊天入口使用各自正式 scope/query-spec/compiler 合同，不转换成这一兼容族绑定。

2026-09-11 增加 `knowledge_record` 目标，受 `FF_V2_GOVERNED_KNOWLEDGE_RECORD_COMPOSITE_V1` 控制，仅匹配 `business.order.lookup` 与 `knowledge.question_answer` 的两个正式目标。共用原父 grant 和节点收窄的工具调用，产出一个验证结果。传输 route 仍为 hybrid；从旧 route 反向转换只会得到 legacy_hybrid，不能推断新能力已经授权。关闭组合开关而保持企业授权时明确拒绝组合，不调用旧出口。完整边界见 `../decisions/2026-09-11-governed-order-knowledge-composite.md`。

所有旧 adapter 校验必须保留，包括请求与 Envelope hash、有效期、grant ref/hash、身份/角色、控制面版本、完整 Goal 集合、每个 Goal 的能力/实体、资源意图交集、workspace、scope outcome/limitation 和时间冲突。失败沿用稳定拒绝码，终态不执行工具；异常不触发隐式降级。

旧 `LegacyExecutionIntent` 只投影为 `doc/db/hybrid/chat/business`，沿用现有原因码以保持 SSE/日志兼容。新入口按 target 调度；关新开关时仍使用旧投影对象。两个对象共享同一校验实现，禁止维护两套授权谓词。

内部绑定只在当前请求使用，不持久化、不提供新 HTTP API。对应的 TS 合同只用于契约同步，不交给前端决定路由或权限。未知字段拒绝，版本和完整 Goal 身份必须保留。


## 2026-12-18 逐目标分析绑定

逐目标执行可接收 v6 并校验当前 Grant、授权范围和计划摘要。新版校验失败即停止，禁止退回文本选取。详见 [RoutePlan v6](route_plan_v6.md)。
