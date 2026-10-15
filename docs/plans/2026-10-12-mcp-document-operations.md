# MCP 文档操作实现计划

Owner 已同意接入上传、重命名、启停和重新处理四个文档操作；不包含删除、发布、权限修改或工作租约管理。

1. 复用现有 STDIO 接入和 HTTP 请求保护，读工具保持兼容；增加独立默认关闭的 `FF_V2_MCP_DOCUMENT_OPERATIONS_V1` 和本地配置镜像。
2. 四个写工具固定调用既有 API，必须提供稳定的 operation_id 作为 Idempotency-Key；超时/网络/返回结果校验失败时明确结果未确认，禁止自动重试或声称回滚。
3. 上传仅读取 `MCP_UPLOAD_ROOT` 下的普通文件，默认 `data/raw_documents`；限制大小、阻止目录穿越/符号链接逃逸，复用已有 upload_security 验证。其余操作必须指定 KB/document ID。
4. 写前经受控 API 校验 KB 或文档目录；写后核对 KB/document、operation_id 和候选版本，输出带版本的安全结果，不转发原始错误/元数据。现有状态工具查询 ChangeJob；activation_performed=false 表示本次未发布，实际活动状态仍由目录决定。
5. 验证协议发现、关闭兼容、权限拒绝、幂等头、请求路径/文件隔离、超时待确认和返回契约；本地真人数据只读核验，真实写入使用隔离测试 API。
6. 更新 ADR、契约、操作手册、Codex 八工具白名单和超时，接入重连后核验发现；不提交/合并其它并行改动，不宣称全量后端门禁已绿。

## 完成记录

2026-10-12：四个文档操作、默认关闭的类型化开关、.env/安全模板/YAML 镜像及有界上传目录已实现。全局 Codex 配置保留原连接名，允许八工具、tool_timeout_sec=210。真实 STDIO 会话发现八工具（四读四写），读取本地 API 的七个知识库成功；没有对真实客户文档执行写入。

最终专项及受影响 API/认证/配置回归：234 passed、1 skipped（当前 Windows 不允许创建符号链接，专用符号链接逃逸用例跳过）；相关发布快照评估：10 passed；前端：131 files / 827 passed；针对五个 MCP Python 文件的 Ruff 检查通过。隔离 ASGI 真实路由验证同编号同输入上传只产生一次任务，MCP 写关闭不改变原 API。

ADR、接口说明和系统操作手册已更新。FF_V2_MCP_DOCUMENT_OPERATIONS_V1 本地 true，依赖只读接入、UI、发布管线、table_facts、现有管理身份与本地 API；重连 MCP/Codex 加载工具，无须为适配器重启 API。回滚置 false 并同步 local YAML，保留读取/已提交任务。此次未合并、切换流量或推进阶段；原全量后端未完成的限制仍保留。
