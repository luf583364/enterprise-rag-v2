# ADR：DA-5X2 Durable Delivery Effects（提案）

## 状态

**Proposed — 等待 Owner 明确接受。** 接受和实现前，`persist_delivery -> emit_delivery -> completed` 仍不得接入真实流量、SSE 或报表下载。

本 ADR 是 [Governed Delivery Effects V3](./2026-08-21-governed-delivery-effects-v3.md) 的持久化实施决策；不替代五层主链、ReportSnapshot/AnswerView/Evidence 的既有合同，也不批准第二条执行或交付管线。

## 背景与约束

已发布的 `persisted-delivery-receipt.v1` 与 `delivery-emission.v1` 已封闭 request、ScopeGrant、RuntimeLineage、ReportSnapshot、AnswerView、idempotency 与 closure hash，但当前 V3 Artifact Resolver 仅为请求内存实现。它不能在进程重启后恢复，也不具备受限读取、加密、事务 outbox、保留期或审计能力。

当前 `ReportService`、`SqliteReportStore` 和同一 `SessionFactory` 已承载 V1 报表快照；其行形状不能承载 `ReportSnapshotV2` 的版本化引用闭包。现有受限 Replay 已证明本仓库可使用 AES-256-GCM、AAD、密文 hash、显式过期和删除流程，但其 7 天 Replay 保留期不适合作为交付快照的权威策略。服务端 Citation Catalog 已强制至少保留 360 天。

当前工作树中的 `20260821_0029_user_account_lifecycle.py`、`tables.py` 和 `db.py` 尚有其他批次的未落定改动。本 ADR 不授权修改它们；后续新增迁移必须是 additive `0030`，且只可在 `0029` 落定并合入后以 `down_revision=20260821_0029` 创建。

本 ADR 的目标是让同一 Delivery 层能够在不重查源数据、不重算 Analysis、不重建 citation 的前提下，安全完成已封存效果、在故障后恢复，并把前端事件交付变成可审计的投影。

## 决策提案

### 1. 只扩展既有交付边界

不新增 `DeliveryService`、平行 Report Store、第二个状态机或第二条事件管线。实现仅增量扩展：

- 同一个 `ReportService` 取得 V2 冻结与受限读取入口；
- 同一个 `SqliteReportStore` 新增 V2 artifact、效果、checkpoint、outbox 与审计方法；
- 同一个 `SessionFactory` 提供单数据库事务；
- 既有 `CurrentFiveLayerRuntime`、State reducer、Artifact Resolver codec registry 和 Delivery nodes 继续是唯一主链。

新增表只存加密 canonical payload 或最小索引，**不**把业务数字、AnswerView blocks、Evidence、Citation 或报表文本复制到新的公共 DTO。已发布 `persisted-delivery-receipt.v1` / `delivery-emission.v1` 仍是唯一效果合同；持久化行不是新的业务分析合同。

```text
Verified Analysis -> DeliveryPlan / AnswerView / ReportSnapshotV2
                         |                 |
                         | exact refs      | encrypted artifact store
                         v                 v
               ReportService / SqliteReportStore (one SessionFactory)
                         |                         |
               persisted receipt              emission + transactional outbox
                         |                         |
                 State checkpoint <--- rehydration / reconciliation
                         |
                    SSE projection (current authorization)
```

### 2. 加密数据、索引与完整性

`0030` 的增量表设计必须至少支持以下逻辑资源（物理命名可随项目约定，但不能混入 V1 行）：

| 资源 | 最小内容与约束 |
| --- | --- |
| sealed V3 artifacts | schema/id/revision/hash、request/scope/runtime 绑定索引、AES-256-GCM 密文、96-bit nonce、key version、AAD hash、created/retain 时间；存放 ReportSnapshotV2、AnswerViewV2 和恢复所需的已封存 artifact。 |
| delivery effects | stage、receipt/emission ref、closure hash、`idempotency_key_hash`、effect 时间和状态；同一受控 scope/stage/key hash 只能绑定一个 closure。 |
| delivery outbox | 只含 exact emission/ref 或加密的既有事件 payload、投递状态、尝试/错误/lease 审计字段；不得生成第二份 AnswerView 或 citation 映射。 |
| V3 checkpoints | immutable State V3 canonical 密文、revision/parent/hash、agent run/request/scope/runtime 索引；只保存 refs 和控制数据。 |
| effect audit | 创建、重试、冲突、读取、授权拒绝、发送接受、删除和恢复的 actor/request/trace/时间/结果码；不记录明文 payload。 |

每个敏感 payload 使用独立随机 nonce 的 AES-256-GCM 加密。AAD 至少绑定表/record kind、schema version、artifact/effect ID、revision、request ID、ScopeGrant ref、RuntimeLineage ref、key version 和 retain-until；密文 hash 覆盖 nonce 加密文。认证失败、未知 key version、AAD/hash 不匹配、JSON/contract 校验失败一律 fail closed，绝不返回部分内容或尝试 V1 投影。

idempotency key 不以明文持久化。推荐以 secret-versioned `HMAC-SHA-256(scope + stage + supplied_key)` 保存 `idempotency_key_hash`；数据库唯一约束至少覆盖 `(workspace/tenant scope, request_id, stage, idempotency_key_hash)`。同 hash 同 closure 返回原封存效果；同 hash 不同 closure 报 `IDEMPOTENCY_CONFLICT`；不得覆盖、重新执行或降级为 legacy 路径。

### 3. 原子效果与 outbox

`persist_delivery` 在一个事务内写入已验证的 ReportSnapshotV2 artifact、idempotency binding 和 PersistedDeliveryReceipt；事务失败则三者均不存在。`emit_delivery` 在一个事务内写入 DeliveryEmission、idempotency binding 和待投递 outbox record。outbox dispatcher 仅投递已有 emission identity，重复投递由同一 key/closure 去重；它不能重新生成 AnswerView、报告、事实或 citations。

效果先于 State patch：commit 后节点才提交 artifact-first State patch。若进程在两者之间中断，reconciler 以封存效果、同一 parent revision、请求/ScopeGrant/RuntimeLineage/closure closure 为依据，重放**同一** reducer patch；不得重新执行 Analysis 或 Oracle。相反，未找到完整效果事务时只能停留在原 checkpoint 并按同一 idempotency 重试。

### 4. 授权过期后的推荐默认

**推荐 Owner 接受以下默认：** 如果 command 在 ScopeGrant 有效期间已被服务端接受、所有上游 refs/closure 已精确验证并被封存，后台 worker 可在 grant 到期后完成该 command 的剩余**持久化效果**（快照、receipt、emission/outbox、checkpoint reconciliation）。这不是对新数据的授权：不得新增 Oracle/向量/数据库源读取，不得扩展 scope，不得重算或重建 report/citation，也不得把 payload 下载或展示给用户。

对外读取、SSE 向订阅者投影、报告预览、导出和下载始终在访问时重新执行当前 RBAC、workspace、row/field policy 和授权判断；过期 grant 不可作为读取凭证。outbox 在到期后可以被服务器接受为 durable emission，但向实际客户端发送前必须重新授权；无授权则保持不可见/待处理或记录明确拒绝，不能以“已封存”绕过访问控制。

若 command 在 ScopeGrant 到期前尚未完成 acceptance/sealing，必须 fail closed；不能以重试延长 grant 或创建新的 sealed command。

### 5. 取消竞态的推荐默认

**推荐 Owner 接受 durable transaction boundary 作为唯一裁决点：**

- cancel 在效果事务开始前或最终 commit 前被观察到：`pre-commit cancel wins`，回滚效果/outbox，State 进入受 reducer 允许的 cancelled/reconciliation 状态；
- 效果事务已经成功 commit：`post-commit effect wins`，取消不得伪造“未持久化”或删除 outbox；reconciler 把 State 对齐到已存在的 persisted/emitted ref，取消仅阻止尚未 commit 的后续 stage；
- 事务结果未知（连接中断等）：先按 key/closure 查询 durable binding；存在即按 post-commit 处理，不存在才按可重试失败处理。

该规则只解决效果与 checkpoint 的一致性，不能改变既有取消 token 的来源、ScopeGrant 或 State 字段所有权。需要的 orchestrator-owned cancelled revision 必须通过现有 reducer 的显式扩展实现，不能由 Delivery 节点猜测或伪造。

### 6. 保留、删除与密钥轮换

仓库没有为 Durable Delivery Effects 发布独立的权威保留政策。**推荐默认是 360 天**：ReportSnapshotV2、AnswerViewV2、效果 receipt/emission、checkpoint、idempotency binding、effect audit 与已接受 outbox 均从终态/最后效果时间起至少保留 360 天，或保留到其服务器 Citation Catalog 的 `retain_until`，取较晚者。这与既有 Citation Catalog 的最小 360 天要求一致，而不是错误复用 7 天 restricted replay 或 30 天 observability 的目标。

未成功投递的 outbox 永不因到期而删除。保留期结束后，受控 GC 只能在所有关联 artifact、citation、legal hold、活跃重试 lease 和未完成 outbox 均已解除时事务性删除密文及其可逆索引；审计保留不可逆最小删除证据和 HMAC key-version，不保留可还原明文。Owner 如有法务/行业期限，应以更长期限覆盖该默认，并发布版本化 policy 与 migration/config 测试。

密钥轮换必须读取旧 key 后用新 key/nonce/AAD 原子重封；旧 key 仅在所有行迁移并审计后撤销。缺少任何所需 key 的读取或 GC 必须 fail closed。

### 7. 恢复、SSE 与发布控制

启动恢复只扫描未终态 V3 checkpoint 和未完成 outbox，通过加密行验证 exact refs/hash/bindings 后 rehydrate 到既有 V3 resolver/codec。它不扫描 chat 历史猜测状态，不使用 latest artifact，不执行业务工具，也不扩大 ScopeGrant。每次恢复/重试沿用原 idempotency key、closure hash、request/trace/runtime lineage。

`answer-view-event.v1` 接入 Chat/SSE 前，必须遵守铁律 #10：同一变更更新 `apps/api/app/schemas/events.py`、`packages/shared-types/`、`apps/web/src/types/events.ts`、`apps/web/src/utils/sseParser.ts` 以及回归用例。SSE 只投影既有 emission，断线/刷新通过相同 identity 幂等恢复；浏览器确认不是 `completed` 的定义。

实现必须新增一个 default-false 的真实 runtime feature flag，并同步 `FeatureFlags`、`.env`、`.env.example`、两个 YAML mirror、Container/Chat 行为边界和 enabled/disabled 测试。关闭 flag 后新请求继续走旧稳定路径；已加密 durable artifacts 留作审计/GC，不删除、不以 flag 绕过 RBAC。不存在真实行为 guard 的配置字段不算完成。

## 失败模式

| 情形 | 必须结果 |
| --- | --- |
| AAD/key/hash/contract/ref/lineage 不匹配 | fail closed，审计完整性错误，不投递不读取。 |
| 同 key 不同 closure | `IDEMPOTENCY_CONFLICT`，不覆盖旧效果。 |
| 事务回滚或 outbox 写入失败 | 没有 success receipt/emission 或 State 前进。 |
| crash 于 effect commit 后 State patch 前 | rehydrate 并幂等 reconciliation；不重算/重查。 |
| ScopeGrant 过期但 exact sealed command 已接受 | 仅完成 server-side 持久化效果；读取/下载/SSE 重新授权。 |
| cancel 与 commit 竞争 | pre-commit cancel wins；post-commit effect wins。 |
| SSE 断线、dispatcher 重试 | 至少一次投递、同 identity 幂等；不造新事实/引用。 |
| retention/GC/key rotation 不满足前置 | 保留数据并 fail closed；不得静默删除或降级解密。 |

## 实施顺序与验收门

1. 先让 `0029` 及其 dirty persistence 改动独立落定；创建 additive `0030`，不得修改或重写 `0029`。
2. 在既有 ReportService/SqliteReportStore/SessionFactory 内增加加密 V2 artifact、effect/outbox/checkpoint/audit 方法及协议测试；V1 snapshot 行、API 和行为保持兼容。
3. 接入 existing V3 resolver、State reducer 与 Delivery nodes，证明 restart/reconciliation 用 exact sealed refs；不得新增 runtime loop。
4. 最后才按 SSE 铁律更新 API/shared/web parser，并在真实 feature flag 下进行小范围 enable/rollback。

最低测试 gate：

- AES-256-GCM/AAD/tamper/key-version/rotation/unknown-key、无明文 idempotency 和受限读取审计；
- 同 key 同 closure 重放、同 key 冲突、并发写入、effect+outbox 原子性与 crash-window recovery；
- 每个阶段的 pre/post commit cancel、grant expiry sealed/unsealed、读取/下载/SSE 重新授权；
- V3 checkpoint restart/rehydration、parent revision/lineage/ref hash 校验、无 Oracle/Analysis/citation 重算；
- pending outbox、重复 dispatcher、SSE disconnect/replay 与五文件事件合同回归；
- 360 天 retention、citation 依赖、legal hold、GC、key rotation、default-off/local-on/enabled/disabled rollback；
- 既有 Report V1、restricted replay、V3 state/resolver、Delivery Effects、backend `pytest`、frontend `vitest` 与受影响 evaluation 全量回归。

## 后果

正面：效果、outbox 与恢复有单一可审计持久化闭包；不会把一次网络断线误报为事实丢失；权限到期不会变成新的数据读取授权。

代价：增加加密表、迁移、GC、密钥管理和故障恢复测试；交付完成语义仍是 port acceptance，不是用户已读；实现需等待 `0029` 落定。

## 备选方案

- **继续只用请求内存 resolver：拒绝。** 无法恢复、无法形成 durable idempotency/outbox。
- **新建独立 Delivery 数据库/服务：拒绝。** 违反现有单一 ReportService/Store/SessionFactory 与五层主链边界。
- **把 V2 强塞进 V1 ReportSnapshot 行：拒绝。** 丢失 V2 artifact/ref/hash 与 header/provenance 闭包，并会静默改变 V1 合同。
- **grant 过期即丢弃已封存效果：拒绝。** 会造成 commit 不确定与重复执行；但绝不允许其成为后续读取授权。
- **取消永远覆盖已提交效果：拒绝。** 会让 durable database truth 与 State/审计相互矛盾。
- **沿用 7 天 Replay retention：拒绝。** 低于 Citation Catalog 的既有 360 天最小约束。

## Owner 接受项

接受本 ADR 前请确认：

1. 接受“已接受且 exact sealed command 可在授权到期后完成仅 server-side 持久化效果；一切读取/下载/SSE 对外投影重新授权”的默认。
2. 接受“pre-commit cancel wins / post-commit effect wins，并用 State reconciliation 对齐”的默认。
3. 接受 360 天为最低默认 retention，或指定更长的法务/行业期限与 legal-hold 要求。
4. 接受 `0030` 必须等待 `0029` 落定、只扩展现有 ReportService/SqliteReportStore/SessionFactory，及 additive encrypted tables/outbox/checkpoint 的实施范围。
5. 接受效果完成只表示 emission port accepted，而非浏览器/SSE 客户端确认；并同意 feature flag/SSE 五文件/完整测试 gate 后才能切流。

## 参考

- [五层运行时与 Delivery 边界](./2026-07-26-five-layer-runtime-delivery-boundary-v1.md)
- [V3 Runtime Adapter](./2026-08-21-five-layer-runtime-v3-adapter.md)
- [Governed Delivery Effects V3](./2026-08-21-governed-delivery-effects-v3.md)
- [Delivery Effects V3 API](../api/delivery_effects_v3.md)
- [AgentRun State V3](../api/agent_run_state_v3.md)
- [Restricted Replay V1](./2026-07-20-restricted-replay-v1.md)
