# 我的附件目录 HTTP 合同 v1

版本：`chat-attachment-catalog.v1`。只管理当前身份拥有的现存会话附件；不支持跨会话重新绑定或提问。与 `/api/chat/attachments` 的上传、job、原会话操作并存，不改变其 DTO 或 SSE。

## 入口与授权

前缀 `/api/chat/attachment-assets`。所有请求使用现有登录态/API-key 身份解析，客户端不得指定 actor。目录每次与现存来源会话重新校验；其他账号、不存在或已撤销的内容统一 404。

| 请求 | 成功响应 |
| --- | --- |
| `GET /capability` | `200 {schema_version, enabled}`，关闭功能时仍可读取 false |
| `GET` | `200 {schema_version, items, next_cursor}` |
| `GET /{ref}` | `200` 单个安全条目，不包含存储地址 |
| `GET /{ref}/content?disposition=inline\|download` | `200` 原始文件内容；默认 download |
| `DELETE /{ref}` | 204 清理完成，或 `202 {schema_version, status: "delete_pending"}` |

开关关闭时，除 capability 外均返回 503；前端隐藏入口。未认证 401；非法参数/游标 422；提供方或目录数据库暂时不可用 503，不能伪装为空结果。重复删除本人已删除记录返回 204；仍待清理时允许重试，不允许因此访问内容。

## 分页与筛选

- `q`：文件名包含匹配，最多 200 字符，`%`/`_` 作为普通文字。
- `session_id`：可选，仅接受本人现存会话，最长 64 字符。
- `created_from` / `created_to`：必须含时区，内部归一 UTC；起点包含、终点不包含。界面结束日期转换为次日零点。
- `status`：可选 `ready` / `unavailable`。
- `limit`：默认 20，上限 100。
- `cursor`：最多 1024 字符，不透明游标，绑定当前 actor 和筛选条件；排序为上传时间/ref 倒序。游标不是授权凭证，查询仍重新限定身份。

`items` 仅含：

```json
{
  "attachment_ref": "att_0123456789abcdef0123456789abcdef",
  "file_name": "说明.txt",
  "content_type": "text/plain",
  "source_type": "document",
  "size_bytes": 128,
  "created_at": "2026-09-08T02:00:00+00:00",
  "source_session_id": "owned-session",
  "source_session_title": "设备咨询",
  "status": "ready"
}
```

`source_type` 为 image/document；空标题显示“未命名会话”。不输出 owner、provider、磁盘路径、hash、原文、索引或内部异常。`ready` 是原文件可访问状态；不表示早期文件拥有完整派生分析清单。

## 内容与删除

内容响应使用 `Cache-Control: no-store`、`X-Content-Type-Options: nosniff` 和安全编码的文件名。Markdown 按纯文本返回；仅图片、PDF、纯文本允许 inline，其他格式强制下载。前端图片/文本在受限预览中显示，PDF 沿用隔离的新窗口原生浏览器查看器，禁止窗口 opener。

下载不依赖提取文本；已登记原文件缺失或 hash 不符时标记 unavailable，允许所有者删除。暂时性 I/O 故障不永久标记 unavailable。下载/预览以及发布、导入、撤权、清理记录复用账户活动日志，不记录正文或内部路径。

删除先事务撤权，再清理原文件、文本、清单和索引。来源会话删除后不返回历史条目，清理记录保留直至完成。开关回滚不恢复被撤销的 ref。已发送到客户端的内容无法收回，前端在退出/换账号/离开页面时取消请求并释放预览 URL。

权威 Python DTO 位于 [目录 schema](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/schemas/chat_attachment_catalog.py)，共享 TS 位于 [附件类型](E:/TraeWorkStation/enterprise-rag-v2/packages/shared-types/src/chat-attachments.ts)，web 通过本地类型文件重导出。
