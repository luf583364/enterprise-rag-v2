# 受控结果关系 V1

本合同用于现有五层主链中的结果依赖，不新增 SQL 入口，不授权自动发现的关系。任务依据见 [通用任务规划决策](../decisions/2026-11-07-general-business-task-planning.md)。

## 关系与身份

`ResultRelationV1` 的单一实现为 `app/domain/entity_registry/relations.py`。字段包括关系 ID、版本、审批依据、candidate/approved/disabled 状态、来源/目标能力 ID、实体命名空间、等长的来源/目标复合键、两端事实粒度、1:1/1:N/N:1/M:N 基数和最大键数。

正式执行只选择唯一 approved 关系。相同能力之间零个或多个候选分别产生 `RELATION_NOT_APPROVED`、`RELATION_AMBIGUOUS`；不取第一条，不根据列名相似度创建关系。自动发现仅可提交候选，正式发布仍须验证业务含义、键唯一性、基数及来源授权。

关联值只能是非空字符串或整数，保持原类型和字面值，不自动大小写折叠、删连字符或把名称当唯一 ID。名称/别名解析继续使用既有 EntityRegistry；源产品标签到产品主 ID 继续使用已启用的精确 ProductKnowledgeRegistry 映射。关系命名空间不替代权限。

批次、租户/公司、有效日期等属于身份的条件必须进入经确认的复合键或工具合同，不能在后续查询中丢弃。V1 支持等值关系；不能将它解释为已支持任意时间区间连接或未经登记的跨库 SQL JOIN。

## Execution 接线

工具在 `result_relations` 发布关系。`MultiGoalExecutionPlanCompiler` 对业务记录依赖固定 `ExecutionNode.inputs["relation:<parent node id>"]` 为关系内容哈希。无登记关系的业务依赖不执行。编译决策新增可选 `reason_code`；缺省序列化省略，保持原无关系计划的哈希。

`bind_result_relation` 消费现有 `BoundGoalDependency/GoalResultRefV1`，核对实际父节点、request、actor、release、授权哈希、范围、有效期、结果内容和当前来源版本，并重新校验父/子节点授权。多个父节点必须明确选定父节点，不能任意选第一项。相同查询键去重，但保留所有来源记录 ID。超过批准键数返回明确失败，不截断为“全部”。

来源和目的来源各自授权；前一步成功不签发目的权限。源为空时既有调度器不执行依赖查询；失败、取消、拒绝与成功零条保留不同状态。每次补读仍消费原预算并重新检查权限。

## Evidence、Analysis、Delivery

`verify_relation_result` 校验目标键属于实际输入集合、两端粒度内事实不冲突、关系基数成立，输出逐来源记录的目标记录 ID 列表。无匹配的来源记录保留空列表。M:N 必须有明确桥记录粒度，不能把扇出行当新事实。

`ResultRelationProofV1` 固定关系版本、来源 Goal、来源结果哈希和逐记录连接。业务 Evidence 条目新增可选 `relation_proofs`，批次验证依据实际父/子证据重新核对连接；Analysis 传递已验证证明，Delivery 按证明检查依赖，不再写死两个 Goal 名字的组合。无证明字段时序列化省略，保持无依赖旧数据的哈希。旧依赖结果缺少证明时须重新执行核验，不能假造证明。

`sum_at_fact_grain` 是 Analysis 内共享计量函数：显式指定事实键及数值字段，单位来自获准度量合同或记录单位字段。同一事实重复投影只计一次；冲突值、未知单位、混合单位及非法数字拒绝汇总，不隐式换算。当前 PP 月度工具使用吨不构成其它品类的默认单位。

关系证明是内部合同，不向普通答案暴露权限结构；普通答案仍只使用既有引用目录。没有新增 SSE 事件，前端不重新推断关系。

## 恢复、关闭与限制

`GoalRecoveryPolicyV1` 由只读工具登记允许重试的错误码，最多两次尝试。既有执行器保留一次请求级恢复额度，先预留原计划调用预算；权限、范围、歧义及未知错误不得通过重试绕过。它是瞬时故障恢复，不代表已经实现任意工具的自主重规划。

关系绑定复用 `FF_V2_GOAL_RESULT_BINDING_V1`，恢复复用 `FF_V2_GOAL_EXECUTION_FEEDBACK_V1`；产品工具另受 `FF_V2_PRODUCT_LINKAGE_V1` 控制。关闭沿既有兼容路径，绝不降级到不校验关系的查询。配置变更与代码加载须重启对应后端进程。旧 `FF_V2_BOUNDED_GOAL_SELECTION_V1` 保持关闭。

V1 不把当前没有真实明细主键的宽表变成商品明细真值；不发布合成发票/设备关系到生产；不允许模型自写 SQL、改单位、改来源或扩大字段范围。
