# Codex 本地文档操作 MCP v1

沿用 `enterprise_rag_v2_readonly` STDIO 连接、绝对路径 launcher 和现有 API。连接名保留兼容；开启写开关后有四个读取工具和以下四个操作工具。实现见 `apps/api/app/mcp_document_operations.py`，返回契约见 `apps/api/app/schemas/mcp_readonly.py`。

## 工具与请求

所有操作必须提供 `kb_id` 和 `operation_id`。operation_id 为 32 位小写十六进制字符串，可用 `uuid.uuid4().hex` 生成；每次新操作使用新编号，不确定结果的重试必须保留原编号和完全相同的参数、文件内容。它作为既有 API 的 `Idempotency-Key`，由 API 决定幂等及冲突处理。

| 工具 | 其他必填参数 | 固定既有 API | ChangeJob 类型 |
| --- | --- | --- | --- |
| `upload_document` | `source_path` | POST `/api/knowledge-bases/{kb_id}/documents`，multipart file | add_document |
| `rename_document` | `document_id`、`new_name` | PATCH `/api/knowledge-bases/{kb_id}/files/{document_id}`，file_name | rename_document |
| `set_document_enabled` | `document_id`、`enabled` 布尔值 | POST `/api/admin/files/{document_id}/enable?kb_id=...&enabled=...` | set_document_enabled |
| `reprocess_document` | `document_id` | POST `/api/admin/files/{document_id}/reprocess?kb_id=...` | replace_document |

KB ID 长度 1–64，文档 ID 长度 1–256，沿用只读工具的路径安全校验。必须使用 API 目录返回的 ID；后三个操作先验证文档在指定 KB 的受控目录中。new_name 长度 1–512，复用原 RenameFileRequest。source_path 长度 1–4096；优先传相对上传根目录的路径。

上传根目录由 `MCP_UPLOAD_ROOT` 指定，当前为仓库根下的 `data/raw_documents`。相对根目录基于仓库解析，与启动 cwd 无关。文件必须已存在、为普通文件且解析后的路径仍在上传根目录内，符号链接越界会拒绝。上传只发送文件名与内容，不发送本地绝对路径。复用 API 的 upload_security 校验：当前上限 50 MiB，允许 xlsx/docx/pdf/txt/md/png/jpg/jpeg，空文件、后缀或 MIME 不符合现有规则均拒绝。

工具不暴露任意 URL、SQL、删除、发布、权限修改或原始 ChangeJob worker 重试。重新处理走现有版本化文档替换接口，不伪造 worker lease/fencing token。

## 输出与不确定结果

结构化返回 `mcp-document-operation.v1`：

```json
{
  "schema_version": "mcp-document-operation.v1",
  "operation": "upload_document",
  "operation_id": "0123456789abcdef0123456789abcdef",
  "job": { "schema_version": "knowledge-base-change-job-response.v1", "...": "既有安全 ChangeJob DTO" },
  "activation_performed": false
}
```

适配器验证写响应的 KB、文档、幂等键及候选版本绑定，上传还核对文件哈希；随后读取并验证同一 KB/job/document/change_type 的安全任务 DTO。响应中的 job.status 才是任务状态，MCP 调用成功不等于 job 成功。succeeded 只表示候选内容版本产生；`activation_performed=false` 表示本次工具没有调用发布接口，并不保证其他操作员没有独立发布。实际 active/pending_activation 和 release ID 仍用 `list_documents` 查看。

写前鉴权、目录或文件校验失败不会发出写请求。提交阶段的网络、超时、重定向、契约或后续状态读取失败返回 `MCP_OPERATION_UNCONFIRMED` 并保留 operation_id；此时不能认定失败、回滚或发布，不能换新编号再次提交。需要重试时使用原编号和完全相同输入。没有自动重试、轮询、分页或发布。调用取消/进程中止也不撤销已提交的 API 任务，结果需另行确认。

HTTP GET 预算 30 秒，单次写 HTTP 预算 120 秒；写入加一次状态读取的总预算 150 秒。上传本地文件读取另有 30 秒预算。Codex 工具超时设为 210 秒；响应上限沿用 4 MiB。API 非预期状态只暴露 HTTP 状态码，内部错误、存储路径和密钥不返回工具。

## 配置与使用

`FF_V2_MCP_DOCUMENT_OPERATIONS_V1` 在代码和安全模板默认 false，本地 `.env=true`。两份 YAML 同步该开关。依赖 `FF_V2_MCP_READONLY_V1`、UI、table_facts、knowledge_base_release_pipeline、本地 API 及原有 KB 管理权限和存储迁移。前置目录检查和结果核验使用 `MCP_READONLY_API_KEY`，四个写请求继续使用受控操作员的部署管理 `API_KEY`。多人或远程接入需要另行批准服务身份边界。

现有全局 `~/.codex/config.toml` 已更新八工具白名单，启动超时 20 秒、工具超时 210 秒；凭据仍只从服务环境/仓库 `.env` 读取。完整配置和安装步骤见 [读取接口说明](mcp_readonly_v1.md)。重连 MCP 或重启 Codex 加载新增工具；无须为适配器重启 API。API 自身依赖配置变化仍遵循原重启要求。

重连后可以直接提出明确操作，例如：

- “把 data/raw_documents 下的供应商手册.pdf 上传到指定知识库，返回任务状态。”
- “将这个知识库中该文档重命名为供应商手册2026.pdf。”
- “停用这个知识库里的指定文档，并查看变更任务状态。”
- “重新处理这份文档，检查是否生成候选版本。”

写开关在进程启动时决定是否注册四个工具，每次操作及实际写请求也再次检查开关。回滚：将 `.env` 的 `FF_V2_MCP_DOCUMENT_OPERATIONS_V1=false` 并同步 local YAML；后续新写请求拒绝，四个读取工具继续可用，已提交任务不会被取消。关闭后重连仅发现四个读取工具；重新开启需要重连注册写工具。

## 验证

协议测试检查发现/标记/输入输出 schema、四个固定 API、权限拒绝、KB/文档隔离、上传边界、幂等头、开启/关闭、结果不确定及不自动重试。ASGI 集成使用真实上传/Operations API 路由和认证边界、替换相邻服务，证明同编号同参数上传重放只生成一次任务；关闭 MCP 写开关不改变直接 API 行为。真实本地 API 仅执行读取，没有改动客户文档。

从仓库根运行（Windows 可指定一个全新的仓库内 basetemp）：

```powershell
& 'apps/api/.venv/Scripts/python.exe' -m pytest apps/api/app/tests/test_mcp_readonly.py apps/api/app/tests/test_mcp_document_operations.py -q
```

架构决定见 [文档操作 MCP 边界](../decisions/2026-10-12-mcp-document-operations-v1.md)。
