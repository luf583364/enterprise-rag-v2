# 原件、已发布记录与候选的隔离对照

2026-12-16 · `codex/supervisor-delivery-b` · `e7662586` 加工作区改动 · [上轮映射复核](2026-12-16-table-mapping-check.md)

**暂缓替换发布 3。** D06 的 59 行和 13 段差异已复现。D01 另有 7 条已发布事实把“产品数据表”当成公司，候选已改为待审。两份 DOCX 合计 11 条错误归属仍存在于旧发布。D07 已复现旧版 23 条表行的原值及位置，仍缺 3 页 OCR 和全文核验。

## 同一修订的实测结果

按启用文档选择原件。核验修订号、SHA-256、版本及清单哈希绑定、表事实制品哈希。下表记录数含正文和表行，候选使用空的内存映射注册表，不代替真实审批或检索试点。D01、D02、D03 属于 pdf 库，D06、D07 属于 PP 库，两库活动发布号均为 3。

| 文档 | 记录，发布 → 候选 | 表行，发布 → 候选 | 结构化事实，发布 → 候选 | 结论 |
|---|---:|---:|---:|---|
| D01 DOCX | 13 → 25 | 9 → 21 | 7 → 0 | 4 段正文一致。首表保留 7 行原文，归属待审。第二表恢复无表头首列 |
| D02 DOCX | 25 → 24 | 6 → 5 | 0 → 0 | 第二表的第 2 行并入表头，4 行指标均保留。2 段正文边界变化，拼接一致 |
| D03 XLSX | 563 → 567 | 563 → 567 | 373 → 373 | 563 条记录文本和位置不变。373 条事实逐对象相等。新增 4 条同表不同位置的重复文本 |
| D06 DOCX | 154 → 213 | 115 → 174 | 4 → 0 | 恢复跨表出处，修正 23 行标题，3 个签名待审 |
| D07 PDF | 36 → 48 | 23 → 23 | 0 → 0 | 诊断用文本和非 OCR 页表格。表行均新增位置标题。正文拼接不相等，仍需识别第 3、5、17 页 |

### D06 历史差异复现

1. 原件解析得到 423 块、29 表。按旧版 `b289ed83` 的文本去重方式，用 NFKC 归一化后删除空白并只保留第一次出现的表行。174 行中恰好保留 115 行，另外 59 行在不同表已有逐字相同的文本。历史发布因此只有 26 张表可定位，t17 的 5 行、t22 的 6 行和 t28 的 5 行全部缺失。当前[质量过滤](../../../apps/api/app/domain/retrieval/quality.py#L62)把来源位置纳入去重键。重复内容仍需保留各自的引用身份，不能把它们算成多个独立结论。
2. 两轮均有 39 段正文。按编号排序、段间加一个换行，合计 21,236 字符逐字一致。原始最大块 202 字符，没有层级标题。重放旧版 600 字符分组时不计段间换行，重现 39 段原文及起点。当前[切片](../../../apps/api/app/domain/retrieval/chunker.py#L115)把换行算入上限，13 段文本变化，11 个起点移动。引用须用候选的位置重新核实。
3. 在内存暂时关闭[清单识别](../../../apps/api/app/domain/ingestion/parsers/docx_parser.py#L82)，叠加上述旧分组及去重，154 条历史记录的键、文本及来源定位全部复现。开启清单保护后，另有 23 行去除伪标题，位置不变。由此可解释全部 36 条同键文本差异。**历史部署的具体提交与构建参数仍未知**，此处验证了可复现的机制。
4. 重跑上轮本机 `check_mapping.py` 返回 `passed`。t0、t5、t15 的待审签名前缀仍为 `294939bbf1`、`177a09afc1`、`1efe0d05ed`。复核 15 个表头、115 个原始数据格。模拟确认后得到 23 行，10 个弯曲模量横线保留，MFR 未标单位。公司仍未知。实际签名、字段和同形表复用范围须由负责人确认。

### D01 新发现及最小修复

在旧推断条件下，“产品数据表”短、非数值，也没有命中字段别名，首表 7 行均自动接受，置信度 0.96。仅在内存撤掉本轮的表题过滤即可逐对象复现发布的 7 条错误事实。当前 [is_company_like](../../../apps/api/app/domain/table_facts/schema_inference.py#L35) 排除以数据表、参数表、性能表、汇总表等通用描述结尾的标题，保留厂商列、后续有效标题和已知公司上下文。无其他证据时公司未知，按[既有阈值](../../../apps/api/app/domain/table_facts/scoring.py#L93)得分 0.80，进入待审。原文仍可检索。

- [签名](../../../apps/api/app/domain/table_facts/signatures.py#L17)仍为 `d3d84934d9…`，标题存在性和原文未改。[已批准映射优先](../../../apps/api/app/application/data_services/mapping_resolution_service.py#L48)的路径由合成用例验证。本机未查到 DOCX 已批准映射。真实历史审批若有错误仍需复查。
- 本次新增规则在所核五份文件中影响 D01 首表 7 条自动事实。D06 的 4 条变化来自上轮清单修复。通用表题模式适用于所有格式，未穷举任意标题或公司名称，其他文件的实际影响未知。回退该规则可恢复旧推断，也会重新产生已复现的错误归属。
- 第二表 14 行共 112 个格子按原件核对一致。无标题首列含 13 个非空值，[按位置保留](../../../apps/api/app/domain/retrieval/table_text_renderer.py#L106)后，原 2 行文本变更，另 12 行获得不同文本。未据空白标记推定应用关系。

### 单位与完整性边界

- D02 第二表核对原始 4 × 5 格，型号 T1000 12K、T800 12K/24K 成为两列标题，单位在独立列中。四行值及顺序保持一致。
- D03 的 23 张工作表中有 3,338 个非空格，未发现公式、隐藏表或外部链接。新增位置为威海光威表 r19、r20、r22、r23。另用 openpyxl 核实上海石化表 A3:A4 合并承接 SCF35，第 4 行 120K 对应 7000 g/km、3500 MPa、220 GPa，与候选一致。
- D07 首次仅执行 [read_pages](../../../apps/api/app/domain/ingestion/parsers/pdf_parser.py#L72)，得到 25 条文本、0 表行。追加现有 [PyMuPDF 表格提取器](../../../apps/api/app/infrastructure/ocr/pymupdf_extractor.py#L20)及高级解析的表转换，排除需 OCR 的页面后，31 个表格区域产生 23 条表行。第 2、8、9、10、11、14、15、16 页的发布表行均能复现。23 条的 ID、来源位置、表头和键值逐字一致，整条文本仅多出一行 `table_title: page:…:table:…`。复验时应见 `pdf_caption_only_rows=23`。第 6、7、12、13 页另有 8 个区域未产生表行，仍需对原版面核查。
- PyMuPDF 1.27.2.3。本次仅对照非 OCR 页表格及文本，未重建索引。13 条同键正文均有变化，新增 12 条，正文拼接不一致。[正式解析器](../../../apps/api/app/domain/ingestion/parsers/advanced.py#L121)在缺少必需 OCR 时会停止。诊断脚本单独统计可核验部分，不改变该行为。完整验收仍须核实 3 个 OCR 页、正文变化及其引用。
- 五份文档中，进入候选的规范化表行无缺行、来源跨度变化或非空具名键值遗漏。工具的 `recognized_unit_values` 只统计现有单位拆分器识别的表头后缀，括号内单位或独立单位列可能计为零。该项不表示单位缺失。以上抽查未证明所有原件单元格和图像均提取完整。

## 复验

[对照脚本](../../../scripts/evaluation/compare_ingestion_records.py)在仓库根目录运行。仅适用于获准的静止 SQLite 快照、同目录修订原件及表事实制品，要求文本和表索引均已就绪。仅输出摘要。使用只读、不可变连接，拒绝 WAL、journal 或比较期间文件状态变化。不同核对批次之间观察到数据库文件大小变化，来源未知。最终复验窗口内文件状态稳定，目标发布和原件哈希一致。文件状态检查不能代替静止快照。DOCX 在内存解析，XLSX 和 PDF 的临时原件仅在忽略目录内使用。未调用模型、写真实索引或修改代理。

```powershell
$py = '.\apps\api\.venv\Scripts\python.exe'
$tool = 'scripts/evaluation/compare_ingestion_records.py'
& $py -B $tool --snapshot data/app.db --kb PP --document 1d8c9522fd5b424f94012a6c0f045df9 55f9d6da36e746d68a76799dbe14824c
& $py -B $tool --snapshot data/app.db --kb pdf --document a697fce7fe0e4be081dc693bd9453dc9 e3f2b7844593441d90fd2645b5890e21 017a5296e36c46a1918a13c0a9c0fcb3
```

脚本验证当前候选、旧正文分组和重复行归属。撤掉历史保护的反事实复算仅在本机内存进行，不是脚本默认选项。脚本成功表示比较完成，存在差异仍须逐项审查。合成测试和定向回归可以不依赖上述快照单独运行。

```powershell
$py = '.\apps\api\.venv\Scripts\python.exe'
$d = (New-Item -ItemType Directory -Path (Join-Path '.tmp/verification/dc' ([guid]::NewGuid().ToString('N').Substring(0,7)))).FullName
& $py -B -m pytest -p no:cacheprovider -o addopts= -q --basetemp "$d/t" --junitxml "$d/script.xml" --tb=short tests/evaluation/test_compare_ingestion_records.py
Push-Location apps/api
try {
    .\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -o addopts= -q --basetemp "$d/b" --junitxml "$d/api.xml" --tb=short app/tests/test_table_company_inference.py app/tests/test_docx_parser.py app/tests/test_ingestion_pipeline_modules.py app/tests/test_text_first_ingestion.py app/tests/test_ingestion_fixtures.py app/tests/test_ingestion.py app/tests/test_tm3_advanced_pdf.py app/tests/test_table_continuation.py app/tests/test_table_header_context_repair.py
} finally {
    Pop-Location
}
```

新推断用例修改前 4 项失败。修复后后端定向回归 91 通过、2 跳过，环境缺少 pdfplumber 和 rapidocr_onnxruntime。对照脚本合成用例首次 7 通过，含错误来源、禁用文档、制品不符、静止检查、重复键、单位及横线反例。JUnit 留在 `.tmp/verification/dc/` 下的 `formatted/r.xml` 和 `check2/r.xml`。增加 PDF 页面排除、标题和数值及位置变化检查后，脚本 9 项与基线工具 13 项合跑通过，见 `.tmp/verification/si/039444/r.xml`。本轮变更的 Python 文件 Ruff 检查通过。
