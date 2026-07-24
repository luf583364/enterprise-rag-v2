# EE-04 复审交接：现有 RAG / DB / Analytics 类型化适配

日期：2026-07-22
状态：实现与针对性 Gate 已完成；等待 owner / Claude 复核；未进入 EE-05/EE-06 后续工作。

## 本轮边界

本轮只复审计划中的 EE-04：

```text
DbResultDTO               -> business_records.v1
StructuredAnalysisResult  -> aggregate_metrics.v1
EvidencePack              -> document_excerpts.v1
Legacy / typed results    -> canonical Citation Projection
```

不切换权威回答链，不接客户生产库，不安装 LangGraph，不实现 EvidenceIngressPort，不读取第二次短期记忆。

## 复审发现与处理

### 1. DB 安全投影

- 每一行必须与治理后的列数量完全一致，禁止 `zip` 静默截断。
- 每条 `BusinessRecord.values` 必须精确覆盖全部治理列；额外列、缺列、空列有行均拒绝。
- 已返回列不能同时出现在 `missing_fields`。
- Decimal 以精确字符串跨 JSON/TypeScript，日期使用 ISO；任意 provider 对象拒绝，不调用 `str(object)` 泄漏内部表达。
- `query_meta`、SQL、presentation 和 provider 私有字段不会进入 typed payload。

### 2. Analytics 安全投影

- Adapter 只接受真实 `StructuredAnalysisResult`，不再对任意 `Any/getattr` 静默生成空结果。
- 只复制现成 KPI、来源查询引用和行数；不读取 tables/charts/narrative 计算指标。
- `metric_id` 必须存在于 Metric Registry；固定单位冲突直接拒绝，缺省固定单位由注册表补齐。
- KPI 的 `missing_reason` / `previous_missing_reason` 原样保留，避免把“无数据”解释成零。
- 有数据行但没有 `aggregate_metrics.v1` 可表达 KPI 时明确失败；零行零 KPI 映射为空结果。当前不会把分析表格强行伪装成聚合指标。

### 3. RAG 安全投影

- `EvidencePack` 只消费一次，不重检索。
- 每条返回项的 `kb_id` 必须与请求级授权 KB 一致，跨 KB 结果在 Adapter 处再次 fail closed。
- `document_excerpts.v1` 保留 `source_type`、file/page/sheet/table/row/source span 和最终排序分数。
- Query、检测公司、原始 retrieval metadata 等不会进入 typed payload。

### 4. Citation 单一来源

- `domain/evidence/citation_mapper.py` 现在统一处理 Legacy RAG、typed document excerpts 和 governed business records。
- `chat_service` 原有 `_db_citations_from_result/_row_preview` 第二套字段映射已移除。
- DB Citation 仍保持 `db:{query_type}:{index}`、`row:{index}` 和 240 字符预览；文档 Citation 保持 `c1...`、160 字符预览和原 SSE 字段。
- Wire `CitationItem`、shared types、前端事件和 SSE 顺序没有变化，因此无需改冻结事件合同。

### 5. 记忆兼容

- EE-04 Adapter 没有 session/history/memory 参数，也不导入记忆服务。
- 既有 `test_chat_memory_compatibility.py` 继续验证顶层 `select_working_memory` 每请求只调用一次，RAG/Execution/Evidence 不创建第二套读取。

## 数据控制结论

- 普通 typed payload 只携带经过既有策略的安全 Projection；不新增 SQL、连接信息、raw metadata 或隐藏字段。
- 返回 KB、注册指标、固定单位、行列形状任一不一致均失败闭合。
- Citation 只从治理后的 typed payload或 `EvidenceItem` 白名单字段产生。
- 本轮未新增可绕过 RBAC/ScopeGrant/行列策略/来源绑定的开关。

## 配置与回滚

- 新增 `.env` 开关：无。
- 原因：EE-04 是现有结果到已批准 v1 合同的兼容投影与数据控制加固，不是可绕过控制面的新能力；旧权威回答链尚未切换。
- 当前 `.env`：无需修改。
- 生效要求：重启 API 进程以加载代码。
- 回滚：回退本批 Adapter/Citation 代码即可；数据库、索引、会话、日志和 SSE schema 均未迁移。

## 已知边界（不是静默成功）

1. `aggregate_metrics.v1` 只表达 KPI。趋势/排名/分布中的表格明细不会被二次推算为指标；有行但完全没有 KPI 的结果会明确失败。若未来 Evidence 必须消费维度/期间观测，需要 owner 批准新的业务合同版本，不能在 Adapter 内猜。
2. 当前 RAG connector 仍不支持真正的 document/attachment 级过滤；该场景延续 EE-03 的 `DOCUMENT_FILTER_NOT_ENFORCED` 访问前拒绝。
3. EE-04 只完成 Execution 输出侧 Adapter；Evidence 唯一入口、Normalizer、Coverage 和 Sufficiency 属于后续已批准批次，当前未提前实现。

## 验证记录

实际结果：

- EE-04 focused（payload / Citation / agent tools / memory / retrieval / executor / envelope）：`47 passed`。
- Citation 兼容（auth、chat API、chat service）：`48 passed`。
- EE-01～EE-05 合同、授权、Adapter、Citation、调度联合回归：`101 passed`。
- EE-01 冻结 catalogue 与真实行为守卫：`38 passed`。
- Ruff（本批涉及 Python 文件）：`All checks passed`。
- 后端全量收集：`1160` 条；结果为 `1141 passed, 8 skipped, 11 failed`。
- 11 条失败与 EE-03 记录的既有集合完全相同：10 条依赖缺失的 `apps/api/data/lf_ceshi_analytics.db`，1 条为未触及的 `test_reports_api.py::test_background_job_pending_to_succeeded_and_history` 后台任务状态失败；没有新增 EE-04 失败。
- 当前目录仍因既有权限不能写 `.pytest_cache`，pytest 产生 warning，不影响用例执行。

常用复核命令：

```powershell
.\apps\api\.venv\Scripts\python.exe -m pytest apps/api/app/tests/test_agent_tool_payload_contracts_v1.py apps/api/app/tests/test_citation_single_source_v1.py apps/api/app/tests/test_agent_tools.py apps/api/app/tests/test_chat_memory_compatibility.py apps/api/app/tests/test_retrieval_answer.py apps/api/app/tests/test_plan_executor.py apps/api/app/tests/test_tool_result_envelope_contract_v1.py -q
.\apps\api\.venv\Scripts\python.exe .\scripts\quality\run_execution_evidence_baseline.py
.\apps\api\.venv\Scripts\python.exe -m pytest apps/api/app/tests -q --tb=no
```
