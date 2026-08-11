# 真实文档检索失败链路修复交付

日期：2026-08-10

## 验收结论

代码级故障已修复并通过全量门禁：授权资源检索失败不会再被前端误报为“请求已完成但没有答案”，
Document RAG Primary 也不会继续把没有活动索引的知识库盲选进检索链路。

本次没有重建真实客户文档索引。当前运行库只有 `xlsx-v2` 是活动索引；`pdf` 没有活动版本，
因此碳纤维等位于 `pdf` 知识库的问题在完成索引重建前会明确失败，而不是生成空答案或未验证答案。

## 修复内容

1. `AnswerService` 在全部授权资源检索失败时抛出类型化
   `AUTHORIZED_RESOURCE_RETRIEVAL_UNAVAILABLE`；部分资源失败仍保留其余证据。
2. Chat 主链向 SSE 仅发送稳定错误码和安全中文文案；服务端 Trace/Query Log 记录失败数量和类型，
   不向客户端泄露资源 ID、凭据、供应商响应或底层连接信息。
3. Document RAG Primary 的资源目录只接受活动 `index_version`。指定范围和全部授权模式发现目录不完整时
   fail closed；Auto 只有明确命中活动资源时才能忽略无关的未就绪知识库。
4. 前端把 `error -> done` 投影为 `failed`，保留后端安全文案与错误码；正常答案、零命中拒答和
   Citation 契约不变。
5. 运行手册已补充活动索引门禁、错误投影和回滚说明。

## 运行态事实

- `FF_V2_DOCUMENT_RAG_PRIMARY_V1=true`
- `FF_V2_AUTHORIZED_RESOURCE_ROUTING=true`
- `FF_V2_EXECUTION_EVIDENCE_SHADOW=false`
- `data/app.db` 的 `index_versions` 只有：
  - `xlsx-v1`：`failed`，0 chunks
  - `xlsx-v2`：`active`，91 chunks，`zhipu:embedding-3`
- 现存历史向量为智谱 `embedding-3` 的 2048 维表示，本地 BGE 配置为 512 维；两者不能热切换并复用旧索引。

## 验证结果

- 后端聚焦回归：44 项通过。
- 后端完整 `pytest`：通过；只有既有跳过项和 1 条 Starlette 弃用告警。
- Evaluation：51 项通过，31 项跳过。
- 前端聚焦 Vitest：45 项通过。
- 前端完整 Vitest：63 个测试文件、230 项通过。
- 前端 `vue-tsc -b && vite build`：通过。
- 前端 ESLint（零 warning）：通过。
- 后端 Ruff：通过。
- `git diff --check`：通过。

## 生效与回滚

代码变更后必须重启 API；如果前端不是 Vite 热更新环境，也需要重启 Web。重启后，同类失败应显示
“授权知识资源暂时无法检索，请稍后重试”或资源索引未就绪的安全错误，不再出现完成态空答案。

如需临时退出 Document Primary，将根 `.env` 的
`FF_V2_DOCUMENT_RAG_PRIMARY_V1=false` 后重启 API；这只恢复旧文档交付路径，不删除索引、消息、Trace
或新合同，也不能绕过 RBAC、授权范围和 Evidence 控制。

## 尚需 Owner 决策

要让 `pdf` 中的真实问题恢复可回答，必须从原始文件重建并激活新索引：

- 继续使用智谱：恢复/确认 Embedding 网络访问，然后按现有 2048 维 provider 重建 `pdf`；这会把待索引
  文档内容发送给外部服务，需要 Owner 明确授权。
- 切换本地 BGE：不得复用旧向量，必须重建所有需要切换的知识库并通过检索回归后再激活。

在 Owner 选择前，本次修复保持 fail closed，不自动上传文档，也不制造混合维度索引。
