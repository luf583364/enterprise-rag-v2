# 本地只读 MCP v1

## 决定与边界

Owner 于 2026-10-12 明确要求：只读 MCP，复用现有 API，查看知识库、文档和入库状态，并完成 Codex 接入配置。

`mcp.readonly.v1` 是五层主链之外的管理控制面接入适配器，唯一扩展点是现有认证 HTTP GET API；接口版本为本地 MCP STDIO v1。它不成为新运行层，不进行查询编排、检索、分析、数据库访问或索引构建。API 继续决定身份、Capability、知识库作用域与发布状态；适配器验证返回 DTO 和请求的 KB/job 对应关系。核心 API 不导入 MCP SDK，也无需重启或安装此可选组件才能继续工作。

## 实现选择

采用官方 Python MCP SDK `mcp==1.26.0`，安装在 API 的可选 `mcp` extra。使用本地 STDIO 进程，HTTPX 只向 `http://127.0.0.1:${API_PORT}` 的固定 API 路径发送 GET。无需新增 HTTP 监听、公开服务、OAuth 系统或数据库 schema。Codex 通过绝对路径 launcher 启动，工作目录不影响加载。

凭据由现有 Settings 从服务端环境/仓库根 `.env` 读取 `API_KEY`，沿用部署管理员兼容 seam；不把密钥写入 Codex 配置、工具参数或结果。这是本地可信操作员接入，并非普通用户只读 service account。凭据本身仍具备原 API 的权限；本模块的只读性由固定四工具和固定 GET 请求保证，不能据此认为 API_KEY 已被降权。未来多人接入须另行批准服务身份契约。

## 依赖、数据与失败语义

- 开关 `FF_V2_MCP_READONLY_V1`，代码/安全示例默认 false，本地 `.env` 和 YAML 意图 true。每次调用重新读取 FeatureFlags；关闭立即阻止后续调用，启动关闭时退出。API 自身的 table_facts/发布管线开关和权限检查继续生效。
- 启动依赖可选 SDK、正在运行的本地 API、有效非占位 API_KEY、table_facts、knowledge_base_release_pipeline。后端还要求现有迁移、注册表、发布/任务存储和对应 KB 管理授权。
- 功能 Capability 复用 `knowledge.kb.read`（KB 列表）和现有 Operations 所需 `knowledge.kb.manage`（KB 文档/ChangeJobs），不新增或推断业务语义。
- 知识库输出省略 collection 名称、Owner/部门身份与治理内部字段；文档目录和任务使用现有安全 DTO，保留 KB、文档、revision、content version、release 绑定。任务没有原始请求、幂等键、存储路径或原始错误堆栈。
- 30 秒整次 HTTP 请求预算、4 MiB 解压后响应上限、任务 limit 1–100。无自动分页、重试、重定向或环境代理。调用取消随 asyncio 取消传播。
- HTTP 非 200、鉴权拒绝、网络/超时、DTO 不合法和作用域不对应均显式失败，不切换到旧全局 document/job 接口。
- 每次实际 HTTP 读取生成 request_id/trace_id 并作为请求头发送；stderr 记录操作名、两个关联 ID 和结果码，不记录密钥、KB 名、正文或后台错误。这里的审计是适配器运行日志，不能替代 API 自身正式审计。

## 测试与回滚

SDK ClientSession 协议测试通过 fake HTTP/ASGI 隔离相邻 API；检查发现的工具/结构化 schema、只读标记、固定 GET、身份拒绝、关闭、依赖缺失、取消/整次超时、响应上限、参数与 KB/job 隔离、错误脱敏。使用真实本地 API 和 Codex 注册连接核验四种读取。

将 `.env` 的 `FF_V2_MCP_READONLY_V1=false` 并同步 local YAML，后续 MCP 调用拒绝；也可 `codex mcp remove enterprise_rag_v2_readonly` 移除客户端连接。恢复时开关 true 并重新连接。代码/凭据/端口改变需要重启 MCP 进程或 Codex；本模块没有更改 API 行为或 SSE 契约，不需要为它重启 API。API 自身依赖配置改变仍按现有重启要求执行。

详细工具契约和接入步骤见 [只读 MCP API](../api/mcp_readonly_v1.md)。
