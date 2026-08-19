# 知识库一键构建并激活设计

## 目标

把文件处理完成后的 `pending_activation` 状态变成普通管理员可完成的页面流程。用户不填写 ContentVersion、索引版本或 Release ID；系统在现有 `KnowledgeBaseOperationsService` 内顺序调用候选索引构建、Release 构建、验证和原子激活。

## 交互

- 任务中心显示知识库级发布状态，而不是为每个文件提供“激活”按钮。
- 首次发布没有已批准画像时，弹出画像确认表单；画像名称、说明和分类字段由人确认。
- 已有活动 Release 时，复用其 ProfileVersion 与 ProfileIndexVersion，直接构建最新内容版本。
- 发布过程中禁止重复提交；成功后刷新文件列表和发布状态。
- 失败时保留当前活动 Release，不把候选构建失败误报为已发布。

## 应用服务边界

新增两个管理员操作：

1. `GET /api/admin/knowledge-base-operations/kb/{kb_id}/publish-readiness`
2. `POST /api/admin/knowledge-base-operations/kb/{kb_id}/publish`

Readiness 返回当前活动 Release、row version、候选/活动文档数和是否需要首次画像。Publish 请求必须回传观察到的活动 Release 与 row version；所有写入仍复用现有会话授权、KB owner/admin 校验和最终 Release CAS。

## 不包含

- 不增加数据库表或 migration。
- 不改变检索、聊天、Citation 或 SSE 合同。
- 不为画像自动编造业务语义。
- 不逐文件激活；激活单位始终是知识库 Release。
