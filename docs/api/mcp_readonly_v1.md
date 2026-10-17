# Codex 本地只读 MCP v1

连接名称：`enterprise_rag_v2_readonly`。实现：`apps/api/app/mcp_readonly.py`；启动：`scripts/mcp/readonly_server.py`。本文的四个读取工具均标记 `readOnlyHint=true`、`destructiveHint=false`、`openWorldHint=false`，只调用现有 GET API。运行时 tools/list 公布由 Python 类型生成的 inputSchema/outputSchema；没有修改已有 HTTP DTO 或 SSE。

2026-10-12 Owner 随后批准四个文档操作，现有连接名称保持兼容，本地已开启独立写开关。当前配置允许八工具；写工具、文件范围、幂等和回滚见 [文档操作 MCP v1](mcp_document_operations_v1.md)。关闭写开关并重连即可恢复只有四个读取工具。

| 工具 | 输入 | 现有 API | 结构化输出 |
| --- | --- | --- | --- |
| `list_knowledge_bases` | 无 | `/api/knowledge-bases` | `mcp-knowledge-bases.v1`，knowledge_bases 数组 |
| `list_documents` | kb_id | `/api/admin/knowledge-base-operations/kb/{kb_id}/documents` | 原 `knowledge-base-document-catalog.v1` |
| `list_ingestion_jobs` | kb_id；可选 status；limit 默认100 | `/api/admin/knowledge-base-operations/jobs?kb_id=...&limit=...&status=...` | `mcp-ingestion-jobs.v1`，kb_id、jobs 数组 |
| `get_ingestion_status` | kb_id、change_job_id | `/api/admin/knowledge-base-operations/jobs/{kb_id}/{change_job_id}` | 原 `knowledge-base-change-job-response.v1` |

KB ID 长度1–64，job ID长度1–256；不可含空白、控制符、`/\?#%` 或为 `.`/`..`。使用接口返回的 ID。limit 为1–100；status 为 queued/running/succeeded/failed/cancelled 或 null。这四个读取工具不执行写操作；任意 URL、SQL、删除和发布没有开放。

`mcp-knowledge-bases.v1` 的每项只含 kb_id/name/active_release_id/emergency_disabled/created_at/updated_at。其 Python 契约位于 `app/schemas/mcp_readonly.py`；文档和任务契约分别复用 `KnowledgeBaseDocumentCatalog` 和 `KnowledgeBaseChangeJobResponse`，不在 MCP 重建第二套状态映射。

ChangeJobs 包含上传/替换及其他文档变更。列表沿用 API 的顺序，当前持久化实现按创建时间升序，返回前 limit 条；到达 limit 时不能据此认为历史任务已完整读取。它不是旧解析任务的百分比进度。succeeded 表示生成候选内容版本，是否进入活动发布须读取文档目录的 active/pending_activation 和 active_release_id。旧文档尚未导入发布目录时可能不在目录中，适配器不自动导入、不静默回退。

## 本机接入

当前仓库已安装 SDK，根 `.env` 的 `FF_V2_MCP_READONLY_V1=true`；本机 Codex 全局配置已注册绝对路径 STDIO 进程，配置中没有密钥。

新机器安装并注册（PowerShell，从仓库根目录运行）：

```powershell
$repositoryRoot = (Get-Location).Path
$python = Join-Path $repositoryRoot 'apps/api/.venv/Scripts/python.exe'
$launcher = Join-Path $repositoryRoot 'scripts/mcp/readonly_server.py'
& $python -m pip install -e './apps/api[mcp]'
codex mcp add enterprise_rag_v2_readonly -- $python $launcher
codex mcp get enterprise_rag_v2_readonly
```

对应的 `~/.codex/config.toml` 示例（按实际仓库位置修改）：

```toml
[mcp_servers.enterprise_rag_v2_readonly]
command = 'E:/TraeWorkStation/enterprise-rag-v2/apps/api/.venv/Scripts/python.exe'
args = ['E:/TraeWorkStation/enterprise-rag-v2/scripts/mcp/readonly_server.py']
enabled_tools = ['list_knowledge_bases', 'list_documents', 'list_ingestion_jobs', 'get_ingestion_status', 'upload_document', 'rename_document', 'set_document_enabled', 'reprocess_document']
startup_timeout_sec = 20
tool_timeout_sec = 210
```

前提是本地 API 正常运行，根 `.env` 或服务进程环境有有效 API_KEY，table_facts 和 knowledge_base_release_pipeline 已启用，后端迁移/授权和存储依赖就绪。API_KEY 在此沿用现有管理员兼容凭据，其本身不是只读凭据。本地进程读取仓库配置；不要把密钥贴进聊天、配置示例或命令参数。Codex 配置和接入方式参考 [官方 MCP 文档](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)。

重新连接 MCP 或重启 Codex 以加载代码/端口/凭据改变；无需为此适配器重启 API。连接加载后可以直接说：

- “列出系统知识库。”
- “查看某知识库的文档和是否已发布。”
- “列出某知识库失败的入库任务。”
- “查看这个入库任务的具体状态。”

## 错误、日志与回滚

MCP 工具失败返回 isError，安全错误标识为 MCP_DISABLED、MCP_PREREQUISITE_MISSING、MCP_CREDENTIAL_MISSING、MCP_INVALID_ID、MCP_API_ERROR（仅HTTP状态码）、MCP_API_TIMEOUT、MCP_API_UNAVAILABLE、MCP_INVALID_RESPONSE、MCP_RESPONSE_TOO_LARGE、MCP_SCOPE_MISMATCH。SDK 自身处理无效参数和未知工具。不返回后台错误正文或密钥，也不把失败伪装成空目录。

读取预算30秒、响应上限4 MiB；request_id/trace_id 随请求头传入 API，操作/结果日志仅写 stderr，以免污染 STDIO 协议。回滚将根 `.env` 开关设 false（同步 local YAML）；已启动进程会在下一次调用拒绝。移除接入：`codex mcp remove enterprise_rag_v2_readonly`。原有 API/UI/问答功能不变。

## 验证

安装可选 extra 后运行（仓库根目录；basetemp 使用新目录）：

```powershell
& 'apps/api/.venv/Scripts/python.exe' -m pytest apps/api/app/tests/test_mcp_readonly.py -q
```

2026-10-12 已通过真实 STDIO ClientSession 与本机 Codex MCP 工具读取：7个知识库；抽查两个库的目录分别9/15份文档，任务列表返回1/0条；存在的单条 ChangeJob详情读取成功。核验仅输出数量/状态，没有输出私人文档名、密钥或原始数据。

MCP 专项38项、关联 API/配置回归127项、前端827项及相关评估10项通过；最终新进程 MCP/配置组合60项通过。全量后端分组检查期间有其它功能并行增加配置字段，长驻测试进程与实时模板的字段集不同，导致三项配置同步断言失败；新进程复测对应模块通过。另有一组未保存最终结果，不能据此宣称全量后端门禁已绿；本次未合并或推进阶段。
