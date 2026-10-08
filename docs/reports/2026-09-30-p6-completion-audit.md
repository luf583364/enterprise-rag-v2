# P6 完成审计（2026-09-30）

## 最新：已批准单目的附件恢复

所有者明确批准[附件单目的恢复 v1](../api/p6_attachment_single_goal_recovery_v1.md)，以下旧“待审/未恢复”状态是批准前的记录。本批已完成受限运行接线：唯一一次正式 V2 理解只接原问题、空历史及服务器附件标记；证明完整 span/hash 与唯一原生附件 Goal 后，重新由原 issuer 签发当前授权，走原 RoutePlan V1、同一 PlanExecutor/附件工具、原 Evidence/Analysis/Delivery。模型改写不替换执行问题，原 packet 闭包保留；V2 lineage 只登记一次。

混合目的、未覆盖需求、报告/导出及无法表示的子集约束继续明确拒绝；原 owner/session/manifest/hash/撤权、预算和附件能力开关仍生效。原 V2 提示词附件名单仅在当前附件调用扩展，不影响普通 V2/V1。能力缺口与无效候选按 typed rejection 标 routing，真权限拒绝保持 authorization，公开 SSE 字段不变。

| 受影响子集 | 结果 | 证明范围 |
| --- | --- | --- |
| 单目的 QR 专属 / 相邻入口 | 24 / 15 passed | span/hash、混合/未知约束、一次理解、旧回滚、原授权和预算 |
| 提示词 / 原模型适配 | 8 passed | 同一 generator seam、仅服务器标记扩 Goal、普通 V2/V1 兼容 |
| 正式 Chat 完整链 | 4 passed | 真实 issuer/native V1/原 executor/工具/Evidence/Analysis/Delivery；成功、他人附件、混合目的、无效候选 |
| 最终共享拒绝分类 | 7 passed | 四类能力缺口、真 ACL、语义故障、澄清；XML `.pytest_p6_attachment_rejection_final.xml` |
| 前端终态定向检查 | 5 passed，10 未运行 | unavailable 附件能力与四种真权限终态 |

各子集独立报告，部分相邻用例有重叠；受影响10个 Python 文件 Ruff 和 tracked 范围 diff 检查通过。附件及模型为合成/替身，真实模型、原 PNG/OCR、SQL 调用0；未进行 A/B、全量回归或真实浏览器发送。截图中的业务问题仍需已登录用户重试，不能据合成链宣称真实案例通过或P6完成。

本批不改九个已启用开关或数据库合同。原启动器已按本仓库进程精确归属校验重启 API，并检查真实库 current/head 均 `20260930_0054`，没有执行新迁移。2026-09-30 15:11（北京时间）启动器 READY 成功，前端原进程保留；随后独立只读探测 `/healthz`、`/readyz`、5173 `/login` 均200。根 `.env` 的九旗及原附件上传/全文/定向检索三旗均 true。原模型/OCR出网 scope 仍不可替代；关闭多目标入口并重启恢复原兼容路径。

历史比较、真实产品导出、PDF/DOCX 全文仍只完成下面的50项独立基础模块检查，跨层[三项草案](../api/p6_remaining_capabilities_v1.md)和真实产品来源仍待审核；本次附件批准不覆盖它们。未提交、推送、打 tag 或切生产流量。

## 最新：三项候选实现与附件误报修复

所有者要求修复历史比较、真实产品导出、PDF/DOCX 全文；三项的运行能力仍未实现，具体跨层合同见 [待审文件](../api/p6_remaining_capabilities_v1.md)。已完成未注册的独立基础模块：

| 模块 | 定向结果 | 当前边界 |
| --- | --- | --- |
| `knowledge_revision_binary_text.py` | 19 passed | 仅可靠嵌入文字 PDF、DOCX 正文段落/简单表格；覆盖/坐标、ZIP/XML/DTD、隐藏和未知结构检查。不是 Execution result 或 Evidence proof |
| `revision_text_diff.py` | 14 passed | 原文字符位置及增删替换可重建右版；进入匹配前限制字符和行数工作量，不授历史读取权限 |
| `literal_table_export.py` | 17 passed | 合成完整字符串表格 CSV/XLSX、保留顺序/重复/前导零、防公式注入与格式容量；局部 openpyxl 内存 XML 写入适配，禁止临时明文文件且构建/保存失败清理。不证明真实来源完整 |

三模块合计50个独立合成检查；未接 Reader/DTO/Grant/Execution/Evidence/Analysis/Delivery，未新增三个拟议开关。原九个本地开关仍 true，不将格式/解析模块算作聊天能力。批准的真实产品来源与字段合同仍缺。

所有者后续截图 bad case：单次 PNG 附件分析两次显示“当前授权范围无法完成该请求”。两子 agent 只读复核确认 PNG 为既有支持格式；P6 入口在模型理解/路由附件授权/工具调用前，直接拒绝所有请求级附件，原因 `MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE`。原 RouteScope 无 Grant 的 denied 是非执行合同；旧 Chat 却把未接入能力误投影为真实权限拒绝，前端再据 `authorization` 阶段标 `permission_denied`。截图不证明当前原始图片内容、OCR、模型或实际请求 trace；定位采用真实代码和定向复现。

本批保留原附件守卫，只修共同原因投影：该 code 归既有 `route.capability.not_available`，Chat 用同一 typed rejection key 输出“当前请求所需的能力尚未就绪，本次未执行。”、`routing` 与 `unavailable`。原 capability/Goal mapping 等三个兄弟拒绝一同修正；真权限拒绝保持 `authorization/denied`，无静默回落、工具调用或 Citation，原 SSE shape 不变。

定向后端8项通过（四类能力拒绝、真实权限拒绝、语义故障、澄清、实际 P6 附件入口）；前端5项通过（能力 unavailable 与四种真权限终态），其余10项未运行。后端 XML：`apps/api/.pytest_p6_attachment_rejection.xml`。本批10个受影响 Python 文件 Ruff、tracked 范围 diff 检查通过；未运行 A/B/全量回归或真实模型/图片/SQL。

原 API 5100 `/healthz`、前端5173 `/login`只读探测均200；之前本线程 API执行句柄4431已结束，不认为当前监听进程仍归该句柄所有，未杀未知进程或重启。此错误分类补丁需原 API加载新代码后生效；真实附件执行仍须所有者审核[单目的恢复提案](../api/p6_attachment_single_goal_recovery_v1.md)。旧附件路由固定单目的，直接删守卫可能遗漏混合请求，故未以一个附件数量作捷径。P6仍未完成，不提交/推送/tag，不改本地九旗。

## 最新本地启用与收尾（所有者明确授权后）

已批准首版范围实现已接原五层链；当时三个子 agent 复核未发现该受限范围内未注册/未接线能力，不包括后续扩展的三个缺口。所有者本轮要求启用九旗，现根 `.env` 与 local YAML 均 `true`，代码、`.env.example` 和 example YAML 保持默认 `false`。这不是 P6 真实验收通过或生产切流。

| 本地开关（均为 `true`） | 前置与数据边界 |
| --- | --- |
| `FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1` | 原 QueryEnvelope/GoalRouting/Grant/Route/Pending、活跃快照及独立续接密钥；只解析授权请求 |
| `FF_V2_MULTI_GOAL_EXECUTION_V1` | 路由、GoalExecutionResolution、0054；原执行器按逐节点 Grant 调度 |
| `FF_V2_KB_BUSINESS_DATE_REVIEW_V1` | 原 Release 管线/0053；封印精确 revision/content_hash，缺日期仍 unknown |
| `FF_V2_KB_DOCUMENT_TOPICS_V1` | Release 管线/0053；只认精确活跃 Release 审核标签 |
| `FF_V2_KB_DOCUMENT_CATALOG_GOAL_V1` | 多目标执行与审核主题；只读授权活跃完整清单 |
| `FF_V2_KB_DOCUMENT_FULL_TEXT_GOAL_V1` | 多目标执行/日期审核/原版本与 FileStore；完整 TXT/Markdown，未证明格式拒绝 |
| `FF_V2_MULTI_GOAL_ORDER_LOOKUP_V1` | 多目标执行/原治理查询与批准目录；当前本地未批准候选已隔离 |
| `FF_V2_MULTI_GOAL_REPORT_DELIVERY_V1` | 多目标执行及已核验结果；不访问新来源 |
| `FF_V2_MULTI_GOAL_REPORT_ARTIFACT_V1` | 多目标执行/报告交付/0054/审计；HTML 原子保存、当前权限重核 |

真实重启首次因独立续接密钥缺失被原守卫拒绝。只读确认本地两张密文状态表0行后，在根 `.env` 安全生成独立32字节 AES 密钥，未输出值、复用其他密钥或替代用户认证。原 Uvicorn dotenv 载入修复启动；`app.main` 同样接原 loader，现有部署环境值不被覆盖。启动命令从 `apps/api` 执行：

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --env-file ..\..\.env --host 127.0.0.1 --port 5100 --log-level warning
```

此轮只启动原 API factory，没有开启定时报表 worker。5100 `/healthz`、`/readyz` 与5173 `/login` 均200；readyz 的 config/runtime 均true，未登录 `/api/auth/me`、模型 availability 均401。真实 SQLite 为 `20260930_0054`，日期审核记录、报告制品各0行。原前端继续运行，未处理任何真实问题/模型调用/Oracle SQL。

为保护所有者明确未批准的四项候选，本地使用原 `governed_query.catalog: []` 整体替换 example 清单。原 loader 实际结果为空，原 DbService 没有回填；它也使旧单目标订单/运单/司机查询不可用，独立 analytics 不受此清单影响。恢复须先完成业务审核，再仅录入批准项并重启。

本批定向门禁 **22 项通过**（仅本轮不同用例，不与历史通过数累加）：

| 定向范围 | 结果与实测边界 |
| --- | --- |
| `test_app_config.py`、订单配置/关闭检查 | 9 passed；合成四候选经原 loader/QueryCatalog/DbService 被空清单隔离，四请求明确拒绝且mandatory审计，SQL fake禁止调用 |
| 报告制品配置及报告章节镜像 | 5 passed；代码/example默认关闭，本地开启，enabled checker/审计注入与身份拒绝，disabled保留原边界；XML `.pytest_p6_local_report_config.xml` |
| 全文与日期/主题/目录镜像 | 2 passed；本地九旗预期与示例安全默认一致，不放宽准入 |
| 多目标路由/执行镜像与关闭路径 | 4 passed；原单目标安全拒绝和工具零调用回退保留；XML `.pytest_p6_local_routing_config.xml` |
| 原 `app.main` dotenv 启动 | 2 passed；用原 Uvicorn Config 真实载入合成 `.env`，外部部署环境值不被覆盖，无文件时保留外部注入；无端口/模型/SQL；XML `.pytest_p6_original_entry_env.xml` |

对应 pytest 均为 `python -m pytest <上述既有文件或节点> -q -o addopts='' -p no:cacheprovider --basetemp=<仓库内专用目录> --tb=short`，非全仓回归。新增配置隔离检查位于 `test_app_config.py::test_local_empty_query_catalog_replaces_example_without_db_service_fallback`；新增启动检查位于 `test_reranker_startup.py::test_original_api_entry_loads_local_secrets_without_overriding_deployment`。受影响十个 Python 文件 Ruff 通过；九旗唯一性、中文依赖/回滚注释、四份配置镜像、代码默认值和真实 loader空目录检查通过。全文合同仅澄清既有主合同：普通工具失败可部分交付，日期/来源拒绝和必需知识证据不足仍整体拒绝事实，未改变业务语义。

旧段落中的 default-off、API不可用、0052和未迁移均为历史读取状态。仍缺真实发布审核日期/主题、正式批准 QueryCatalog 的 SQL 验收、原登录模型 scope 下的真实调用与混合对话。历史比较、真实产品导出、PDF/DOCX 全文按批准首版边界不可用。回滚九旗为 `false` 并重启；不自动回填订单示例、不删除密钥或迁移数据，不运行 A/B/全量回归、不提交推送或 tag。

## 范围与结论

只核对执行计划 591–620 行的 P6 最小能力、交付条件及 G01–G13，不扩展 P7，不重新运行已经通过的测试，不修改业务代码。审计过程中根线程根据具体发现修复终态说明、报告预算及制品链接；本文件区分已核对代码、定向 fake 证据和真实运行证据。下列初始发现保留审计过程，最新 HTTP / 浏览器结果见末节。

**P6 真实验收仍未完成；本地已获授权启用，见顶部最新记录。** 当前存在完整的五层内部接线和多种正式聊天消费，但不能把合成来源、fake 模型或直接调用 API 函数的测试称为真实模型、真实资料、真实数据库或浏览器验收。未批准的数据源与版本能力保留明确不可执行结果，不构成已实现的查询或导出能力。

审计读取时，9 个 P6 开关在 `.env` / `.env.example` 均为 `false`：

- `FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1`、`FF_V2_MULTI_GOAL_EXECUTION_V1`
- `FF_V2_KB_BUSINESS_DATE_REVIEW_V1`、`FF_V2_KB_DOCUMENT_TOPICS_V1`
- `FF_V2_KB_DOCUMENT_CATALOG_GOAL_V1`、`FF_V2_KB_DOCUMENT_FULL_TEXT_GOAL_V1`
- `FF_V2_MULTI_GOAL_ORDER_LOOKUP_V1`、`FF_V2_MULTI_GOAL_REPORT_DELIVERY_V1`、`FF_V2_MULTI_GOAL_REPORT_ARTIFACT_V1`

日期审核设计已有所有者批准：独立不可变 `release-document-review.v2` 锚定核心 Release `manifest_hash`，不改变核心 Release 语义。迁移 0053 / 0054 只具备代码与 SQLite 定向证据，本审计没有执行真实库迁移、重启、切流、提交、推送或 tag。

## P6 能力与实际边界

| 能力 | 当前实现及关键边界 | 定向证据 / 仍未实现内容 |
| --- | --- | --- |
| 日期 / 主题审核 | `KnowledgeBaseOperationsService.publish()` 校验候选 document/revision/content_hash，封印审核清单后激活；`KnowledgeView.publishKnowledgeBase()` 提交逐文档日期 / 主题；Evidence 当前活跃 Release 精确回读。未知日期继续 `DOCUMENT_BUSINESS_DATE_UNKNOWN`，不使用上传、审核或 chunk 时间替代 | `test_release_business_date_review.py`、`test_goal_continuation_admission_v4.py`；未取得真实发布、真实审核记录、真实资料回答证据 |
| 单目的多对象 / 普通知识 | 原检索能力 + 逐候选 membership / 当前实例 Grant；V2 对象绑定、V3 受审核主题、V4 原回执续接；Evidence → Analysis → Delivery 按原 Goal / Requirement 隔离 | `test_multi_goal_runtime_handoff.py` 的多文档、普通主题来源归属、当前 Release 变化测试；`test_goal_continuation_admission_v4.py`、`test_p6_indexed_continuation_chat.py`。正向来源与模型仍为 fake |
| 查找资料 | 显式 `document_catalog` 用途，经原执行器读取授权活跃 Release 完整允许清单；目录 Evidence / Analysis / Delivery 使用内部身份，不借正文 Citation；普通 `list` 不自动变目录 | `test_multi_goal_runtime_handoff.py` 的目录完整性 / 主题归属 / Release 变化；`test_p6_mixed_catalog_delivery.py`、`test_goal_report_catalog_artifact.py`。目录有覆盖 / 完整清单合同，不能将 Top-K 当完整目录 |
| 指定文档摘要 | `GoalKnowledgeFullTextTool` / `KnowledgeRevisionFullTextReader` 只读当前授权活跃 Release 的精确 revision blob；UTF-8 TXT / Markdown 保留原文完整性和真实读取回执，经全文 Evidence V4 与已有知识语义核验 | `test_knowledge_revision_full_text.py`、`test_goal_revision_full_text_evidence.py`。PDF / DOCX 尚无完整性生产者，明确失败；历史全文读取未实现，不能宣称所有格式全文摘要可用 |
| 制度最新版本 / 两版比较 | `DeterministicResolver.resolve_goals()` 的 `version_basis` 缺项及 `GoalExecutionResolver.resolve_v3()` 不可执行 comparison 边界 | `test_p6_version_export_guard.py`。未批准最新有效版排序；未实现授权历史全文与逐版 Evidence / Analysis 比较，即使两版明确也不能声称比较已执行 |
| 订单 | 运行时 QueryCatalog → 当前 ScopeGrant / 数据源 / 角色 / 行字段策略 → 原 `DbService` 与原 PlanExecutor → 保留 `DbResultDTO` 的业务 Evidence / Analysis / Delivery；完整 RD 缺失先澄清，成功订单行不跨轮当当前事实复用 | `test_goal_database_query_access.py`、`test_p6_composite_report_delivery.py`。查询源 / 字段来自示例 fixture，未证明真实环境 catalog 已审核启用；无真实 SQL 验收 |
| 产品清单导出 | 不注册未批准产品数据源；保留 unmapped 原需求或 export-unavailable；不借知识片段、不造真实空清单、不把 HTML 报告当产品导出 | `test_p6_version_export_guard.py`、`test_p6_goal_capacity_delivery.py`。真实产品数据源、字段和导出能力仍未实现，属所有者批准的首版安全边界 |
| 通用报告 | Composite 只消费已核验依赖；原 ReportService / Store 原子保存不可变 Snapshot + canonical HTML，审计成功才 ready；当前下载权限、原会话、资源 / 发布身份再核验。制品只支持 HTML，无统一业务时间则显示未知 | `test_goal_report_html_artifact.py`、`test_goal_report_scope_checker.py`、`test_goal_report_catalog_artifact.py`、`test_p6_report_artifact_chat_api.py`。已核对 API 预览 / 下载、CSP、完整性错误和审计；后续原 HTTP 鉴权 11 项及隔离浏览器六组通过，仍无真实来源 / 模型验收 |

以上五层复用的主入口为 `CurrentOrchestrationRuntime.execute_goal_handoff()`、原 `PlanExecutor.execute_goals()`、`EvidenceAssembler`、逐 Goal Analysis handoff 与 `GoalCompositeDeliveryProjectionV1`。业务 / 目录 / 全文当前执行结果均不作为不可变旧事实复用；索引知识只在 CheckpointV2 携带真实原 membership receipt 时续接。旧 CheckpointV1 没有证明时不补造。

## 具体审计发现与修复状态

### A1：阶段拒绝漏掉逐 requirement 终态（已定向修复）

原 `chat_service.finish_goal_delivery()` 对全文业务日期拒绝、Analysis 依赖缺失、Delivery 不可交付及外层 provider 异常只返回通用一句，不能满足 G13。根线程改用 `_goal_stage_terminal_message()`，只遍历原 route 的 ordinal / requirement，不暴露正文或内部权限；异常普通日志也不再记录 provider traceback / 私有字符串。

新增专属 `test_p6_goal_terminal_coverage.py` **3 项通过**：真实 issuer / compiler / 原 runtime / revision blob 执行器的两个独立全文 Goal，分别验证日期 unknown、缺 Analysis 预算、日期 provider 抛异常；每个 ordinal 都有状态，事实 / 引用为空，provider 私有字符串不进入答案或普通日志。此测试只验证已授权边界，未调用真实模型或工具。

### A2：多个报告耗尽预算后被悄悄省略（已定向修复）

原 `chat_service.compose_delivery()` 报告循环在 10 秒预算耗尽时直接 `break`，后续报告没有 Result，Composite 将其解释成依赖受阻。根线程已为剩余报告逐项追加 `GoalReportArtifactResultV1(outcome='failed', reason_code='GOAL_REPORT_TIMEOUT')`，并报告专项 `test_p6_report_artifact_chat_api.py::test_chat_exhausted_report_budget_preserves_each_remaining_report` **1 项通过**；本审计没有重复运行。

### A3：聊天制品 Markdown 没有可点击链接（代码已补，后续隔离浏览器已核验）

报告 Composite 原先输出 `[预览](/api/reports/goal-artifacts/...)` / 下载，但 `MessageBubble` → `SafeMarkdownContent` → `SafeInlineText` → `parseInlineMarkdown()` 只接受 text / strong / code，显示字面量。审计发现后根线程已加入只允许精确 `/api/reports/goal-artifacts/goal-report-<32 hex>/preview` 或 HTML export 的 link token 与 `<a>`。API 使用既有 HttpOnly session cookie，不需要新认证绕道；外部 / javascript URL 不能因此放开。全文子代理报告前端受影响 **3 文件 / 7 项 Vitest 及 vue-tsc 通过**，本审计没有重复运行；后续隔离浏览器已核验真实点击、预览和下载；真实发布环境对话仍未验收。

### A4：制品关闭时误称“依赖目标未完成”（代码已补）

原 `chat_service.compose_delivery()` 在 artifact flag 关闭 / service 缺失 / actor 缺失时返回没有 report Result 的 Composite；`goal_composite_delivery_projection._compose()` 的尾部对任何含依赖且没有 ready artifact 的 Goal 统一 `blocked`，即使依赖已核验完成。根线程现已按 `depends_on_goal_ids <= completed` 区分为 `unsupported / GOAL_REPORT_ARTIFACT_UNAVAILABLE`，真正缺依赖才保留 blocked。另一子代理更新 `test_p6_composite_report_delivery.py` / `test_p6_goal_capacity_delivery.py` 的无制品断言并报告受影响 **13 项通过**；本审计没有重复运行。依然没有伪造 ready Snapshot。

### A5：所有目的均未映射时逐项说明丢失（已定向修复）

原 `GoalRoutingService._prepare_multi_goal_v2()` 在 `candidate.goal_candidates` 为空时只返回 `NO_EXECUTABLE_GOAL`，未带回候选 / unmapped 引用；`RoutePlanService` 随后进入旧 reject，聊天给单个通用拒绝。根线程已使原 resolver 校验全部原问题 span，在 RoutePlanService 生成原生 `RoutePlanV3(disposition='reject')`，不签发 Grant、不读取资料、不创建执行 handoff。`RoutePlanningResult` 保留 V3 未映射字段；Chat 独立重验当前 envelope / packet / hash / coverage / 依赖后逐 ordinal 输出安全说明，普通查询日志没有问题或答案正文。

独立 `test_p6_all_unmapped_delivery.py` **9 项通过**：1 / 2 / 8 个未批准目的的真实 V2 parser → resolver → 原生 V3 rejection / 序列化 roundtrip；2 / 8 项正式 Chat SSE 每个 ordinal 一项、引用为空、查询 / 业务 / 执行 / 签发 Scope 方法不可调用；关闭入口保留旧 V1 安全拒绝；原 envelope hash、span hash、依赖被篡改时当轮 Chat 拒绝且不调用工具。首轮发现 Chat 终态调用漏传 `workspace_trace_id`，根线程补齐后全文件通过，Ruff / 范围 diff 检查通过。这些是相邻 fake 模型证据，没有替代真实运行验收。

## G01–G13 对照

以下“已有证据”只表示代码与存在的受影响定向测试；不把本审计未运行的文件标成新增通过，不相加不同批次的重叠数量。

| 项 | 当前核对结果 / 主要证据 | 实际验收或具体缺口 |
| --- | --- | --- |
| G01 单目的多主题 | `test_multi_goal_understanding_contract.py::test_one_goal_can_preserve_three_subjects_without_three_tool_goals`；多文档准入、逐 subject 覆盖与受审核普通主题归属 | 真实模型主题理解和真实多对象检索仍缺 |
| G02 2–3 独立意图 | 实例 Grant / 编译 / 混合 Composite；知识 + 目录、两个订单 + 报告有 Chat 测试 | 正式知识 + 订单 + 目录 + 制品全混合真实输入未验收；不能从子集推导所有组合通过 |
| G03 依赖 | 编译 DAG 与 `test_goal_report_unavailable_dependency.py` / 报告依赖失败测试，未调度知识不补造 scope；无制品能力与依赖失败已区分 | 多报告预算终态专项实际结果见 A2 |
| G04 同类型对象隔离 | 独立 RD 查询参数 / 原 DTO；逐文档 pair / subject / membership / Citation；源码禁止借目标证据 | 真实业务字段与权限环境未验收 |
| G05 8 / 10 极端输入 | `test_p6_goal_capacity_delivery.py` 的真实 issuer / compiler / 原 executor，fake SQL 逐原始 ordinal 和 Citation；含未批准产品导出；A2 多报告耗尽预算专项 1 项通过 | 该 fixture 使用合成连接池与来源，不能证明生产并发 / 时延 |
| G06 部分缺参 | 逐 Goal Pending 状态、原存储 / CAS / 缺 RD 澄清，独立完成结果有 CheckpointV2 原证明 | 所有者规定的澄清规则已保留；真实跨轮请求验收未完成 |
| G07 不支持 | 未登记产品 export / 不支持版本与格式保留明确状态，混合用例不当知识替代；全未映射集合 A5 独立 9 项通过 | 真实不支持输入的模型理解验收仍缺 |
| G08 权限拒绝 / 变化 | 节点 / Evidence 当前 Scope；`test_goal_report_scope_checker.py` 的 ACL、角色、会话、配置、活跃 Release、文档紧急停用；下载不执行 SQL | 真实 ACL / 真实会话撤销、隔离资料验收未做 |
| G09 模型失败 / 无效输出 | v2 parser 拒绝残缺 JSON、额外可执行字段 / 伪 span，原语义适配器 timeout fail closed | 真实 provider 输出尚为零；A1 的异常日志 / per ordinal 说明已加 3 项定向 |
| G10 澄清 / 追问 | 原 V4 / V5 状态、回复来源 / current Grant / Release 重验；CheckpointV2 原 receipt 续接 + 正式 SSE 3 项 | 旧无证明 checkpoint 仍拒绝；订单 / 目录 / 全文当前重执行，不承诺跨轮当前事实缓存 |
| G11 范围 / 版本 | 精确 document/revision/hash/Release；受审日期 / 主题；`version_basis` / comparison-unavailable 安全边界 | 最新有效版排序、授权历史全文与比较没有业务合同，未实现 |
| G12 开关关闭 | typed default-off、`.env` 与 YAML 镜像、真实 runtime 边界；旧报告 / 旧聊天定向兼容 | 9 开关关闭；没有重启或切流；原 Grant 过期但当前权限一致的历史 HTML 可读 |
| G13 执行 / 交付一致 | Composite 验全部 mapped / unmapped ordinal / requirement 集合；HTML 原子保存和审计后 ready；A1 3 项通过、A2 1 项通过、A4 13 项通过、A5 9 项通过 | A3 隔离浏览器六组已通过；真实模型 / 来源受控执行证据仍缺 |

## 初始运行证据缺失（后续 HTTP / 隔离浏览器补充见末节）

1. `2026-09-30-p6-model-understanding-readiness.md` 实际探针为 `CURRENT_PUBLISHED_MODEL_SCOPE_REQUIRED`、`model_calls=0`；不能称模型质量已通过，也不能为继续测试绕过原模型控制面。
2. 当前本机 API 不可用，没有正式认证 HTTP 请求贯穿发布 / 审核 / 查询 / preview / export。现有报告 API 专属测试直接调用 endpoint 函数，与真实 HTTP 依赖、cookie 与浏览器验证不是同一证据。
3. 尚无真实发布文档经业务日期 / 主题审核、封印当前活跃 Release 后进入 Evidence / Analysis 的资料结果；未知日期拒答仍属正确行为。
4. 订单示例 QueryCatalog 不等于真实生产审批或可用数据库；未执行真实 SQL，也没有产品数据审批。
5. HTML、未知时间展示、目录无公开 chunk 引用及 Citation 编号均有合成 / SQLite 证据；真实浏览器渲染、点击预览 / 下载和旧 SSE 消费仍未验收。

本轮审计的 A1–A5 均已收敛到代码修复和定向证据，A3 真实浏览器证据仍缺。根线程另报告理解 / 路由 / 隔离相邻 **57 项**、Chat / Composite / 容量 / 终态 / 索引续接 / 订单访问 **51 项**、报告剩余子集 **15 项**通过；这些集合互有重叠，本审计不相加或重复运行。

这些事实说明 P6 当前仍不能结案；不在本审计中启动 P7、A/B、全量回归或上线操作。根线程应更新计划事实，保留版本比较 / 产品导出的批准安全边界和真实运行缺口。没有此次审计已确认且未修复的新内部实现缺口，但 fake 定向证据不能证明真实模型、发布数据、SQL 或浏览器门槛。


## 2026-09-30 后续 HTTP / 原因保真证据

报告已增加 `test_p6_report_artifact_http_auth.py` **11 项通过**：原登录、真实会话 capability guard、真实临时 SQLite Identity/Role/资源授权、原 current checker、存储和 outbox；metadata/preview/export 原路由返回安全响应，非本人/管理员隔离、原会话/角色/资源撤销、旧 Grant 过期、关闭与审计缺失均有证据。原 Grant/Route/Executor/Evidence/Analysis 由当前原会话重新签发，不改签旧证明。三项默认 fixture / 查询禁止守卫兼容验证含一项重叠。没有合法的活跃 builtin 角色缺 `report.read/export`（所有 builtin 自带且 base 强制），不伪造角色合同强测 403。

共享状态渲染修正取消和语义未明确被误称能力未就绪的问题；混合订单启用 / 关闭两项专属通过，五文件相邻 27 项通过，SQL/引用只属于独立订单。原非执行 V3 及阶段终态沿同一原因函数，无新 DTO 或权限。

上述 HTTP 证据为原 ASGI 应用的 TestClient，不再只直接调用 endpoint；SQL 源仍 InMemory 合成，runtime/registry 邻接 fake。真实部署、真实资料业务审核、模型、Oracle 和浏览器结果不由它替代。后续隔离 headless 浏览器已完成，结果如下；不启用生产环境。


## 最新：隔离原应用 HTTP / 浏览器验证完成

命令：`python scripts/smoke/p6_report_browser.py`。最终结果为 `artifacts/p6-report-browser/44b93708a81c/browser-validation.json` 的 **PASS / 六组检查**；首次运行输出通道未完整捕获，已修正 Windows 子进程 UTF-8 stdout 捕获；子 agent 只读复核发现 PASS 早于清理、未核线程退出及 generator.close 可能跳过 Identity engine.dispose，均已最小修正。针对输出和清理这两项具体风险分别重跑，最后命令退出 0；只有 Node close 成功、Python 服务线程退出及 fixture 关闭后才持久化 / 打印 PASS。本记录只采用最终持久结果，不累加。

| 检查 | 实际结果 |
| --- | --- |
| 原 `MessageBubble` / Pinia / SafeMarkdown 渲染原 Composite 与 Citation | 两个独立 RD 订单和依赖报告分开显示；原生预览 / 下载链接可点击 |
| 原登录 Cookie 经临时原 API，点击预览 | HTTP 200；CSP 禁脚本、no-store、nosniff；业务统一时点显示未知 |
| 点击 HTML 下载 | HTTP 200 / attachment；文件 SHA-256 与原 ReportStore canonical HTML 完全一致 |
| PDF 未注册 | HTTP 503，未生成替代文件 |
| 原 HTTP 登出后预览 | HTTP 401 |
| 另一用户登录后读取他人制品 | HTTP 404；全程外部 HTTP / WebSocket 请求 0，无页面错误 |

实际使用已安装 Playwright、Vite 和本机 Edge，无安装 / 下载。原 `create_app`、Session guard、Identity/Role/资源授权、current checker、ReportStore / outbox 使用同一临时 SQLite；原 Route / Grant / Executor / Evidence / Analysis / Composite 由测试会话重建。仅 DI 配置与测试数据容器替换；业务数据仍 InMemory 合成，runtime / registry 邻接 fake，模型及 Oracle 调用均为 0。

浏览器仅渲染原 Composite 的结果；此脚本未走浏览器发送问题 → 真实语义模型 → 真实发布资料的完整聊天链，也不证明真实资料业务日期或主题已审核。原公开 Citation 映射只调用 `_project_primary_citation`，没有另造 UI 引用。临时 API 使用随机 loopback 端口；Node finally 核对 Vite / 浏览器 close 结果，Python finally 停服务并核对线程退出、关闭测试 fixture 与两个 SQLite engine；未运行生产 Container、迁移真实库、修改开关或切流。

留存截图与文件：

- [聊天截图](../../artifacts/p6-report-browser/44b93708a81c/p6-report-chat.png)
- [报告预览截图](../../artifacts/p6-report-browser/44b93708a81c/p6-report-preview.png)
- [验证结果](../../artifacts/p6-report-browser/44b93708a81c/browser-validation.json)
- [下载 HTML](../../artifacts/p6-report-browser/44b93708a81c/goal-report-2936292566f4c6e17d18f8395ffbcfb3.html)

HTTP 专项 **11 项**、原因保真相邻 **27 项**和浏览器**六组**是不同证据，不相加成回归总数。P6 仍未完成：缺原控制面签发的真实模型访问 scope、真实审核后活跃 Release 文档事实回答、实际已批准 QueryCatalog / Oracle 与正式环境多目的聊天验收。不能用本次临时环境替代这些门禁；最新制度 / 历史比较与产品导出继续维持已批准的安全不可用边界。


本批最终静态检查：受影响七个 Python 文件 Ruff 通过，`node --check scripts/verify_p6_report_browser.mjs` 通过，tracked 范围 `git diff --check` 与九个本批文件手动尾随空白检查通过。只提取开关名 / 布尔值复核，`.env` 和 `.env.example` 的九个 P6 开关均 false，未输出其他环境配置。部署前仍须按既有流程迁移 0053 / 0054，并满足原权限、模型 scope、来源审核及日期 / Release 精确绑定；配置变更须重启 API 生效，回退为相关 `FF_V2_*` 保持 false 后重启。当前没有执行上述部署操作。


后续真实模型只读核实：原 store / SQLite mode=ro 已证明活跃模型发布配置存在（发布版本 6、激活修订 5），独立脚本缺请求 scope 并不说明模型配置不存在。正式 API 5100 仍不可用，真实认证 availability / 自有会话绑定 / 模型连通仍未验证；无任何模型调用。详见 [就绪记录](2026-09-30-p6-model-understanding-readiness.md)。


## 最新：正式本地数据库与 API 启动缺陷修复

此前“API 不可用”现已推进：原持久层 `init_db` 的 `_REQUIRED_ALEMBIC_REVISION` 固定 0053，但新报告迁移 head 为 0054，导致正确升级库仍被拒。修复这一共享门禁至 0054；既有 migration-head 专项先实际失败，修复后如下六项通过（Junit `apps/api/.pytest_p6_startup_schema.xml`）：

- 两个既有 head 同步检查。
- 完整空库经 Alembic upgrade head 后原 init_db 可初始化；旧不完整 baseline 经手动 stamp 后仍拒绝，不用 create_all 补造缺失表。
- 两项原报告迁移不可变 / 非空禁止破坏 downgrade 与空表 rollback / 再升级检查。

首轮新增的完整启动断言错误用于旧“局部 baseline”夹具，得到缺表拒绝；核实该夹具本来只提供部分 baseline 后，保留该拒绝为预期并只对完整 empty upgrade 证明启动成功。六项最终通过，受影响 db.py / persistence 测试 Ruff 与范围 diff 通过。未全量回归。

实际本地 dev SQLite 按原 `python -m app.prepare_database` 执行，原流程先备份和预演再升级 0052→0054，退出 0。备份 `data/backups/startup/app-20260930T043045449066Z.db` 保留在本机；未导出 / 上传客户内容。只读复核新旧 quick_check / foreign_key_check 均通过，原有表行数差异为空；新增 `release_business_date_reviews` 和 `goal_report_artifact_records` 均零行。没有审核或填入任何真实业务日期、主题，没有发布 / 激活新文档 Release。

API 从 `apps/api` 用原 factory 启动：`.venv/Scripts/python.exe -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 5100 --log-level warning`；start_background_workers 默认为 false，未启动原定时报表 worker。保留原 Container、版本 / 全表检查、本地 reranker warmup、报告定义幂等初始化及原过期密文清理，不使用 lifespan-off 绕过启动。执行会话 `62700`，原 `/health` → 200 / ok，`/readyz` → 200 / ready。

原 Vite `npm run dev -- --host 127.0.0.1 --port 5173 --strictPort` 已运行，执行会话 `31906`；首页 200，原 `/api` proxy 请求 auth/me 得到 401。Vite `/readyz` 返回 SPA HTML，不能当作后端 ready 证据，本节 ready 只取直接 5100 的响应。原后端 auth/me、model availability 匿名均 401；注册了原登录、模型 availability 和三个 Goal 报告路由。只证明真实启动 / 未登录鉴权，尚未证明已登录模型 / 业务查询。

九个 P6 flags 只读确认全部 false，原管理员存在但没有可用测试密码 / 会话，未重置密码或伪造身份。已向所有者请求安全本地凭据 / 会话或可操作测试浏览器；本地入口为 `http://127.0.0.1:5173/login`。后续仍须经原 availability、自有 Session 绑定与当前 authorize_call；真实审核日期 / 活跃资料 / 批准 QueryCatalog 与模型 / Oracle 仍未验收，P6 不结案。API / Vite 为本轮启动的本地开发进程，配置未启用新路径；不提交、推送或打 tag。


## 所有者真实环境输入及当前复核

所有者明确四个 QueryCatalog 项目 `sales_order_detail`、`express_order_detail`、`express_by_sales_order`、`express_by_driver` 均为配置候选；两个 Oracle 数据源槽位虽完整、只读且 enabled，仍未完成业务审核与真实 SQL 验收。仅配置启用不能视为本轮正式批准，故不执行真实 SQL，不将这些候选记为 P6 实际订单来源通过。

其提供的 API未运行 / DB0052 / 无日期表快照与上节已完成操作有时间差；当前再次只读观察为：5100 `/health`、`/healthz`、`/readyz` 均200，DB `20260930_0054`，日期审核表存在且零记录，业务日期审核 / 两多目标开关仍false。日期无可信记录的实质限制仍成立，真实文档事实回答不获得准入。

所有者明确不提供密码、Cookie、API Key或访问令牌，服务恢复后仅提供 session_id。后续尊重此限制，不再请求安全凭据文件；session_id只能定位原会话，不能替代原 HttpOnly登录态、当前 actor / ACL / network revision 与发布策略。真实模型 / 查询必须由原认证浏览器或所有者执行原请求，再按原可读审计 / 验证投影提供证据；不从 ID 伪造身份 / ModelRuntimeScope，不重置管理员或新造测试授权。模型实际调用仍0，P6不结案。


### 未批准的 QueryCatalog 可审清单

子 agent 只读核对原 loader：`application.local.yaml` 未定义以下四项，实际经 `load_app_config` 继承 `application.example.yaml` 的 catalog。这解释了运行目录中候选存在，不能证明示例成为生产审批。现有 `QueryCatalogItemConfig` 没有 approved / reviewer / reviewed_at / release 字段；原业务审核规则为配置经所有者复核，没有独立 SQL 批准 API，不新增审批机制。

| 候选 | db_slot | 固定 SQL 参数 / 必填 slot | 配置角色 | 返回字段数 | 配置敏感字段 | max_rows |
| --- | --- | --- | --- | --- | --- | --- |
| sales_order_detail | sales_db | order_no | system/admin/sales/logistics | 17 | CELLPHONE、TOTALAMOUNT、REALTOTALPRICE | 1 |
| express_order_detail | express_db | express_no | system/admin/sales/logistics | 21 | CELLPHONE、FREIGHT | 1 |
| express_by_sales_order | express_db | order_no | system/admin/sales/logistics | 9 | 无声明 | 20 |
| express_by_driver | express_db | driver_name | system/admin/logistics | 13 | 无声明 | 50 |

共同：optional_slots 为空、row_filters 与 role_fields 均为空；原目录 lookup 默认 timeout 为 5000ms，数据库槽位 query_timeout 为60秒。这些仅是原配置投影，实际调用仍须原 Execution budget / ScopeGrant / 当前源、角色、行字段校验，不能将槽位超时当作放宽工具预算。

原 `GET /api/admin/query-catalog` 是只读概要；`GET /api/admin/policies` 提供管理员策略查看；`/api/admin/database-sources/{source_id}/grants` 管理 QUERY 权限。均不批准 SQL 语义或业务字段。完整原合同见 [配置](../../apps/api/config/application.example.yaml#L593)、`app/core/app_config.py` 与 `app/domain/db/catalog.py`。

业务所有者仍须逐项核固定 SQL / 参数关系、字段含义和枚举、日期与金额单位、角色 / 行 / 字段权限、敏感字段覆盖及行数上限；司机查询的姓名、车牌和地址未在原候选中声明敏感，这项分类也待审核，不自行修改合同或认为“无声明”代表已批准公开。当前四项全部保留 **未批准**；本轮没有查询 SQL、修改目录、改变 QUERY Grant 或读取客户值。
