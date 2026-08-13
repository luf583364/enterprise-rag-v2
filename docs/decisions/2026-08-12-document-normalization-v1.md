# ADR：Document Normalization v1 与 XLSX 安全增强

- Status: Accepted
- Date: 2026-08-12
- Owner: Ingestion
- Runtime switch: `FF_V2_ENHANCED_XLSX_NORMALIZATION`

## Context

文档解析后的标准化、表格转文本、TableFact 构建和索引写入原先集中在摄取编排中，导致职责边界不清；“写入完成”也不能证明文件已经在当前查询范围内可检索。文件替换若在中途失败，还必须保证现有可用知识不被新失败内容破坏。

XLSX 还存在宏、外链、公式、隐藏 Sheet 和压缩炸弹等输入风险。通用 `document-xlsx` Skill 对这些问题提供了有用的方法论，但 Agent Skill 不是可直接嵌入生产 API 的运行时依赖。

## Decision

采用唯一摄取主链：

```text
Parser
  → DocumentNormalizer
  → Evidence Builder
  → Atomic Publisher
  → Retrieval Verifier
```

1. `Parser` 只恢复来源结构并输出统一 `ParsedDocument`。
2. `DeterministicDocumentNormalizer` 是表格预处理和续表连接的唯一标准化入口，输出 Parser/Normalizer 版本、安全计数及来源信息。
3. `IngestionEvidenceBuilder` 构建向量 Evidence 和受映射门禁约束的 TableFact；它不写存储。
4. `IngestionIndexPublisher` 对查询活跃 collection 中的同一文件执行 vectors/facts 原子替换，并保留可回滚的旧派生数据备份；staging 构建不得提前改写活跃 TableFact。
5. `RetrievalVerifier` 对发布 collection 执行真实查询，强制使用 `kb_id`、`file_id`、`enabled` 过滤，并要求命中项含页、Sheet、块、表、行或 `source_span` 等来源定位。

原始上传字节的 SHA-256 是唯一防重事实。Parser/Normalizer 身份、schema 版本和计数是安全审计 metadata，不构成平行哈希或第二套防重规则。

## Ready 与激活语义

- `ready` 仅表示：目标 collection 已通过检索验证，且它与当前 query collection 一致。
- `pending_activation` 表示：staging collection 已发布并验证，但当前查询仍绑定 active index。只有受治理 rebuild 成功并显式 activate 后，新内容才进入查询主链。
- 发布或验证失败进入 `failed`，Atomic Publisher 恢复旧 vectors/facts。
- 文件替换 API 同时恢复旧 raw、旧 job 和旧质量统计，因此替换失败保留旧 raw/vectors/facts/job 的完整可用状态。

知识库 rebuild 必须在新 collection 上通过样本检索。zero hit 触发
`REBUILD_RETRIEVAL_VERIFICATION_FAILED`，新版本不得 ready/activate，旧 active index 保持不变。

候选版本的 TableFact 不进入活跃仓库，而是写入受控的版本 sidecar。sidecar 使用
`sha256(index_id)` 目录和相对引用，并校验 schema、SHA-256、数量、KB、文件范围和
`fact_id` 唯一性。rebuild 同时冻结排序后的 `job_id/file_id/content_hash/raw_sha256/enabled`
源快照；activate 前若文件集合、任务状态、内容哈希、原始字节哈希或启用状态漂移，则拒绝切换。
只有本次快照内且完全匹配的任务会从 `pending_activation` 收敛为 `ready`。

TableFact 在单个 KB 内通过仓库级 `replace_kb` 原子替换；SQLite 实现在同一事务中删除旧事实并
写入新事实。TableFact、任务状态和索引注册表仍属于跨存储的应用层补偿边界：可捕获异常会恢复
旧事实和任务状态，并保持注册表未激活；进程在步骤间硬崩溃的自动收敛属于后续 activation journal
增强，不在本 ADR 中声称为跨存储 ACID 事务。

## XLSX 安全决策

第三方 `document-xlsx` Skill **未安装、未执行、未作为生产依赖**。只在审查后采用以下原则，并由仓库内代码独立实现：

- `keep_vba=False`、`keep_links=False`；不运行宏、不跟随外链；
- 公式视图只用于类型化计数，不执行或求值；
- 宏、外链、隐藏 Sheet、公式及缺失缓存只输出固定安全计数、告警和 reason code；
- ZIP member、总解压大小、压缩比、Sheet 数、单 Sheet 行列数及非空单元格数超限时 fail closed；
- 禁止在日志、诊断或向量 metadata 中记录公式文本、单元格内容样本和 Sheet 名称列表；
- 保留 Sheet/行/`source_span` 作为来源定位，不修改业务字段映射或 TableFact 判定。

## Rollout and rollback

XLSX ZIP、解压规模、压缩比、Sheet/行/列、扫描单元格数和非空单元格数门禁属于上传后的不可绕过控制面，开关开启或关闭都执行。`FF_V2_ENHANCED_XLSX_NORMALIZATION` 只控制公式双视图、宏/外链/隐藏 Sheet 等增强安全画像。

该开关的代码默认值与示例配置为 `false`；本地验证环境的 `.env` 和 `application.local.yaml` 为 `true`。修改后必须重启 API。

回滚步骤：

1. 将 `.env` 中 `FF_V2_ENHANCED_XLSX_NORMALIZATION=false`；
2. 重启 API；
3. 后续 XLSX 摄取不再运行增强画像，但仍执行全部资源安全门禁。

回滚不会关闭 ZIP/工作簿资源门禁，也不会绕过上传安全、SHA-256 防重、统一 Normalizer、Evidence 构建、原子发布、检索验证、授权或索引版本治理。现有派生数据不会自动改写；如需改变历史 XLSX 结果，必须重新处理文件或 rebuild。

## Consequences

摄取完成现在同时包含“结构已标准化、派生数据已原子发布、目标 collection 可真实检索”三项证据。代价是每次增强 XLSX 摄取需要额外的本地只读扫描，且已有 active index 的知识库在 direct upload 后会明确停留在 `pending_activation`，直到完成 rebuild/activate。
