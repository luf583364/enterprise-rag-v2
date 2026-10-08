# admin 查询采购款知识库的授权预览

状态：Owner 已批准并执行该单项授权。下文保留执行前的只读预览证据；执行结果见末节。

## 已证实的现状

- 请求 `c9d8e666-341d-4aef-bc9d-f0b43bd9881c` 的 `policy-v2` 来自 admin 当前唯一可查询的知识库。只读调用正式 `SqliteResourceAuthorizationStore.resolve`，结果为 `['policy-v2']`，授权版本为 `28`；不是选择器把 `xlsx` 排错。
- admin（用户 ID `a4f9c3e4-20e7-4566-9387-b8da765db119`）没有正式部门成员关系，也没有 `xlsx` 的个人 QUERY Grant。平台管理能力不隐含业务数据权限，见 [已确认的授权边界](../decisions/agent_run_smoke_authorization.md) 和 [RBAC 角色模型](../architecture/rbac_role_model_v1.md)。
- `xlsx`（采购款，包含本次 T03 所需数据）的现有 QUERY Grant 只授予销售部。该授权由 admin 于北京时间 **2026-09-01 10:02:47** 创建，revision `0`，之后未更新；审计事件为 `RESOURCE_GRANT_CREATED`，authorization revision `27`。不是本轮修复新增或收窄的授权。
- 销售部当前唯一有效成员是鲁峰（`dhe04750`，analyst）。正式 resolver 允许其查询 `PP / pdf / policy-v2 / xlsx`，并确认其有 `knowledge.query.execute` 能力。

## 待批准的具体变更

仅向 **admin 这一个账号**增加 **采购款知识库 `xlsx` 的 QUERY 权限**，作为有期限的 USER 例外；不授权其他账号、部门或知识库。

| 字段 | 提议值 |
| --- | --- |
| subject_type | USER |
| subject_id | a4f9c3e4-20e7-4566-9387-b8da765db119 |
| resource_type / capability | KNOWLEDGE_BASE / QUERY |
| knowledge_base_id | xlsx |
| valid_from | null（批准并执行后立即生效） |
| valid_until | 2026-10-10T23:59:59+08:00 |
| grant_reason | Owner 批准 admin 临时查询采购款知识库，用于 T03 问答恢复验收。 |

批准后应通过现有受控接口 `POST /api/admin/knowledge-bases/xlsx/query-grants/users/a4f9c3e4-20e7-4566-9387-b8da765db119` 执行，并由现有事务写审计及更新 authorization revision。到期时间为排他上界；也可通过现有 Grant 撤销操作提前回收。

## 正式只读预览结果

使用当前有效 admin 会话和正式 Capability 解析，调用 `ResourceAuthorizationService.preview`；底层连接使用 SQLite `mode=ro`。执行时间：北京时间 **2026-09-10 18:16:58**。

```json
{
  "mutation": false,
  "subject_type": "USER",
  "subject_id": "a4f9c3e4-20e7-4566-9387-b8da765db119",
  "knowledge_base_id": "xlsx",
  "current_v2_authorized": false,
  "proposed_v2_authorized": true,
  "affected_users": { "total": 1, "primary": 0, "secondary": 0 },
  "authorization_revision": 28,
  "evaluated_at": "2026-09-10T10:16:58.590825+00:00"
}
```

预览后再次读取 admin 的有效资源，仍然只有 `policy-v2`。此预览不是授权批准，也不是 T03 端到端验收通过；实际变更后仍需重新校验当前权限版本、已发布来源和完整 SSE 结果。

## Owner 批准后的执行结果

Owner 在本任务明确选择“批准这项 admin 个人授权并继续验收”。随后以实际有效 admin 会话解析正式 Capability，调用现有 `upsert_user_query_grant` API 函数与原应用服务/事务，未直接修改 SQL 或部门关系。

- Grant：`grant-b4b3b87b-bd3e-4804-a472-cbcf0ebf0895`，`USER / admin / xlsx / QUERY / ACTIVE`。
- 到期：2026-10-10 23:59:59（北京时间），与预览相同。
- 授权版本由 `28` 升至 `29`，原事务写入授权审计。
- 执行回执保存在忽略目录 `logs/knowledge-runtime-diagnosis/owner-approved-admin-xlsx-grant.json`。
- 不需要重启才能读取该授权；新请求按更新后的 revision 重新确定范围。在途请求不能借此扩大其原有快照。
- 提前回收使用既有 Grant 状态接口将该 Grant 改为 INACTIVE，并提交当前 revision；不得改用关闭权限检查或切回旧授权模式。
