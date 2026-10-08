# 开发启动器自动数据库准备与稳定 API 进程

2026-09-11，依据 Owner 要求：每次启动检查并更新至当前代码的最新数据库版本。

## 原因

旧 `start-dev.ps1` 只在没有 API 端口时执行 Alembic upgrade；复用端口的分支仅检查版本，
发现新迁移直接失败。当前日志还显示 0043 已是 head，但本地模型预热接近 30 秒等待上限；
开发热重载监测到连续的源码/测试变化后，反复打断启动并重新预热。

## 实现边界

这是既有本地开发启动协调流程的修复，不新增 Query Routing/Execution/Evidence/Analysis/Delivery
能力、不改变业务授权或运行开关，也不将数据库迁移放入 API import、请求或模型预热流程。

1. 使用仓库路径派生的 Windows named mutex 串行化整个启动流程，避免两个窗口并发创建 API。
2. `app.prepare_database --check` 对比 SQLite 当前 revision 与唯一 Alembic head；最新版本直接复用。
3. 有待迁移时，只停止命令行路径明确匹配本仓库虚拟环境的 API 根进程及其子进程；
   监听端口必须属于相同进程树。未知端口占用明确失败，不按端口号盲目杀进程。
4. 使用 SQLite backup API 创建一致性备份，先在副本运行真实迁移及完整性校验，再升级当前库。
   成功后校验 revision、quick_check 与 foreign_key_check。保留原库备份；失败不启动 API，
   不自动 stamp、降级或用备份静默覆盖原库。
5. 数据库文件级锁避免多个准备进程并发迁移。未知版本、多 head、无 revision 的已有库、
   非本地文件型 SQLite 配置均拒绝自动处理。
6. 桌面/API 联合启动使用 `python -m app.main --no-reload`，避免开发中源码变化反复加载本地模型。
   直接运行 `python -m app.main` 仍保留原开发热重载行为。
7. 启动健康等待默认 120 秒，可用 `-ApiTimeoutSeconds 30..600` 调整；仍以 readyz 成功为准。
   超时清理属于本仓库的失败 API，下次重试可重新创建进程；前端展示数据库自动升级与模型预热说明。
8. Windows 后台服务可能继承输出管道，导致 PowerShell 已退出而 Node `close` 事件迟迟不到。
   桌面端收到 `exit` 后最多等待一秒排空输出，再关闭管道；仍同时要求退出码 0 与有效 READY，
   不以计时或进程存在代替启动成功。实际桌面协调模块重启与复用验证见验收记录。

## 使用与回滚

桌面启动入口和 `start-dev.ps1` 自动执行上述流程，无需每次手工运行 Alembic。
备份目录为当前 SQLite 数据库相邻的 `backups/startup/`，文件名含唯一 UTC 时间戳；不自动删除备份。
命令行 `-SkipMigrations` 保留为显式关闭自动版本准备的方式，不关闭 API 原有 schema guard。
没有改动迁移业务语义、已有数据库迁移文件、权限分配或真实数据来源。

修改启动器代码后重新启动桌面启动流程即可生效；启动成功的 API 不会随源码变化热重载，
后续修改后端代码可使用启动器“重新启动”，或执行 `start-dev.ps1 -RestartApi`，
仅重建本仓库的 API 进程。普通重复启动继续复用健康进程。不要用删除数据库的方式解决版本问题。
