# Agent 下载清单子任务交接

本次修复的真实接缝是：Agent 已生成文件，但 `MessageBubble` 使用结构化 AnswerView 时会隐藏回答 Markdown，Markdown 下载链接随之不可见。新增最小 Delivery 事件 `agent_files`，由服务端已登记文件清单驱动独立链接；不解析自由文本、不伪造 Office Skill 执行。

## 合同与接线

- `AgentFilesEvent`: `type="agent_files"`, `run_id`, `session_id`, `files`；条目严格为 `artifact_id, filename, url, sha256`，不接收 rows/columns 等额外字段。
- 文件 URL 必须精确为 `/api/chat/agent-runs/{run_id}/files/{artifact_id}`；1–16 个唯一 artifact，标识为受限 ASCII、SHA256 为 64 位小写十六进制，filename 禁止路径字符。
- `schemas/events.py`、shared types、前端事件类型及 SSE parser 同步。transport 校验原请求会话和响应 `X-Agent-Run-ID`（恢复时为 observeRunId）；parser 校验 start 会话与事件顺序。
- `ServerMemoryService.wrap_stream` 校验当前 run/session，把清单保存在 `structured_result.agent_files`，兼容 v1/v2；session DTO 不丢字段。
- dialogue 与兼容 chat store 接收实时事件并从同条历史消息恢复；无清单的旧事件和历史保持原行为。持久化历史清单复用 parser 校验，非法清单不变成可点击链接。
- `MessageBubble` 在结构化答案旁独立显示清单；下载仍使用原端点重新执行身份、范围、版本和 hash 校验。
- 父任务负责生产者接入和真实运行验收；本子任务没有修改 Python `api/chat.py` 或 `bounded_chat_agent.py`，没有重启共享服务。

另已按父任务协调在 `PreparedServerMemory` 增加 `inherited_attachment_refs: tuple[str,...]=()`，供父任务区分新附件和自动继承附件。

## 验证证据

- `agent-files-04.xml`：下载事件与真实 SQLite 持久化/DTO 重载专项 8 个通过；包含跨 run/session 拒绝、URL 外站/路径/查询参数拒绝及 v1/v2 历史恢复。
- `agent-files-memory-final.xml`：四个关联后端文件共 52 项，51 通过、1 个旧精确 DTO 预期未列新增可选 `agent_files: null` 字段。补齐该预期后单独复验 1 项通过（`agent-files-compat-final.xml`），没有额外修改实现，也不累计重跑次数。
- `agent-files-web.xml`：受影响前端 5 文件、180 个通过，覆盖 parser、transport、dialogue 实时/历史恢复、结构化答案与独立下载链接。
- `agent-files-transport.xml`：补充 run header 绑定变体后，chat transport 文件当前 25 个通过。这与上条有重叠，不累计历史测试次数。
- 最终 `vue-tsc -b --pretty false` 通过。定向 ESLint 0 errors，`MessageBubble.vue` 整体既有缩进/属性换行等 150 warnings，未为消除存量警告改写整组件。
- 初次 AnswerView 测试夹具误改 request ID 导致既有身份/hash 校验拒绝；最终复用未经修改的真实 fixture，不放松校验。失败日志 `agent-files.xml`、`agent-files-03.xml` 保留；`agent-files-02.xml` 为系统临时目录权限错误，后续使用仓库独立临时目录。

## 前置用户意图历史修复

`sqlite_session_message_store._context_messages` 保留失败轮用户要求，排除 failed/pending 助手事实；当前关联键重试在窗口裁剪前排除自身消息，保持同一次有界读取。已修改旧 `test_attachment_terminal_history.py` 的整轮清空预期为仅保留用户，`terminal-intent.xml` 12 个通过。该改动及专用测试已先前交接。

真实浏览器点击、刷新恢复与真实三轮生成结果由父任务整合核验；单元/组件通过不代替实际验收。

## patched 第三轮真实承接核验

证据：`evidence/dsh-comparison-patched-2-history.json`、`dsh-comparison-patched-3-model-wire.json`、`dsh-comparison-patched-3-state.json`；提取结果为 `evidence/patched3-memory-handoff-evidence.json`。

- 第 2 轮失败用户消息 `e1f5221094dc4e28ae33818235755ad0` 保留完整 Excel 四列及来源区分要求，终态为 failed / `AGENT_TABLE_VERIFICATION_INCOMPLETE`；没有失败助手消息。
- 第 3 轮首个模型请求角色顺序为 system、user、assistant、user、user。第 2 轮失败用户内容逐字保留；唯一历史 assistant 与第 1 轮成功回答完全一致。没有把失败助手事实纳入上下文。
- 当前请求附加继承附件 `att_13c04fba375646f6a349a7403e37bb4e`，实际 `read_attachment` completed。模型随后提交的表头正确为主题、行动建议、具体做法、来源类型、完成标准五列。
- 后续 Analysis proposer 的 evidence query 仍包含完整第 2 轮要求加第 3 轮修改要求，因此这里没有第二次丢失 Excel 约束。
- 首次偏离在模型提交 `submit_attachment_analysis` 时 `statement_kind:null` 被 schema 拒绝。末条 transcript 是该工具的 error；工具当时 `return_direct=True`，未再请求模型改参。通用附件 fallback 随后触发，state 缺少 analysis_draft/excel_sheet_name，却以 delegation=attachment、status=completed、files=[]、error=null 结束。

结论：这轮 memory 与附件继承修复已在真实模型请求中生效，不需继续修改 memory。剩余缺陷是工具参数失败后的执行恢复与交付终态，已交父任务修复；此观察不能算 Excel 验收通过。
