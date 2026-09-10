# 任务 5：Query Routing 收敛与兼容执行边界

- 日期：2026-09-08。
- 状态：按负责人“执行任务 5”指令实施；保持既有业务语义、权限和外部合同，不表示生产流量切换。
- 依据：任务 5 执行计划、2026-07-23 Router/Execution ADR、2026-07-26 五层 ADR。

## 决定

`RoutePlanService` 继续拥有唯一正式路由计划。删除已生效计划之外的重复 `decide_route` 调用和无人使用的旧 preview。GoalRoutingService 分开候选准备、确定性裁决、Goal 构造和控制面授权。

Execution 使用 `goal-execution-resolution.v1`：复用旧适配器的完整校验，按 Goal 解析已有执行目标；旧适配器成为同一实现的兼容投影。旧路由标签只用于旧调用协议与 SSE/日志，不是新解析入口的输入。见 `docs/api/goal_execution_resolution_v1.md`。

附件、fixed-E0、sales/logistics primary 已有各自的原生绑定和失败守卫；保持现有主入口的优先级和一次调度，不为了统一类名把它们绕回旧适配器或重做校验器。普通 conversation/document/record lookup 与兼容 business/hybrid 才进入抽取后的绑定解析器。这是对计划 D 的最小实现细化，不引入第二条执行链。

QR 读取同一受控支持声明的可用性事实，不再调用旧标签映射。临时附件声明继续受原功能开关和授权服务约束。声明不授权，不执行工具，不允许把未知或无法完整覆盖的复合 Goal 当作成功。

LF 的语义指标识别与执行 query ID 分离：语义目录只包含当前五个已批准指标及固定月报识别规则；Execution 保留 query ID、输出能力和连接信息。授权服务根据原有来源策略固定相同 profile/binding 版本；同源各 query 的版本必须以定向比较证明一致。保留原有 Envelope 与 grant 各自的版本含义，不在 Execution 重新签发 grant，不新增或修改业务指标、来源授权和版本 DTO。

## 开关与回滚

新普通执行解析入口由 `FF_V2_GOAL_EXECUTION_RESOLUTION_V1` 控制，typed 默认 false，依赖 RoutePlan/GoalRouting/ScopeGrant/QueryEnvelope。开关关闭恢复本任务前的 adapter 接线，保持原有附件、fixed-E0 和其他 primary。配置必须同步根 .env、example 和两个 YAML 镜像；改变后重启 API。

解析只做有界、请求本地校验和固定登记项选择，不调用模型、网络、数据库或历史存储。执行预算/超时/取消继续由已有能力和运行时负责。请求/trace、actor/workspace、完整 Goal 集合、资源、行列策略和版本 hash 必须保持。任何校验或执行失败都不隐式改路，不扩大 scope；沿用现有安全错误码和审计，不另建遥测存储。

## 兼容清单

| 项 | 当前消费者与证据 | 处置 / 复核点 |
| --- | --- | --- |
| decide_route | RoutePlan 关闭路径 | 保留旧路径；主路径禁止重复调用 |
| LegacyExecutionIntentAdapter | 关闭回滚、测试 | 保留最小投影，共用校验 |
| legacy_route_for_goal_types | 冻结评测、smoke 脚本 | 保持映射及冻结文件不变；任务 6 接入前复核 |
| /api/workspace/route | 已注册 API；前端只有封装测试，外部未知 | 保持认证/DTO；外部使用确认前不删除；E 验收与任务 6 开工复核 |
| MainHierarchicalRouter / OperatingAnalysisService | 容器预留实例、独立单测 | 仅清理无运行引用的容器字段，类保留供现有测试/旧服务使用 |
| router_lora | V1 默认配置导入、配置字段/镜像/单测；无运行推理消费者 | 清理 V2 无效配置；V1、模型资产及历史训练材料不变 |
| hybrid | 旧映射允许的 knowledge + order | 明确兼容；正式复合闭环由任务 6 单独验收 |

移除外部接口、修改跨层正式合同或新增业务映射需另附具体审阅，不因本 ADR 默认为批准。当前只移动同一语义/校验和授权策略，不改变两侧现有正式合同。

## 验证

仅运行任务 5 指定功能测试、失败/关闭路径和窄冻结映射检查；不运行全量回归、不推进发布门禁。实际结果写回执行计划。
