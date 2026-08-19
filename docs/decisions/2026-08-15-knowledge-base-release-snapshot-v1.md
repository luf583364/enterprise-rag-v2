# ADR：知识库不可变 Release 与请求快照 v1

## 状态

2026-08-15 Accepted for contract design，经 Owner Gate 0.5 明确批准。

本 ADR 冻结知识库版本、Release、激活事件和请求快照的领域语义。Batch 1A 提供纯领域
合同和 Port；Batch 1B 提供不接 Container 的持久化骨架和 migration。两者都不改变聊天、检索、
Evidence、Citation、SSE 或前端行为，也不启用真实流量。

## 背景

现有文档摄取以 `file_id` 标识文件，但原文、表格事实和向量集合存在当前态读取或原地覆盖
路径；正式检索还能在同一请求中再次解析 active index。因此，旧路径不能证明一次请求始终
使用同一组可复现文档、索引和画像版本。

本能力必须加入唯一五层主链：

```text
Query Routing -> Execution -> Evidence -> Analysis -> Delivery
```

知识库快照属于 Execution 的请求级 Artifact。它不复用应用级 `RuntimeRef.release_id`，不形成
第二条编排链，也不允许模型选择物理 collection、后端引用或未授权 KB。

## 决策

### 身份与不可变内容

- 现有 `file_id` 冻结为稳定 `document_id`；内容替换不产生新文档身份。
- 每次内容变化创建不可变 `DocumentRevision`；重命名虽不改变原文字节，也创建新的
  `KnowledgeBaseContentVersion`。
- ContentVersion manifest 包含 0–1000 个文档，按 `document_id` 稳定排序且不得重复；删除
  最后一个文档会产生空 manifest 的新 ContentVersion，其 canonical hash 仍须稳定。
- 所有新版本、Release、任务和快照 DTO 使用 Pydantic `frozen=True`、`extra="forbid"`、长度上限、
  时区感知时间和 canonical SHA-256。既有 `KnowledgeBase` 注册表聚合保持可变，以兼容管理写路径；
  其迁移状态与活动指针仍由模型、持久化约束及后续 CAS 服务共同校验。合同不包含物理 collection、
  数据库连接或可执行 SQL。
- 为匹配现有 `knowledge_bases.kb_id` 与 `ingestion_jobs.file_id` 的持久化宽度，`kb_id` 和
  `document_id` 最长 64 字符；Release、Revision、Profile、Index、Job、Event ID 最长 256 字符。

### Release 与激活

`KnowledgeBaseRelease` 是不可变版本引用集合，必须绑定同一 KB 的：

- ContentVersion；
- DocumentIndexVersion；
- TableFactIndexVersion（精确绑定 KB、ContentVersion、content manifest hash、artifact hash
  与 fact count）；
- 人工批准的 ProfileVersion；
- 包含该 ProfileVersion 的跨 KB 共享 ProfileIndexVersion。

Release 只有 `building / ready / failed` 构建状态，没有 `active` 字段。活动性以
`KnowledgeBase.active_release_id` 和 append-only `KnowledgeBaseActivationEvent` 为权威。
激活/回滚事件必须记录 CAS 前后 `row_version`，每次恰好递增 1；历史 Release 不因激活或
回滚被改写。
`KnowledgeBase.migration_state=legacy` 时活动 Release 指针必须为空；`release_v1` 时指针必须
存在，从而让混合 legacy/release 请求可被确定性识别和拒绝。

### Profile 与自动选库

模型只能产生 `KnowledgeBaseProfileDraft`；正式 `KnowledgeBaseProfileVersion` 必须包含
`approved_by` 和 `approved_at`。ProfileIndex 采用跨 KB 共享索引，但 Query Routing/Execution
只能在 ScopeGrant 已授权候选内选择，ProfileIndex 不能扩大权限。

### ChangeJob

管理写入使用闭合的 discriminated union：新增、替换、重命名、删除。ChangeJob 包含有界
重试、幂等键、严格状态和净化错误，不保存 SQL、凭据、堆栈或客户载荷。具体持久化和恢复
流程属于后续 Batch。

Batch 1 将 `succeeded / failed / cancelled` 持久化为不可变终态。`error.retryable` 只是净化后的
错误分类，不能授权原地改写终态记录；领取、重试、恢复和是否创建后继任务的具体流程由 Batch 2/7
冻结并测试后才能接入。

Owner 在进入 Batch 2 前确认：同一 Job 的中间可重试失败不得写成 `failed`，而是保持
`running` 并在下一次调用前增加 `attempt_count`；中间错误只进入受控审计/尝试记录，不进入终态
`error`。只有 `attempt_count == max_attempts` 时，`retryable=true` 的错误才可形成不可变
`failed`；不可重试错误可以立即形成 `failed`。`succeeded / failed / cancelled` 均不得原地恢复。
跨进程领取租约和崩溃恢复仍由 Batch 7 的运维协议定义。

### Batch 2B 内容写入语义

`KnowledgeBaseChangeService` 是新增、替换、重命名和删除的唯一应用层写入口，
`SqliteKnowledgeBaseChangeStore` 是对应的单事务 SQLite 适配器。它们只产生候选
ContentVersion，不修改 `active_release_id`，也不调用摄取、向量或表格事实发布路径。

- 在同一 KB 内，应用层 keyed lock 避免同进程并发写；持久化层仍以“事务开始时的 latest ready
  ContentVersion + 下一个版本号”做 CAS。跨进程冲突返回安全的内容版本冲突，不覆盖另一写入。
- `create_bound` 若在跨进程唯一键竞态中返回另一进程已绑定的 Job，replace/rename/delete 必须重新
  读取该 Job 的 base ContentVersion，再执行 head CAS；不得沿用本进程预检所得的新 head 隐式变基。
- `add_document` 的 v1 Job 按冻结合同继续令 `base_content_version_id=None`；其准确含义是执行事务
  原子继承当时 latest ready ContentVersion，而不是创建只含新文档的孤立 manifest。替换、重命名
  和删除则把所依据的 ContentVersion 明确写入 Job。
- 没有 ContentVersion、但已有 legacy ingestion file 行的 KB 必须先完成 Batch 4 baseline；该检查
  发生在写 Blob、Document、Revision 或 Job 之前。`create_bound` 与成功事务都在
  `BEGIN IMMEDIATE` 后检查 KB 必须为 active、未 emergency-disabled，并在无 head 时再次确认没有
  legacy 行。真正空 KB 可从首次新增创建 ContentVersion 1。
- 新增/替换先发布内容寻址的不可变 Blob，再在数据库事务中完成 Job attempt、Document/Revision、
  building→ready ContentVersion、manifest 和可选 tombstone。数据库回滚不会删除可能被共享的 Blob；
  未引用 Blob 只能由后续受控 GC 判断。
- 中间可重试失败保持 `running` 且终态 error 为空，并在同一数据库事务向受控 outbox 写入只含
  job/ref/code/message-key/attempt 的安全审计；下一调用开始前递增 attempt。耗尽或不可重试失败才
  进入不可变 `failed`。SQLite `OperationalError` 等适配器临时故障先转换为不含 SQL、路径或驱动文本
  的类型化 temporary error，不得把一次数据库锁冲突冻结成不可重试终态。
- 完整请求绑定只把 SHA-256 fingerprint 写入 ChangeJob 自身的 `change_json` 私有键，并在 DTO
  反序列化前剥离；fingerprint 覆盖 change type、document ID、content hash、display name、
  media type 和 max attempts。Outbox 只承载现有 `AuditRecord` 形状的审计，不是幂等事实源，因此
  审计投递或保留清理不会破坏 360 天 Job 生命周期内的相同请求重放与冲突检测。
- 同 scope 的终态 Job 重放先于当前 KB 的 active/emergency 检查：相同请求稳定返回原 Job，不同请求
  稳定返回幂等冲突；非终态 Job 和任何新请求仍必须通过最新 KB 准入检查。
- `inspect_document_admission_state(kb_id, document_id)` 是只读准入输入 Port：它保留 KB 的原始
  status/migration state/emergency 状态，并区分 Document 的 missing/active/tombstoned 与 emergency
  状态；策略调用方必须只显式放行已知安全组合，读取异常一律 fail closed。
- SQLite 仍有数据库级短写锁；“不同 KB 不串写”在本版本表示幂等键、head CAS 和业务冲突均按
  `kb_id` 隔离，不宣称 SQLite 能提供物理并行提交。

### Batch 2A 原文存储边界

- Revision Blob 使用服务端不透明 `storage_ref`，物理上位于 legacy raw 根目录的同级私有目录；
  KB scope 由精确 UTF-8 `kb_id` 的 SHA-256 派生，相同字节只在同一 KB 内幂等复用。
- 写入采用同目录临时文件、flush/fsync 和原子 publish-if-absent；已存在目标必须逐字节一致。
  symlink/junction/reparse、外部 hardlink、hash 不一致、篡改或读取异常全部 typed fail closed。
- legacy `FileStore.save()` 只服务 Flag-off。其组件和 suffix 均经过路径约束，覆盖通过原子替换
  目录项完成，因此即使 legacy 文件名被预置为 Revision 的 hardlink，也不会修改 Revision inode；
  legacy 根或子目录是 link/reparse 时拒绝访问。legacy delete/delete-kb 不进入 Revision 私有目录。
- 文件系统与 SQLite 不能组成同一事务。顺序固定为 Blob 完整发布并复验，再进入单一数据库事务；
  崩溃最多留下无引用 Blob，不能留下引用缺失 Blob。无引用对象只由 Batch 7 受控 GC 处理。

### Batch 2C 管理入口与实时准入

- `FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE` 默认关闭；本地验证环境开启时要求 SQLite schema 0025
  与完整 ChangeStore/Revision storage 接线。依赖缺失或状态未知不得回退破坏性的 legacy 写路径。
- Flag-on 的上传、替换、重命名、候选任务读取、任务日志和直接 TableFact 读取都必须先获得服务端
  principal，并只允许管理员或 `owner_actor_id` 精确等于 actor 的 KB；无 owner 的 KB 仅管理员可写读
  这些管理入口。任务 ID 在 legacy/candidate 或多个 KB 间歧义时返回 409，不选择第一个命中。
- 客户端可传 `Idempotency-Key`；缺省时服务端生成并只在创建响应头/创建响应中回显。控制字符、空值
  和超长值拒绝。后续 candidate GET/log 不回显 key，适配器错绑或 DTO 畸形统一净化为 503。
- Flag-on 的成功写只返回 `pending_activation` 候选，不调用旧摄取/向量/TableFact 发布，不修改
  `active_release_id`。删除在数据库事务中 tombstone，但保留 raw、Revision、旧向量、旧事实和旧 Job。
- 统一实时准入只放行已知 `legacy/release_v1` 状态及精确 `(kb_id, document_id)` 绑定。legacy KB
  仍叠加旧 enabled 状态以保证现有查询；`release_v1` 的 active Document 只依赖版本化状态，不依赖
  legacy FileStore。release-v1 缺行、tombstone、任一 emergency、KB 删除、跨库结果、非布尔准入或
  状态读取异常全部拒绝。向量、identifier、TableFact 与直接 TableFact API 共用该决定。
- 非空 legacy KB 在 Batch 4 baseline 前的 Flag-on 管理写返回
  `KNOWLEDGE_BASE_BASELINE_REQUIRED` 且零写；查询兼容不受此限制。Flag-off 完整保留原上传、替换、
  重命名、删除、任务读取和检索行为。

### Batch 1B 持久化不变量

- `knowledge_bases` 增量增加 `updated_at`、活动指针、row version、紧急下线和迁移状态；旧行的
  `updated_at` 按 `created_at` 回填。
- 活动指针只能指向同 KB 的 ready Release。SQLite trigger 负责写入时约束，Store 读取时再次
  fail closed；不使用反向 FK 制造 metadata 依赖环。
- 所有状态的 Release 都必须精确绑定同一 ContentVersion、content manifest hash、文档/表格事实
  索引以及共享 ProfileIndex 的 `(profile_index_version_id, kb_id, profile_version_id)` 成员。
- ContentVersion manifest item 的外键包含 Revision `content_hash`，不能冻结与原文 Revision
  不一致的 ready manifest。
- 旧 `IndexVersionRegistry` 只读写 `legacy-index-version.v0`，不能终结或枚举 Release v1 候选。
- `init_db()` 只允许真正空库进行测试/首次 bootstrap；已有或已 stamp 数据库只能由 Alembic 演进，
  版本不匹配时启动前 fail closed 并提示运行 `alembic upgrade head`。
- 0025 downgrade 只允许空的 Release 骨架；发现版本数据、活动控制状态或新建索引表中的数据时拒绝，
  不静默删除 360 天保留范围内的 lineage。稀疏旧库修复使用内部 marker 保证空库 round-trip 可逆。

### Batch 3 候选索引与 Release 验证

- `KnowledgeBaseCandidateIndexBuilder` 只消费一个持久化的 ready ContentVersion，按其不可变 manifest
  构建文档索引与 TableFact 索引候选。两个终态版本必须在同一 SQLite 事务写入；任一引用、hash、
  embedding 或产物重检失败时不得留下半对候选。空 manifest 合法地产生 0 chunk、0 fact 的 ready 候选。
- 候选物理产物由服务端私有 resolver 按 index version ID 重开，descriptor 采用 publish-if-absent，
  已存在内容只有逐字节相同才可幂等复用。公开版本 DTO 不含 collection、路径或 backend ref。
- 共享 `KnowledgeBaseProfileIndexBuilder` 只读取人工批准的 ProfileVersion。产物 manifest 精确绑定排序后的
  `(kb_id, profile_version_id, profile_hash)`、embedding fingerprint 和 artifact hash，并在 ready 前及幂等
  重放时重新读取验证；provider 异常只形成净化的 failed 候选。
- `KnowledgeBaseReleaseValidator` 重新读取五个版本引用、Document/Revision、三类实际候选产物，独立计算
  artifact document 集合与 ContentVersion manifest 的差集，不信任调用方声明的 unknown 集合。Revision
  四元组、tombstone/emergency、partial embedding、smoke、TableFact 与共享 ProfileIndex 复合成员任一
  不一致都拒绝候选 Release。
- 文档/TableFact 候选对、ProfileIndex 和 Release 共用请求的 `started_at`；发布、重检和最终验证的真实
  耗时都计入 4 小时硬时限。ready 对象的 `retain_until` 不得早于最终 `ready_at + 360 天`。
- Batch 3 只写不可变 ready/failed 候选，不调用 legacy activate，不修改 `active_release_id` 或 KB
  `row_version`，也不接 Container、聊天、检索或真实运行流量。激活、回滚与 baseline 仍属于 Batch 4。

### 请求快照

`AuthorizedKnowledgeBaseCatalogSnapshot` 在 ScopeGrant 之后一次生成，并固定每个授权 KB 的
Release、ContentVersion、文档索引、表格事实索引、ProfileVersion 和共享 ProfileIndexVersion。
快照按 `kb_id` 稳定排序，序列化上限为 512 KiB，并绑定 request、trace 与 ScopeGrant hash。

V1 快照只接受 `migration_state=release_v1`。现有 KB 逐库迁移；同一请求混合迁移库与 legacy
库时明确拒绝，不部分成功、不静默回退 `kb_default`。正式检索后续只能消费 pinned binding，
不得再次解析 active index。

Batch 5 将该边界接到既有聊天主链，而不新增编排链：`AuthorizedResourceRoutingService` 在
ScopeGrant 后调用一次授权快照源；SQLite 适配器在一个显式读取事务中只查询 grant IDs，并
重建活动 Release 的五个不可变引用。选择结果将完整快照传给 Answer，Answer 为每个被选 KB
传递对应 ref；Retrieval 通过 server-only descriptor resolver 得到精确文档 collection 与不可变
table-facts，Planner 在 pinning 模式缺少成对产物时直接拒绝。模型选择越出快照、任何 KB 产物
失效或多 KB 中单库失败，都拒绝整次检索。

完整快照与物理 backend ref 不进入 AgentRunState、SSE 或普通 Trace。State 只保存
`ArtifactRef`，Trace 的 `resource.catalog.snapshot.bound` 只含 ref/hash/count/duration。
`ResourceDescriptor.release_id` 继续表示应用运行版本；KB Release 只存在
`KnowledgeBaseSnapshotRef.release_id`，禁止复用 `RuntimeRef.release_id`。

`FF_V2_KNOWLEDGE_BASE_SNAPSHOT_PINNING` typed 默认关闭；开启要求 SQLite、Release pipeline、
QueryEnvelope、Goal/RoutePlan、ScopeGrant、动态目录与授权资源路由同时可用，缺依赖启动失败。
关闭并重启恢复 legacy 检索。开启时 legacy 或缺少活动 Release 的 KB 必须 fail closed，不能以
回滚开关为由放宽控制面。

除跨 KB 共享 ProfileIndex 外，版本存储 Port 的读取必须显式接收 `(kb_id, object_id)`，写入
必须显式接收 `(kb_id, DTO)` 并在适配器内校验归属相等。ProfileDraft 纳入同一持久化 Port，
不得仅停留在内存。激活事件不提供可单独追加的通用写 Port；Batch 4 只能通过
`activate_release_cas` 在同一事务更新活动指针并追加事件，避免出现无指针变更的孤立事件。
ChangeJob Store 的创建、按 ID 读取和按幂等键读取也必须显式接收 `kb_id`。

## 状态和失败语义

| 条件 | 结果 |
| --- | --- |
| 跨 `kb_id` Release 绑定 | 拒绝候选 Release |
| ContentVersion/索引/Release 非 ready | 拒绝发布 |
| table-fact 无显式版本 | 拒绝 Release 或 snapshot |
| shared ProfileIndex 不含批准画像 | 拒绝 Release |
| snapshot 含 legacy 或超过 512 KiB | fail closed |
| 激活 CAS 版本不连续 | 拒绝激活 |
| 可选能力关闭 | 保持既有路径；不得绕过控制面 |

Release 构建硬时限为 4 小时。Revision、ContentVersion、文档/表格事实索引、批准画像、
共享画像索引、Release 和 ActivationEvent 都携带时区感知的 `retain_until`。创建者按对象的
创建/批准/ready/事件基准时间加 360 天写入该 deadline；合同保证 deadline 不早于基准时间。
到达 deadline 只表示可进入 Batch 7 的受控 GC 评估，不代表自动删除；合规冻结和受控硬删除
可继续延长或阻止清理。Citation 复现资料在 Batch 6 加入同一 360 天策略。RPO 为 24 小时，
RTO 为 4 小时。

### Batch 7B 保留评估与 GC 冻结边界

- `KnowledgeBaseGcPlanV1` 是 server-only、确定性的只读计划。`plan_hash` 精确绑定 KB、Release、
  Release manifest hash、请求保留窗口、全部 lineage deadline、文档/表格事实索引产物 ID 与 hash，
  以及排序后的 blocker code；`observed_at` 只用于本次判定，不进入 hash。
- 候选评估与执行前事务重验都必须复用 Release binding gate，重建 canonical content manifest，
  校验数量/连续 ordinal、ContentVersion manifest hash、两个索引的 exact content-version/manifest
  绑定、共享 ProfileIndex 成员及 Release manifest hash。恢复库任一畸形都 fail closed。
- 只有非 active、请求保留窗口已过、全部 `retain_until` 已过、且没有未完成 Job、共享 Release、
  Activation、Evidence 或私有 Citation 引用的对象才可成为候选。dry-run 是默认且零写入。
- CLI 必须给出现有的非默认 SQLite URL；`--execute` 还必须给出 actor、reason 和 expected plan hash。
  未绑定 server-only collector 时只能记录净化后的拒绝审计。回执与执行合同把
  `physical_deletion_performed` 冻结为 `false`；Batch 7B 不提供生产硬删除 collector，也不删除
  Revision、Release、Activation、Citation 或数据库 lineage。
- 真正硬删属于后续独立 Gate，必须先设计并证明跨数据库重验与外部产物操作的 reservation/fence、
  崩溃恢复和幂等协议。在该 Gate 完成前，collector 成功仅表示对精确目标的零删除确认，不能声称
  数据已清理。备份、恢复与演练步骤见
  `docs/runbooks/knowledge_base_backup_recovery_v1.md`。

## Baseline 与迁移

第一版为单租户，不新增推测性的 tenant/workspace 字段。Owner 批准所有现有 KB 作为
baseline 候选，但必须逐库验证原文 hash、manifest、索引产物和画像审批；验证失败不得导入
或自动发布。Shadow、Comparison、Canary 已正式退役，不得在本能力中恢复。

### Batch 4 原子激活、回滚与内容基线

- `KnowledgeBaseReleaseService.activate/rollback` 是应用层唯一切换入口。服务先用 Batch 3
  Validator 重开不可变物理产物；Store 随后在一个 `BEGIN IMMEDIATE` 事务中重读 KB、目标
  ready Release、五类引用、ContentVersion manifest、Document/Revision 安全状态及 CAS
  前置值，再同时更新 `active_release_id/migration_state/row_version/updated_at`、追加不可变
  ActivationEvent 和 payload-free `release_op` audit。不存在独立 append-event 写入口。
- 切换服务必须注入可信授权 Port；请求中的 `actor_id` 只用于与当前已认证/已授权身份精确绑定和
  审计，不能单独构成权限证明。activate/rollback 在任何产物验证或 Store 写入前均先做 action-
  aware 当前权限检查。权限失败保持 pointer、row version、event 和 audit 零写。
- 激活和回滚都要求调用方提供当前 `active_release_id` 与 `row_version`。两个并发候选至多一个
  成功；验证、审计或唯一约束失败必须回滚指针、事件和 audit。回滚只是重新激活一个历史
  ready Release，目标必须已有成功 ActivationEvent；它也必须重新打开产物并重做当前
  tombstone/emergency/integrity 检查，不能把“历史上曾经可用”当成当前授权。
- `ActivationEvent.retain_until` 至少为 `occurred_at + 360 天`。Release 本身保持不可变；活动性
  只由 KB 指针和事件历史表达。
- legacy baseline 分成只读 `validate` 与显式 `apply`。计划绑定 KB row version、全部当前
  ingestion job、实际 raw SHA-256、大小、名称、类型、更新时间和 canonical `plan_hash`；apply
  必须携带相同计划与 expected hash，并在写事务内重验精确 job 集、KB 状态和“无任何部分 v1
  lineage”。
- baseline apply 只导入内容寻址 Blob、稳定 Document、Revision 1 与 ready ContentVersion 1。
  它不复制 legacy 向量或 TableFact，不生成或批准 Profile，不构建 Release，不激活，也不修改
  KB pointer、row version 或 migration state。旧衍生产物必须经 Batch 3 重建；Profile 必须人工
  批准后才能构成完整 Release。
- 首次 apply 必须重验当前源状态。若该 exact plan 已完整提交，重放改为精确回读既有
  ContentVersion、Document 和 Revision 后稳定返回；它不再次依赖可能已经演进的 legacy raw，
  也不把正常的后续索引/Profile/Release 派生物误判成冲突。任何不完整或不相等的既有 lineage
  仍 fail closed。
- 任一 non-ready job、空/非法/不匹配 hash、缺失或未登记 raw、歧义文件、超过 1000 个文档、
  deleted/emergency KB、已有指针或部分 v1 lineage 都阻断整个 KB。没有“跳过坏文件后导入其余
  manifest”的兼容模式，也没有自动写入全部 KB 的 `--all` 模式。
- 物理产物检查与 SQLite CAS 不能组成跨介质事务。Batch 4 的安全前提是 Batch 2/3 的内容寻址、
  publish-if-absent 不可变存储；CAS 事务仍独立重验全部数据库绑定和可变安全状态。任何绕过
  不可变发布器的 out-of-band 写入都属于运维完整性事件，不能被激活流程视为受支持输入。

公开 Citation 保持现有前端展示兼容；完整 KB Release lineage 只在服务端 Evidence 和
CitationCatalog 中保留并通过 `evidence_id` 验证。

Batch 6 冻结单一实时 AccessGuard，在物理 artifact read、Evidence ingress 和 Delivery consumer
三个边界重验确切会话、当前 RBAC、精确 source/KB/document 绑定、行列策略以及 KB/Document
安全状态。检查只允许收窄原 ScopeGrant；任一 selected KB 或 Citation 原子失败时整请求拒绝，
不能删掉失败 Citation 后继续。普通 Release 激活不会打断已固定请求。服务端 CitationCatalog
以 Alembic `20260816_0026` 的私有不可变表保存至少 360 天；公开 Evidence、SSE 与前端合同不增
lineage 字段。pinning 开启时 Document Primary、三次 Guard 和私有 store 都是启动前置，hybrid
知识库旁路不允许产生首个 AnswerDelta。

## 兼容与回滚

现有 `KnowledgeBase.collection_name` 和 `IndexVersionRegistry` 的 collection 字段暂作为旧运行
路径的内部兼容 seam；它们不是本 ADR 的新边界合同。后续批次通过默认关闭的
`FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE` 接线。Flag 关闭时保留旧路径；Flag 开启后任何版本
解析失败必须 fail closed。旧行为只有在全量 Gate 和 Owner cutover 后才能移除。

## 后续 Gate

1. Batch 1B：可逆 migration、不可变约束和 SQLite store；
2. Batch 2：Revision/ContentVersion/ChangeJob 管理写路径与 tombstone；
3. Batch 3–4：构建、验证、CAS 激活、回滚与 baseline；
4. Batch 5–6：请求 pinning、实时安全复核、Evidence/Citation lineage；
5. Batch 7：保留、GC、恢复和最终验收。

任何 Gate 未通过都必须停止，且不得提前连接真实流量。

## 参考

- `docs/api/knowledge_base_release_snapshot_v1.md`
- `docs/architecture/knowledge_base_release_snapshot_audit.md`
- `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`
- `docs/plans/2026-08-15-knowledge-base-release-snapshot-sync.md`
