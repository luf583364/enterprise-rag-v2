# ADR: Goal Registry 与 RoutePlan 领域验证 v1

- 状态：owner 已确认，实施完成
- 日期：2026-07-20
- 所属层：Query Routing
- 扩展点：`RoutePlan` 输出进入 Execution 之前

## 决策

用独立、版本化、客户无关的 Goal Registry 定义“用户要达成什么”，并由纯
`RoutePlanValidator` 在层边界 fail closed。Execution 的能力选择、SQL、数据源适配、
调度与模型参数均不得进入 Goal 或注册表。

首版只注册当前产品已经存在的七类诉求：知识问答、订单查询、描述性分析、比较分析、
社交回复、历史回忆和报表请求。注册表内容参与稳定 SHA-256 哈希，未知字段、重复 Goal、
未知证据类型、版本漂移和未注册 Goal 均拒绝。

阻塞槽位以 `slot:<slot_type>:<reference>` 形式引用确定性解析结果。校验器只验证引用和
RoutePlan 语义，不读取槽位存储；生成这些引用及其完整 Trace 属于 QR-08。报表 Goal 当前
映射到业务域，不重复声明证据，证据由其上游依赖 Goal 负责。

## 数据控制与失败规则

- 注册表不得出现客户名、连接信息、来源绑定、SQL、表字段、工具或模型参数。
- 校验器不访问 LLM、数据库、执行器或 application/infrastructure 实现。
- 注册表缺失、格式错误、版本不一致、阻塞槽位未解析或语义不匹配全部 fail closed。
- QR-07 只构造领域组件，不连接聊天主路径，因此不新增 feature flag。真实 Goal 路由在
  QR-08 通过 `FF_V2_GOAL_ROUTING_V1` 落到运行边界；该开关关闭时旧链保持不变。

## 回滚与替换

当前没有主路径行为需要回滚。删除容器中的 QR-07 构造不会改变旧聊天链，但在 QR-08
接入后必须通过对应 feature flag 回滚，不能绕开数据控制面。客户接入只替换后续数据
adapter/source binding，不复制或修改本注册表的主干处理逻辑。

## 人工 Gate

owner 已通过进入 QR-08 确认：七个 Goal 名称和领域、每个 Goal 的允许/必需证据类型、
阻塞槽位，以及报表 Goal“依赖上游已验证证据、自己不重新取证”的定义。后续变更这些
语义仍需新的 owner 审查，不得通过配置或模型输出静默改变。
