# 真实文档检索恢复设计

日期：2026-08-10

## 问题

真实请求已经证明 HTTP、鉴权、会话和 SSE 入口可用，但授权资源全部检索失败后，后端仅留下
`chat.retrieval=status:error`，随后继续发送 `done`。前端没有把既有 `error` 事件投影为失败结果，
最终用“请求已完成但没有答案”覆盖了真实、安全的错误信息。

同时，本地运行库只有 `xlsx` 存在活动索引版本；`pdf` 等知识库仍绑定旧共享集合。
Document RAG Primary 若继续把未版本化资源当作候选，只会在检索或 Evidence 阶段较晚失败。
当前向量为智谱 `embedding-3` 的 2048 维向量，本地 BGE 为 512 维，禁止热切模型复用旧索引。

## 方案选择

不采用“只关闭 Primary”或“只打开本地 fallback”。前者掩盖数据未就绪，后者会产生向量维度和
fingerprint 不一致。采用以下最小闭环：

1. 保持冻结 SSE 事件结构不变，继续允许 `error -> done`，但消费端必须以 `error` 为权威失败状态。
2. 授权资源全部失败时抛出应用层类型化异常，只向用户暴露稳定错误码和安全文案；Trace 记录失败
   资源数量，服务端日志记录异常类型，不记录密钥、文档内容或后端响应正文。
3. Document RAG Primary 的授权资源目录只允许活动索引进入候选；全部未就绪时在检索前 fail closed，
   返回“索引未就绪”，不调用 Embedding，不回落到未验证答案。
4. 不在本批自动重建真实索引。重建必须由 Owner 选择智谱或本地模型；切换模型必须从原始文件重建，
   不能复用 2048 维旧向量。

## 数据流

```text
Authorized Resource Routing
  -> active-index readiness filter
  -> AnswerService multi-resource retrieval
  -> typed safe retrieval failure
  -> SSE error + done
  -> business adapter status=failed
  -> dialogue renders server-safe message and request_id
```

## 验收

- 全部资源检索失败时，后端错误码为 `authorized_resource_retrieval_unavailable`，Trace 含失败数量。
- 未激活索引不能进入 Primary 候选；全部未就绪时检索调用次数为零。
- 前端收到 `error -> done` 后结果为 `failed`，显示安全错误文案，不再显示空答案兜底。
- 正常答案、零命中拒答、部分资源失败和旧路径回滚行为保持不变。
- 后端聚焦 pytest、前端聚焦 Vitest、完整前后端回归和构建通过。
