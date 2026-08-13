# 文档标准化与 XLSX 安全增强实施记录

**状态：已完成**
**日期：2026-08-12**
**目标：** 将散落的摄取职责收口为一条可测试、可回滚的主链，并以受控方式增强 XLSX 预处理。

## 1. 已落实的主链

```text
上传安全校验与 raw SHA-256 防重
  → Parser
  → DocumentNormalizer
  → Evidence Builder
  → Atomic Publisher
  → Retrieval Verifier
  → ready | pending_activation | failed | needs_ocr
```

- `Parser` 只恢复正文、表格、页码、Sheet 和原始来源结构。
- `DocumentNormalizer` 是唯一结构标准化入口，负责表格预处理、续表连接以及安全诊断。
- `IngestionEvidenceBuilder` 统一构建 prose、`table_text`、质量统计和受业务映射门禁约束的 TableFact。
- `IngestionIndexPublisher` 原子替换同一文件的 vectors 与 facts，并持有旧派生数据备份。
- `RetrievalVerifier` 必须对目标 collection 执行真实查询，使用 `kb_id + file_id + enabled` 精确过滤，并校验来源定位字段。

原始文件字节的 SHA-256 仍是唯一的内容防重事实。Parser/Normalizer 版本和计数只用于审计与重建追踪，不参与第二套内容身份判断。

## 2. 状态语义

- `ready`：发布目标 collection 已通过真实检索验证，而且它就是当前查询绑定的 collection，文件已可被问答链路使用。
- `pending_activation`：新派生数据已在 staging collection 发布并通过检索验证，但知识库仍查询已激活的旧版本；必须完成受治理 rebuild/activate 后才能对问答可见。
- `failed`：解析、标准化、Evidence 构建、原子发布或检索验证失败。不得以“已写入”冒充“可查询”。
- `needs_ocr`：PDF 没有可靠嵌入文本，需要 OCR，不产生空 ready 索引。

## 3. 原子替换与重建门禁

文件替换失败时保留替换前的完整可用状态：

- API 恢复旧 raw 文件、旧 ingestion job 和旧质量统计；
- Atomic Publisher 恢复旧 vectors 与旧 TableFacts；
- 新文件不会以失败 job 的形式残留为可查询派生数据。

知识库 rebuild 在新 collection 上进行。若确定性样本查询得到 zero hit，则以
`REBUILD_RETRIEVAL_VERIFICATION_FAILED` 失败，不把新版本标为 ready，也不改变当前 active index。

staging 构建只写候选向量，不提前改写活跃 TableFact。全量候选事实写入版本 sidecar，并和
`file_id + content_hash + raw SHA-256 + enabled` 源快照一起接受激活门禁；任何新增、删除、禁用、
替换或原始文件漂移都会拒绝激活。TableFact 通过 KB 级 `replace_kb` 原子切换，只有快照内完全匹配
的任务才会进入 `ready`。

## 4. XLSX 原则级 Skill 接入

候选 `document-xlsx` 第三方 Skill 只提供设计原则参考：**未安装、未导入、未执行其脚本**。生产代码只实现仓库内的确定性安全规则：

- `openpyxl` 禁止保留 VBA 和外链；
- 公式只做本地只读计数，绝不求值或执行；
- 宏、外链、隐藏 Sheet、公式和缺失缓存只形成类型化计数、告警和 reason code；
- 对 ZIP member 数、总解压大小、压缩比、Sheet 数、单 Sheet 行列数和非空单元格数执行 fail-closed 门禁；
- 日志、诊断和向量 metadata 禁止记录公式文本、单元格原文样本或 Sheet 名称列表；
- 不改变业务字段映射，不绕过 TableFact 置信度与人工审核边界。

## 5. 配置与回滚

运行开关为 `FF_V2_ENHANCED_XLSX_NORMALIZATION`：

- 本地 `.env` 和 `application.local.yaml`：`true`；
- `.env.example` 和 `application.example.yaml`：`false`；
- 修改开关后必须重启 API；
- 回滚时设为 `false` 并重启，后续 XLSX 摄取停止公式双视图和宏/外链/隐藏 Sheet 等增强画像；ZIP、解压规模、压缩比、Sheet/行/列、扫描单元格数和非空单元格数门禁仍始终执行。已生成索引不会被启动过程自动改写，需要重新处理或 rebuild 才会改变派生数据。

关闭开关不能绕过 XLSX 资源安全，也不关闭上传安全、SHA-256 防重、统一 Normalizer、Evidence、原子发布或检索验证。

## 6. 验收结果

- Normalizer、Evidence Builder、Atomic Publisher、Retrieval Verifier 均有独立合同测试。
- XLSX 增强开/关路径、安全加载参数、资源门禁、来源保留、安全 metadata 和告警均有测试。
- 替换失败回滚、`ready`/`pending_activation`、rebuild zero-hit 和 active index 保留均有回归测试。

补充验收已覆盖 staging facts 隔离、版本 sidecar 完整性、源快照漂移拒绝、路径逃逸防护、SQLite
KB 级事实事务和 activation 补偿回滚。

架构决策见
[`2026-08-12-document-normalization-v1.md`](../decisions/2026-08-12-document-normalization-v1.md)。
