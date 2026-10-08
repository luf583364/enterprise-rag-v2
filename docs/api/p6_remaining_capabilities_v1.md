# P6 剩余三项能力：版本化合同补齐草案

状态：**Proposed，待所有者审核；尚未接运行路径。**

2026-09-30：所有者要求修复历史版本比较、真实产品导出、PDF/DOCX 全文缺口。本文件给出具体实施边界，不将该请求当作业务字段、历史权限或新跨层 DTO 的自动批准。依据根 `AGENTS.md`，跨两层合同须 ADR 和所有者明确审核。

## 1. 共用主链与兼容

仅使用原 `Query Routing → Execution → Evidence → Analysis → Delivery`、原 `PlanExecutor`、当前认证/ScopeGrant/来源/字段政策/模型 scope/审计。

不改变核心 `KnowledgeBaseRelease`、原日期审核清单、旧全文 V1、旧公开 SSE；不得移除当前活跃 Release 守卫使历史来源伪装为当前。新版本消费者拒绝未知版本。

原九个 P6 开关保持本地 `true`。拟新增三个独立回退开关：`FF_V2_KB_DOCUMENT_BINARY_FULL_TEXT_V1`、`FF_V2_KB_DOCUMENT_VERSION_COMPARE_V1`、`FF_V2_PRODUCT_LIST_EXPORT_V1`。代码/示例默认 `false`；本地开启须本合同批准、接线及必要定向门禁通过，沿用现有本地试用授权，不扩大生产流量。所有新开关补齐根 `.env`、`.env.example`、local/example YAML 的中文依赖/数据范围/回滚注释及实际运行边界。关闭二进制分支保留 TXT/Markdown；关闭比较/产品分支保留原明确不可用终态。配置改变后重启 API。

## 2. PDF/DOCX 完整文本 V2

### 2.1 明确支持面

“全文”指此版本解析 profile 能证明覆盖的完整可提取文字，不承诺 OCR、视觉版式或图形意义。任一未覆盖结构使整个文档目标失败，不截断或省略后声称完整。

- PDF：从原完整 blob，按全部页顺序提取可靠嵌入文字；保留完整页边界与可映射字符。任何加密/修复损坏、扫描或空白页、图片/未覆盖非文字视觉内容、隐藏内容、表单/批注等返回完整性不可用。禁止原入库 parser 的跳页、NFKC/字体修补、页眉过滤及 Top-K。
- DOCX：在 ZIP 容量/成员路径/重复/加密检查后，按正文 XML 原顺序提取全部段落及简单表格，保留换行/制表符/单元格和行边界。页眉页脚/脚注尾注/批注部件、图片/文本框/OLE/altChunk/修订/字段/公式、嵌套/合并或不规则表格，以及自动列表编号、超链接、内容控件、隐藏文字及未知样式等尚无覆盖的结构整份拒绝。DTD（包括 UTF-16 编码）拒绝，外部关系不取回，不执行宏，不落临时原文。
- 沿用 10 MiB blob、200,000 字符、2 MiB typed payload、每段4,000字符、1–16份文档及原 Execution/Analysis 总预算。容量超限明确失败，不截断。

以上受限 profile 需要所有者确认，不能把任意 PDF/DOCX 宣称为支持。

### 2.2 版本合同

原 `kb_document_full_text.v1` 的 UTF-8 parser Literal 保持不变。新增 `KnowledgeRevisionFullTextPayloadV2` (`kb_document_full_text.v2`) 与 `KnowledgeRevisionFullTextV2`：

| 字段 | 含义/可信生产者 |
| --- | --- |
| 原 identity/release_ref/raw_byte_size | 原当前 ACL/活跃 Release 精确 revision/content_hash 与 FileStore 字节校验 |
| parser_name/parser_version/profile_hash | 服务器注册的受限 PDF/DOCX profile，不能由模型/客户端自报 |
| canonical_text_hash/char_count/chunks | 全部提取单元串联的 canonical 文字与连续字符分区 |
| extraction_units | 按序页/正文单元 ID、原结构位置、字符范围及单元 hash；覆盖全部允许结构，无未处理单元 |

原真实 `GoalRevisionReadReceiptV1` 仍封闭 result_hash、完整 document manifest 集和 verified_at；不能用自洽 hash 替代实际读取回执。Reader 读取前后仍核当前权限/版本/字节。

Evidence 新 `GoalRevisionBlobProofV2` / `GoalRevisionEvidenceDocumentV2` / `GoalRevisionFullTextEvidenceBatchV2`核 profile、完整单元分区、真实读取回执和原日期准入。`GoalDocumentEvidenceViewV5` / `GoalAnalysisRequestV5` 显式接受新版全文；复用原知识策略、语义核验、预算和 Citation identity。旧V4消费者拒绝V2，不放宽 Literal 冒充旧合同。日期未知仍拒绝当前事实回答。

失败码至少区分格式/未覆盖结构/提取错误/空文本/容量；授权、Release、字节 hash、回执篡改仍整体拒绝。

## 3. 用户精确指定两版的历史文字比较

### 3.1 权限和版本规则（待所有者确认）

- 仅同一 KB/逻辑文档、两个不同修订；用户明确指定左右两版，缺项按 `version_basis` 澄清。不开“最新有效”自动选择，不用 revision_number、日期或 Release 编号推断效力。
- 复用当前同逻辑文档的 `knowledge.kb.read`/查询权限及资源 ACL，再要求新增独立 `knowledge.document.history.read` Capability；不自动授予任何现有角色，包括管理员。允许历史版本范围仅为曾经 activate/rollback、当前仍可读取完整 blob 的保留 Release；未激活候选/草稿、墓碑/紧急停用拒绝。
- `retain_until` 不被擅自当业务失效日期；物理不可读即失败。历史读取仍不能超出父 Grant 当前已授权 KB/逻辑文档范围。
- 首版只交付两份指定文件的**精确文字差异**，不解释哪一版有效、制度适用或业务影响。建议历史日期未知时允许这一受限原文计算，并明确 `DOCUMENT_BUSINESS_DATE_UNKNOWN`；不把历史日期设为当前 `known`，不调用或修改原 active-date 判定。这一独立历史文字准入政策需所有者批准；未批准保持拒绝。

### 3.2 Typed 交接

新增 `RequestedDocumentVersionPairV1`：ordered `left/right={kb_id, release_id, document_id, revision_id, content_hash}`、`mode=exact_text_diff`。它进入显式新版请求/Route 交接，不能只用旧 `document_ids` 集合猜修订。

原 issuer 核当前身份/父 Grant/历史 Capability 后签发 `GoalHistoricalRevisionScopeV1`：原 request/trace/actor/runtime、Goal/node/route/parent Grant 封印、两版 Release/content manifest hash、当前逻辑文档 ACL/可读证明及 expiry。当前来源与历史来源 proof 各自明确，不伪造 active snapshot。

稳定 Execution capability `knowledge_document_version_pair`，output `kb_document_version_pair.v1`。原执行器在同一节点预算内读取两份完整 blob，返回 ordered 全文与 server-only 真实逐版读取回执；续接实际重读，不复用旧当前结果。PDF/DOCX 仅在第2节profile成立时可比较。

Evidence 新 `GoalHistoricalTextEvidenceV1`：精确 pair/版本槽位、逐版发布清单、hash、读取回执、完整文本及连续字符分区、当前历史授权和日期 limitation；每侧完整准入后才进入 Analysis。Evidence/Citation ID包含 revision，防同文档两版合并。

Analysis 新 `GoalDocumentVersionComparisonV1`：算法标识及版本、pair_hash、left/right文本 hash、按序增删/替换 hunk 的精确字符范围与原文、逐侧 Evidence refs、明确 unchanged；每个差异可按序重建 right 文本。不输出语义条款解释、不存在事实或“最新有效”。候选 `bounded_line.v1` 先消去共同前后缀，再按原行匹配；每侧200,000字符、差异区总100,000字符和行数乘积250,000为硬上限，进入匹配前核验。工作量超限明确失败，不假装全部比较完成。

Delivery 显式新版逐目标结果只呈现核验的原文差异与版本标签。当前 UI 非附件 Citation 只按 file_id 合并，须以 Evidence 生成的 revision locator 分组，展示两版并拒绝跳到当前文件冒充历史。若提供历史预览/下载，必须新增精确版本入口并重核当前历史授权；公开 SSE保留原字段。

## 4. 完整产品清单的真实源适配与 CSV/XLSX

### 4.1 必须由所有者提供的业务合同

仓库尚无获批产品主清单。必须提供批准的 QueryCatalog ID/数据源槽、固定只读 SQL/视图合同、清单筛选范围（含停用策略）、每行粒度/唯一键/重复规则、允许字段及含义/单位/敏感字段/角色行范围、有效时间依据、完整读取上限和导出权限。不得把 V1 示例、产品身份映射、销售/物流记录或知识片段当作企业产品全集。

实现可先对配置与合成数据闭合；没有批准的配置就不连接真实来源、不生成空文件。真实源批准与验收不能由一个 feature flag代替。

### 4.2 Typed 交接与完整性

- Routing 注册 `business.product.list_export`，独立 Goal/参数来源/完成条件；后续服务器将其绑定批准的 QueryCatalog ID。用户参数仅填配置允许的slot，不造 SQL/列。
- Execution 新实例产品访问适配，复用原当前 ScopeGrant/数据源/只读/角色/行字段策略和 DbService，而不是借订单 RD 访问许可。原 `DbResultDTO`不改，额外 `GoalCompleteQueryReceiptV1` 封闭 query/catalog/SQL/params hash、Goal/node/Grant、来源版本与实际调用/结果hash、允许字段、读取结束状态/行数/字节和已批准清单范围。
- 首版单次有界完整读取；只有原受控 cursor 确认 EOF、无截断/超限、无字段缺失/去重丢行且符合批准范围才准入。不能仅凭少于 max_rows 认完整；固定 SQL有业务范围内隐性分页/limit时必须经批准的完整性声明/验证，不从 EOF 假推企业全集。超过行数/字节/时间上限整体拒绝导出，不扩大预算或自动分页。
- Evidence 新 `GoalProductListEvidenceV1` 复核真实 receipt 与当前授权/字段政策，只交本 Goal完整核验行；Analysis 新产品表格结果仅投影完整行/原字段/日期 limitation，不推算库存、价格或产品数量含义。
- Delivery新增 `GoalProductExportSnapshotV1`，封印完整已核验表格、原Evidence/Scope/列/行集合与目录版本。复用原 CSV/XLSX writer、ReportService/Store、原子保存/readback/审计和当前下载权限；不套销售模板。导出完成仅在真实文件保存与审计成功后。CSV/XLSX格式、行集合及哈希必须一致；公式字符串按原防注入规则处理。
- 缺来源/字段合同/完整性或已批准导出权限时明确拒绝，空结果只能来自成功且完整的实际查询；不得制作貌似真实的空清单。只使用批准格式，不顺便扩展 PDF。

## 5. 实施顺序与门禁

1. 所有者审核本合同/ADR及三个独立回退边界；补产品真实业务合同。此前只准备无运行注册的纯解析/精确文字差异候选实现，不接跨层 DTO。
2. PDF/DOCX V2：纯parser → 原Reader/Tool → Execution/真实回执 → Evidence → 原Analysis/Delivery。
3. 历史比较：明确pair/澄清 → 原issuer/历史Capability → 原Executor双版读取 → 历史Evidence → 确定性exact diff → 版本分离引用。
4. 产品：批准配置 → 同一执行器受控完整查询 → EOF/范围receipt → Evidence/完整表格 → CSV/XLSX原子制品/当前下载权限。
5. 每批只做受影响模块的开/关、失败/预算、来源/字段/跨目标隔离、篡改、续接和兼容测试；更新原执行计划和完成审计。旧公开SSE如确需字段改变，按AGENTS同批更新五处合同与测试。

真实模型、真实PDF/DOCX、历史授权样例、真实产品源及浏览器文件验收独立记录；不运行A/B/全量回归，不提交推送tag，不修改V1，不自动切生产流量。
