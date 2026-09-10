# Oracle 初始化故障隔离（2026-09-05）

## 已确认故障

实测桌面启动的 API `/api/sessions`、`/api/chat/attachments` 与知识库接口返回 500。
日志显示 `Container -> build_sql_executor -> OracleSqlExecutor.__init__` 加载客户端时
抛出 DPI-1072；本地会话数据库记录仍然存在。前端在会话加载失败时阻止附件操作。
独立 Python 进程可成功加载同目录 19.31 客户端；线程单独初始化与并发初始化也成功，
因此尚不能把桌面进程的原始 DPI-1072 归因为客户端版本过低或并发。

## 修复边界

在现有 Execution 数据库适配器内，将 native client 与 SQLAlchemy engine 的初始化
延迟到实际查询、元数据访问或显式健康检查。查询目录、参数绑定、授权字段、预算、
只读事务、取消操作继续在原有边界执行。初始化失败返回已有 `SqlExecutionError`
错误合同；不返回空数据、不切换驱动或数据源。每次调用最多初始化一次，失败不缓存
假成功，后续调用可在环境修复后重试。

每个 executor 的 engine 使用实例锁；多个 Oracle slot 共用的客户端初始化使用进程锁。
注入测试 engine 时不再访问本机 Oracle。该变更是现有适配器故障隔离修复，无新增能力、
Feature Flag、SSE 字段或数据迁移。

`/healthz` 仍是进程存活检查。现有 `/readyz` 改为实际解析共享 Container，成功返回
200 / `status=ready` / `checks={config:true,runtime:true}`；初始化异常返回
503 / `status=not_ready` / `checks={config:true,runtime:false}`，不公开异常或配置。
这仅证明核心服务完成装配，不保证外部数据库、模型或向量服务在线。
桌面启动器新建与复用 API 两条路径均等待 `/readyz`。

## 验收与回滚

测试覆盖：Oracle 初始化失败后的会话列表、历史消息读取、实际文本上传和下载；
附件跨用户隔离；查询失败的安全错误、再次调用恢复、并发单次初始化；就绪失败与
存活检查的区分。所有写入验收均使用临时数据库及附件目录。

回滚恢复 Oracle executor、health 路由与启动器这次补丁并重启 API 即可，无数据转换。
回滚会恢复 Oracle 初始化故障影响共享服务的旧行为。

## 本次验证结果

- Oracle executor、数据库 factory、健康路由、Container、会话持久化、附件接口及
  `tests/evaluation/test_regression_v2.py` 的聚焦回归通过；依赖外部条件的用例按原规则跳过。
- 桌面端 17 项测试、Python Ruff、PowerShell 语法解析、`git diff --check` 通过。
- 已重启本地 API；使用现有部署鉴权进行只读检查，会话、消息和附件列表均返回 200。
- 启动器复用服务路径实测通过，日志确认等待的是 `/readyz`；未执行数据迁移。
- 文本上传/下载写入验证使用临时数据。真实用户桌面页面需要点击“重试加载”获取恢复后的数据。
