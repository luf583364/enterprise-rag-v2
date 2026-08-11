# Operation Snapshot v1（Batch A）交接

日期：2026-08-10

## 验收结论

Batch A / Task 1～6 已完成。管理端请求诊断现在优先读取后端生成的五层
`OperationSnapshotV1`，能够显示 Query Routing、Execution、Evidence、Analysis、Delivery
各层的状态、权威性、安全指标、可用性和审计摘要；缺失数据保持显式 `partial`、`legacy_only`
或 `not_recorded`，不会由前端伪造成真实五层成功状态。

本批只增加管理员只读投影和现有诊断页消费，不改变五层运行时主链、聊天、SSE、Citation、
消息持久化或生产数据。实现已于 2026-08-11 随提交 `025bdec` 纳入当前短期分支，尚未推送；
是否合并、切流或进入后续批次仍需 Owner 决定。

## 接口与运行条件

- 详情接口：`GET /api/admin/operations/requests/{request_id}`。
- 列表入口：继续使用 `GET /api/observability/queries`；前端入口为 `/admin/traces`。
- 权限：必须同时通过已认证身份与管理员角色校验。普通用户、匿名请求以及仅携带部署
  `X-API-Key` 的请求均不能读取快照。
- 必需开关：`FF_V2_UI`、`FF_V2_OBSERVABILITY`。
- 当前根目录 `.env`：两个开关均为 `true`。
- `.env.example` 与 `application.example.yaml`：两个开关均为安全默认 `false`；
  `application.local.yaml` 的本地验证镜像均为 `true`。
- 本批没有新增 `FF_V2_*` 开关；YAML 仍只是审计镜像，实际启用状态以 `.env` 为准。
- 修改代码或开关后必须重启 API；非 Vite 热更新环境还需重新构建并重启 Web。

## 读取与失败语义

快照以 Query Log 为必需锚点，并只读聚合已有 Audit、Span、Evidence、
Execution/Evidence Comparison、Analysis Shadow 和 Delivery Shadow 安全投影。可选来源缺失或
读取失败时返回带 availability 的部分快照；Query Log 不存在时返回不枚举内部信息的安全 404，
服务未装配或依赖开关关闭时返回安全 503。

前端按以下规则处理：

1. 成功时渲染固定五层顺序和 `primary`/`shadow`/`legacy` 权威性；
2. 401/403 显示权限不足，不读取或伪造受限内容；
3. 安全 404、503 或网络失败时才显示 `Legacy QueryLog 推导视图`；
4. Legacy 时间分配明确标为兼容推导，不代表真实五层状态。

## 安全审查

- 新响应合同 `extra=forbid`，artifact、metric、source、status、authority 和 reason code 均受
  闭合枚举或格式白名单约束。
- 响应与前端 Operation Snapshot DTO 不包含 `query`、`answer`、`sql`、`prompt`、
  `credential`、`raw_row`、`connection` 或自由 `metadata`。
- request ID 使用有界安全字符集校验，不进入 shell、路径拼接或自由模板。
- `OperationSnapshotService` 构造器只有 Query/Audit/Span/Evidence/Comparison/Shadow Reader
  和时钟，没有 AnswerService、检索器、数据库工具、LLM、Replay 解密器或 Delivery emitter。
- 管理 router 使用 `require_authenticated` + `require_admin` 的真实会话管理员边界，并受
  UI/Observability 双开关约束。
- 前端客户端为 session-only：保留登录 Cookie，同时主动剥离兼容层或调用方注入的
  `X-API-Key`。
- 没有修改 SSE 事件 schema、共享事件类型、前端 SSE parser、Citation 映射、数据库 schema、
  Alembic 或依赖清单。
- 人工安全审查未发现 Critical、High 或 Medium 级问题。

## 验证结果

| 验证项 | 结果 |
|---|---|
| 后端 Operation Snapshot + Graph/Trace/P7 定向回归 | 60 passed |
| 前端 API、两组件与 Trace 页面定向 Vitest | 15 passed |
| TypeScript（`npx vue-tsc -b`） | passed |
| 前端 ESLint（零 warning） | passed |
| `pytest tests/evaluation -q` | 51 passed, 31 skipped |
| Task 5 生产构建（`vue-tsc -b && vite build`） | passed，2643 modules transformed |
| 人工权限、字段白名单、副作用、开关与 SSE/Citation 检查 | passed |
| `git diff --check` | passed |

仓库没有 `npm run typecheck` 脚本，因此 Task 6 使用其等价底层命令 `npx vue-tsc -b`。本次
没有宣称运行后端全量 `pytest`；验收范围是计划规定的后端定向集、前端定向集和完整
`tests/evaluation`。

## 回滚

首选无数据破坏回滚：

1. 前端撤销 `getOperationSnapshot` 消费，恢复明确标识的 Legacy QueryLog 诊断；或
2. 后端取消 operations router 注册及对应 Container 装配。

紧急配置回滚可将根 `.env` 的 `FF_V2_UI=false` 或 `FF_V2_OBSERVABILITY=false` 后重启 API，
但这两个是既有广域开关，会同时关闭其他管理端或可观测能力，不建议作为精细长期回滚。

任何回滚都不删除 Query Log、Audit、Span、Evidence、Comparison 或 Shadow 数据，不修改
聊天/SSE/Citation 契约，也不能绕过 RBAC、授权范围、数据隔离或 Evidence 验证。

## 未进入本批

- **Batch B：** BadCase 复核元数据、请求/比较/评测关联和人工闭环。
- **Batch C：** Capability、配置、版本和运行时数据档案的只读资产目录。
- **Batch D：** 发布候选、审批、灰度切流和回滚写操作；必须另立 ADR、专用 Feature Flag、
  数据与审计门禁，并重新获得 Owner Gate。

## Owner Gate

Owner 需要复核管理员权限语义、Legacy 回退文案、五层状态/权威性展示和上述回滚影响，随后
决定：合并 Batch A、补充验收，或进入 Batch B。未经该决定不自动开始后续批次，也不进行
生产切流。
