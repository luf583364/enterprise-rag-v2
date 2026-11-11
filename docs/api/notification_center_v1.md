# 全局通知中心 v1

实现用户批准的全局通知与独立报告通知分工。通知属于应用控制面，对现有结果做只读投影，不进入或重建五层 Agent 主链，不修改 Analysis、Delivery、SSE 或原报告合同。

## 接口与权限

`GET /api/notifications/capability` 返回当前功能开关；其余接口均受 `FF_V2_NOTIFICATION_CENTER_V1` 控制。

- `GET /api/notifications` 返回 `notification-center.v1`，含 items、当前展示集合 unread_count、truncated 和 unavailable_sources。
- `POST /api/notifications/read` 接受最多 200 个通知 ID。先重新校验整个集合仍可见，然后幂等保存当前登录账号的已读回执。新到通知不包含在提交集合内，不会被误标。
- `GET /api/notifications/announcements/{id}` 读取尚未撤回的公告。
- `POST /api/notifications/announcements` 仅交互式登录且具备 `system.platform.manage` 的管理员可发布。类型为 update、maintenance、incident、recovery；标题 100 字、正文 4000 字；必填 publication_key 保证重复提交幂等，不同内容重用同一 key 返回 409。
- `POST /api/notifications/announcements/{id}/withdraw` 管理员撤回。保留原公告及审计，不删除记录。

读取要求登录，写入执行原有可信来源检查。所有响应 no-store。公告发布对象是当前部署内所有登录用户，表单明确提示范围并确认实际发布；不支持自由 URL、HTML、自动读取 Git/版本号后伪造更新公告。发布和撤回与既有用户活动审计同一数据库事务提交。

## 来源与边界

个人结果取当前 SQLite 数据配置下 actor 所有的 dialogue 会话终态消息，保留已有 partial/failed 标记，普通完成使用中性“对话有新结果”，不自行推断业务成功。失败的用户提交仅在无对应 assistant 回答时展示，避免重复。预览不含回答正文、SQL、错误内部信息。未归属历史消息不纳入。

报告通过原 `ReportInAppDeliveryService.list_notifications` 重验接收人、当前报告权限和数据范围。时间取真实 delivered_at，回退 queued_at，不使用报表统计截止日冒充通知时间；ID 绑定原交付版本。点击沿原安全报告打开 API，已读回执与 opened_at 独立。

文件异常目前覆盖本人会话仍存在的聊天附件失败 Job。知识库 ChangeJob 尚无本轮统一的本人接收者绑定，因此不扩大为管理员全量导入提醒。

只展示最近 30 天，最多 200 条，截断显式告知。过期通知不影响原会话、报告或公告详情存储。列表不是任务队列，不显示持续进度、不重试任务，也不把已读当已处理。公告正文按纯文本渲染。

## 前端与兼容

共享 Pinia store 驱动铃铛及 `/notifications`，每 30 秒在可见页面刷新，切换身份/能力即清空并丢弃旧请求。当前可见且实际已渲染的会话结果自动标为已读；后台结果保留未读。铃铛浮层固定高度，标题和底部入口固定，中间列表独立滚动显示已加载通知（最近 30 天，最多 200 条），不再截断为前 5 条。无加载、失败、未启用分别显示对应状态，不能将加载失败当空列表。

管理员在通知中心发布、阅读详情时撤回公告。普通账号没有写入口，服务端仍强制检查。点击个人通知通过服务端已保存 session ID 回到原会话，具体消息用既有 ChatContainer 导航定位；附件通知打开该会话附件抽屉。

关闭开关恢复原报告铃铛。原报告页面、已打开状态和 API 不变。服务端开关变化需重启后端和刷新页面。新公告不会修改旧会话或重算报告。

## 存储、发布和回退

新增 Alembic `20261107_0060`，仅新增 `system_announcements`、`notification_receipts`，不迁移业务内容。公告含发布人、发布时间、撤回时间；回执以 actor_id + notification_id 唯一标识。关闭通知开关时，新代码仍接受原 `0059` schema；启用前必须升级到 `0060`，缺失迁移拒绝启动，不自动修改已有数据库。

四份配置均为 false。启用前在隔离库验证迁移、鉴权、前端接线，再按共享环境发布门禁备份、迁移、启用和重启。关闭开关为首选回退，不删除公告和回执；有记录时 downgrade 主动拒绝，须先经授权归档后处理。无需模型调用。
