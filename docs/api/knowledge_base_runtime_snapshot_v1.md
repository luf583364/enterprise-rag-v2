# KnowledgeBaseRuntimeSnapshot v1

`GET /api/admin/knowledge-bases/runtime` 返回管理控制台使用的只读运行态快照。

## 安全边界

- 同时要求 `FF_V2_UI=true`、`FF_V2_KB_RUNTIME_CONSOLE=true` 和现有管理端认证。
- 只读取知识库注册表、摄取任务、受管向量集合和索引版本；不执行检索、不修改
  集合、不扩大 actor/tenant/source 范围。
- 关闭专项开关返回 503。前端禁止回退到 mock 或静态样例。

## 计数语义

- `activeChunkCount`：当前活动检索集合内的物理 Chunk 数。
- `storedChunkCount`：该文件在受管活动、暂存、注册及版本集合内的物理行总数。
- `uniqueChunkCount`：按 Chunk ID 跨集合去重后的数量。
- `collectionStats`：每个实际有数据的集合及其角色。角色可同时包含
  `active`、`staging`、`registry`、`legacy`、`version`。

## 文档状态

- `active`：完成且活动集合有 Chunk。
- `staged_only`：物理数据存在，但活动集合为零。
- `multi_collection`：活动集合可检索，同时还存在其他受管副本。
- `missing`：任务完成但所有受管集合都没有 Chunk。
- `processing`：任务处于 uploaded/parsing/chunked/indexed。
- `failed`：任务 failed 或 needs_ocr。

`retrievable` 仅在文件启用、任务为 ready 且活动集合 Chunk 大于零时为 true。
前端不能覆盖该判定。

## 空值

知识库注册表当前没有负责人、标签、用途描述和业务版本号。契约不伪造这些字段；
前端显示“未配置/暂无数据”。
