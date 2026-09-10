# 2026-09-09 本地报表状态库迁移

默认 `data/app.db` 已从 `20260908_0037` 升级到唯一 head `20260909_0042`。

先通过 SQLite backup API 保存一致性备份，再复制到演练库执行 Alembic upgrade head。演练通过后，重新确认默认库仍与备份一致，才执行实际升级。

- 备份：`apps/api/.reporting-migration-20260909-125752/before-0037.db`
- 演练库：同目录 `rehearsal.db`
- 本地校验记录：`apps/api/.pt-local-migration-0909.json`
- 58 个原有业务表逐行 SHA-256 汇总及行数：演练、实际升级前后全部一致。
- 新增 9 个报表表：V4 快照与请求关联、历史 Analysis、定义、收件人版本、计划版本、运行、投递和审计。
- SQLite `PRAGMA quick_check`：`ok`。
- `python -m alembic current`：`20260909_0042 (head)`。
- 当前代码 `init_db` 的版本、表和字段完整性检查：通过。

此步骤只落地已批准的状态库迁移；未重启 API、未启动调度 worker、未给真实账号增加权限、未修改物流开关。服务重启与目标用户切换继续保留在 Owner 放量门禁之后。备份包含本地业务数据，仅保留在工作区，不作为可发布测试产物。
