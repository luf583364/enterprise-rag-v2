# 迁移与审计相邻回归修复

日期：2026-09-11。全部验证使用临时 SQLite 数据库；本次没有访问或修改真实授权数据库。

## 两处根因

1. Alembic 在同一 Python 进程执行时，默认 `fileConfig()` 会禁用配置中未列出的既有应用 logger，包括数据库审计持久化失败和 outbox 投递失败告警。因此单独运行审计测试可以通过，迁移先执行的整套测试会丢失告警记录。`apps/api/alembic/env.py` 显式保留既有 logger，新增 `test_migration_logging.py` 保护这一行为；数据库查询依旧在审计不能持久化时拒绝交付。
2. 0031 两个历史种子测试用当前 `init_db()` 构建测试数据。当前初始化已包含 0043 的显式 `super_admin` 第四角色，而 0031 冻结兼容门禁只接受历史三个角色，所以测试不再构造它声称的历史状态。只调整测试夹具，从临时数据库中移除 0043 新角色及其能力绑定，再按原有规则构造历史种子。未知能力拒绝测试也采用同一历史夹具，避免被第四角色提前拒绝而掩盖真正断言。

0031 迁移实现没有放宽，也没有允许把当前超级管理员种子伪装成旧版本。新增反例确认当前四角色种子仍被拒绝，版本号保留 0030，超级管理员角色不被删除。

## 实测证据

- 修复历史夹具前：3 个文件，24 通过、2 失败；两个失败均为历史种子测试。记录：`logs/qa-authorization-hardening/migration-audit-before.log` 与同名 XML。
- 修复后：7 个文件，**44 通过，0 失败，63.26 秒**。覆盖 0031 历史种子与无损回滚、0035 能力绑定、资源授权迁移、0043 超级管理员及数据库授权迁移、启动备份/迁移失败保护、迁移后的日志有效性和数据库强制审计故障注入。记录：`logs/qa-authorization-hardening/migration-audit-repaired.log` 与同名 XML。
- 定向 Ruff 检查通过：`alembic/env.py`、`test_migration_logging.py`、`test_formal_rbac_migration.py`。
- 测试产生 296 条既有 Python SQLite datetime adapter 弃用警告，未影响断言；不把弃用警告算作回归失败，也不修改过滤器隐藏告警。

本记录是相邻模块验证结果，不代表整个后端全量测试已完成。

## 后续全量发现：当前版本断言过期

备份恢复回归在新全量测试中失败，定向复现为实际恢复版本 `20260911_0043` 与旧测试硬编码 `20260909_0042` 不一致。备份内容、迁移执行没有发现对应生产缺陷。扫描全部后端测试，又找到知识库发布迁移的两处同类断言，以及会话迁移往返的一处同类断言。

这三个测试文件的“升级至 head”验证现在读取 Alembic 脚本目录的真实单一 head；固定历史升级、回滚和启动备份版本的 0042 断言保持原样。备份恢复用例同时覆盖历史 0042 和当前 head，逐项保留完整性、原版本恢复、激活发布、引用一致性和损坏 manifest 拒绝断言。

- 首次备份定向复现：1 通过、1 失败；`logs/qa-authorization-hardening/backup-recovery-before.log` 与同名 XML。
- 修复后完整三个测试文件：**23 通过，0 失败，83.16 秒**；`logs/qa-authorization-hardening/backup-head-repaired.log` 与同名 XML。
- 三个变更测试文件 Ruff 检查通过；这次仅修改测试及本报告，没有修改生产备份、迁移、授权代码或真实数据库。

文件：`test_knowledge_base_backup_recovery.py`、`test_knowledge_base_release_migration.py`、`test_owned_session_message_store.py`。
