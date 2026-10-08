# 请求级三库 Global Rerank：一次真实问答诊断

日期：2026-09-23。问题：`介绍一下东华能源`。本地已登录云端问答，用户明确授权本次智谱 AI 处理。新会话、浏览器点击计时；成功请求 `e2adceef-da3a-4f5d-a389-46b1dc85d46b`，正式 Fixed E0 `route=doc`，3 个已选知识库、1 个请求级 Tool 调用。页面显示“回答已核验”，3 条引用、2 个来源。公开 Span 只记录库序号，故本次不能从 Span 单独证明各序号对应的具体 KB/Release；授权与逐项 Release 检查仍在执行。

## 分段耗时

| 指标 | 本次观测 |
| --- | ---: |
| 浏览器点击至首段 / 完整回答 | 40,747 / 40,758 ms |
| 后端完整请求日志 | 39,484 ms |
| Query Routing | 1,718 ms |
| 请求内 Retrieval 总墙钟 | 12,898 ms |
| Retrieval 请求级 Embedding 准备 | 77 ms；逻辑调用 1 次 |
| 库序号 0：dense / lexical / hybrid / 召回墙钟 | 1,032 / 625 / 1,782 / 3,157 ms；候选 20 |
| 库序号 1：dense / lexical / hybrid / 召回墙钟 | 265 / 155 / 420 / 750 ms；候选 20 |
| 库序号 2：dense / lexical / hybrid / 召回墙钟 | 62 / 30 / 92 / 172 ms；候选 20 |
| 全局 RRF / dedup / Coverage | 0 / 0 / 15 ms，整数毫秒精度 |
| 全局 CrossEncoder 输入 / 调用 / 排队 / 推理 | 30 个 / 1 次 / 0 / 8,422 ms |
| 全局重排阶段墙钟 / Coverage 后入选 | 8,437 ms / 10 项 |
| Analysis / Delivery | 24,687 / 15 ms |

三库召回并行，不能将三个资源墙钟相加当作 Retrieval 总耗时。`model.embedding` 发布模型 Span 另报 1 次 provider call、1 次 cache hit、582 ms wall / 594 ms provider latency；它覆盖请求中其他嵌入用途，不等同于 Retrieval 请求级 Embedding 的 77 ms，不能把两者简单相加。浏览器首段与完整回答接近，是经过验证的交付文本一次显示，并非模型草稿提前流出。

## 修复与限制

第一次新路径尝试在约 5.5 秒被授权守卫拒绝，未进入召回；原因是路由序元组被直接传给要求规范排序的实时授权守卫。修复仅将守卫的来源绑定排序，库召回和结果仍保持路由序。修复后同题成功，未放宽 ScopeGrant、Release、Evidence、Coverage 或 Citation。三库规范排序与顺序保持已加入回归测试。

旧 G0 的三个同题成功请求，Retrieval 为 20,620 / 20,324 / 20,850 ms，每请求 CrossEncoder 3 次；浏览器完整回答 50,446 / 57,379 / 54,443 ms。本次 12,898 ms Retrieval、1 次 CrossEncoder、40,758 ms 完整回答显示出方向性降时，但环境时点、缓存和样本量不同，且本次公开 Trace 不含具体库身份，**不能当作受控 A/B、P50/P95 或质量改进证明**。本次单样本中 CrossEncoder 推理约 8.4 秒、Analysis 约 24.7 秒，是下一轮凭 Trace 优先检查的阶段；暂不夹带模型、Analysis 或前端改动。

本地 `.env`：`FF_V2_SKILL_MULTI_KB_RETRIEVAL_V1=true`，`FF_V2_GLOBAL_KB_RERANK_V1=true`，Profile `rerank_strategy=global`。两个开关分别控制请求级接线与既有重排策略；示例配置均安全默认关闭。修改 `.env` 或 Profile 后须重启 API。关闭接线开关回到逐库节点；保留接线但选择 `per_resource` 回到逐库重排。原 `retrieve(top_k=...)` 兼容行为未变。为正式 A/B 引入的私有候选记录、读取接口、相关测试/文档及残留私有日志已移除；普通 Trace/审计日志保留。
