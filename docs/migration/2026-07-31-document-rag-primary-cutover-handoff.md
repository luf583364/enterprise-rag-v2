# 文档 RAG 五层 Primary 第一批交接

日期：2026-07-31

## 本批结论

文档问答 `doc` 路由已经从“旧答案为主、五层链路旁路观察”改为：

```text
Query Routing
  -> Execution
  -> Evidence
  -> Analysis
  -> Delivery
```

新链复用同一轮已授权检索结果；每个选中知识库最多检索一次，Primary 不进行第二轮
向量检索，也不再次读取会话记忆。只有 Delivery 产出的 `AnswerViewModelV1` 是权威
答案；兼容文本和旧引用事件从同一视图与 Evidence Citation Catalog 投影。

`db`、`hybrid`、`business`、原因诊断、报告审批和业务写回不在第一批范围内。

## 开关与当前状态

- 开关：`FF_V2_DOCUMENT_RAG_PRIMARY_V1`
- 本地 `.env`：`true`
- `.env.example`：`false`
- `application.local.yaml`：`true`
- `application.example.yaml`：`false`
- 生效方式：修改环境变量后重启 API
- 回滚：设置 `FF_V2_DOCUMENT_RAG_PRIMARY_V1=false`，重启 API

关闭开关会完整恢复旧文档答案生成路径，不删除索引、历史消息、Trace 或 Comparison
数据。任何开关状态都不能绕过授权与数据控制边界。

## 强制依赖

启动时会校验：

- QueryEnvelope、共享 ContextPacket、RoutePlan 和 ScopeGrant；
- 动态知识库目录与授权资源路由；
- Execution/Evidence Comparison 与运行时；
- AnalysisDirective 与 Analysis 验证；
- Delivery View Model 与 Delivery SSE；
- SQLite application-control persistence；
- Observability 与 Trace lineage。

任一依赖缺失时，API 启动失败，不允许带着不完整链路接管文档答案。

## 运行行为

1. 自动资源路由只在用户已授权知识库中选择候选资源。
2. `AnswerService` 执行一轮检索，每个选中资源最多一次；Primary 不迭代旧答案
   generator，也不发起第二轮检索。
3. 多知识库结果按 `kb_id/index_version` 分成同一
   `ExecutionResultBatch` 中的多个 node，不复制检索。
4. Evidence 执行来源、版本、权限、准入、覆盖与充分性检查。
5. Analysis 只使用已准入 Evidence，Claim 必须通过证据验证。
6. Delivery 生成唯一 Answer View；旧文本和旧引用只是同视图兼容投影。
7. 前端优先渲染 Answer View，刷新后从
   `message-structured-result.v2` 恢复同一模型。

失败策略为 fail closed。授权上下文、来源版本、Evidence、Claim、Citation 或
Delivery 任一关键闭包失败时，返回 `document_rag_primary_*` 错误，不回落到未验证的
旧自由文本。

## 已执行门禁

- `ruff check`：本批相关 Python 文件通过。
- 后端聚焦回归：60 个用例通过。
- 后端完整 `apps/api` pytest：通过，含 7 个环境相关 skip。
- `tests/evaluation`：50 passed，31 skipped。
- 前端聚焦 Vitest：29 passed。
- 前端完整 Vitest：63 files、229 tests 全部通过。
- `npm run build`：TypeScript 检查与 Vite production build 通过。
- 真实本地 `.env` 依赖校验：Primary=`true`、授权资源路由=`true`、SQLite，校验通过。
- 使用真实本地配置导入 `app.main`：109 条路由完成构造，启动导入通过。

Vite 仍报告既有主 bundle 大于 500 kB 的性能警告；不影响本批正确性，但后续可通过
路由级动态导入或 `manualChunks` 优化。

## 人工验证建议

重启 API 后至少验证以下请求：

1. 单知识库命中：答案页面显示结构化 Answer View，引用可打开。
2. 自动选择多个知识库：Evidence 面板显示不同知识库来源，答案没有重复引用。
3. 无证据问题：返回受控错误或限制，不出现编造的旧答案。
4. 刷新会话：Answer View、引用和限制保持不变。
5. 关闭 Primary 开关并重启：同一请求恢复旧文档答案路径。

在 Trace 中检查同一 `request_id`：

- 只有一轮知识检索，单知识库一次；多知识库时每个选中库最多一次；
- Primary 编排运行时为 `document-rag-primary.v1`；
- 多资源时 Execution node 数与实际命中知识库一致；
- Evidence 准入/淘汰原因、Sufficiency、Verified Claim 和 Delivery hash 可追溯；
- 没有第二套 Citation 映射。

## 已知边界

- 当前 Primary 的兼容文本是 Answer View 的确定性投影，不再使用旧 LLM 自由生成答案。
- 未绑定可信 `index_version` 的旧共享集合会被 Evidence fail closed；应重新处理并绑定
  活动索引，不能用假版本补齐。
- 本批没有把 DB、Hybrid 或经营分析切到 Primary。
- 工作区在实施前已有大量未提交改动；本批没有自动提交或合并，避免混入其他在途修改。
