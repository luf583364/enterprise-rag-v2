# 普通聊天记录查询来源绑定修复验证

最终状态：主任务真实 ordinary SSE 请求 `0ca049a6-b211-435f-9101-d73487618e84` 已成功交付 T03 的 19 行 / 7 列 / 19 引用；独立比对原文件 133 个单元格无差异，19/19 行引用覆盖通过。本分支局部回归累计 518 个去重节点 / 27 文件。下文按阶段保留曾出现的故障和授权缺口，不代表最终状态仍失败。

依据已接受 ADR：`docs/decisions/2026-09-10-automatic-record-source-binding-repair.md`。仅本次受影响模块做局部回归；未运行全量测试，本文测试未调用真实 LLM 或业务 SQL。

## 改动与边界

- Container 复用同一个当前 QueryCatalog，向初次授权提供不可变的已注册查询类型集合。已注册类型保留 DB；未注册确定类型仅在 auto/all_authorized、纯 `business.order.lookup`、原角色已有双能力与授权 KB 的情况下签发文件来源 grant。
- `ContextPacket.effective_query` 的既有确定性槽位解析是查询类型依据。模型不决定 Catalog 支持与授权范围。
- `has_structured_file_lookup_binding` 成为 Execution resolver、授权资源选择、chat 入口和实时安全检查的共同判定。保持业务 Goal，进入已有 `document`/Document RAG Primary 能力；不改为 knowledge Goal，不改 SSE。
- 初始 grant 的授权集合/hash 不在执行中重写。已发布候选、快照、版本、实时身份、双能力、KB/document、行/字段权限与停用状态继续使用原控制面；没有候选、快照异常和撤权均不得换源。
- 真实普通聊天请求 `c9d8e666-341d-4aef-bc9d-f0b43bd9881c` 已验证前半段进入 `document`，随后发现原实时 guard 只接受 knowledge Goal，误报 `KNOWLEDGE_BASE_ACCESS_REVOKED`。已修正这一个接线假设，增加三个安全阶段的撤权回归。完整真实 SSE 的最终数据与引用验收由主任务报告记录，本文不将 fake 验证当作真实结果。

## 配置

`FF_V2_AUTOMATIC_RECORD_SOURCE_BINDING_V1`：FeatureFlags 默认 false，根 `.env` 与 local YAML 为 true，`.env.example` 与 example YAML 为 false。四份配置均有紧邻中文依赖、权限边界与关闭说明。开启依赖授权资源选择、已发布版本固定、现有 Document RAG Primary，以及它们原有 QueryEnvelope/RoutePlan/ScopeGrant 等依赖；启动时明确校验。

修改根 `.env` 后需要重启 API；关闭该开关并重启恢复本次修复前的 DB/显式文件分流，不删除索引或改动角色权限。配置来源仍以根 `.env` 为准，YAML 仅作审计镜像。

## 局部回归

使用 `apps/api/.venv/Scripts/python.exe -X utf8 -m pytest ... -p no:cacheprovider --tb=short`。

第一组 18 个文件，335 passed（其中当时新增来源绑定测试为 16 项）：

```text
test_automatic_record_source_binding.py
test_container_wiring.py
test_authorized_resource_routing_config.py
test_goal_routing_config.py
test_query_envelope_config.py
test_goal_execution_resolution_config.py
test_authorized_scope_grant.py
test_goal_routing_service.py
test_goal_execution_resolver.py
test_legacy_execution_intent_adapter.py
test_authorized_resource_routing_service.py
test_authorized_resource_catalog.py
test_knowledge_base_snapshot_pinning.py
test_query_envelope_service.py
test_resource_authorization_runtime_cutover.py
test_document_rag_primary_chat.py
test_document_rag_primary_runtime.py
test_route_plan_cutover.py
```

实时 guard 修复后第二组 143 passed（包含已扩充到 43 项的来源绑定文件，与第一组重复）：

```text
test_automatic_record_source_binding.py
test_knowledge_base_realtime_security.py
test_knowledge_scope_access_grants.py
```

最后增加当前真实 reader 的双能力投影与无发布候选的终止断言，`test_automatic_record_source_binding.py` 为 **47 passed**。新增测试覆盖 T03、另一牌号和订单号、同一上下文改写、Catalog 已注册/关闭回滚、原双能力、授权候选、明确 scope、snapshot 版本与失败，以及 backend_read / evidence_ingress / delivery 各阶段的撤权和资源停用。以上组别存在重跑，不应直接相加。

原安全测试的 3 条 SQLAlchemy/sqlite3 datetime adapter deprecation warnings 不影响通过，未因本次修复更改持久化配置。

去重清单为第一组 18 文件加第二组两个安全文件，共 20 文件。最终 `--collect-only` 确認为 **466 个唯一测试节点**；计数公式为第一组 335 减去旧 16，再加最终 47 与两个安全文件 100。所有节点均在上述局部运行中通过，不等于执行了全仓库回归。变更的 11 个 Python 文件 Ruff check / format check 通过。

## 真实验收边界

主任务与独立审查核对正式 V2 授权后确认：当时 admin 的查询范围仅包含 `policy-v2`；目标采购资料库 `xlsx` 的既有 QUERY grant 授予销售部，而 admin 没有对应成员关系或直接 grant。选择器排除 `xlsx` 符合实际权限，不能通过此路由修复放开访问。主任务正在准备可审阅的有限授权提案，须由 Owner 决定。当前不声称 admin 原问题的 19 行 / 7 列 / 引用 / 历史恢复已通过真实验收。

独立子 agent 对初次来源绑定补丁及随后实时 guard 双能力补丁均完成只读审查，未发现阻断性代码问题；真实权限缺口作为独立控制面事项记录。

## 后续 Evidence 合同补全

Owner 随后批准 admin 对 `xlsx` 的有限期 QUERY 授权，主任务通过原授权 API 执行。请求 `5bc2cd17-951d-41a3-9f41-7306e0e58b8f` 已选中正确资料库、实时 guard 通过、检索/context 均为 19 条，但出现 `ANALYSIS_PRIMARY_EVIDENCE_UNAVAILABLE`。定位到正式 Goal 仍声明 `business_record`，而该文件路径实际产生 `knowledge_search` / `governed_document`；Evidence adapter 因没有匹配需求返回 None，没有工具/Evidence trace。

按已批准 ADR 补全 Goal Registry revision `2026-09-10.1`：原数据库来源仍需 `business_record`，原文件 grant 需 `governed_document`，在首次正式 RoutePlan 生成前确定；validator 强制来源与需求一致。没有在 Evidence 阶段重写种类/ID，没有修改既发 grant/hash，也没有新增层间 DTO 字段。

新增 `test_automatic_record_document_delivery.py` 的完整合成回归从普通聊天 ingress、正式文件 grant/RoutePlan，走真实 ExecutionEvidence / Evidence admission / sufficiency / Analysis / claim verification / Delivery / 实时 guard / 私有 Citation catalog，再经真实 `_run_doc_answer` 产出 SSE。断言 **19 行、7 列、19 个 Citation、每个单元格引用可解析、引用持久化先于 answer_delta/citations**；撤权及成员证据漂移不能交付。另覆盖 proceed/clarify/reject 的源-kind 正确绑定、错误替换与缺失 grant 拒绝。后端检索数据与状态端口使用合成 fakes，未将此结果混称真实数据验收。

本次新修复的扩展局部运行 406 passed（3 条已知 datetime adapter warnings），涵盖以下 15 文件，和前面 466 个节点有重叠：

```text
test_automatic_record_document_delivery.py
test_automatic_record_source_binding.py
test_goal_registry.py
test_route_plan_validator.py
test_goal_routing_service.py
test_goal_execution_resolver.py
test_legacy_execution_intent_adapter.py
test_route_plan_cutover.py
test_document_rag_primary_chat.py
test_document_rag_primary_runtime.py
test_authorized_scope_grant.py
test_knowledge_base_realtime_security.py
test_knowledge_scope_access_grants.py
test_authorized_resource_routing_service.py
test_knowledge_base_snapshot_pinning.py
```

完整真实数据 SSE 继续由主任务验收并记录；本节未提前声明真实 T03 最终成功。

## 最终局部清单与真实交付确认

本次完整 Evidence 修复后，原生附件的 4 个受影响测试文件另外通过 13 项：`test_attachment_primary_dispatcher.py` 2 项、`test_attachment_full_text_primary_runtime.py` 4 项、`test_attachment_targeted_primary_runtime.py` 4 项，以及根 `tests/evaluation/test_attachment_targeted_retrieval_v1.py` 3 项。附件仍走原生 Goal/`temporary_attachment`，没有被文件记录 profile 替代。GoalRegistry 增加 4 条不允许的 source profile 配置拒绝测试后，该文件共 13 项通过。

最终当前测试 collection 去重为 **518 个节点 / 27 文件**。前述第一/第二组/扩展组有重跑，以下为单一计数清单（除最后一行外，路径均在 `apps/api/app/tests/`）：

| 文件 | 用例数 |
| --- | ---: |
| test_automatic_record_source_binding.py | 47 |
| test_container_wiring.py | 62 |
| test_authorized_resource_routing_config.py | 4 |
| test_goal_routing_config.py | 3 |
| test_query_envelope_config.py | 3 |
| test_goal_execution_resolution_config.py | 4 |
| test_authorized_scope_grant.py | 23 |
| test_goal_routing_service.py | 86 |
| test_goal_execution_resolver.py | 12 |
| test_legacy_execution_intent_adapter.py | 34 |
| test_authorized_resource_routing_service.py | 27 |
| test_authorized_resource_catalog.py | 6 |
| test_knowledge_base_snapshot_pinning.py | 7 |
| test_query_envelope_service.py | 7 |
| test_resource_authorization_runtime_cutover.py | 6 |
| test_document_rag_primary_chat.py | 10 |
| test_document_rag_primary_runtime.py | 4 |
| test_route_plan_cutover.py | 21 |
| test_knowledge_base_realtime_security.py | 71 |
| test_knowledge_scope_access_grants.py | 29 |
| test_automatic_record_document_delivery.py | 9 |
| test_goal_registry.py | 13 |
| test_route_plan_validator.py | 17 |
| test_attachment_primary_dispatcher.py | 2 |
| test_attachment_full_text_primary_runtime.py | 4 |
| test_attachment_targeted_primary_runtime.py | 4 |
| tests/evaluation/test_attachment_targeted_retrieval_v1.py | 3 |

主任务随后确认真实请求 `0ca049a6-b211-435f-9101-d73487618e84`：`doc → xlsx → 19 items → AnswerView ready`，输出 data_table + limitations + citations。独立原 XLSX 比对 133 格零差异，逐行 source_span 覆盖 19/19。真实 Vue 渲染在 1440 与 390 宽度均与这 133 格一致，无页面溢出；手机可以横向滑动至末列。真实模型、授权 API 与页面操作均由主任务执行，本分支没有通过测试 fake 冒充该结果。最终事件、校验与截图以[正式修复验收报告](2026-09-10-record-query-runtime-repair.md)为准。
