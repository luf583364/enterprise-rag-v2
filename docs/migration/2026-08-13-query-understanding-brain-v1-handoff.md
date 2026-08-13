# Query Understanding Brain v1 交接（2026-08-13）

## 结论

## 统一聊天入口补充（2026-08-13）

交互式对话页不再调用 `/api/workspace/route` 或 `/api/business/analytics`
作为提交前预检。每次用户提问只提交一次 `/api/chat`：`workspace_mode` 只表示
`auto` / 知识偏好 / 经营数据偏好，最终 `GoalRouting -> RoutePlan -> LegacyExecutionIntentAdapter`
仍是唯一的路由和执行决定者。知识检索范围仍会随请求提交，但只会在后端实际选择
知识 Goal 时参与授权交集。

- 开关：`FF_V2_UNIFIED_CHAT_INGRESS_V1`；本地 `.env=true`，示例配置为 `false`。
- 前置：QueryEnvelope、Query Understanding Brain、GoalRouting、ScopeGrant、PendingRouteState 和 RoutePlan 必须全部开启。
- 生效：变更 `.env` 后重启 API；前端需重新构建或刷新。
- 回滚：设为 `false` 并重启 API；旧客户端仍可使用 `/api/workspace/route`，而统一 UI 不会在关闭状态下悄悄降级到双路由。
- 验收：`2024年1月 PP 产品销量怎么样？` 进入描述性分析；`解释牛顿第一定律` 进入 `DIRECT_ANSWER_NO_TOOLS`，二者都不再被前端或旧预检澄清拦截。

查询阶段已经接入专用 GLM-5.1“理解大脑”，并保持原四层主链、RoutePlan v1、SSE 和下游
合同不变。模型只产出不可执行候选；最终 action、Goal 注册、必填槽、授权、资源边界和旧执行
适配仍由确定性代码决定。没有迁移 LangGraph，没有新增资源选择 UI，也没有恢复任何
Shadow / Comparison / Canary / 实验管理能力。

## 开关与配置

- 运行开关：`FF_V2_QUERY_UNDERSTANDING_BRAIN_V1`。
- 根 `.env` 当前值：`true`；`.env.example`：`false`。
- `application.local.yaml` 审计镜像：`true`；`application.example.yaml`：`false`。
- 前置开关：`FF_V2_QUERY_ENVELOPE_V1=true`、`FF_V2_GOAL_ROUTING_V1=true`。
- 专用 provider：`glm-5.1`，temperature `0.0`，thinking `disabled`，JSON object，
  max tokens `1024`，timeout `45s`，retry `0`。
- 密钥继续只从 `${GLM_API_KEY}` 展开；示例和文档不保存密钥。
- 任何开关或 GLM 配置变化后必须重启 API。

开关开启而依赖、GLM key/provider 缺失时，Container 启动 fail closed；不会回退到共享回答
模型。模型超时、非法 JSON、未知字段、非法枚举、低置信度或未注册 Goal 均不得进入业务执行。

## 六类能力与七种处置

| 用户目标 | 注册 Goal |
|---|---|
| 闲聊与不依赖企业私有资料的公开常识 | `conversation.social_reply` |
| 企业内部制度、流程与文档知识 | `knowledge.question_answer` |
| 订单号等业务记录查询 | `business.order.lookup` |
| 描述性业务分析 | `business.descriptive_analysis` |
| 对比分析 | `business.comparison` |
| 报告交付 | `delivery.report_request` |

纯策略的七种 action 为：

- `route`：单一明确且已注册 Goal；
- `route_composite`：现有执行适配器可无损承接的复合 Goal；
- `governed_plan`：新说法经受治理 taxonomy 映射到已有能力；
- `unsupported`：理解明确但当前没有能力或无法无损适配；
- `clarify`：语义或确定性必填槽不足，只问一个最必要问题；
- `reject`：越权或禁止操作；
- `direct_answer_no_tools`：闲聊/公开常识只调用普通回答模型，业务工具为零。

当前明确不支持因果解释。诸如“为什么销量下降”必须识别为
`analytical_delivery + causal_explanation`，Goal 为空并返回 `CAPABILITY_NOT_AVAILABLE`。

## 回滚

1. 将根 `.env` 中 `FF_V2_QUERY_UNDERSTANDING_BRAIN_V1=false`。
2. 重启 API。
3. 验证 GoalRouting 恢复旧 `LlmSemanticUnderstander(self.generator)` 路径。

关闭只恢复旧理解模型，不删除新合同和冻结集，不改变 RBAC、资源授权、行列策略、只读数据库、
Evidence 验证、RoutePlan 或 SSE。旧路径关闭时不会构造或调用专用理解 provider。

## 实际验证

- Query Understanding 冻结合同门禁：`61 passed`。
- RoutePlan + 无侧车 Query Routing + Query Understanding 门禁：`76 passed`。
- 受影响后端集合：`188 passed`（pytest 输出为 188 个进度项，无失败）。
- GLM/prompt/factory/config 定向回归：最后一轮 `28 passed`，此前关联流式测试合计
  `37 passed`；ruff 与 py_compile 通过。
- 全量后端：`1554 passed, 5 skipped, 2 failed`。两项失败均为本次开始前已存在的发布元数据
  不一致：API/CHANGELOG 为 `0.2.4`，README 与前端 metadata 仍含 `0.2.3`。本步骤未擅自修改
  发布版本。
- pytest cache 因本机 `.pytest_cache` 权限产生 warning，不影响测试结果；测试临时目录均使用
  仓库内 `--basetemp`。

冻结集是“确定性处置合同门禁”，不能宣称为模型准确率，也不能单凭 JSONL 声明零工具。
订单号、显式知识范围、相对时间、授权拒绝、解析失败和直答零工具均绑定现有真实集成测试。

## 12 条真实 GLM-5.1 冒烟

输入全部使用虚构企业、虚构产品和测试订单，输出不含 query、密钥或模型原始响应。最终限速批次
结果为 `9/12 PASS`；3 条仅因 `PROVIDER_TIMEOUT` 失败，随后分别单次复核均通过：

- 企业知识：`route → knowledge.question_answer`，14.1s；
- 描述+比较+报告复合：三个 Goal 完整且 `route_composite`，4.1s；
- 因果解释：`unsupported`、Goal 为空、`CAPABILITY_NOT_AVAILABLE`，4.9s。

因此 12 个语义场景均取得过一次符合预期的真实结果，但尚未达到“同一批次 12/12 无超时”；
负责人验收时必须把 provider 延迟稳定性作为独立观察项，不能把单次补跑说成批次全绿。生产仍保持
retry `0`，超时安全闭锁，不在 Query Routing 内隐藏重试。

负责人建议重点抽查：

- “上个月虚构产品甲销量怎么样”是否直接进入描述性分析；
- “分析虚构产品甲本月销量，对比上月并生成报告”是否保留三个 Goal 与依赖；
- 问候和牛顿第一定律是否 `direct_answer_no_tools`；
- 因果解释是否 `unsupported` 而非编造原因；
- “帮我看看那个产品”是否只问对象；
- 超时/非法 JSON、越权请求是否都不调用业务工具；
- 关闭开关并重启后旧流程是否恢复。

## 仍需负责人决定

1. 是否接受“语义 12/12 各自通过，但限速批次存在 3 次偶发 provider timeout”的当前状态。
2. 是否另开发布维护任务，同步 `0.2.4` 的 README、前端 package metadata 与 lockfile。
3. 在真实流量验证前，不删除旧理解路径；待负责人批准后再讨论切流与后续资源自动选择。
