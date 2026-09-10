# 管理员问答诊断记录

2026-09-10 修复：QueryLogRecord schema 6 增加可空的 `actor_id`、
`actor_username`、`actor_display_name`、`actor_department`、`session_id`，
以及默认 `runtime` 的 `record_source`（补录为 `session_history`）。旧日志兼容读取，
未知账号不根据文本或时间推断。共享身份及完整问答类型位于
`packages/shared-types/src/observability.ts`。

`GET /api/observability/queries?actor_id=...&limit=200` 返回所选账号的最近记录，
账号过滤在 limit 之前执行；省略 actor_id 返回全局记录。
`GET /api/observability/query-actors` 返回全部日志中的已知提问账号，
不受最近记录窗口限制。二者均要求既有 `system.audit.read` 交互登录权限。

聊天入口为每个请求建立 `QueryLogStream`，包裹最终流式/非流式公共事件流。
它保留旧链的完整诊断指标，补齐未写日志的新主链，在 Done 发出前统一写入一次；
异常、断开和持久化失败不算成功。身份仅来自服务端 IdentityPrincipal，
结构化回复只提取展示文本，摘要继续脱敏。没有新增业务编排或跨层取数链。

`GET /api/observability/queries/{request_id}` 继续要求交互登录会话和
`system.audit.read`。这是全局审计读取权限，不按查看人的账号过滤。
普通账号不能通过猜测请求 ID 读取他人的问答；普通会话接口的所有权检查不变。

响应保留 `query` 与 `audit`，新增：

```json
{
  "conversation": {
    "question": "持久化的原始问题",
    "answer": "持久化的完整回答"
  }
}
```

`conversation` 也可以为 `null`。完整问答必须通过日志记录的可信
`actor_id`、`session_id` 调用已有会话存储接口进行所有权验证，再精确匹配
assistant 消息的 `request_id`，并用连续 ordinal 找到前一条 user 消息。
无绑定的历史日志、已删除会话、所有权不匹配、请求不匹配或无法唯一定位的消息
均返回 `null`，不根据问题文本、用户名或时间猜测所属会话。

当文本回答为空、仅保存了结构化 AnswerView 时，只提取既有可展示区块的文本，
不返回内部绑定、证据元数据或完整 `structured_result`。列表继续使用受控摘要；
完整问答仅在打开诊断详情时读取。审计权限与既有受限内容策略均保留。

JSONL 存储按请求 ID 精确查询详情，因此该请求即使已离开全局列表的最近
1000 条窗口，仍可通过账号筛选后正常打开。未找到请求仍返回 404。

## 历史恢复与开关

使用 `python scripts/maintenance/recover_query_logs.py` 预览；停止本地 API 后，
加 `--apply` 追加补录。脚本只读会话数据库，要求 owner、连续 ordinal、
完成状态和唯一 request_id 均能证明对应关系，已有请求不重写。重复执行不再追加。
补录保留原时间，标注 `RECOVERED_FROM_SESSION_HISTORY` 和
`RUNTIME_METRICS_UNAVAILABLE`；不伪造路由、耗时和检索指标。总览计入请求数，
成功率和延迟仅使用 runtime 记录；没有可用运行指标时 KPI 显示“—”。

本次沿用 `FF_V2_OBSERVABILITY`，本地 `.env=true`，没有新增能力开关或数据库迁移。
关闭此开关并重启恢复既有 NullSink/观测 API 关闭边界；普通会话所有权检查不变。
代码需要 API 重载或重启，前端重新构建或开发服务器热更新。若回滚补录，先停 API，
仅在确认备份后无新诊断写入时恢复备份；已有新记录时按补录 request_id 精确移除，
不得整文件覆盖丢失新的运行日志。
