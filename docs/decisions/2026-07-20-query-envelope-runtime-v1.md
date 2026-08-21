# QueryEnvelope v1 runtime 接入决策

**Status:** Implemented, pending owner Gate QR-06
**Date:** 2026-07-20
**Owning layer:** Query Routing ingress
**Extension point:** `ChatIngressRequest -> QueryEnvelope`

## Context

现有 `ChatRequest` 同时承载用户输入和旧链兼容字段，不能作为客户试点时的可信边界。
但直接替换现有 Router/RAG 会扩大变更面，可能破坏已验证的引用、日志和 SSE。因此 QR-06
只建立服务端可信入口，并用显式适配器接回现有执行链。

## Decision

1. 外部输入先收敛为版本化、冻结、`extra=forbid` 的 `ChatIngressRequest`。actor、role、
   trace、runtime version、source binding、SQL 和物理连接信息没有外部字段入口。
2. `QueryEnvelopeService` 只依赖认证 principal、actor-owned session revision protocol、
   `RuntimeSnapshot` 和服务端 ID，不直接读取数据库或具体 session 实现。
3. `RuntimeSnapshotProvider` 从 active verified release、应用配置安全投影、能力注册表、
   标准业务模型版本、data profile 与 source/entity binding 冻结六类版本。任何强制来源
   缺失均 fail closed。
4. `requested_resources` 始终是未授权请求意图。QR-06 不创建 ScopeGrant，不调用客户
   数据源，不允许模型或客户端扩大访问范围。
5. `LegacyChatIngressAdapter` 是唯一兼容接缝。它只映射旧链可表达字段；不能无损表达的
   资源请求明确失败。关闭开关时不调用 builder、provider 或 adapter。
6. 一个请求沿用同一 `request_id == trace_id` 和服务端 root span。普通 Trace 只保存
   Envelope hash/ref；完整 Envelope 仅在受限 Replay 的独立 `query_envelope` 投影授权后
   加密保存。

## Interface and dependencies

- Stable capability ID: `query_envelope_v1`
- Input/output: `chat-ingress.v1 -> query-envelope.v1`
- Required controls: authentication、SQLite actor-owned session、active verified release、
  capability/source registries、Trace 数据安全；启用 Replay 时还要求独立密钥和读取审计。
- Data access: 本模块不访问客户数据库、向量库或工具；session 只通过 owned revision
  protocol 读取，runtime provider 只读服务端配置与注册表安全投影。

## Failure and rollback

- 身份缺失返回 401；session 不存在或不归属 actor 返回无存在性泄露的 404；runtime
  snapshot 缺失返回 503；旧链无法表达资源意图返回 422。
- 不生成伪 release、不自动认领旧 session、不静默忽略附件/文档/多 KB，也不降级到
  匿名默认角色。
- `FF_V2_QUERY_ENVELOPE_V1=false` 并重启 API 后恢复原 `ChatRequest` 主路径；RAG、引用、
  日志和 SSE 合同保持不变。关闭开关不删除既有受限密文或审计记录。

## Non-goals

本决策不实现 Goal Registry、ScopeGrant、RoutePlan、Execution DAG、Evidence Bundle 或
最终 Analysis；这些能力继续按后续 QR 批次接入同一运行时主链。当前层级权威以
`2026-07-26-five-layer-runtime-delivery-boundary-v1.md` 为准：
`Query Routing -> Execution -> Evidence -> Analysis -> Delivery`。
