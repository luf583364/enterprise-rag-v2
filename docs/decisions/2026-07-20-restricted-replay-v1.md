# Restricted Replay v1：授权投影、加密存储与强制读取审计

**Status:** Implemented, pending owner Gate QR-05
**Date:** 2026-07-20
**Owning boundary:** Query Routing observability / cross-cutting audit

## Context

普通 Trace 必须足够安全，不能为了排错保存可读 query、会话历史、SQL、凭据或客户
数据行；但试点阶段又需要把一次请求的真实理解与路由输入恢复出来。把原始全集先加密、
读取时再做权限过滤会扩大密文泄露半径，也无法证明写入时 actor 有权看到这些内容。

## Decision

1. 运行时只在 Query Routing 完成一次顶层记忆选择和 route 后、Execution 调用工具前
   创建快照。payload schema v3 在原 effective query、已选历史及 route/context/release
   引用和可选 `QueryEnvelope` 之外，增加独立可选的 `understanding_candidate`；客户数据行
   和任意 metadata 仍没有字段入口。
2. `ReplayProjector` 根据服务端可信 actor 的 `ReplayProjectionPolicy` 先过滤字段和历史
   上限。`query_envelope` 与 `understanding_candidate` 都是独立可见字段：拥有
   query/history 投影不自动获得 Envelope 的身份/版本或模型候选。`SqliteReplayStore` 只接受过滤后的
   `AuthorizedReplayPayload`。
3. SQLite 只落 AES-256-GCM 密文、随机 nonce 和有限索引元数据。除密文 hash 外的元数据
   作为 AAD 参与认证；修改 actor、workspace、trace、版本或保留期都会导致解密失败。
4. `REPLAY_ENCRYPTION_KEY` 必须是标准 Base64 编码的 32 字节随机值，只出现在根 `.env`
   或客户部署密钥服务；`.env.example` 和两个 YAML 镜像均不保存密钥。
5. 普通 Trace 只通过 typed `LineageProjection` 写 `replay:*` 引用、密文 hash、schema
   version、受限分类 reason 和保留天数，不复制明文载荷。
6. 不建立普通用户 Replay API。受信管理工具必须通过 `ReplayAccessService`，提交服务端
   capability projection（`restricted_replay.read`）和枚举 purpose。
7. 每次读取尝试都先形成持久审计：actor、purpose、snapshot ref、时间、outcome、
   reason code。未授权不触发解密；成功解密后若审计提交失败，载荷不得返回。

## Failure and rollback semantics

- 缺钥、错误钥、非法 key 长度、hash/tag/AAD 不一致和过期快照全部 fail closed。
- 读取审计不可用时 fail closed；不降级到无审计读取。
- `FF_V2_RESTRICTED_REPLAY=false` 停止构建运行时 capture service，所以不写新快照；
  原聊天、RAG、经营分析、SSE、日志和 QR-04 既有 Trace 阶段保持不变。
- 关闭开关不删除既有密文和审计。清理只按 `expires_at` 有界执行。

## Configuration and prerequisites

- `FF_V2_RESTRICTED_REPLAY`：typed 默认 `false`；本地验证 `.env=true`。
- `REPLAY_RETENTION_DAYS=7`：范围 1–365。
- `REPLAY_ENCRYPTION_KEY`：根 `.env`/部署密钥服务独有，不进入模板或日志。
- 必须使用 SQLite 应用状态库，并具备 QR-03 的可信 actor 身份绑定。QR-06 后 actor 和
  workspace 来源迁移到 `QueryEnvelope`，本 ADR 的存储与读取合同不变。

## Consequences

- 可从普通 Trace 找到受限快照引用，但拿到数据库文件仍不能读取明文。
- 不创造新的 auditor 业务角色。客户角色到 `restricted_replay.read` 的映射属于角色能力
  白名单，由 owner/客户注册表决定，避免把客户组织语义写死在基础设施中。
- v1 暂不保存 Execution 工具结果或客户数据行；后续若要扩展必须新增版本化字段、授权
  投影规则、数据分类、保留策略和独立 owner ADR。
