# EE-13 单次执行被动 Shadow 复核交接

## 交付结论

EE-13 已把当前 Legacy 能力结果接到 Execution → Evidence 的非权威观察链。它复用同一次已授权执行产生的同一个结果对象，不再次查询数据库/向量库，不再次读取短期记忆，也不改变旧答案、Citation、SSE 或 Query Log。EE-14 尚未开始，正式 Owner Gate、客户库试点和权威切换均未授权。

## 真实运行链

```text
QueryEnvelope + ContextPacket + validated RoutePlan + ScopeGrant
                        ↓
Legacy RAG / DB / Analytics（原调用，只执行一次）
                        ↓ 同一个结果对象
             request-local passive observer
                        ↓
              SingleInvocationBridge
               ├─ LegacySafeProjection
               └─ typed payload Adapter
                        ↓
EvidenceIngress → Admission → Bundle → Sufficiency
                        ↓
安全 Trace Graph + EE-11 Comparison Store
                        ↓
EE-12 前端能力对比工作台
```

Shadow 运行在现有回答与日志完成之后，不生成第二套回答，也不改变事件顺序。Comparison 只保存 ref/hash/count/status/reason/耗时与安全语义 ID；原始 rows、SQL、文档全文、凭据和普通日志中禁止出现的授权资源均不落普通 Store。

## 新增边界

- `SingleInvocationBridge`：受控测试中保证 source callable 恰好调用一次；被动模式根本不接收 source callable，只消费已有对象。
- `LegacyCapabilityProjector`：把 `DbResultDTO`、`EvidencePack`、`StructuredAnalysisResult` 翻译成 EE-04 typed payload 和可比较的安全指纹。
- `ExecutionEvidenceShadow`：重验 QueryEnvelope/RoutePlan/ScopeGrant lineage、能力/来源/KB/DB 槽位白名单，然后调用真实 Evidence 组件并写 Comparison。
- `chat_service` / `business_service`：只暴露请求内结果观察点；观察器关闭时不传新参数，兼容旧 Fake、旧服务和旧调用方。
- `container`：开关关闭不构造 Shadow；开启但依赖、档案或白名单不安全时启动失败。

## 数据控制

1. 只接受 `route_plan.disposition=proceed` 且与 RoutePlan 中 grant ref 完全一致、actor/request/trace 一致、执行完成时未过期的 ScopeGrant。
2. capability/source/KB 必须同时位于 Grant 与本地显式注册表范围内；未命中即跳过，不做降级猜测。
3. 运行档案只允许 `smoke` 或 `validation_snapshot`。
4. `business_lookup` 还必须命中 `EXECUTION_EVIDENCE_SHADOW_SAFE_DB_SLOTS`。当前值为空，本机 Oracle `sales_db/express_db` 均不会进入 Adapter/Comparison。
5. RAG 在检索前一次性解析实际 collection 与 active index ID，并把该 ID 随同一个请求内 `EvidencePack` 传播到 `SourceProvenance.index_version`。没有 active version 的 Legacy KB 仍使用 `kb_default` 交付旧答案，但 Governed Evidence 保持无版本并被 Admission 拒收；禁止用 `legacy`、`kb_default`、release ID 或当前时间伪造版本。DB 当前没有可靠 data-as-of 时仍保持 unknown/limitation。
6. Shadow、Evidence、Trace、Comparison 任一步失败均吞吐为观察失败，不回退到第二次查询，也不影响 Legacy 返回。

## 配置与回滚

根 `.env` 当前本地验证值：

```env
FF_V2_EXECUTION_EVIDENCE_SHADOW=true
EXECUTION_EVIDENCE_SHADOW_CAPABILITIES=business_lookup,knowledge_search,descriptive_analytics
EXECUTION_EVIDENCE_SHADOW_SAFE_DB_SLOTS=
```

依赖同时包括：`FF_V2_QUERY_ENVELOPE_V1`、`FF_V2_ROUTE_PLAN_V1`、`FF_V2_AUTHORIZED_SCOPE_GRANT`、`FF_V2_EXECUTION_EVIDENCE_COMPARISON`、`FF_V2_OBSERVABILITY`、`FF_V2_TRACE_LINEAGE`、SQLite 持久化和非生产数据档案。`.env.example` 与 example YAML 默认关闭且 DB 白名单为空；local YAML 只作审计镜像。

回滚：把 `FF_V2_EXECUTION_EVIDENCE_SHADOW=false`，重启 API。关闭后容器不构造 Shadow，聊天不注入结果观察器，旧 RAG/DB/Analytics/记忆/Citation/SSE/日志路径不变。不要通过关闭 RBAC、ScopeGrant、只读 DB 或 Evidence 校验来“回滚”。

## Claude / Owner 重点复核

1. `SingleInvocationBridge` 是否可能让 Shadow 触发第二次 source callable。
2. Chat 的观察点是否都位于原能力结果产生后，且 Shadow 故障不能改变 Done/Citation/Query Log。
3. RoutePlan 中 grant ref 与完整 Grant 是否逐字段/hash 一致，是否存在跨 actor/source/KB 漏放。
4. 普通 Comparison SQLite 和 Trace 是否只含安全投影，是否能搜索到测试中的敏感全文。
5. 当前 Oracle DB 槽位为空白名单时是否确实不产生 DB Comparison。
6. EE-12 页面是否只显示真实 EE-11 Store 数据，空数据时是否仍为真实空态。
7. 关闭 Shadow 并重启后，旧聊天、短期记忆、RAG 引用和日志是否完全一致。
8. active index ID 是否与同一次检索实际使用的 collection 一起解析；Legacy KB 是否仍严格拒收而未伪造版本。

## 本批测试

- 新增：单次调用、被动真实 Evidence/Graph/Comparison、Grant lineage、未批准 DB 槽位、Shadow 故障隔离、配置同步与非生产启动约束。
- 回归：`test_chat_memory_compatibility.py`、`test_chat_api.py`，覆盖单次记忆读取、旧 SSE/Citation 和 HTTP Chat。
- EE-13 不执行 EE-14 pilot gate，不宣称 Owner Gate 已通过。
