# 本地文档操作 MCP v1

## 决定

Owner 同意将原只读 MCP 扩展为上传、重命名、启停、重新处理四个文档操作。稳定接入能力 ID 为 `mcp.document_operations.v1`，所属边界是五层主链之外的管理控制面，唯一扩展点是既有认证管理 HTTP API。不得新增问答编排链、直接访问数据库/索引，或赋予 MCP 发布/删除/权限管理能力。

原只读四工具与连接名称保留；复用现有 MCP SDK、HTTPX 请求校验与安全 DTO，在独立小模块注册四个操作。只有本地适配器导入可选 MCP SDK，原 API 不依赖它。无数据库 schema、现有 HTTP DTO 或 SSE 契约变更。

## 契约、范围与状态

工具输入显式绑定 KB，既有文档操作还绑定 document ID。每次写前读取受控目录，验证 KB 和文档归属；实际 API 继续执行身份、capability 和范围检查。部署 API_KEY 沿用管理员兼容身份，只限本地可信操作员；SDK 的工具标记不构成授权机制。

上传只读取 `MCP_UPLOAD_ROOT` 内文件，默认仓库 `data/raw_documents`；解析路径后拒绝越界及符号链接逃逸，复用现有 upload_security 类型/MIME/大小限制。不提供任意文件读取或 URL 参数。重新处理使用文档替换 API，不接管 worker lease 或运行任务内部重试。

调用者必须提供稳定 operation_id（32 位小写十六进制），映射原 Idempotency-Key；API 持有唯一幂等事实，MCP 不另建任务/幂等存储。校验提交响应，随后读取既有安全 ChangeJob DTO，再输出 `mcp-document-operation.v1`。任务成功、候选版本和已激活发布保持原有区别；工具返回 activation_performed=false 表明自身未调用发布，不推断其他操作员的发布状态。

## 预算、失败与观测

GET 30 秒、写 HTTP 120 秒、写加状态核验总预算 150 秒；上传文件读取 30 秒，Codex 配置总工具超时 210 秒。保留解压后响应 4 MiB 上限、无重定向/代理/自动重试。启动和调用使用真实开关边界；授权拒绝、缺依赖、目录/路径/契约不符均明确失败，无旧接口回退。

写发送后发生故障保守返回 MCP_OPERATION_UNCONFIRMED 及原 operation_id，不声称已回滚；重新提交必须原编号同参数。取消/进程退出不会撤销 API 已提交任务，需后续核验。该适配器不自动轮询或发布。

每个 HTTP 请求发送 request_id/trace_id，stderr 只记录操作名、关联 ID 与结果码；API 原有身份、审计、任务版本 provenance 不变。不得把适配器日志当成正式审计的替代品，不返回原始 ActionResult detail/任意后台 metadata 或凭据。

## 发布配置、测试与回滚

`FeatureFlags.mcp_document_operations_v1` / `FF_V2_MCP_DOCUMENT_OPERATIONS_V1` 默认 false；本地 `.env=true`、local YAML=true，安全 `.env.example` 和 example YAML=false，开关前有中文边界/依赖/回滚注释。依赖原只读接入、UI、table_facts、发布管线、有效管理身份及本地 API。该开关既控制启动工具注册，也控制每次操作和写 HTTP 请求，不仅用于健康展示。

SDK 协议测试以 fake HTTP 替换相邻 API，覆盖四工具、显式 KB/文档绑定、文件/响应限制、授权失败、启动关闭/运行时关闭、默认关闭/本地意图开启、提交不确定、返回字段及幂等。ASGI 使用真实 API 路由与认证、替换相邻服务，验证上传重放仅提交一次及关闭 MCP 不影响原 API。真实本地 STDIO 发现八工具并读取知识库；真实客户数据不执行写入。

回滚把 `.env` 写开关置 false 并同步 local YAML，拒绝后续新写请求、保留读取与已经提交的任务。重连后只注册四个读工具；再次开启需重连。适配器代码/凭据/端口/工具清单变化重启 MCP/Codex，API 无需为本适配器重启。没有删除任何旧路径或完成流量切换。

详细契约、使用与配置见 [文档操作接口](../api/mcp_document_operations_v1.md)。
