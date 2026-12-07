# D01：首次知识库发布与现有库 readiness 交接

日期 2026-10-27。源码修复/本地回归已完成；根代理负责独立副本加载、真实合成资料首次发布及员工问答。共享服务未重启、根配置未改、无 Git 操作、没有绕过发布门禁。

## 确认根因

旧 run02 `evidence/kb-publish.json`：首次库 head=null/row=0、提供人工确认画像后，正式 `/publish` 返回 503 `KNOWLEDGE_BASE_OPERATION_UNAVAILABLE`。`kb-publish-diagnosis.json` 证明模型 snapshot 可解析；`diagnostic-state-readonly.json` 有对应 profile draft/version，而没有对应 profile index。原报告谨慎标 D01 高可信待定位，本轮补齐了可证调用因果。

`publish_pending_content` 首次分支先发布已确认 ProfileVersion，再 `build_profile_index`；正式 `FrozenSnapshotProfileIndexBuilderFactory.create` 却要求 active_release_id 非空，并要求 active Release 的 profile 等于新 member，因此首发必在任何 Embedding 调用之前抛 `source_version_changed`；operations service 将其包装成同款 503。原有工作流测试用替身 build_profile_index，漏测正式 factory 接缝。

新增测试让真实 publish service → 正式 factory → 真实 profile builder 贯通（外部模型/存储为合成替身）。修复前实际复现上述异常链：[失败证据](kb-first-publish-red.txt)；修复后通过，且不需要预先创建或伪造 active release。

## 最小修复

- `domain/knowledge_base/releases.py`：内部 `ProfileIndexFirstReleaseSource`，固定 kb/profile/hash、候选 content/manifest hash、expected row version；不是新增 HTTP 可控字段。
- `knowledge_base_operations_service.py`：只在已核对的首次发布分支传入该来源绑定，沿既有 builder factory 协议到达正式执行。
- `knowledge_base_profile_model_scope.py`：仅明确首发绑定可在 head=null 构建；对其它调用继续要求现有 active Release。构造时校验唯一 member/候选版本；实际 Embedding 前及持久化前仍重验空 head/row、画像 hash、ready content、live document/revision/hash、账号/会话、目标版本、逐原件 Embedding 许可。KB 紧急禁用拒绝。
- 已有文档索引构建、Artifact inspection、Release validation、乐观锁 activate、DB schema、公开 API/SSE 未改变。

复用 `FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE`、`FF_V2_MODEL_ACCESS_V1`、`FF_V2_NETWORK_MODES_V1`，当前根 .env 均 true，未修改。本次是修复既有已批准首发合同，无新增独立能力/开关。API 重启后加载；回退这三个模块的候选绑定修复恢复旧行为。

## 测试及真实只读证据

7 个相关文件 **127 项通过**，JUnit：[kb-first-publish-tests.xml](kb-first-publish-tests.xml)。范围：新增 profile_model_scope 14 项、publish_workflow、profile_index_builder、release_workflow、release_contract、release_api、release_validator。覆盖首次成功、显式绑定缺失拒绝、已发布库兼容、profile/content/head/member 漂移、持久化前撤权/会话/权限/文档停用/版本变化。此为本地替身回归，不是外部模型首次发布验收。唯一现有警告是 Starlette TestClient 的 httpx 弃用提示。

5109 独立实例正式 API 只读结果：[readiness](evidence/kb-runtime-readiness.json)、[active release validation](evidence/kb-runtime-validation.json)。pdf、知识库、PP、xlsx、policy-v2 均 up_to_date 且当前 active release `/validate` 为 200 valid；该验证读取实际 Document/TableFact/Profile artifact、hash、向量覆盖和 snapshot 绑定，超出仅查数据库 ready 状态。xls和xlsx、procurement-v2 无 active release，profile_required；不据此判 Bug，也未擅自发布它们。首次 `/validate` 没有 JSON 请求头被 origin_required 拒绝，证据保留；补 JSON body 后正常通过，属于测试调用格式问题。

这些只读结果不证明员工可检索或能按题意回答。继续由根代理用真实员工账号和原问题检查 scope、检索内容、模型输出及引用；不要把管理员 Release 校验当作员工问答通过。

## 根代理真实首发流程

1. 独立实例加载上述三个模块，创建本轮独立合成 KB，通过正式导入流程提交一份有明确可核对事实的原文（可用本轮 `tests/ca27/fixtures` 中合成制度）。不要重新使用旧 run02 request 中的文档/revision/hash。
2. 调用 `GET /api/admin/knowledge-base-operations/kb/{kb_id}/publish-readiness`；必须记录 head=null、row、candidate content ID/hash 和 profile_required。
3. 用当前已发布 Embedding snapshot、原文精确 document/revision/hash 获得该目标的 embedding 许可。执行账号需 **knowledge.release.manage 与 network.external_model.use 两项**；纯 admin 默认角色不包含后者，测试也实证会被现有守卫拒绝，这与本次循环修复无关。保持当前授权合同，不把禁用控制面当验收准备。
4. `POST /api/admin/knowledge-base-operations/kb/{kb_id}/publish` 的 JSON 合同不变：上步 expected_* 字段、model_access_snapshot_id、network_mode、reason、first_release_profile（name/description/routing_terms/business_domains/entity_types/human_confirmed=true），按现有审阅配置补精确文档 business_dates/document_topics。root 构造内部来源绑定，客户端不可传入它。
5. 核对 profile index、document/table indexes、release 状态和 activate event；再次 GET readiness 与 POST 当前 release `/validate`（JSON body `{}` 以符合 CSRF 同源契约），最后真实员工精确事实与无答案问题查询。HTTP 200、文件建成或 ProfileIndex ready 任一单项均不能替代整体验收。

未收尾：真实首次发布/外部 Embedding、独立实例加载新补丁、员工检索与正常问答；原 run02 503 内部日志未恢复，但本轮正式函数链已复现同一必然前置冲突。没有向现有生产库发布，也没有改旧冻结报告。
