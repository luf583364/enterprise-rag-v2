# ADR：QR-08 Goal Routing 与 AuthorizedScopeGrant v1

- 状态：实现完成，等待 owner QR-08 Gate
- 日期：2026-07-20
- 所属层：Query Routing + 强制数据控制面
- 扩展点：`ContextPacket` 之后、正式 `RoutePlan` 之前

## 决策

顶层记忆只在 ContextPacket 构建时读取一次。`GoalRoutingService` 把该 packet 交给 LLM
形成严格、不可执行的 `UnderstandingCandidate`，再依次经过确定性槽位解析、Goal Registry
验证、ScopeIntent 和 `AuthorizedScopeService`。服务输出内部 GoalSpec、ScopeIntent 与
请求级 Grant，不选择工具、不生成 ExecutionPlan、不检索、不查询数据库、不形成最终回答。

模型只能建议自然语言目标、依赖、实体和时间。订单号等业务标识必须来自确定性解析；
实体必须来自 enabled 注册表且绑定到 enabled 来源。冲突时确定性结果覆盖候选并记录安全
reason code。模型超时、坏格式或低置信时，明确业务标识仍具有最高优先级；已由顶层判定的
历史回忆，以及用户明确选择 `knowledge` 工作区或知识资源的请求，可生成受治理的确定性
Goal。知识降级只生成 `knowledge.question_answer` 候选，仍须经过角色能力和 enabled 来源/
KB 绑定交集；未获授权则拒绝。其余请求澄清，禁止静默调用旧 Router 猜测。

## 授权与数据边界

授权取以下集合的交集：服务端角色能力白名单、Goal 所需能力策略、enabled 来源、enabled
实体绑定、用户请求资源以及 row/field policy refs。请求资源只能缩小范围。Grant 冻结 actor、
role、request/trace、运行版本、Goal、来源、实体、KB/文档/附件和行列策略引用，并带稳定
hash 与过期时间。重试必须引用上一个 Grant hash，且任何授权维度都不得扩大。

当前只批准 Smoke：本地 `application.local.yaml` 使用独立
`agent_run_registry.smoke.yaml`，知识来源 `kb_default` 仅显式绑定合同样例 `kb_default` 与
界面“测试”知识库真实 ID `pdf`；未把同机 `kb1` 自动加入。`sales_smoke` enabled，
`customer_sales_prod` 仍为 draft，实体注册表为空。通用 `agent_run_registry.example.yaml`
不包含本机绑定。QR-08 不连接客户生产库；不同客户只替换受控注册表/adapter，不复制主干
处理逻辑。

## 失败、Trace 与 Replay

- partial 只保留获准 Goal/资源并输出安全 limitation code；不得列出被裁剪资源。
- denied 清空所有授权维度并统一输出 `SCOPE_NOT_AVAILABLE`，不区分角色拒绝还是绑定拒绝。
- 普通 Trace 仅保存候选/槽位/Grant 的 hash、ref、count、version、reason 和 status。
- Replay v3 的候选正文是独立受限字段；只有显式投影后才加密写入，读取继续强制能力、
  purpose 和持久审计。

## 开关与回滚

- `FF_V2_GOAL_ROUTING_V1`：默认 false；关闭时在模型调用前退出。
- `FF_V2_AUTHORIZED_SCOPE_GRANT`：默认 false；关闭时不调用授权服务、不签发 Grant。
- 本地 `.env` 两者为 true，`.env.example` 和 example YAML 为 false；修改后重启 API。
- 服务已在 Container 注册，但聊天主路径仍由旧 Router 执行。QR-10 完成 Shadow 比较且
  owner 批准前，不得在 QR-11 切换主路径。关闭两个开关不会改变现有 RAG、业务查询、
  日志、SSE 或数据控制。

## Owner Gate

owner 必须逐项确认：

1. `viewer`、`analyst`、`admin` 的能力白名单是否符合试点职责。
2. `kb_default`、`sales_smoke` 的 enabled 状态和所有 row/field policy refs 是否正确。
3. `entities: []` 是否符合当前 Smoke 阶段；客户实体映射必须现场确认后才能启用。
4. partial limitation 和 denied `SCOPE_NOT_AVAILABLE` 是否满足产品提示要求。
5. 未授权资源不出现在结果、普通 Trace、错误文本；真实试点还需做时间侧信道观测。

Gate 未通过不得进入 QR-09/QR-10 流量验证，也不得启用客户生产来源。
