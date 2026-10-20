# 普通业务分析的网络入口 V3 兼容修复

负责人在本轮故障修复中进一步要求“还需要解决最后输出正确的结果”。本增量针对普通聊天的受控分析入口，沿原五层链路恢复既有能力，不变更指标、日期口径、数据来源、授权、模型用途或外发范围。

## 已验证故障与最小范围

16:17 请求 `5ab65785-9ba1-4b43-8646-d55df68e3101` 已完成路由，执行输入拒绝 `query-envelope.v3`。随后错误收尾重复发送 start，SSE 守卫中断，页面只收到失败进度且继续计时。日志位于 `logs/desktop-runtime/20261020T081627Z-11804/`。

标准报表修复只覆盖 report-window；本增量覆盖普通 inline 分析。不能把 V3 伪装成 V1：必须保留 network context 和完整 canonical hash。必要修改点：

1. `GovernedAnalyticsExecutionInputV2` 接受真实 V3 引用，保留请求 ID、授权、数据版本、行列策略及参数闭包检查。
2. 原 Artifact registry 注册精确 `QueryEnvelopeV3` codec，复用身份、hash、读写阶段和作用域校验；聊天 primary 按实际 schema 存储。
3. 仅当前 `AgentRunStateV4` 接受 V3 引用，旧 StateV3 不扩大；状态与 request hash 必须一致。QueryEnvelopeV2 和未知版本继续拒绝。

这些是既有 Query Routing → Execution 合同的版本兼容修复，不建立新编排、记忆、工具或通用版本转换。共享 Execution 校验点保留另一窗口已完成的标准报表能力；其余报表/SQL 修复不覆盖。当前进程加载须核对其他窗口任务，不能擅自打断在途验收。

## 验收与回退

- 复用真实 RoutePlanService、primary、artifact resolver、五层节点、PlanExecutor、受控工具、Evidence、Analysis 和 Delivery；仅语义模型输出及底层 SQL 使用合成夹具。
- 覆盖年度销售额、月度订单数、实际应付和物流；核对月份行数、确定性总额及原 V3 hash。篡改 network context、错误身份/hash、未知版本仍拒绝。
- 复验 V1、结构化 BI、标准报表及 SSE 错误收尾；真实请求最终结果与受控接口同期间、同单位、同版本对照。合成结果不冒充真实销售数据。
- 不新增依赖、配置或开关；沿既有网络入口和销售/物流分析开关。后端需重载，前端刷新。回退仅撤销本增量，不整文件恢复或撤销另一窗口修改；保留原始产物，不承诺旧代码可回放新 V3 产物。

实际测试、加载与真实验收结果续记在 `docs/plans/2026-10-19-conversation-experience.md`。尚未完成真实结果核对前，不标记业务问题解决。
