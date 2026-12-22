# 待办展示与刷新续接 v1

负责人于 2026-10-16 授权按交付计划实现，仅面向 PC，不做对照组实验。
本能力位于 Query Routing 既有 pending 扩展点 `query.pending_task_recovery.v1`，前端是消费者。
复用原会话、状态、加密上下文、权限与续接；不增加模型、会话编排、数据库表或运行层。

## HTTP 合同

两个接口均要求交互式登录、`knowledge.query.execute` 和当前会话归属，不接受部署 API-key
代替个人身份。响应禁止缓存。规范类型为 `domain/query_routing/pending_task.py` 与
`packages/shared-types/src/pending-task.ts`。

- `GET /api/sessions/{session_id}/pending-task` 返回 `pending-task-view.v1`：
  enabled、status（none/awaiting_input/unavailable）、task。只有 awaiting_input 有 task。
- task 只有不透明待办引用、revision、Goal 序号/类型/缺项、安全追问、原 expires_at、attempt/
  max_attempts；没有原文、Grant、数据源、密码、token 或 token_hash。GET 不解密上下文。
- `POST /api/sessions/{session_id}/pending-task/resume` 接收引用及 expected_revision，
  成功返回原 `RouteClarificationEvent` 载荷形状。它是 HTTP 响应，不新增或改动 SSE 事件。
- 同源/CORS 明确允许的浏览器来源可以换发；跨站、null 或非法来源拒绝。没有浏览器来源
  头的受信 API 客户端仅接受 JSON 请求。换发不调用模型、检索、SQL 业务查询或任何工具。
- 401/403 为身份/权限/来源拒绝；404 为不可见会话或关闭的换发功能；409 为过期、版本、
  身份、目标或 revision 变化；状态/存储故障为 503。状态未知不能伪装成 none。

## 状态与数据控制

现有 SQLite `find_open` 按 actor/session 查唯一开放待办，并按原规则清理过期状态。
V2 及已有文档/主体续接使用同一版本与身份守卫；旧式非版本化 pending 不被猜测迁移。
重登录、角色/授权修订、发布、配置、能力、业务模型、数据配置或来源版本变化不换发。

换发仅在原状态上 CAS 更新 token_hash/state_hash/state_json，保持原状态 ID、原目标、所有
条件、加密原文、route revision、attempt、expires_at 和原权限上界。旧令牌失效；另一个
标签页用旧 revision 换发失败，须重新读取。新令牌只在当前 Pinia 会话内使用，不写浏览器
持久化或消息历史。后续输入仍走原聊天主链、实时授权及证据检查。

换发审计复用 `pending_original_goal_context_audit`，原因码 `RESUME_CREDENTIAL_ROTATED`，
和状态更新在同一事务内提交，审计失败一起回滚。恢复已有主体选项时，只在交互身份和版本
核验后使用原带审计的解密入口及既有选项投影；其权限、身份和引用关系不重建。

## 开关、依赖与回退

`FF_V2_PENDING_TASK_RECOVERY_V1` 代码/示例默认 false，本地验证意图 true。依赖原
QueryEnvelope、server_session_memory、pending_route_state、goal_routing、multi_goal_route_entry、
route_plan 和 SQLite。API 配置类型、根 env 和两面 YAML 同步，修改后重启 API。

关闭后 GET 返回 enabled=false，POST 拒绝新换发；前端保留原聊天事件产生的有效续接，
已换发令牌仍遵守原 TTL 和普通聊天合同。不删除任务、密文、密钥或索引。没有运行中工具的
断点恢复或后台自动重跑承诺；中断的生成按原错误与消息恢复规则处理。

## 验证

直接验证功能，无模型 A/B：刷新后的原任务续接、非日期缺项、不同 Goal、关闭回退、过期、
重登录/撤权/运行版本改变、其它用户/会话、并发 CAS、无查询、密文不变及审计失败回滚。
桌面端覆盖恢复后携带原待办凭据、身份/会话变更丢弃迟到响应、禁用功能保留原续接。


## 2026-12-18 逐目标分析绑定

普通 LF 补槽在目标状态和加密原上下文保留相同的 analysis_version。旧记录不升级，公开恢复接口保持不变。详见 [RoutePlan v6](route_plan_v6.md)。


H8 的待确认绑定随加密原上下文保存。恢复列表不携带展示凭据或原始绑定，凭据轮换不能证明新状态已经展示。缺少与当前状态匹配的完整展示回执时，要求明确补充，禁止直接确认。参见 [H8 续答合同](route_plan_v6.md#h8-经营回顾建议与续答)。
