# T03 已发布数据追溯

日期：2026-09-10。范围：本地只读检查；没有向模型发送企业内容，没有执行远程 SQL，没有修改来源绑定、原文件、索引或 V1。

## 结论

T03 的订单/销售文件记录已经存在于当前已发布的“采购款”知识库。现有本地精确标识符检索可取回全部 19 行，用户所需七个字段也已在原表中定义。当前数据库 QueryCatalog 没有 `order_by_brand`，只能解释错误选择数据库入口后的失败，不能解释为业务数据不存在或这些字段尚未定义。

## 当前来源与版本

| 对象 | 只读检查结果 |
| --- | --- |
| KB | `xlsx`，名称“采购款”，active |
| 文件 | `7.22采购款.xlsx`，`Sheet1` |
| 本地原文件 | `data/raw_documents/xlsx/69052861e7f844b1aa48b2343d4e4822.xlsx` |
| Document ID | `69052861e7f844b1aa48b2343d4e4822` |
| Revision ID | `baseline-revision-9f305f1f998d5430a65689c9eb0d4ad5f5bce9a809b7e1c6` |
| 原文件 SHA-256（已发布 revision 元数据） | `c1a33ac09e3e686469f80ffbd93d3719c3275d78bb4b8ca813adc7f872343ce1` |
| Active Release | `release-5682f7ba9aba476d820b3c95d2c42843`，ready |
| ContentVersion | `baseline-content-004a24d1bf0f2232274f77e8adb06109ddb4120b60e2dd7b` |
| DocumentIndexVersion | `document-index-919402dd51914b10a798c2b8bd630d8c`，ready，91 chunks |
| TableFactIndexVersion | `table-fact-index-8442a29981d64676a001c8623ee0ebdf`，ready，0 facts |
| 发布 collection | `kb_release_fe83e653ffe867173082db2a00a70fa3a140a78bfd7739db9cd286ace74e3bfb` |

SQLite `data/app.db` 的 `knowledge_bases`、`knowledge_base_releases`、`knowledge_base_content_manifest_items`、`document_revisions`、`index_versions` 和 `vector_records` 共同确认上述关系。collection 按现有 `_candidate_collection_name` 规则，由当前文档索引 ID 和 content manifest hash 计算；没有使用历史 legacy collection。

Excel 数据在发布索引内为 `chunk_type=table_text` 的逐行文本，保留 `table_id`、`row_id`、`source_span` 与 ContentVersion。`table_facts=0` 不代表表格内容缺失。

## 精确匹配验证

使用 `apps/api/.venv/Scripts/python.exe`，以 `sqlite3.connect(..., mode=ro)` 构建只读 session，再调用现有 `SqliteVectorStore.query_identifiers`。没有提供 embedding provider，也没有发起外部模型调用。

- 查询使用用户的 T03 订单/销售问题；现有标识符提取结果为 `T03`。
- 显式过滤当前发布 collection、`kb_id=xlsx`、`enabled=true`、上述 ContentVersion；`top_k=MAX_IDENTIFIER_MATCHES`（50）。
- 返回 **19 行**，耗时 **0.031 秒**；按现有 `estimate_tokens` 合计 **3654 tokens**。这是单次本地诊断测量，不是性能 SLA。
- `openpyxl` 以 `read_only=True, data_only=True` 检查原文件，同样发现 **19 行**牌号单元格精确等于 `T03`。
- 原表物理行号：2、23、27、28、29、30、31、34、48、52、53、54、55、62、70、71、75、76、77。
- 发布索引出处：`Sheet1:r1`、`r22`、`r26`、`r27`、`r28`、`r29`、`r30`、`r33`、`r47`、`r51`、`r52`、`r53`、`r54`、`r61`、`r69`、`r70`、`r74`、`r75`、`r76`。索引数据行编号不包含 Excel 表头，因此与物理行号相差 1。

用户要求的字段原名均存在：`成交方式`、`数量`、`销售单价 USD`、`销售总额 USD`、`采购单价 USD`、`采购总额 USD`、`交期`。本报告不复制交易金额、客户、合同号或其他行内容。

已批准 Profile 名称为“外贸采购款台账”，其描述覆盖成交方式、销售/采购 USD 单价与总额。发布资源的 `ResourceDescriptor` 已通过现有目录机制提供 `structured_file_lookup` 能力。

## 历史成功链与业务语义证据

- 2026-07-28 请求 `5c9ec106-fb3d-4077-a5f6-61ef144b143d`：`route=doc`、`query_type=order_by_brand`、`kb_id=xlsx`、`refused=false`、`context_selection_mode=identifier_complete_rows`。持久化回答包含上述七列表头。该历史回答存在并不证明其覆盖了当前全部 19 行。
- 2026-08-11 请求 `7011caaf-e9fa-4994-81a1-2bb6922d65d7`、`d79499d0-a9d6-4a8d-810b-9e0bc1c76963` 同样通过 `doc / order_by_brand / xlsx` 成功交付，引用指向同一个文件的具体数据行。
- [演示验收记录](../showcase/fde-demo-final-acceptance.md) 的“真实链路验收”已记载指定采购款知识库后，精确合同检索返回该文件及 `Sheet1:r1`。
- [2026-08-25 路由计划](../plans/2026-08-25-unified-query-routing-fix.md) 的 Batch B 明确记录：显式知识库/文档/附件范围的订单查询进入文件路径，无显式范围仍进 DB。
- [资源选择合同](../api/resource_selection_plan_v1.md) 已定义 `auto/all_authorized` 在授权资源内受控选择；恢复来源选择必须沿用该授权和版本边界，不能通过数据库失败后的无条件跨库回退实现。

## 旧 MySQL 模板不适用于本例

只读检查冻结 V1 的 `E:/TraeWorkStation/AICustomerService/demo/db_qa.py`：其 `order_by_brand` 模板从 MySQL `testlink` 按商品牌号查订单号、客户名称、配送量和提货时间，没有本例所需的成交方式、销售/采购 USD 单价与总额。因此复制该旧模板不能恢复这里已经存在的七列文件查询，也不能据此推断真实 MySQL 当前存有这些 T03 记录。本次没有连接或查询该 MySQL。

## 本报告的验证边界

已证明原文件、当前发布版本、19 行精确匹配及历史成功路径。未以本次只读检索证明新的 Query Routing → Execution → Evidence → Analysis → Delivery 整条链能够按七列完整交付；来源选择与最终表格投影必须单独验证。

## 表格投影追加核查

对已经定位的 19 行做本地投影夹具验证：把行内容转换为现有 `DocumentSupportContent`，为夹具提供逐行 Evidence ID 和已验证引用集合，再调用 `DocumentTableDataViewProjectorV1.project`，最后调用现有 Answer View 的 `_table_block`。夹具没有执行授权请求，也没有向模型发送内容；它只验证投影算法，不替代真实权限、Evidence admission、Snapshot 校验或整个聊天入口验收。

结果为 **1 个 VerifiedDataView、7 列、19 行、133 个 supported 单元格**，各单元格保留所属行的 Evidence ID。Delivery 输出 **data_table、7 列、19 个内联行、19 个行引用**，每个单元格均绑定引用；默认 50 行上限下不需要额外分页 Artifact。

代码中两条现有路径必须区分：

- `DocumentRagPrimaryRuntime → AnalysisPassiveShadow → AnalysisShadowRunner` 已在 Snapshot 验证后调用 `DocumentTableDataViewProjectorV1`，再将 `verified_data_views` 传给 Delivery；现有 `test_document_rag_primary_runtime.py` 和 `test_document_table_data_view_projector_v1.py` 已有规范表格投影用例。
- 本次读取时，`FixedE0PrimaryRuntime` 的 `BatchFirstDocumentAnalysis` 仅调用 `StructuralAnalysisStrategy → ClaimVerifierV2 → VerifiedSnapshotBuilderV2 → AnalysisOutputAdapterV1`，没有调用上述现成表格投影器。其 document-support Claim 是原文 `exact_excerpt`，因此不能假定选择文件后就自然得到七列表格。

如果来源修复落在 FixedE0 路径，最小可复用策略是在其 Snapshot 验证之后调用现有 `DocumentTableDataViewProjectorV1.project(directive, evidence, snapshot)`，把结果传入现有 `AnalysisOutputAdapterV1.adapt(..., verified_data_views=...)`。此策略不需要新增 DTO、SQL、字段口径或引用映射；本只读追溯任务没有实施该生产接线。
