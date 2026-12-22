# Knowledge Base Release Snapshot v1 合同

## 适用范围

本文定义知识库控制面的不可变领域对象，以及未来在 ScopeGrant 之后由 Execution 捕获的
请求级授权快照。本版本没有 API route、SSE 或前端字段变化。

权威 Python 合同位于：

- `app/domain/knowledge_base/documents.py`
- `app/domain/knowledge_base/index_registry.py`
- `app/domain/knowledge_base/releases.py`
- `app/domain/knowledge_base/change_jobs.py`
- `app/domain/knowledge_base/snapshots.py`
- `app/domain/knowledge_base/ports.py`

## 统一约束

- 新增的版本、Release、任务和快照 DTO 为 frozen，拒绝未知字段；字符串、集合和载荷均有上限。
  既有 `KnowledgeBase` 注册表聚合为兼容管理写路径而保持可变，但仍拒绝未知字段并校验指针不变量。
- `kb_id` 和 `document_id` 非空且最长 64 字符，以匹配现有持久化列；其他 ID 最长
  256 字符。内容/manifest/artifact/grant hash 为小写 SHA-256。
- 所有时间必须携带时区。
- 集合型语义使用 tuple，并要求显式稳定排序和去重；不在 validator 中静默重排。
- Profile 的路由词、业务域和实体类型每项最长 128 字符。
- `contract_hash`、`manifest_hash`、`snapshot_hash` 使用 UTF-8 canonical JSON：键排序、无
  空白、保留 `None`、拒绝 NaN。
- 任何边界对象都不得出现 `backend_ref`、`collection`、`collection_name`、数据库连接或 SQL。

## 文档与内容版本

### `KnowledgeBaseDocument`

| 字段 | 约束 |
| --- | --- |
| `document_id` | 稳定逻辑身份；沿用既有 `file_id` |
| `kb_id` | 所属知识库 |
| `created_at` | 时区感知时间 |
| `tombstoned_at` | 可选；不得早于创建时间 |
| `emergency_disabled` | 实时安全状态，不删除历史 Revision |

### `DocumentRevision`

以 `revision_id + document_id + kb_id + revision_number + content_hash` 绑定不可变原文；同时记录
`content_hash`、`byte_size`、`media_type` 和服务端 `storage_ref`。`storage_ref` 是不透明内容
寻址引用，不是公开下载地址。

### `KnowledgeBaseContentVersion`

状态为 `building / ready / failed`。manifest 含 0–1000 个
`ContentVersionManifestItem`，必须按 `document_id` 排序，且 document/revision ID 均唯一。
失败状态必须有 `failure_code`，非失败状态不得携带它。空 manifest 表示删除了最后一个文档，
是合法且可稳定 hash 的不可变版本。

## 索引与画像

### `KnowledgeBaseDocumentIndexVersion`

绑定一个 `kb_id` 和一个 `content_version_id`，并记录 content manifest hash、artifact hash、
embedding fingerprint、chunk count 和构建状态。ready 必须有 artifact hash 与 `ready_at`；
该安全 DTO 不暴露后端引用。

底层向量后端可以共享，但记录身份必须为 `(collection, kb_id, record_id)`；`kb_id` 是物理主键和查询前置条件，不得仅依赖 metadata 软过滤。metadata 中的 `kb_id/document_id` 仍用于端到端 provenance 复核，缺失或与物理列冲突时 fail closed。

### `KnowledgeBaseTableFactIndexVersion`

表格事实是 Release 的正式索引产物。该 DTO 精确绑定 `kb_id`、`content_version_id` 和
`content_manifest_hash`，并记录 artifact hash、fact count 与构建状态。ready 必须有 artifact
hash 与 `ready_at`；无版本或 manifest 不匹配的 table-fact 不得进入 Release/snapshot。

### `KnowledgeBaseProfileDraft` / `KnowledgeBaseProfileVersion`

Draft 没有批准字段，不能直接用于 Release。ProfileVersion 必须记录人工批准者和批准时间。
路由词、业务域和实体类型要求稳定排序且唯一。

### `KnowledgeBaseProfileIndexVersion`

表示跨 KB 共享画像索引的一次不可变构建，使用类型化 `ProfileIndexMember(kb_id,
profile_version_id)` 声明所含画像，按复合键排序去重。Release 验证必须精确匹配自己的
KB/profile 组合，不能只按 profile ID 命中。它不授予 KB 权限；授权候选集合仍由
ScopeGrant 决定。

## Release 与激活

### `KnowledgeBaseRelease`

```text
release_id + kb_id + release_number
  -> content_version_id
  -> document_index_version_id
  -> table_fact_index_version_id
  -> profile_version_id
  -> profile_index_version_id
```

所有状态的 Release 引用都必须存在并满足同 KB、精确 ContentVersion、manifest hash 和共享
ProfileIndex 复合成员约束；只有 ready Release 才进一步要求 ContentVersion 与全部索引产物均为
ready。`table_fact_index_version_id` 必填，禁止无版本表格事实进入 snapshot。Release 没有 active
字段，避免用原地修改表达切换或回滚。

### `KnowledgeBaseActivationEvent`

事件为 append-only，记录 `activate / rollback`、前后 Release、actor、reason、occurred_at
以及 CAS 的 `expected_row_version / resulting_row_version`。后者必须恰好递增 1；rollback
必须携带 `previous_release_id`。

`KnowledgeBase.active_release_id` 只能指向同 KB 的 ready Release；持久化写入和 Store 读取均须
fail closed，不能把 building/failed Release 投影为活动版本。

### Batch 4 activation request

```text
activation_event_id + kb_id + release_id
expected_active_release_id + expected_row_version
actor_id + reason
```

`activate` 的首次切换要求 `expected_active_release_id=null`；`rollback` 必须提供当前活动
Release，且目标必须已有成功 ActivationEvent。目标必须与当前指针不同。服务在生成事件前先通过
必需的授权 Port 绑定当前 actor 与 action，再重开实际索引/ProfileIndex 产物；Store 再在
单一写事务内重读全部持久化绑定和当前 KB/Document 安全状态。成功事件的
`resulting_row_version = expected_row_version + 1`，`retain_until >= occurred_at + 360 天`。
冲突返回稳定 activation conflict；目标或当前安全状态非法时不写 pointer、event 或 audit。

### `BaselineImportPlanV1`

```text
kb_id + expected_kb_row_version + inspected_at
items[] sorted by document_id
  -> job_id + document_id + display_name + media_type
  -> actual content_hash + byte_size + source_updated_at + enabled=true
plan_hash = canonical hash(schema, kb, expected row version, exact items)
```

`inspected_at` 是观察元数据，不进入 `plan_hash`；源状态不变时重复 validate 产生相同 token。
`apply` 需要计划和调用方显式给出的 expected plan hash。首次提交会重新 validate 当前源；若
exact plan 已完整提交，则精确回读既有 ContentVersion、Document 和 Revision 后幂等返回，而不
要求 legacy raw 永久保持在首次导入状态。成功只创建
Document、Revision 1 和 ContentVersion 1；Revision/ContentVersion 的最早保留期限为创建时刻后
360 天。它不会返回物理路径/backend ref，不会导入 legacy index/TableFact，不会创建 Profile、
Release、ActivationEvent，也不会移动活动指针。

命令行分为逐库 `validate --kb-id ... --output ...` 与
`apply --plan ... --expected-plan-hash ...`。不存在 bulk write；未提供显式 apply 时只能只读验证。

## ChangeJob

`KnowledgeBaseChangeJob.change` 是以 `change_type` 判别的闭合 union：

- `add_document`
- `replace_document`
- `rename_document`
- `delete_document`

`base_content_version_id` 只存在于 ChangeJob，避免 change spec 和 job 出现双真相源。
replace/rename/delete job 必须携带它，add job 必须为空；重命名后续仍必须生成新
ContentVersion。状态为
`queued / running / succeeded / failed / cancelled`，attempt 不得超过 `max_attempts`；失败只
保存 allowlisted code、message key、retryable 和可选 internal error ref。cancelled 必须有
`completed_at` 且不得携带 result/error；`updated_at` 不得早于 started/completed 时间。

管理端任务历史响应额外投影安全的 `target_document_id`，用于把成功的历史任务与当前文档目录
按文档身份合并展示；请求载荷、幂等键、内部错误引用和文件系统路径仍不得进入公开响应。

Batch 1 持久化把 `succeeded / failed / cancelled` 视为不可变终态。`retryable` 是安全错误分类，
不是绕过终态不变量的写权限；任务领取、重试和恢复协议在后续 Batch 单独定义。

进入 Batch 2 前冻结的重试规则是：中间可重试失败保持 `running`，下一次调用前递增
`attempt_count`，且不得填写终态 `completed_at/error`；只有次数耗尽时才允许以
`retryable=true` 进入 `failed`。不可重试错误可立即失败。终态 Job 不得原地重开；跨进程领取、
租约和崩溃恢复由 Batch 7 定义。

ProfileDraft 与其他版本对象均通过持久化 Port 保存。除共享 ProfileIndex 外，读取签名必须为
`(kb_id, object_id)`，写入签名必须为 `(kb_id, DTO)`，适配器发现归属不一致时 fail closed。
ChangeJob Store 的 create/get/get-by-idempotency-key 同样显式接收 `kb_id`。
ActivationEvent 不允许独立写入；Batch 4 只可通过原子 CAS 激活接口同时更新活动指针并追加
事件。

### Batch 2B Change Service 约束

- `add_document` 的 Job 仍按 v1 合同不携带 base ID；Store 在执行事务中继承当时 latest ready
  ContentVersion，并以该 head 做 CAS。因而第二次及后续新增会确定性保留全部未变化 manifest item。
- replace/rename/delete 的 `base_content_version_id` 固定其输入版本；head 已变化时任务安全失败，
  不从新 head 猜测或覆盖。跨进程幂等竞态返回已有 Job 时，执行方必须重新加载该 Job 的 base，不能
  继续使用本地预检得到的版本。
- 非空 legacy KB 若尚无 baseline ContentVersion，任何 Flag-on 写在 Blob/Job/版本零写入前返回
  `KNOWLEDGE_BASE_BASELINE_REQUIRED`；空 KB 的首次 add 是唯一允许的无 base 创建。
- 同一 `(kb_id, idempotency_key)` 的相同类型化请求返回原 Job；语义不同的重用返回
  `KNOWLEDGE_BASE_CHANGE_IDEMPOTENCY_CONFLICT`。请求的完整绑定是与 Job 同行保存的 SHA-256
  fingerprint（包括 media type），不依赖可投递或可清理的审计 outbox；幂等键在不同 KB 间彼此
  隔离，私有 fingerprint 不出现在返回 DTO。
- 终态 Job 的相同请求重放与不同请求冲突判定先于当前 KB active/emergency 检查，保证结果稳定；仅
  非终态重试和新任务重新执行实时准入。新 Job 的 request binding 事务本身也重验无-head legacy
  baseline，失败时不得留下 Job 或 outbox。
- 成功事务同时冻结 Revision、ready ContentVersion 与 manifest，并完成 Job；删除还在该事务中
  写 `tombstoned_at`。事务取得写锁后必须重验 KB active/emergency 状态，并在无 head 时重验 legacy
  baseline 条件。Blob、旧 Revision、旧 ContentVersion、旧索引和活动 Release 均不删除或改写。
- 中间 retryable 错误不进入 Job `error`，仅写 payload-free 的 attempt outbox 记录；达到
  `max_attempts` 后才允许 `failed(retryable=true)`。所有 `release_op` outbox payload 均符合现有
  `AuditRecord`，不含异常原文、SQL、路径、凭据、文件名、media type 或客户 bytes。SQLite 临时操作
  失败由适配器转换为 `KNOWLEDGE_BASE_CHANGE_TEMPORARY_FAILURE`，不得被固化为不可重试失败。
- `KnowledgeBaseDocumentAdmissionReader.inspect_document_admission_state(kb_id, document_id)` 返回
  KB status/migration/emergency 与 Document missing/active/disabled/tombstoned/emergency 的只读状态。它不
  自行作准入决定。调用方必须显式 allowlist，任何读取异常均拒绝。

### Batch 2A Revision Blob 约束

- `save_revision_blob(kb_id, bytes, expected_content_hash?)` 返回服务端内部的
  `StoredRevisionBlob(storage_ref, content_hash, byte_size, path)`；公开合同只持久化不透明
  `storage_ref`、hash 和大小，`path` 不进入 API DTO。
- `storage_ref` 仅接受规范形状 `sha256/<2位前缀>/<64位小写hex>`，调用时仍必须同时提供 `kb_id`
  与期望 hash。跨 KB 读取、伪造 ref、磁盘篡改、link/reparse 或多 hardlink 一律拒绝。
- 同 KB 同内容重复保存返回同 ref 且不改写 mtime；同地址不同字节永不覆盖。legacy 文件写入与
  Revision 物理根隔离，legacy overwrite/delete/delete-kb 不能改变或删除 Revision Blob。

### Batch 2C HTTP 与准入约束

- Flag-on 的 upload/replace/rename 返回现有 `IngestionJob` 兼容投影加
  `change_job_id/content_version_id/idempotency_key`，状态为 `pending_activation`；这只是候选，不代表
  已摄取或已激活。响应头回显 `Idempotency-Key`。candidate GET/log 不返回 idempotency key。
- Flag-on 写、candidate GET/log 和直接 TableFact GET 要求认证；授权为 admin 或精确 KB owner，
  owner 为空时仅 admin。跨 KB 或 legacy/candidate 的同 job ID 歧义返回
  `KNOWLEDGE_BASE_CHANGE_JOB_SCOPE_AMBIGUOUS`，错绑/畸形 Store 返回统一 503。
- Flag-on delete 由管理员入口创建 delete ChangeJob，在事务内 tombstone；不物理删除原文、旧向量、
  TableFact、Revision、旧 ContentVersion 或 legacy Job。reprocess 创建 replace ChangeJob，并从当前
  manifest 绑定的不可变 Revision Blob 读取原文，不依赖 legacy ingestion job/raw file。文档
  enable/disable 创建 `set_document_enabled` ChangeJob，只修改候选 ContentVersion manifest 的
  `enabled`。停用提交成功后立即从可检索范围移除。启用和恢复只允许访问活动发布中已启用的内容，新修订须发布后才能检索。
- Release 文档的 download/chunks/delete/reprocess 管理动作必须显式携带 `kb_id + document_id`；
  download 只返回当前 ContentVersion 绑定且 hash 校验通过的 Revision Blob，chunks 只读取当前已激活
  Release 验证过的 document-index artifact。未指定 `candidate_revision_id` 时，候选文档尚未激活返回
  `KNOWLEDGE_BASE_DOCUMENT_PENDING_ACTIVATION`。管理员可显式传入 `candidate_revision_id` 预览当前候选修订，
  服务校验原文件和修订绑定后在本地解析并切片，响应沿用 `FileChunksResponse`，预览中的
  `text_preview` 包含完整切片内容。预览跳过 OCR 服务、向量写入和表格映射，需 OCR 的文件返回
  `KNOWLEDGE_BASE_CHUNK_PREVIEW_REQUIRES_OCR`。预览与发布后的检索索引状态独立。
- 实时文档准入要求状态结果精确绑定请求 `(kb_id, document_id)`、migration 只能是
  `legacy/release_v1`，且 callback 必须返回字面量 `True`。legacy Document 仍叠加旧 enabled；
  release-v1 的 active Document 不依赖 legacy FileStore。release-v1 缺行、停用、tombstone、emergency、
  deleted KB、空白/跨库 ID、依赖缺失或读取异常拒绝。
- Flag-off 的旧 HTTP DTO、SSE、上传/替换/删除和查询行为不变。本批不修改 `active_release_id`。

### Batch 3 候选构建合同

- 远程 Embedding 候选构建请求必须提交 `model_access_snapshot_id` 与 `network_mode`。服务端只接受
  已冻结且绑定唯一 `embedding` 用途的模型快照；调用方不得提交模型地址、密钥或自报 fingerprint。
  每个文档发送前重新校验当前 Session、权限、KB head、ContentVersion manifest、Revision hash，
  以及精确到来源版本、目的地版本和用途的活动外发许可。OCR 若由同一候选构建触发，必须另有
  `ocr` 用途许可；Embedding 许可不能代替 OCR 许可。
- 文档索引和 TableFact 索引以同一个 ready ContentVersion 为唯一输入，产物分别精确携带
  `kb_id/content_version_id/content_manifest_hash/artifact_hash` 及 count/document set。文档产物还携带
  embedded count 与 smoke document set。unknown document 由 Validator 根据实际集合差计算。
- 两个索引版本的 ready/failed 终态成对原子持久化；空 manifest 的合法结果为 0 chunk、0 fact。
  服务端可按版本 ID 在重启后重开并复验物理产物，但公开 DTO 不暴露 backend ref、collection 或路径。
- TXT 或 Markdown 无法可靠解码时，候选索引记录 `DOCUMENT_INDEX_TEXT_DECODE_FAILED`。
  构建或发布操作返回 HTTP 409 和 `detail.code=KNOWLEDGE_BASE_TEXT_DECODE_FAILED`，提示检查原文并另存为 UTF-8。
- XLSX 普通区域存在独立表迹象且边界证据不足时，候选索引记录
  `DOCUMENT_INDEX_XLSX_TABLE_BOUNDARY_REVIEW_REQUIRED`，当前生效版本不变。构建或发布操作返回 HTTP 409 和
  `detail.code=KNOWLEDGE_BASE_XLSX_TABLE_BOUNDARY_REVIEW_REQUIRED`，在 `detail.message` 中提供文件、工作表和疑似区域。
- ProfileIndex 产物必须精确列出每个 `(kb_id, profile_version_id, profile_hash)`，并绑定 embedding
  fingerprint。只允许人工批准的 ProfileVersion；相同 profile ID 在不同 KB 中仍是不同成员。
- Release ready 前必须重读并验证 ContentVersion、DocumentIndex、TableFactIndex、ProfileVersion、
  ProfileIndex、所有 manifest Revision/Document 及实际产物。任一错绑、非 ready、未知文档、部分
  embedding、tombstone/emergency、smoke 或 hash/count 漂移均 fail closed。
- 候选构建从统一 `started_at` 起最多 4 小时，最终 ready 的保留期至少为 `ready_at + 360 天`。
- 模型快照激活前重新运行固定连接探针，再校验全部目标候选的 snapshot/fingerprint 绑定并执行
  CAS。任一步失败都保持或恢复原模型与原 KB Release 指针，不允许部分切流。

### 显式 Release 构建操作入口（2026-08-17 收口 Batch 1）

管理面只接受服务端认证的当前 Session，并提供五个显式动作：创建 Profile Draft、以精确
`profile_draft_id + expected_profile_draft_hash + human_confirmed=true` 发布 ProfileVersion、为精确
ContentVersion/manifest hash 构建 document 与 table-fact 候选、为批准画像构建共享 ProfileIndex、以
五类逻辑版本引用构建候选 Release。请求不得携带 actor、版本号、时间、保留期、embedding fingerprint、
collection、backend ref 或物理路径；ID、编号、时间、保留期与 fingerprint 均由服务端产生。
每个逐 KB 写入或构建请求都必须显式携带 `expected_active_release_id + expected_row_version`；
服务端认证 Session 是 actor 的唯一来源，并在最终写事务内再次校验同一 KB head。
CLI 对 active head 使用互斥必选项：`--expected-active-release-id` 或
`--expect-no-active-release`，禁止把省略参数解释成 `null`。
创建 Draft 的安全响应会额外返回服务端计算的 `draft_hash`；人工操作者必须把该值原样作为
`expected_profile_draft_hash` 提交，不能自行重写 Draft 后发布。

每个最终 SQLite 写事务会重新读取当前 User、精确 AuthSession、KB owner/admin、emergency 状态、
`active_release_id` 与 `row_version`，并在同一事务分配版本号。任一漂移均拒绝且不写终态候选。构建入口
只写不可变 Draft/ProfileVersion/index pair/Release candidate；不会调用 activate/rollback，不修改 active
pointer、row version 或 ActivationEvent。CLI 的敏感命令只能从调用者指定的环境变量读取服务端 Session
token，并只连接 loopback origin；不接受自报 actor、`--all` 或部署 API key 代替当前 Session。
  相同 ID 与相同请求只返回原终态；相同 ID 不同请求冲突。Batch 3 没有激活 API，不改变活动指针。

### 页面一键发布

2026-11-05 管理状态投影修复：当前活动版本与候选改动分别呈现。有 active Release 且存在新候选时显示“已发布 · 待更新”；候选 enabled 开关不冒充当前已生效的检索开关。发布状态不能代替账号授权或索引健康检查；并发读取的 active/candidate 身份不一致时显示状态未知。

`knowledge-base-document-catalog.v1` 增补可选、缺省为空的 `duplicate_content_groups: string[][]`。每组只包含同一获准 KB 当前清单中内容 hash 相同的至少两个文档 ID，顺序确定；不同名字不影响内容匹配，同名而 hash 不同不算重复。管理页仅提示核对历史副本，不自动删除、停用或激活，不改变现有新上传同内容拒绝机制，也不跨 KB 或授权范围合并。该字段不含正文、存储路径或连接信息。

管理页面通过 `GET /api/admin/knowledge-base-operations/kb/{kb_id}/publish-readiness`
读取服务端观察到的活动 Release、row version、`candidate_content_version_id`、
`candidate_content_manifest_hash`、候选/活动文档数和首次画像要求。随后可调用
`POST /api/admin/knowledge-base-operations/kb/{kb_id}/publish`，回传相同的 expected pointer 与
row version，并必须把候选身份回传为 `expected_content_version_id + expected_content_manifest_hash`。
服务端在创建任何产物前及进入构建前再次读取候选身份，任一漂移均以 workflow conflict 拒绝且不创建产物。
应用服务只编排现有的 Profile、candidate indexes、Release validate 与 activate
入口，不新增活动指针写旁路。

首次发布必须携带人工确认的画像；已有活动 Release 时复用其已批准 ProfileVersion 与
ProfileIndexVersion。任一步骤失败都不得切换活动 Release。页面和 API 不要求调用者提供
ContentVersion、DocumentIndexVersion、TableFactIndexVersion 或 Release ID。

管理员仅更新已批准画像时走[单库画像索引更新](knowledge_base_profile_routing_v1.md#单库已批准画像更新2026-12-16)，再执行原有的构建、验证和激活接口。一键发布候选内容的行为不变。

### 已发布内容首次补审文档主题（2026-12-16）

管理员调用原有 `POST /api/admin/knowledge-base-operations/kb/{kb_id}/publish`，仅在
`publish-readiness` 返回 `up_to_date`、已开启逐文档主题审核且当前发布没有主题或日期审核时，
可以只传非空的 `document_topics` 补审。保留原有四个 `expected_*` 前置条件、模型快照、
网络模式和原因。不传首次画像及日期。每项必须精确对应启用文档的 ID、修订 ID 和内容哈希，
主题列表必须经人工确认、排序、去重。知识库画像和模型建议均不自动成为文档审核。

服务端重开原发布的文档和表格事实索引，沿用画像及画像索引，不重新解析文档或请求模型。
新发布通过原有发布校验，绑定不可变的 `release-document-review.v2`，再校验和 CAS 激活。
审核记录保留实际操作者和时间，不写入业务日期或改动旧发布。已有审核、文档或指针漂移、
索引不可读等条件均阻断切换。普通无改动请求仍返回无待发布内容。需要回退时使用原流程
校验并重新激活先前发布，历史审核随原发布保留。

### 已发布原件首次补审标题（2026-12-17）

经负责人确认，管理员可在相同的发布接口单独提交 `document_title`。对象包含
`document_id`、`revision_id`、`content_hash` 与 `alias`，本次仅接受一个完整标题。
沿用上述首次补审的四个前置条件、管理员权限、活动模型快照、网络模式和既有
`FF_V2_KB_DOCUMENT_TOPICS_V1` 开关。要求发布内容未变化、未有任何既存审核记录、
文档已启用、修订和内容哈希一致。不得同时提交主题、日期、首次画像或新增内容。
同库其他文件名或主文件名冲突时拒绝发布。现有主题补审也不能覆盖标题审核。

新发布沿用原内容、两个索引、画像及画像索引。不可变的 `release-document-review.v4`
记录 `title_entries`、实际审核人及时间，绑定发布与清单哈希。标题不产生主题或业务日期。
仅在授权范围内按活动发布读取审核，核验清单和审核哈希后，用文档 ID、修订及内容哈希
投影 `AuthorizedDocumentIdentityV1.reviewed_title`。无审核时省略该字段，旧版本散列保持原样。
路由还须排除跨库重名。关闭开关后不投影受审标题，回退旧程序前须先校验并切回旧发布。

## 保留期限

Revision、ContentVersion、DocumentIndex、TableFactIndex、批准的 ProfileVersion、共享
ProfileIndex、Release 和 ActivationEvent 必须携带时区感知 `retain_until`。创建者按各对象
的创建/批准/ready/事件基准时间加 360 天生成 deadline；DTO 至少校验 deadline 不早于对应
基准。deadline 是进入受控 GC 评估的最早时间，不是自动删除时间；Citation 的同类字段在
Batch 6 定义。

### `KnowledgeBaseGcPlanV1` 与 GC 执行合同（Batch 7B）

`KnowledgeBaseGcPlanV1` 不进入公开 API/SSE。它包含 `kb_id`、`release_id`、Release manifest
hash、`observed_at`、请求保留窗口、排序的全部 lineage deadline、仅限文档索引和 TableFact
索引的 exact artifact ID/hash，以及排序的 blocker code。除 `observed_at` 外，这些字段共同生成
canonical `plan_hash`。计划生成和执行授权必须分别在数据库事务中重建现有 Release DTO 并调用
同一 `validate_release_bindings` 语义；canonical manifest 的数量/连续 ordinal/hash、两类索引的
content-version/manifest 绑定或共享画像成员任一畸形都拒绝。

默认操作是 dry-run 且不写数据库。候选必须同时满足：Release 非 active、全部 deadline 和请求保留
窗口已过、无 queued/running ChangeJob、无其他 Release 共享引用、无 ActivationEvent、Evidence 或
私有 Citation 引用。CLI 不解析应用默认数据库：必须显式提供已存在的 SQLite URL；执行还必须提供
actor、reason、expected plan hash，并在同一写事务内重验计划。审计只保存安全 ID/hash/count/code。

`KnowledgeBaseGcExecutionV1` 和 collector receipt 的 `physical_deletion_performed` 均为
`Literal[False]`。Batch 7B 没有生产 collector；无 collector 的 execute 是带审计的 typed refusal，
collector 回执错绑或失败也不能声称删除。首版只闭合候选、授权和零删除确认协议，不删除数据库
lineage。真实硬删必须等待后续 GC reservation/fence Gate，证明并发请求、活动指针、事务重验、
外部产物删除及崩溃恢复之间的安全性。

### 文件归档与单文件检索隔离

版本管理开启时，管理页用 `POST /api/admin/kb/{kb_id}/files/{file_id}/archive`
提交归档，沿用 delete ChangeJob 和 Idempotency-Key。版本管理关闭时此专用入口返回 409。
旧版未迁移文件的原始删除接口保持原语义，界面单独标注不可撤销。

- `GET /api/knowledge-bases/{kb_id}/deleted-files?offset=0&limit=50` 列举可见归档，
  返回文件 ID、文件名、时间、来源内容版本及 `purging`。分页上限 100。
- `POST /api/knowledge-bases/{kb_id}/files/{file_id}/restore?source_content_version_id=...`
  校验当前归档版本、内容冲突、修订和原件哈希，恢复到候选清单。列表和恢复沿用库管理权限及归属校验。
- 归档与彻底删除使用管理员路由。`POST /api/admin/kb/{kb_id}/files/{file_id}/purge`
  要求 JSON 字段 `confirm_name`、`source_content_version_id` 与当前归档完全一致。
  需迁移 `20261217_0065`。当前发布仍引用、未满既有 360 天最低保留期、历史证据引用、
  共享原件、关联旧版任务或构建中等情况均拒绝清理。清理开始前持久化文件身份，
  中断后只能继续清理，禁止恢复。完成后原件、目标文件的向量和表格事实、对应已过期且
  可释放的旧索引描述文件清除，保留不可变版本元数据、归档标记和审计回执。不能从归档恢复。

请求内 `KnowledgeBaseSnapshotRef.excluded_document_ids` 固定活动清单中已归档、已停用或
紧急禁用的文档，非空时参与快照哈希。完整清单与索引仍须通过完整性校验。
全库查询在候选打分前缩小检索范围，表格和文档别名沿用同一范围。没有可用文件时
从可读目录移除。显式限定文档的请求、在途请求的权限复查仍须满足原范围。
此规则不改变发布校验，不能跳过构建失败的文件并自动发布残缺版本。

### 归档知识库清理

管理员从[已归档列表](knowledge_base_owner_contract.md#permanent-removal)提交整库清理。
此入口独立于单版本 GC，原有 CLI 和零删除回执合同保持不变。清理要求 SQLite
迁移 `20261216_0063`，并校验管理员身份、归档版本与二次输入的原 ID。

归档保留历史版本和文件，停用检索、发布及现有授权的运行时投影。恢复只适用于
`archived` 状态。活动发布指针、激活事件、业务日期审核、有效关联授权、默认库设置、
未完成任务、共享索引、证据及会话引用会阻止清理。已发布且仍有激活记录的库只能归档。
各版本按既有 360 天最低保留期及实际期限检查。每个 Release 还须通过现有 GC 绑定校验、
请求窗口与引用检查。未产生版本的空库不额外设置等待期。

首次检查在 SQLite 写事务内生成清理清单，持久化目标摘要、文件标识、画像索引 ID、
管理员和开始时间，再将库置为 `purging`。第二个写事务内重新检查版本、引用和清单，
只有该事务中的 `purge_commit` 状态允许删除预约范围内的版本记录。清理所有权明确的文件、
版本、向量、表格事实、索引和处理记录后，写入完成时间和审计发件箱，留下 `deleted` 占位。
清理中断时数据库事务回滚，已移除的文件无法恢复。预约仍保留，禁止恢复或复用 ID。
重试允许文件已经不存在，出现新文件、文件被替换或版本清单变化时停止并要求管理员核查。

## 请求快照

### `KnowledgeBaseSnapshotRef`

固定一个授权 KB 的完整版本链：Release、ContentVersion、文档索引、表格事实索引、画像和
共享画像索引，并记录 release manifest hash 与捕获时 KB row version。V1 的
`migration_state` 只能为 `release_v1`。

Registry 中 legacy KB 的 `active_release_id` 必须为空；`migration_state=release_v1` 的 KB
必须已有活动 Release 指针。

### `AuthorizedKnowledgeBaseCatalogSnapshot`

| 字段 | 约束 |
| --- | --- |
| `snapshot_id` | 请求级快照 ID |
| `request_id` / `trace_id` | 兼容期内必须相等 |
| `scope_grant_id` / `scope_grant_hash` | 精确绑定授权决策 |
| `knowledge_bases` | 按 `kb_id` 排序唯一，只能包含 Release v1 |
| `captured_at` / `expires_at` | expires 必须晚于 captured |
| 序列化大小 | 最大 512 KiB，不含文档正文 |

普通聊天主链先从 ScopeGrant 内解析 `EligibleKnowledgeBaseSet`，再构造排序、去重的精确
候选 `RetrievalTargets`。普通不可运行状态（PENDING、SPLIT_REQUIRED、EXCLUDED、emergency、无
ready Active Release 或不可重开的派生产物）只从 Eligible 集合排除；lineage/binding 错绑、授权
或会话失效继续 fail closed。`RetrievalTargets` 当前等于全部 Eligible KB，最多 10 个；超过 10 个
明确拒绝，不能静默截断。

Snapshot 只读取 `RetrievalTargets`，并在读取前验证它是 ScopeGrant 的排序唯一子集；返回 KB 集合
必须与 targets 完全一致。每个 KB 独立固定自己的 Release、ContentVersion、DocumentIndexVersion、
TableFactIndexVersion、ProfileVersion 和 ProfileIndexVersion，因此多 KB 不要求共享同一个
ProfileIndexVersion。语义选库启用时，selector 只重开这些精确索引并校验所有 artifact 使用同一
embedding fingerprint，以及每个候选精确匹配 Snapshot 中的 ProfileVersion；随后在授权候选内
选择最多 3 个执行目标。语义选库关闭时，执行目标仍等于全部 1–10 个 Eligible KB。资源选择、
Answer、Retrieval 与 Planner 传递同一组 snapshot refs；文档集合
和表格事实都从快照指定的不可变 descriptor 解析。检索期间不得重新解析 active index、读取当前
可变 table-fact 仓库或回退 `kb_default`。

Execution 对 1–10 个 targets 使用一个请求内有界队列，最大并发为 3，但不会只执行前三个。
结果按 targets 的治理顺序收集，不按线程完成顺序排序。每个目标产生内部状态 `SUCCESS`、
`NO_HIT` 或 `OPERATIONAL_FAILURE`；只有带 Evidence 的 `SUCCESS` 进入一次全局 RRF。
`NO_HIT` 保留在 searched 范围，但不进入 RRF，也不计入 unavailable。

只允许 timeout、向量查询后端暂时不可用和受控 read failure 作为普通部分失败。它们只能公开为
`partial_result=true` 与失败源数量，并追加一次通用限制；不得公开失败 KB、异常文本或物理引用。
会话/身份/角色/能力/部门/Grant/emergency、Scope/Target/Snapshot/Release、lineage/artifact/
Citation 错绑以及未分类异常必须整单 fail closed。当前授权在打开检索后端前和进入 RRF 前各重验
一次，Delivery 前继续复用既有 Citation Guard。全部普通失败、全部无命中或部分失败后剩余目标
全无命中时，不调用生成模型。

checkpoint/state 只保存快照 `ArtifactRef`；普通 Trace 只记录 namespaced ref、SHA-256 hash、
KB 数量与耗时，不记录 KB ID、Release/Profile 详情、物理 collection 或表格事实。公开 SSE 与
`ResourceDescriptor v1` 形状保持不变，其中 `ResourceDescriptor.release_id` 仍表示应用运行版本，
不得改写为 KB Release ID。

## 兼容说明

- KB Release ID 不写入应用级 `RuntimeRef.release_id`。
- Citation 前端展示不变；完整版本链留在服务端 Evidence/CitationCatalog。
- Batch 6 的 `KnowledgeBaseEvidenceLineageV1` 对 chunk 与 table-fact 使用互斥的来源身份：
  chunk 必须绑定精确 DocumentIndexVersion 与 `chunk_id`，table-fact 必须绑定精确
  TableFactIndexVersion 与 `table_fact_id`。候选索引 inspection 同时冻结排序唯一的
  `chunk_ids`；检索返回不属于该集合的 chunk 必须拒绝。
- 同一原始 ScopeGrant 和服务端冻结的 `source_id + kb_id + document_ids` 贯穿三次实时复核：
  打开物理索引前、ToolResult 进入 Evidence 前、Delivery 消费全部 Citation 前。检查同时绑定
  请求的确切 `auth_session_id/identity_version`；撤权、会话撤销、tombstone、KB/文档 emergency
  或状态读取失败均整次拒绝。普通 active Release 切换不属于紧急状态，不刷新既有请求快照。
- 服务端 `ServerCitationCatalogV1` 以 Evidence Bundle ref 和 `evidence_id` 闭合公开 Citation
  与私有 lineage。私有资料写入独立 `private_server_citation_catalogs` 表，`retain_until` 至少为
  `created_at + 360 天`，支持重启复现且禁止更新/删除；不得写入公开 EvidenceRow、SSE 或前端 DTO。
- 开启 pinning 时只允许 governed Document Primary；hybrid/其他知识库旁路在首个 AnswerDelta、
  Citation 或消息持久化前拒绝。公开 SSE/Citation 形状保持不变。
- 请求固定能力由 `FF_V2_KNOWLEDGE_BASE_SNAPSHOT_PINNING` 控制，typed 默认值为 `false`；开启
  依赖 SQLite schema `20260816_0026`、Release pipeline、QueryEnvelope、Goal/RoutePlan、
  ScopeGrant、动态 KB 目录、授权资源路由、Document Primary、实时 AccessGuard 和私有 Citation
  Catalog store。关闭并重启 API 恢复原检索路径，不删除 Release、候选产物或审计资料。
- V1 开启后只接受已激活的 `release_v1` KB。没有活动 Release 的 legacy KB 会按设计拒绝，
  不允许通过 feature flag 静默回退。
- Batch 1A 不创建配置项。首次接入真实行为时使用默认关闭的
  `FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE`，并同步 `.env`、example 和 YAML mirrors。
- 第一版为单租户；合同不新增未经证实的 tenant/workspace 字段。
