# 订单查询与知识规则的正式组合能力

状态：Owner 于本轮明确要求补齐组合能力，并选择“查询一笔订单，同时解释相关制度或业务规则”为首个真实验收场景。本决定沿现有五层合同实施；运行切换和测试结果另记。

## 问题

旧 hybrid 可以组合数据与文字，但未保持正式数据库资源授权、统一 Evidence 和最终验证。此前修复只能拒绝该旧出口，未实现用户要求的组合能力。

## 实施决定

1. Query Routing 一次读取记忆并产生两个已批准 Goal：`business.order.lookup` 与 `knowledge.question_answer`，各自保留 `standalone_query` 和 EvidenceRequirement。登记 SQL 的确定性订单槽位不能由模型改变。新增执行目标 `knowledge_record`，旧传输 route 仍投影为 hybrid；旧 route 不能反向成为新能力授权。
2. 一个父 ScopeGrant 是两个目标的授权上限；必须同时具备业务、知识功能和对应数据库/知识库资源权。不创建第二授权表、不在 Execution 签发子 grant。选库仍只在该父范围内固定已发布版本。
3. 使用现有 `ExecutionPlan(shape=composite)` 和唯一 PlanExecutor。每个节点固定 capability、来源、知识库范围、Goal 的独立问题和 requirement_ids，这些字段均受计划哈希保护。数据库节点不能携带知识库/附件范围；知识节点不能使用数据库来源。工具只收到从已批准节点收窄的调用上下文。
4. 数据库仍绑定精确 QueryCatalog 项、db_slot 和配置指纹，并在执行前后复验。知识检索仍使用固定发布和原实时 guard。计划或节点替换、错查询、错来源、角色/资源撤销、自然到期、审计失败均明确终止，不能在失败后换源或恢复旧 hybrid。
5. 一个执行批次的两类 ToolResult 进入一个 EvidenceBundle，保留同一父 grant、request、trace 和版本。复用既有 normalizer、EvidenceAssembler 和 sufficiency；不把两个已生成答案拼接伪装成组合主链。
6. 一次 Analysis 在同一输入哈希下组合数据库结构化事实和知识规则候选。数据库记录由现有确定性数值验证支撑；知识模型只接收 DocumentSupport 子集，独立核验相关性、事实和完整引用。AnalysisRunner 从既有 RoutePlan 和原 AnalysisInput 构建不可变 `KnowledgeGoalQueryBindingV1`，将原输入引用、请求/trace、路由哈希与已批准知识 Goal 的 ID/独立问句绑定。候选与语义核验均通过可选端口获得请求局部实例，模型问题只使用该知识 Goal；不改原混合输入、父问题、Goal refs、证据或哈希，不向模型补送数据库行。错输入、路由、Goal 或问句拒绝；缺绑定的组合策略也拒绝；共享实例不得保存请求问句。一个 ClaimVerifier、一个验证快照、一个 CitationCatalog 与 Delivery 产出订单表及规则说明。没有证据证明关联时，不声称该规则直接适用于该订单，不生成无依据的合规结论。
7. 两类目标均为必需。任一必需节点执行失败、证据不可用或核验失败时，明确告知组合未完成，不交付暗示整体成功的结果。权限/审计失败始终拒绝。取消、超时及依赖失败使用既有执行器语义；数据库后台名额保持至读取与审计完成，迟到结果不交付。
8. 本轮完成明确订单与明确规则问题的组合。不依据 SQL 返回值自由拼接新的查询或猜字段含义；需要未登记的“结果字段 → 后续查询参数”映射时给出明确未满足条件，不声称现有 DAG 已具备任意动态工具编排。

## 配置与回退

新增 `FF_V2_GOVERNED_KNOWLEDGE_RECORD_COMPOSITE_V1`，类型与示例默认 false；依赖正式数据库记录、知识语义、GoalExecutionResolution、授权资源选择和已发布快照固定。根 `.env` 为开关真值源，两个 YAML 同步镜像。启用需重启服务。关闭只让组合能力明确不可用，单独订单/知识路径和全部数据控制保持生效，不恢复旧 hybrid 裸数据出口。无需数据库迁移。

## 验收

覆盖真实订单＋规则、只授权其中一侧、节点范围/问题/计划被替换、错库、SQL或检索失败、空证据、审计持久化失败、核验漏引用、撤权与到期、取消与超时、禁用回退。成功结果须有正式订单表和知识规则引用，且实际 SQL/检索次数受原预算限制。功能完成后统一运行全量测试。
