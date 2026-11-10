# 可复用资产审查与后续计划调整

> **2026-11-02 决策更新：** 负责人决定继续建设现有 enterprise-rag-v2，DSH 二次开发不再作为当前替换主线。下文保留 2026-10-27 审查时的结论和证据；“不迁移”“停止推进”及新底座第一阶段计划已不作为当前执行方向，也不代表应删除现有实现。依赖、缺陷与验证范围仍可参考，不能视为今天的运行验收。当前方向见[继续现有项目计划](controlled-autonomy-20261027/task_plan.md)。

审查日期：2026-10-27。状态：**本轮审查完成；原完整平台路线停止推进；新系统尚未实施、尚未验收。**

## 1. 结论：带走业务资产和少量函数，不搬走整个平台

首轮建议带走：已经批准的指标定义、字段映射、固定只读 SQL、独立核算结果、代表性测试材料；按实际需要复用本地 DOCX 读取和简单 Excel 写出函数。第一条流程只选 **销售订单数按月查询**，不同时接入全部销售、物流、知识库和 Office 能力。

不迁移旧聊天界面、上下文管理、Routing/RoutePlan 与完整五层编排、旧 Office Agent/Skill 发布执行体系、完整角色管理后台和诊断平台。它们保留在原项目供追溯，不删除，不以新界面连接旧后端来宣称轻量化完成。

业务 API 可以作为过渡或比对入口，但仍依赖旧后端及完整分析交付链。长期推荐从已批准的查询中选取一个固定查询，形成范围明确的企业工具；**本轮没有实现该工具，也没有启动迁移**。现有 RAG 不列为首轮必带资产；其安全检索与版本读取依赖较重，允许后续仅带原始资料和业务权限定义，重新评估现成知识库。

DSH 是优先验证的底座候选。历史 DSH 转换实验及经旧系统包装的 Agent 成功，不证明当前独立工作台已适配本机、已发布模型、员工身份、上下文或交付要求。下一步只验证一条闭环：**2025 年月度销售订单数 → 完整展示 → Excel → 改为 2024 年并保留其他要求 → 重新打开原对话继续**。

## 2. 当前状态与证据适用范围

已核对当前 AGENTS.md、排错手册执行区、系统运行手册、活动计划，以及受控业务查询、业务语义、五层边界、Managed Skills/Office 的相关合同与记录。用户本次停止旧路线的决定优先于旧计划的继续推进要求；既有业务口径和数据权限仍有效。

基线采集于 2026-10-27 11:28（北京时间）：

- 分支：`codex/enterprise-rag-v2-snapshot-20261026`。
- HEAD：`266cb23bdbdde639aa4ca3643e7a3854909d46f2`。
- 基线记录 99 个已跟踪变更路径、11 个未跟踪产品文件。包含先前任务成果及原有删除，不能当成本轮新增修改；旧测试材料的删除状态未被自动恢复或进一步清理。
- 对 41 个候选源文件、合同及证据记录 SHA-256；其中 38 个有隔离副本，选中文件逐一匹配。其余 3 个没有对应副本，不能将“无副本”解释为代码不一致。
- 当前调用在已有隔离实例 `tests/ca27/ws`、API 5109 上进行；本地文档与 Excel 函数从当前工作区导入。上述匹配仅覆盖选中文件，**不是整套已运行进程与全部工作区代码一致的证明**。

版本、变更路径和逐文件散列见 [review-baseline.json](2026-10-27-reusable-assets-evidence/review-baseline.json)。结束时再次核对 41 个候选文件未变，报告本地链接有效，证据散列见 [review-check.json](2026-10-27-reusable-assets-evidence/review-check.json)。旧报告结果按其当时版本解释，不能仅凭 HEAD 相同移植“已完成”结论。

本会话三个旧子任务 `account_cleanup`、`office_completion`、`web_answer` 已中断并收到停止新增工作通知。核对时未发现本任务仍在运行的旧 pytest/验收客户端；已存在的隔离 API/Web 和全部成果保留。未停止或重启共享服务。其他会话不在本会话控制范围内，**不能声称全项目所有任务均已停止**。

## 3. 资产矩阵

分类表示去向，证据表示已知程度，两者独立。A 也只适用于表中列出的用途；内部函数可复用不等于已具备面向员工的安全接口。成本“小”指局部适配现有入口；“中/大”指需要拆除运行时、身份或发布依赖，不提供虚构工期。

| 能力或资产 | 实际入口与关键位置 | 关键依赖 | 当前证据 | 建议去向 | 复用所需工作与限制 |
| --- | --- | --- | --- | --- | --- |
| 销售、物流业务定义 | `docs/analytics/sales_logistics_business_semantics_p0.md`；`domain/analytics/metric_registry.py`、`source_binding.py` | 批准口径、LF 源、指标版本、单位及时间规则 | 当前代码/合同核对；历史独立核算 | **C：保留定义，不迁移整个注册治理体系** | 小。保留五项已批准指标及其版本；不增加 PP 映射或新统计口径。首轮只用订单数 |
| 固定只读查询与 Oracle 执行 | `domain/db/catalog.py::lf_acceptance_execution_shape`；`infrastructure/db/oracle_executor.py::OracleSqlExecutor.execute` | 固定 SQL/SqlQuery、Oracle 驱动与 Instant Client、只读账号、源及超时配置 | 当前订单数经真实 API 调用；独立执行器边界完成代码检查，尚未作为新独立服务调用 | **B：选取单个查询及必要执行保护** | 中。去掉旧编排接入，保留参数绑定、固定查询白名单、只读事务、限制和审计；工具接口补可信身份及来源授权，不能把执行器本身当授权层 |
| 受控销售/物流 API | `api/data_platform.py`：`/api/data/query-rules`、`POST /api/data/sales/query`、`/api/data/logistics/query` | 完整 Container、身份/授权数据库、LF 发布配置、ControlledDataQueryService、旧执行分析交付链 | 当前隔离 analyst 员工销售订单数 12 月全匹配；匿名 401；物流等有历史数值证据 | **B：只作过渡调用或参考比对** | 小量适配认证和返回数据即可接入，但运行依赖大；不是最终轻量方案。返回 `AnswerViewModelV2`，须明确取出数据及单位/范围/限制 |
| 业务标准答案 | 原验收 `independent-business-aggregates.json`、`business-numeric-comparison.json` | 独立 Oracle 原始结果核算、Decimal 聚合及源记录摘要 | 历史 5 指标×12 月共 60 对照一致；本轮订单数 12 月再次一致 | **A：复用核对材料** | 小。注明数据快照与口径版本；不把模型答案当标准答案。数据变化后不能沿用旧数字作为新快照真值 |
| 标准月报及复杂业务报告 | 现有标准报告入口、Analytics/Analysis/Delivery 相关链路；原验收 B13 | 多指标、覆盖声明、冻结计划、执行/核验及交付 | 历史失败及局部只读 Oracle 核对；没有当前完整员工流程通过 | **C：只留报告要求、口径、失败材料；原编排 D** | 大。首轮 Excel 明细导出不等于标准经营月报。未确定完整覆盖范围，不能把最大数据日期当覆盖声明 |
| 知识检索服务 | `application/retrieval_service.py::RetrievalService.retrieve/retrieve_raw`；`agent_tools.py::KnowledgeSearchTool.execute` | Planner、embedding、reranker、发布快照、索引、版本、KB AccessGuard、授权上下文 | 当前依赖检查；已有发布物校验记录，非当前员工语义检索正确性证明 | **E：独立复用暂不选入** | 中/大。没有找到供外部工作台直接调用且保留同等控制的现成语义检索端点；需要边界适配和安全复测，价值未证明 |
| 版本全文读取 | `application/knowledge_revision_full_text.py::KnowledgeRevisionFullTextReader.read`；`goal_knowledge_full_text_tool.py` | versions/blob/snapshot stores、KnowledgeSearchTool、授权文档身份、节点范围、handoff | 当前代码检查；本轮未调用这一授权全文入口 | **C：保留版本/来源/引用及访问规则；完整旧包装不迁移** | 中/大。现有 reader 检查发布版本、哈希、大小和前后权限；不能直接移除控制后称为独立安全工具 |
| 原始知识资料与来源信息 | 原始文件、文档版本、来源/hash/段落信息、合法测试资料 | 原文件可读性、合法用途与所属资源范围 | 文件与相关管理入口存在；未逐份审查全库授权和内容 | **C：保留资料及元数据** | 按选定范围小批接入。旧向量/chunk/table-fact/cache 归档保留，不能假定跨产品可直接迁移；换底座后按实际方案重建派生索引 |
| 现有只读 MCP | `app/mcp_readonly.py`：list_knowledge_bases/list_documents/list_ingestion_jobs/get_ingestion_status | 旧 API、部署 API key、管理查询及功能开关 | 当前代码检查 | **C：保留运维检查用途，不选为知识问答工具** | 它列目录和任务状态，不提供语义检索或正文读取；管理 key 不等于普通员工的 KB 授权 |
| 本地 DOCX 读取 | `domain/ingestion/parsers/docx_parser.py::DocxParserReal.parse` | python-docx、解析块类型；本地文件 | **当前独立实际调用**：合成 DOCX 4 段与配对原文一致，保留 source_span | **A：有限格式的内部函数** | 小。无旧后端/模型；外部附件入口仍需文件大小、类型、资源范围等控制。复杂表格、页码和全版式保真未验证 |
| PDF/全文基础解析 | `domain/ingestion/parsers/full_revision.py::FullRevisionDocumentParser` 及 PDF parser | PyMuPDF、DOCX/XML 等库、临时文件与边界检查 | 当前代码检查；本轮无 PDF 样本复测 | **B：按具体材料选取，不是首轮必需** | 小/中。扫描 PDF、加密/复杂结构存在显式限制；不等于 OCR。优先复用工作台已有读取能力 |
| 简单 Excel 生成 | `infrastructure/office_table_files.py::write_table_candidate` | openpyxl、office_artifacts 检查函数、Office 类型常量、Table/SourceRow | **当前独立实际调用**：12 行逐值一致、12 行来源、公式样文本保持文本 | **A：内部 values-only 写出函数** | 小。首轮整数订单数适用；不保留原版式/公式计算。函数不接受 Decimal，金额精度方案尚未验证；下载身份控制需由工作台或明确接口承担 |
| 表格合并/核对/补列纯运算 | `infrastructure/office_table_operations.py` | 已解析 Table/SourceRow；冲突、去重、列规则 | 当前代码检查及已有局部测试；未重做真实 Office 交付 | **B：出现实际需要再复用** | 小。没有 IO/模型/身份；先确认业务规则，不把纯运算通过当整份表格任务通过。首条流程不需要接入全部操作 |
| OCR | `infrastructure/ocr/glm_ocr_engine.py`、PublishedGlmOcrEngine 调用路径 | 已发布 OCR 服务、模型目的/外发控制、字段及表格解释 | 历史缺字段/上传失败；当前补丁有局部测试，新上传试验在 Origin 校验处 403，未抵达 OCR | **E：当前不选；保留样本与故障材料 C** | 中。需先隔离上传和 provider 故障，再无答案泄漏地复测。不能把 403 当 OCR 自身失败，也不能把本地测试当服务成功 |
| DSH/LibreOffice 格式转换 | `docs/reports/2026-10-22-dsh-office-probe.md` 及 Managed Skills Office ADR 的实际接入 | 特定运行环境、已安装转换器、固定 DSH/镜像及文件边界 | 历史 Windows 零模型转换；后续固定镜像另有真实 Agent 产物证据 | **B：必要时用底层转换能力；旧包装 D** | 小/中，取决于新工作台环境。当前独立 DSH 未验证；不同日期/平台结果不能合并成当前全通过 |
| 身份与资源范围 | `api/auth.py`、`application/effective_capability_service.py`、受控查询的授权前后校验 | 身份库、能力/来源/规则授权、版本或撤销状态 | 当前已授权 employee 查询成功、匿名拒绝；其它边界有历史材料，未逐项重跑 | **B：保留接口处必要控制；旧管理后台 D** | 中。工作台以可信会话映射员工；模型传入的 actor 字符串不可信，不能统一换成共享管理员 key。未证明原业务系统已有可直接接入的 SSO |
| 文件存储、下载与诊断 | `infrastructure/storage/file_store.py`、`office_artifacts.py`；现有服务 download 和 trace 入口 | 文件路径/hash/所属人，当前会话/来源授权；旧接口还有 Skill pin/发布依赖 | 当前代码检查；本轮只验证本地文件，不验证新下载入口 | **B/C：选用必要检查与日志；完整平台 D** | 小/中。优先让工作台提供所属人隔离和下载；保留 request_id、来源版本、错误与耗时，不搬诊断后台/replay 控制体系 |
| 测试、失败案例及模板 | 原验收 RESULTS/BUGS/CASE_DETAILS/EVIDENCE_INDEX；合成 fixtures；排错记录 | 样本合法性、独立预期、版本与首次失败记录 | 证据存在，污染/题目错误已有明确记录 | **C：保留材料和经验** | 小。保留 OCR 首题泄漏、旧会话污染、应收/应付混用等说明。旧测试通过数不能换算新系统通过率 |
| 前端与完整 Agent 平台 | Vue 聊天/管理界面、记忆、Routing、冻结计划、Office Skill 发布执行、通用调度与分析交付编排 | 整套后端、状态库、模型调用、发布与运行时合同 | 存在大量实现及历史成功/失败，非迁移价值证明 | **D：不再采用** | 现成工作台承担这些职责。源代码原样保留；不再全面整改、一期补齐、另建工具总线或通用治理平台 |

表中代码路径省略统一前缀 `apps/api/app/`，标注 `docs/` 的路径除外。A/B/C/D/E 为资产处置，不是“测试通过/失败”的替代字段。

## 4. 哪些依赖会把旧平台带回来

### 4.1 业务入口：有真实边界，但不等于独立轻量服务

`data_platform._query` 获取运行快照后调用 `ControlledDataQueryService`。该服务虽然不读聊天短期记忆，仍构建 QueryEnvelope、ResolvedGoal、授权范围、**RoutePlan**，执行验证，再进入 `GovernedAnalyticsChatPrimary`。返回包含 `AnswerViewModelV2`，依赖 Evidence、Analysis、Delivery 等旧链路。

因此，调用旧 API 不要求先进入自然语言聊天，也不一定要求用户经历 Office 式计划冻结，但**需要整套旧后端和业务运行资产**。本轮轨迹出现 `data.query`、`execution.tool` 及 execution/evidence/analysis/delivery 操作；未观察到模型调用 span。结构化指标请求这条路径不需要另做自然语言模型规划，不代表所有业务分析或报告都零模型。

固定 Oracle 执行器可以脱离 Web 进程运行，但其 `SqlQuery`、查询目录及授权元数据仍有依赖。适合带走的是一项已批准查询、参数和必要保护，不是搬入 Container 以便“少改代码”。数据库只读事务防写入，**不替代员工来源、行和字段权限**。

### 4.2 知识服务：底层拆分存在，直接可用边界不足

`RetrievalService` 不是最终答案生成器，但依赖 embedding/reranker、发布快照和源版本、KB 访问守卫、索引存储及运行身份。`KnowledgeSearchTool` 接受旧 ExecutionNode/ToolExecutionContext；全文工具另要求 scope、AuthorizedDocumentIdentity 和 handoff。直接暴露其内部结果需筛选返回内容、保留引用身份并重新验证授权，不能把内部 EvidencePack 原样交给外部模型。

已有 KB 发布物有效/更新就绪，仅证明当时资源可解析和版本状态，不证明员工能问对、找到正确片段或读到全文。当前 QA 的失败证据与未完成补丁保留，不为复用结论继续修旧主链。重新选用知识库产品时优先迁移原始资料、资源所属和来源版本信息。

### 4.3 推荐候选的独立性检查

| 候选 | 必须启动旧后端？ | 旧规划/五层链？ | 实际服务边界与模型调用 | Agent 可消费性 | 身份/范围在哪里处理 | 独立依赖 |
| --- | --- | --- | --- | --- | --- | --- |
| 现有销售 API（过渡） | 是 | 有 RoutePlan 和后续链；不走聊天理解 | 已有 HTTP；本轮未观察到模型 span | 返回旧 answer_view，需明确数据投影 | 原 API/服务授权及撤销复核 | Container、身份/授权/发布配置、Oracle 源与驱动、运行时配置 |
| 单项固定查询（后续建议） | 执行器本身不需要 | 无须保留旧链；新工具尚未实现 | 现有 execute/固定 SQL 函数，尚无已验收的独立工具端点；无需模型生成 SQL | 应返回月份、整数、单位、指标版本、范围、来源、限制和 request_id | 新接口可信身份与最小来源授权，数据库只读兜底 | Oracle 驱动/客户端、只读凭据、批准 SQL、参数校验、预算和审计 |
| DOCX 解析函数 | 否 | 否 | 本地 parse；无模型 | 块、原文、source_span 可用 | 调用入口负责文件归属与大小/类型 | python-docx、现有块 DTO；无发布数据库 |
| Excel 写出函数 | 否 | 否 | 本地 writer；无模型 | 文件 bytes/路径需工作台文件交付接口 | 工作台或明确下载接口负责所属人与可见范围 | openpyxl、表格/来源类型、文件检查；无 Skill 发布或计划库 |
| 旧检索/版本全文工具 | 服务可构造，外部安全入口未现成提供 | 工具包装绑定节点上下文/handoff；不能直接断言全部可绕过 | 内部 retrieve/read；检索含 embedding/rerank，周边聊天可另调用生成与核验模型 | 内部 DTO 不能无筛选地直接外发 | AccessGuard、当前授权、版本/发布快照前后复核 | 索引/原文/元数据库、发布资产、模型及资源授权 |
| 原 Office Agent 包装 | 是或须迁移大量配套 | Skill pin、计划与交付合同等 | 执行/生成/核验可能多次模型调用 | 有产物，但依赖旧任务/文件状态 | 旧模型、网络、文件、Skill 控制链 | DSH 运行环境之外还有旧 Container、发布/任务/产物库；不推荐搬入 |

现有服务已提供的只读数据库限制和有效授权不能重复实现为另一套管理平台；现成工作台若提供身份、附件和日志，需先验证其实际能力，再补企业工具确实缺少的接口检查。未确认的 SSO、业务数据库逐员工行权限、DSH 文件隔离能力，均不假定已经存在。

## 5. 必要验证：实际做了什么

本轮没有运行全部产品验收、没有新模型请求或新外发授权、没有改产品行为。临时脚本集中在 `tests/asset-review-20261027/probe.py`，有逐项断言；不写入产品执行路径。

### 5.1 已批准只读业务查询

使用原隔离实例中已经授权的 analyst 员工，调用一次 `POST /api/data/sales/query`，指标 `sales_order_count`，`2025-01-01` 至 `2026-01-01`（右开），按月，使用当前查询规则的 definition_hash。没有新增授予权限、变更数据源或调用外部模型。

- 得到恰好 12 个不重复月份，单位 count。
- 每个月整数与原先独立 Oracle 核算材料一致，12/12；比较使用数值而非回答措辞。
- 匿名访问该接口被 401 拒绝；这只覆盖匿名负向边界，不代表全部跨员工/跨租户权限验收完成。
- request_id：`d67ce44f-f4f5-4fbe-9a8e-de8012510b2a`。
- [原始请求与响应](2026-10-27-reusable-assets-evidence/business-api.json)、[检查结果](2026-10-27-reusable-assets-evidence/business-check.json)、[调用轨迹](2026-10-27-reusable-assets-evidence/business-trace.json)。

结论：**现有隔离员工 API 对这个快照、指标、年度的结果正确；接口仍依赖旧平台；新独立工具和 DSH 尚未验收。** 本轮没有重新验证 2024 年、全部物流指标或所有过滤组合。

### 5.2 独立文档读取候选

从当前源码直接调用 `DocxParserReal.parse`，读取原有合成工作计划 DOCX。4 段与配套 TXT 原文逐段一致，包括未提供的字段，保留 b0–b3 来源位置；没有启动旧后端或调用模型。见 [document-read.json](2026-10-27-reusable-assets-evidence/document-read.json)。

结论：**这个本地文档读取函数值得按需复用**。它不是 KB 语义检索验证，也不是授权全文 API、扫描 OCR、复杂版式或任意文档解析通过。

### 5.3 独立 Excel 写出候选

把上述已核对的 12 月订单数交给当前 `write_table_candidate`，写出工作簿后重新打开核对：12 行值一致、来源页 12 行，公式样字符串 `=1+1` 仍是文本。此调用没有模型、旧计划冻结或 Skill 发布依赖。见 [file-check.json](2026-10-27-reusable-assets-evidence/file-check.json) 和 [实际 Excel](2026-10-27-reusable-assets-evidence/sales-order-count-2025.xlsx)。

结论：**整数结果的简单 Excel 写出可复用**。没有验证金额 Decimal 转换、公式重算、原文件版式复制、工作台交付、下载鉴权和恢复会话后的再次下载。当前函数有大小/行列限制，不是全能电子表格执行器。

### 5.4 可复用历史证据与不能提升的结论

- [独立业务核算](agent-full-acceptance-20261026-run02/evidence/independent-business-aggregates.json) 来自原始 Oracle 结果独立聚合，保留源摘要及排除记录；[历史数值对照](agent-full-acceptance-20261026-run02/evidence/business-numeric-comparison.json) 为五指标×12 月。它们不是模型生成答案。本轮只对订单数重新比对。
- [原测试结果](agent-full-acceptance-20261026-run02/RESULTS.md) 为 87 项：35 PASS、28 FAIL、14 BLOCKED、10 PARTIAL。此处保留原证据，不换算新路线完成率。
- [原 Bug 清单](agent-full-acceptance-20261026-run02/BUGS.md) 记录 OCR 首题透露预期、旧会话污染、应收/应付混用等测试局限；清洗后的 V2 也应按各自局限解释，不能把模型答对泄漏题作为标准答案来源。
- 旧任务的 `controlled-autonomy-20261027/evidence/kb-runtime-validation.json` 只是发布资源物理校验；`report-oracle-row-shape.json` 是有限只读 SQL 形状核对；都不等于最终报告或普通员工问答通过。
- [DSH Office 历史实验](2026-10-22-dsh-office-probe.md) 的 Windows 转换结果，与后续固定镜像经旧 Managed Skills 执行的真实 DOCX/PPTX 证据是不同环境和用途。后者在 [Office ADR](../decisions/2026-10-22-managed-skills-office-agent-v1.md) 及相应产物记录中；不能据此标记当前独立 DSH 的模型/工具/续问能力通过。

## 6. 必须保留的业务约束及明确不迁移内容

业务口径仍以批准合同为准：销售源 `DISSUSER.LF_CESHI` 的订单键 `ORDER_NUM`、时间 `ORDER_DATE`；物流源 `EXPUSER.LF_CESHI` 的运单键 `EXPRESS_NUM`、实际出厂时间 `leave_out`。现有五项指标为销售订单数、销售总额、实际应付总额、运单数、实发数量；金额的 LF v2 CNY 绑定与 generic v1 未确认币种定义要区分，实发数量按批准吨单位。实际应付不能改称收入、收款或结算额。状态/类型过滤沿用固定查询的批准映射，不将其它系统的状态码直接套到物理字段。

查询合同允许的整月时间区间不等于实际完整覆盖承诺。最大一条销售/物流记录的日期与时间不能证明整年、整月已完整入库。原先尚未确认的覆盖问题继续保留为限制；本轮不为它发起新的业务定义或扩大授权。

明确不迁移：旧聊天/导航/管理前端，独立对话记忆机制，模型路由和复杂规划主链，整个 Evidence/Analysis/Delivery 编排体系，Office Skill 发布审批与完整 Agent 执行包装，通用权限管理后台、诊断后台、调度、长期记忆、预测、动态业务闭环和离线训练飞轮。必要的证据来源、数值核对、身份和审计要求保留在实际工具边界，不能因不迁移整套体系而取消。

“不迁移”是新系统选型决定，不是删除指令。本轮保留源码、未提交补丁、数据库、附件、原产物、失败证据和隔离环境；不执行 reset/clean、自动提交、分支清理、覆盖基线或数据迁移。

## 7. 第一阶段只做一条完整流程

选择月度销售订单数而不是知识问答作为第一条流程，原因是：正式定义明确、固定 SQL 已存在、有独立数值真值、本轮真实员工 API 验证成功，并且整数 Excel 不引入金额精度或知识检索质量的新变量。首轮不是标准经营月报，也不要求图表、经营归因或新增指标。

### 真正需要的最小资产

1. 一个已批准的 `sales_order_count` 定义及其固定月度查询、只读数据源、原有过滤口径。
2. 可信员工身份和此来源/规则的最小授权；读取凭据在服务端，不交给模型。
3. 结构明确的月份/数量/单位/范围/来源版本/限制返回值及必要请求日志。复用已有定义，不另建工具总线或统一协议平台。
4. 一份独立月度核对材料，及当前 Excel 写出函数作为工作台原生能力不足时的备选。若工作台原生生成 Excel 可靠，就不接入旧 writer。
5. DSH 候选工作台、实际获准模型和现成对话/附件界面。**当前兼容性待验，模型、网络、身份与文件控制不能仅凭官方功能说明判定通过。**

### 后续顺序与可观察通过条件

1. **先做 DSH 的最小环境适配验证。** 确定实际版本、现有模型连接、一次工具调用和文件返回方式。可用最小合成材料确认连接机制，但只能记为连接实验，不算企业业务通过。失败定位到环境或接口即可，不回头修复整个旧平台。
2. **只接一个只读企业工具。** 推荐选取现有固定查询和必要保护，形成独立入口；旧 API 用作结果参考或临时过渡。若只能靠启动旧五层后端才能工作，明确记录为过渡方案，不能宣布独立轻量化完成。此实现属于下一轮，本轮没有开始。
3. **用普通员工走完整闭环。** 查询 2025 年逐月订单数并完整显示 12 行和范围/单位；下载 Excel 后逐值核对；要求“改为 2024 年，其余不变”，核对年度变化、原指标/粒度/交付要求保留；关闭并重新打开原对话继续，验证引用的范围、原文件可见性、续问和权限。2024 年需另有独立核对，不能使用本轮 2025 年证据代替。增加一项无权身份负向检查，保证工具及文件边界真实有效。

只有真实结果、实际文件、续问和重开对话都通过，才将这条流程记为完成；模型自述成功、HTTP 200、管理员试跑或替身数据不能代替。没有通过前不扩展第二条能力，不接长期记忆、预测、调度、新管理后台或全量数据迁移。

本计划是后续目标和验收边界，不是自动开始开发、发布、共享服务重启或新增外发的授权。后续沿用授权时仍须核对用途与接收方，本轮没有借新方向扩大权限。

## 8. 活动计划调整与结束状态

已更新实际驱动旧工作的两份计划，统一标明：**原完整平台路线停止继续推进；未完成项保留历史记录；后续转入现成 Agent 工作台与最小企业工具验证。**

- [最终任务准确性与受控自主执行旧计划](controlled-autonomy-20261027/task_plan.md)：原修复与验收状态保留，不再驱动十项收口。
- [企业 Skills 一期旧计划](../plans/2026-10-22-enterprise-skills-v1/task_plan.md)：停止原平台补齐，不将“停止”改成“完成”。
- [既有进度记录](controlled-autonomy-20261027/progress.md)：记录中断范围、成果保留及本轮审查结果。既有已结束验收报告和历史 ADR 不批量改写。

主要资产、关键候选的最小验证、A–E 取舍、首条流程和计划方向均已给出，本轮到此结束。知识检索独立服务、OCR、DSH 新环境、2024 年新流程与下载隔离尚未验收；这些不是继续旧系统建设的理由，也不在本轮自动展开。
