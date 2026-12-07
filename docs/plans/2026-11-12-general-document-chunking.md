# PDF、Word 与表格通用分块执行计划

日期为 2026-11-12。本文件是待执行计划，依据本轮源码核对、上轮真实资料检查和本机合成复现。当前工作区相关模块已有修改，实施以当前工作区为基线，按实际补丁保留并行成果。

**目标**是让现有「测试」知识库通过重新处理原件得到完整、可定位的检索证据。分块规则根据标题、段落、问答和表格结构工作，验收覆盖多种文件和合成反例。每批修改后提供可对比的结果和评分。

**架构**沿现有解析、标准化、索引构建和 Release 流程实施，继续由既有五层主链使用发布后的证据。复用 ParsedDocument、ParsedBlock、ParsedTable、结构化 chunker、跨页续表、质量过滤与引用身份。优先修复信息丢失，再改善边界，最后按证据决定是否调节长度和重叠。

**技术基础**沿用 Python、Pydantic、python-docx、PyMuPDF、现有向量存储和 pytest。真实试检索继续使用知识库页面入口。

## 已有依据与需要补核的部分

| 项目 | 已核对结果 | 实施影响 |
| --- | --- | --- |
| 表格空表头 | preprocess_table 用非空 headers 筛选单元格，空表头下的非空行名会丢失。真实宣传页与合成矩阵均复现 | 先修标准化结果，检查 TableFact 字段映射和索引文本两个消费者 |
| 表格空值行 | 行名丢失后，重复表名和表头仍可能使记录通过长度过滤 | 质量判断必须观察实际内容，行名、0、否定值和空值分别保留语义 |
| Word 主题边界 | 解析器保留 heading 类型，正文入库目前只有 Markdown 使用结构化路径 | 将可信标题结构接入现有分块能力，并检查无标题文档回退 |
| PDF 页边界 | 通用 chunker 遇页变化立即分块，已发现原句跨页被截开 | 补齐续文时同时解决两页来源定位 |
| PDF 解析能力 | PdfTextParser 读取文本，AdvancedPdfParser 可组合表格提取器与 OCR | 每份样本先记录实际解析器、结构输出及启用配置 |
| 现有续表能力 | normalization 已调用 link_continued_tables，相关测试覆盖续表标记、表头匹配、三页续表和页码 | 扩展必要边界，复用已有逻辑 |
| 重新处理 | 从当前 manifest 指定的 Revision Blob 读取原件并校验 hash，产生候选 | 重新处理后需构建、验证和激活新版 Release，试检索才会读取新版 |

此前界面短摘录与真实 chunk 的长度曾不同。每轮同时保留原始 chunk、命中摘录和展开上下文，分别检查它们的范围。此前 v4 结果只作为历史基线，实施前再次确认活动 Release。

RAGFlow 的参考限于官方 v1.0.0 分块文档。可复用的思路包括解析与分块分离、标题层级、按句控制长度以及表格邻近上下文。其 token 参数与本项目字符参数分别记录。当前没有同语料运行 RAGFlow 的效果证据。[RAGFlow 分块组件](https://ragflow.io/docs/v1.0.0/configure_chunker_component)

## 阶段 0　固定原件、启用路径和验收基线

1. 记录分支、HEAD、相关未提交 diff 和相关源文件 hash。核对本地运行实例的启动路径、加载代码及配置。
2. 在当前「测试」库核对 KB ID、授权、活动 Release/index、启用文件清单和原件 hash。保留上轮已选母公司、子公司、宣传表格及问答的原文位置。
3. 对每个代表文件记录实际 parser、解析版本、正文块、表格 raw_matrix、合并区域和标准化输出。PDF 另核对文本层、版面阅读顺序和是否真正提取到表格。
4. 用下方小型验收集建立基线，保存原始响应、排名、chunk ID、来源范围、摘录及展开内容。定位记录保存在现有本机诊断目录，真实资料保持当前授权范围。
5. 在现有测试中保存三个已复现缺陷，并添加各自反例。独立失败继续记录，不影响其余独立检查。

本阶段产物是可重放的基线与源文核对表。验收集预期取自原件。文件名、问句、公司名和样本牌号仅出现在测试输入与证据中。

## 阶段 1　修复表格信息保留

主要修改 [preprocess.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/table_facts/preprocess.py)、[table_text_renderer.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/retrieval/table_text_renderer.py)。按需要调整 [base.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/ingestion/parsers/base.py) 与 [quality.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/retrieval/quality.py)。检查直接调用方 [normalization.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/ingestion/normalization.py) 和 [ingestion_evidence_builder.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/ingestion/ingestion_evidence_builder.py)。

1. 给空表头、重复表头、仅行名、真正空行、数值 0、否定值和显式合并区域补充最小回归，运行并记录修前结果。
2. 保留原列位置与非空单元格。无语义表头时使用可追溯的位置表示，并避免覆盖同名列。位置名称进入映射推断前按现有置信与确认规则处理。
3. 让索引文本携带表名、真实表头、行名、值及已有单位。标题与邻近说明使用原文和来源定位，限定在同一版本的相关表格范围内。
4. 仅依据明确合并区域恢复被合并覆盖的单元格。空白维持空白。仅行名的行可用于定位，该行中的空白数据不能产生适用性或数值结论。
5. 质量过滤识别有效内容，避免靠重复表名和表头保留空内容记录。复验 TableFact 的字段映射、数值、单位与行引用。
6. 复用 [table_continuation.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/ingestion/table_continuation.py)，检查相邻同表续接、异表不串接、每行页码和原始位置。

若 DOCX/PDF 原解析结果缺少合并几何，先在已有 [docx_parser.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/ingestion/parsers/docx_parser.py)、[advanced.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/ingestion/parsers/advanced.py) 和 [pymupdf_extractor.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/ocr/pymupdf_extractor.py) 定位具体缺口，再补必要结构。结构有歧义时保留原始内容与限制。

验收要求为真实宣传表格行名可检索、值与列对应正确、单位与引用无损，合成的空行、重复表头和多级表头均按原文保留。另回归 XLSX，因为它也使用共享标准化代码。

以下命令均从仓库根目录执行。先在当前验证终端设置导入路径，然后按阶段运行定向组，保存独立失败及修后结果。修前新增用例应复现对应缺陷，修后对应断言及受影响既有用例应通过。

```powershell
$env:PYTHONPATH = Join-Path (Get-Location).Path 'apps/api'
```

```powershell
& apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests/test_table_header_context_repair.py apps/api/app/tests/test_table_continuation.py apps/api/app/tests/test_docx_parser.py apps/api/app/tests/test_text_first_ingestion.py apps/api/app/tests/test_ingestion.py -q
```

## 阶段 2　接通 Word 结构与问答边界

主要修改 [docx_parser.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/ingestion/parsers/docx_parser.py)、[chunker.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/retrieval/chunker.py) 和 [ingestion_evidence_builder.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/ingestion/ingestion_evidence_builder.py)。

1. 用两个独立标题、父子标题、无标题正文和超长段落建立边界测试。
2. 从 Word 标题样式和已有可信结构生成 heading_path，复用现有结构化分块。上下级标题作为所属正文的上下文，内容归属保持可追溯。
3. 识别有明确重复标记的问答边界。长答案拆分后保留所属问题与位置，普通句子里的问号继续按正文处理。
4. 无可靠标题或问答结构时按段落及句子处理。超长无标点文本沿预算有界切分，保留截取位置。
5. 检查短尾段的修补逻辑，避免按半字符长度移动内容后又切断语义。保持有效短事实可检索。
6. 原有 Markdown 功能开关继续控制其原路径。通用修复依据解析结构接入，覆盖实际的上传、重新处理和 Release 构建调用方。

验收要求为标题与正文对应、相邻无关主题分离、问题与答案可共同还原，已通过的正文和 Markdown 样例无退化。长度与 overlap 先使用固定基线参数，单独记录边界修复效果。

```powershell
& apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests/test_docx_parser.py apps/api/app/tests/test_markdown_structural_ingestion.py apps/api/app/tests/test_retrieval_infra.py apps/api/app/tests/test_lexical_relevance.py apps/api/app/tests/test_ingestion_pipeline_modules.py -q
```

## 阶段 3　补齐 PDF 续文与来源范围

主要核对 [pdf_parser.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/ingestion/parsers/pdf_parser.py)、[pdf_layout_noise.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/ingestion/parsers/pdf_layout_noise.py)、[chunker.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/retrieval/chunker.py)、[metadata.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/retrieval/metadata.py) 和 [OCR/解析装配 factory.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/ocr/factory.py)。

1. 建立跨页续句的失败样本，同时建立新标题、两栏文本、重复页眉页脚、相邻同词不同段的反例。
2. 按现有版面信息保留段落阅读顺序，明确哪些连续性可以可靠判断。证据不足的页面沿现有保守边界处理并记录限制。
3. 对可靠续文补齐上下文，优先复用现有来源范围和证据组合。合并前验证所有来源位置都能保留，跨页内容须能定位到各自页面。
4. 当前 metadata 以单一 page 为主。若需要补充多位置字段，先追踪索引持久化、Evidence、引用、API 与展开原文的消费者，按既有版本与兼容合同同步实现。
5. 检查纯文本、表格增强、扫描页和低质量文本的实际处理路径。OCR 依照当前能力与授权执行，无法解析的状态和原因保留。

验收要求为跨页原句在可检索证据上下文中完整可还原、每部分引用准确，两栏及章节边界反例保持独立。PDF 结构无法恢复的样本明确列为解析能力缺口。

```powershell
& apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests/test_text_first_ingestion.py apps/api/app/tests/test_tm3_advanced_pdf.py apps/api/app/tests/test_pdf_layout_noise.py apps/api/app/tests/test_retrieval_infra.py apps/api/app/tests/test_table_continuation.py -q
```

## 阶段 4　每批构建隔离候选并做同条件比较

1. 每批仅带入该批目标变化，在 `.tmp/verification/general-document-chunking/` 下保存本机候选和证据。复用原件字节，记录 parser、normalizer、chunker 参数和源码 hash。
2. 比较正文长度分布、过短块、断句、标题归属、表格非空单元格保留率、行列对应和引用范围。分块数量减少本身不计作改善。
3. 先用固定查询、授权、返回数及词法配置比较 v4 基线和候选。排序机制保持同条件，记录排序与切片变化分别造成的结果。
4. 若结构完整但仍存在大小问题，再进行单变量长度或 overlap 对照。每次只调整一个因素，保存退化样例与通过样例。
5. 如需向量或混合比较，固定同一模型发布绑定、维度和检索配置。改用本地模型时，基线与候选都使用该本地模型重新构建隔离对照，单独标记其适用范围。

真实企业切片继续遵守既有外发边界。此前四次查询向量授权不覆盖新的文档向量化。远程 OCR 与远程 embedding 各自核对授权，在必要本地工作完成后统一列出实际待授权范围和预算。

本阶段完成后提供该批候选的结果表，说明本地结构验证与真实页面验证的状态。发现共同缺陷直接修复并复验受影响用例，独立检查继续推进。

## 阶段 5　测试库重新处理、发布与用户试检索

复用 [重新处理入口 admin.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/admin.py)、[候选构建 index_rebuild_service.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/ingestion/index_rebuild_service.py)、[知识库页面 KnowledgeView.vue](/E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/views/KnowledgeView.vue) 和 [Release 合同](/E:/TraeWorkStation/enterprise-rag-v2/docs/api/knowledge_base_release_snapshot_v1.md)。

1. 核对新代码实际加载。共享服务重启按当前任务授权安排，启动器复用健康实例时须另核对源码版本。
2. 在「测试」库对目标文件执行重新处理，核对原件 hash 与基线相同、候选清单正确。
3. 通过页面发布更新，记录构建和激活结果。发布会重新摄取该库启用文件，检查该范围及每份文件结果。
4. 核对页面版本与后端 active Release/index 一致，确认新 chunk 来自本轮源码。失败候选保留可定位原因。
5. 用户按本批重点问题试检索。记录问题、模式、版本、前三条和展开原文，由执行者按下方规则评分并解释扣分项。
6. 执行者补跑固定小集和本批反例。试检索与正式聊天共享的解析、索引和引用路径做相应回归，真实聊天需要单独满足模型外发授权。

回退通过已保留的旧 Release 和对应兼容源码完成，先检查现有激活合同及授权。保留原件、旧索引、旧回归预期和本轮失败证据。候选构建失败、发布拒绝、版本变化和权限不足均按现有状态处理。

```powershell
& apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests/test_knowledge_base_release_workflow.py apps/api/app/tests/test_knowledge_base_release_activation.py apps/api/app/tests/test_knowledge_base_release_concurrency.py apps/api/app/tests/test_stable_index_rebuild.py apps/api/app/tests/test_knowledge_base_retrieval_preview.py apps/api/app/tests/test_retrieval_preview_repair.py -q
```

上述命令为待执行的相关验证组。新增行为测试优先补在已有测试文件，实际运行前核对测试数据库和网络隔离。实现期间按影响运行相关组，最终整合时执行受影响路径的完整验证。

## 小型验收集与评分

以下 9 项为待冻结清单。阶段 0 将原文摘句、章节、页码、表行与预期补齐后固定，后续修改保持同一组输入。资料不足项先在允许查询的资料范围内确认其缺口。

| 编号 | 问题或输入 | 应验证的结果 |
| --- | --- | --- |
| A | 介绍一下东华能源？ | 母公司介绍靠前，主体完整，原句可还原 |
| B | 介绍一下东华能源股份有限公司。 | 全称查询保留已正确的母公司证据 |
| C | 介绍一下东华能源（茂名）碳纤维有限公司。 | 子公司主体独立，母公司数值归属准确 |
| D | 从已核对母公司介绍摘取的一句原文 | 原文可召回，页码或段落对应 |
| E | 宣传页的碳纤维应用领域表里，航空航天这一行记录了什么？ | 行名、列对应和空白状态均保留 |
| F | 原表中标有 12K 的那一行，其行名和对应型号是什么？ | 行名与值同属原表对应行，单位和型号不串列 |
| G | 工艺包是什么，包含哪些资料？ | 问答对应，回答边界完整，下一问题不混入 |
| H | 东华能源如何打造全产业链优势？ | 相关跨页续句完整，来源覆盖两页实际位置 |
| I | 一项经原文核对确实缺少的信息 | 明确记录覆盖缺口，关联片段不被评为直接答案证据 |

每轮沿用已提出的 100 分维度，阶段 0 固定逐题应命中的证据点。

| 维度 | 分值 | 评分依据 |
| --- | --- | --- |
| 证据命中 | 35 | 原文支持的目标是否在前列出现，主体是否正确，是否覆盖问题所需证据点 |
| 信息完整 | 30 | 句子、问答、行列标签、数值、单位、否定和条件是否完整保留 |
| 来源可核对 | 25 | 原件版本、页、段、表、行与返回内容逐项对应 |
| 干扰控制 | 10 | 空内容、近重复和无关结果是否挤占有效证据 |

资料不足题依据正确保留范围与空缺状态评分。截图只能支持可见维度，其余标记待验。单题分数与整体验收分数分别记录。100 分以冻结样本及必要结构反例的完整证据为条件，结论限定在本轮验收范围。

除分数外，事实值变化、单位丢失、母子公司混用、引用错位、越权关联和原本正确样例退化均单列失败。先修复这些缺陷，再评估该批能否发布和完成。负责人依据结果确认适用的验收与阶段切换门槛。

## 最终交付

- 三批结构修复的实际代码及必要回归，说明共享调用方和兼容影响。
- 同原件、同查询、同模式的修前修后结果，保留每次失败与扣分依据。
- 测试库重新处理、加载、构建、发布及试检索证据，包括原件 hash 和 Release/index。
- 可操作的回退记录，以及解析能力、外发授权或未验证路径的具体限制。

后续调参入口以 [chunker.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/retrieval/chunker.py) 与 [ingestion_evidence_builder.py](/E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/ingestion/ingestion_evidence_builder.py) 为准。参数变动、结构规则变动和模型变动分别记录，便于用户每轮试检索后判断改善来自哪里。

## 2026-11-12 执行补记：最终向量输入预算

本批在既有结构修复基础上完成最终输入预算接线，标题、表头和正文共同检查。对同字节 9 份原件的本地回放，记录数 3,187 → 3,189，超过本轮保守字节允许量的记录 2 → 0，384 条 TableFact 无变化，固定 9 问本地词法前 8 项顺序保持。获准的 6 次智谱 Embedding-3 边界调用全部接受，共 4,433 输入 token、2048 维、无重试。

当前采用保守 UTF-8 字节法，**不是供应商精确 token 计数**，可能提前拆分；两条旧记录未云端实测，不能声称它们原本超过服务限制。本批没有发布新索引或重启共享服务，阶段 5 仍需真实加载、候选重建和页面验收。六次授权已使用完毕，不覆盖全库切片上云。

具体变更、样本结果、局限、评分与证据入口见 [最终输入预算验证报告](../reports/2026-11-12-chunking-embedding-budget.md)。预算入口新增 `apps/api/app/domain/tokens/embedding_budget.py`，供已发布模型与旧智谱适配器共用；不把正文长度参数当作最终模型输入上限。
