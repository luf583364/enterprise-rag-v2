# 任务 4：聊天附件目录与“我的附件”执行计划 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 为当前账号建立跨现存会话的附件目录，支持查找、预览、下载和删除；附件随来源会话删除，同时将目录、文件和检索索引的存储职责拆开。

**Architecture:** 复用 SQLite、既有 `ChatAttachmentStore` 协议、任务 3 上传处理和会话授权。附件目录属于聊天资源管理控制面；问答仍沿 `Query Routing -> Execution -> Evidence -> Analysis -> Delivery`，检索继续限定原会话，前端只消费安全 DTO。

**Tech Stack:** Python 3.11、FastAPI、Pydantic v2、SQLAlchemy/Alembic、SQLite、文件系统、pytest；Vue 3、TypeScript、Vue Router、Vitest。首版不增加第三方依赖。

---

## 1. 状态、范围与负责人已确认决定

- 编写日期：2026-09-08。状态：**已按负责人后续指令完成任务 4 实施和小范围定向验证，未提交**。实际执行记录见第 9 节。
- 来源：[渐进式重构任务包](E:/TraeWorkStation/enterprise-rag-v2/docs/plans/2026-09-07-frontend-refactor-task-bundle.md)任务 4；衔接[任务 3 执行记录](E:/TraeWorkStation/enterprise-rag-v2/docs/plans/2026-09-08-task-3-chat-attachment-async-jobs.md)。
- 2026-09-08 负责人确认保留规则：**“随会话一起删除，附件中心只汇总现存会话”**。
- 2026-09-08 负责人确认首版能力：**“首版只支持查找、预览、下载、删除；跨会话提问后续再做”**。
- **测试要求：只做任务 4 单功能、小范围定向测试，不运行全量回归测试。** 不运行全量 pytest、全量 Vitest、整套 evaluation、完整端到端巡检；全项目构建不作为本任务验收前置条件。
- 计划编写轮次只交付计划。负责人随后明确要求“执行任务 4”，本轮已实施业务代码、数据库迁移、附件元数据回填和本地开关配置；没有 Git 提交、合并或发布。
- 编写时所在分支为 `codex/security-remediation-20260905`，HEAD 为 `5d2e685c`；任务 1–3 及其他既有改动尚未提交。执行时重新核对，逐段编辑，不覆盖或清理这些改动。

### 1.1 首版完成后，用户看到的行为

| 场景 | 确定行为 |
| --- | --- |
| 打开“我的附件” | 汇总本人所有现存会话中已成功保存的附件，默认按上传时间倒序分页 |
| 查找 | 按文件名关键词、来源会话、上传日期筛选；提供状态筛选，不搜索文件正文 |
| 查看条目 | 展示名称、文件类型、大小、上传时间、来源会话和可用状态 |
| 预览 | 沿用图片、PDF、纯文本预览范围；其他格式提供下载，不引入 Office 转换服务 |
| 下载 | 下载原始文件；每次请求重新验证当前身份与来源会话 |
| 删除单个附件 | 确认后撤销全部访问，清理原文件、文本、清单、检索索引；原会话不能再用它提问 |
| 删除来源会话 | 会话及其附件退出用户目录；附件撤权和后续清理遵循第 4 节 |
| 处理尚未完成或失败 | 保持任务 3 在会话中的进度/失败展示，不将未发布文件作为可用历史附件 |
| 切换账号 | 清空当前页面数据、预览和请求状态；上一账号的迟到响应不能回填 |
| 用历史附件提问 | 首版不新增该入口；现有提问仍要求附件所属会话与当前会话一致 |

不纳入首版：跨会话复用/重新绑定、重新处理、批量删除、回收站、已删除会话附件保留、管理员查看所有附件、对象存储接入、自动正文检索、新配额计费或新的杀毒服务。

### 1.2 保留既有规则，避免引入未确认业务语义

- 单文件继续沿用现有 50 MiB 上限、后缀/MIME/签名校验和解析限制；不自行制定用户总容量、附件数量配额或自动过期时间。
- 账号停用或归档继续由现有身份系统撤销访问，不等同于删除会话，不自行清除其数据。
- 永久清除账号继续遵循现有“引用检查通过才能清除”的规则；新增目录及未完成清理记录应进入引用检查，不能绕过既有门槛。
- 不增加外部存储地域、加密服务或审计保留天数等政策。沿用现有安全和审计规则；将未来需要负责人定义的策略记为后续事项，不阻塞本次已明确的本地文件方案。

## 2. 已核对的代码现状与实施影响

| 已有位置 | 已确认事实 | 对本任务的要求 |
| --- | --- | --- |
| [领域协议](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/context/chat_attachment.py) | `ChatAttachmentStore` 已覆盖保存、原文/清单/索引读取、会话列表和删除 | 继续作为问答模块消费的边界，避免下游直接查询目录数据库 |
| [文件存储](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/storage/chat_attachment_store.py) | 每个 ref 一个目录；列表扫描整个存储根目录；metadata 最后写入 | 用户目录改走 SQLite 索引，保留原路径和 ref，迁移不搬动文件 |
| 同一文件中的读取/删除 | 下载和删除依赖 `read_owned`，会同时读取派生文本 | 原文件下载、删除不能因为缺少派生文本而全部失效；归属校验与内容读取分开 |
| [附件服务](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_attachment_service.py) | 同步、异步上传共用校验、解析和保存 | 保持一条处理实现，新增目录发布步骤，不重写解析链 |
| [任务 3 协调服务](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_attachment_job_service.py) | 先保存附件，再把 job 转为 ready；冲突时尝试删除已保存文件 | 目录不得在 job 成功前暴露文件；清理失败必须有可恢复记录 |
| [会话 API](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/sessions.py) | 先删除数据库会话，再尝试删除文件；文件失败只记录日志 | 改为事务内撤销目录访问、事务外清理文件，保留失败重试依据 |
| [会话仓储](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/persistence/sqlite_session_message_store.py) | 拥有实际删除会话的事务 | 撤权落在该事务中，覆盖直接调用服务/仓储的路径 |
| [容器装配](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py) | 当前文件存储先于 SQLite session factory 构造；多个附件工具共用存储 | 仅调整有关初始化顺序，所有入口注入同一套授权和存储实例 |
| [身份持久化](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/persistence/identity_store.py) | 永久清除账号会检查字符串引用，会话本身已有引用检查 | 补齐目录/待清理引用，不创建第二套账号生命周期 |
| [会话附件抽屉](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/dialogue/SessionAttachmentDrawer.vue) | 已有展示、确认删除和预览格式判断 | 保留会话入口，新增“我的附件”跳转；只抽取确实被两处调用的展示逻辑 |
| [对话页](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/views/DialogueView.vue) | 已有账号/会话切换、取消请求和任务轮询保护 | 新页面继承相同生命周期要求，不复制整个上传/轮询实现 |

编写时迁移 head 为 `20260908_0036`。计划中的下一迁移文件为候选命名，执行时必须确认 head 唯一并按实际情况调整。

## 3. 目标结构与最小契约

### 3.1 职责与依赖

```text
“我的附件”API ── 当前身份 + 来源会话授权 ── 附件目录服务
同步上传 / 任务3异步上传 / 原会话附件操作 / 附件工具
                        │
              统一 ChatAttachmentStore 门面
                ├── CatalogRepository：SQLite 元数据、发布、撤权、分页
                ├── BlobStore：原文件、文本、清单；文件系统首版实现
                └── IndexStore：独立检索索引；文件系统首版实现
```

- `attachment_ref` 保持稳定，来源会话不改变。首版一个附件只属于一个会话，用一个 `source_session_id` 字段表达，不增加多对多绑定表。
- 不把原文件或提取文本存成 SQLite BLOB；也不把附件导入知识库向量集合。
- 只定义实际使用的窄协议：目录查询/生命周期，文件 put/read/delete，索引 write/read/delete。用现有依赖注入选择实现，不建设插件平台。
- 现有知识库 `file_store.py` 带 `kb_id` 和文档版本职责，不直接套用于个人附件。不为本任务改写知识库所有权模型。
- 附件工具继续通过 `ChatAttachmentStore` 读取；模型指纹、manifest/chunk hash、owner/session binding 的校验保持唯一实现。
- 不改变 QueryEnvelope、RoutePlan、Evidence、CitationItem 或问答 SSE。新目录 API 是独立 HTTP 合同。

### 3.2 SQLite 目录记录（实施前写入 ADR 和内部类型）

建议新表 `chat_attachment_catalog`，记录下列最小字段：

| 字段组 | 字段及约束 |
| --- | --- |
| 身份 | `attachment_ref` 主键；`actor_id`；不可变 `source_session_id` |
| 安全展示 | `file_name`、`content_type`、`source_type`、`size_bytes`、`content_truncated`、`created_at`、`updated_at` |
| 文件定位 | `blob_provider`、服务端生成的不透明 `blob_key`、原文件 `content_sha256`；绝不输出给浏览器 |
| 生命周期 | `state: staging / ready / unavailable / delete_pending / deleted`，`revision` 用于条件更新 |
| 清理恢复 | `delete_requested_at`、`last_cleanup_error_code`、`cleanup_attempts`；仅存安全错误码 |
| 任务衔接 | 可空 `source_job_id`，仅追溯，不能随 job 保留期结束而删除附件 |

- 按 `(actor_id, state, created_at, attachment_ref)` 和 `(actor_id, source_session_id, created_at, attachment_ref)` 建索引。文件名首版在当前账号结果内做参数化关键词过滤，不新增全文检索设施。
- `source_session_id` 保留为清理依据，不使用会话删除级联直接抹除目录。所有用户查询必须 JOIN 仍存在且 `owner_actor_id` 相同的会话；目录孤儿不代表可访问资产。
- 用户列表只返回 `ready / unavailable`；`staging / delete_pending / deleted` 永不进入列表。`unavailable` 表示原文件缺失/损坏等已确认故障，允许所有者删除；单纯索引过期不使原文件不可下载。
- 不建立用户外键来错误排除现有 API-key actor 命名空间；沿用当前身份解析，禁止前端指定 `actor_id`，管理员身份也不能借此查询他人附件。
- 生命周期变更与审计记录同事务提交；优先复用现有 `UserActivityRow` 写入能力。若需复用辅助函数，只抽取最小会话内写入函数，不新增通用审计框架。
- 删除成功后去除文件名等非必要展示字段，表约束允许 `deleted` 行将这些字段置空，保留最小撤权标记和清理/审计依据；不得自动清除撤权标记导致旧文件被回填复活。最终保留/清除政策沿用项目规则，新增期限另行决策。

### 3.3 HTTP 与共享 DTO（拟定 v1）

新路由使用 `/api/chat/attachment-assets`，避免与任务 3 的 capability、jobs 和 `/{attachment_ref}` 路由混淆。

| 方法和路径 | 输入与输出 |
| --- | --- |
| `GET /capability` | 已认证调用返回 `{ schema_version: "chat-attachment-catalog.v1", enabled: boolean }`；不扩展任务 3 的 upload_mode DTO |
| `GET /` | `q`、`session_id`、`created_from`、`created_to`、`status`、`cursor`、`limit`；返回 `schema_version, items, next_cursor` |
| `GET /{attachment_ref}` | 返回本人现存来源会话内的单条安全元数据；供刷新与深链接使用 |
| `GET /{attachment_ref}/content` | `disposition=inline/download`；重新授权后读取原文件，下载名称经安全编码 |
| `DELETE /{attachment_ref}` | 撤权成功后尝试清理；全部清理完成返回 204，仍待清理返回 202 和固定安全状态 |

条目 DTO 固定为 `attachment_ref, file_name, content_type, source_type, size_bytes, created_at, source_session_id, source_session_title, status`；不暴露 actor、目录路径、provider key、文件哈希、解析文本、索引和内部错误。

- `limit` 默认 20、上限 100；日期采用明确带时区的 ISO 输入，约定起点包含、终点不包含；文件名 `%`、`_` 按文字处理并参数化，关键词长度有界。
- 游标承载稳定排序键 `(created_at, attachment_ref)` 及筛选条件指纹；解析有界、校验格式，不能覆盖当前 actor 或过滤条件。翻页每次重新授权，不把游标当权限凭证。
- 列表只统计当前账号范围，不返回跨账号总数。会话标题从当前会话读，改名后生效，不复制成第二事实源；未命名会话显示“未命名会话”。
- 未登录 401；他人/不存在/已撤销的内容读取统一 404；明确不存在的原文件返回安全不可用结果；存储短暂故障返回 503，不伪装成空列表或永久丢失。
- 删除重复请求对同一所有者幂等；仅删除接口可识别本人撤权标记，他人始终 404。
- 内容响应使用 `Cache-Control: no-store`、`X-Content-Type-Options: nosniff`。Markdown 作为纯文本；HTML/SVG 不作为活动页面渲染，PDF 沿用受限预览方案，不增加脚本执行能力。

## 4. 发布、删除与恢复的一致性

### 4.1 上传发布：不能仅因文件写完就进入目录

1. 在短事务内验证现存来源会话，分配 ref 并登记 `staging`；通过一次服务端生成的定位写入文件。文件 I/O、解析、哈希计算不放在 SQLite 写事务中。
2. 同步上传：文件完整落盘后，短事务复核会话、actor 和目录 revision，将目录转为 `ready`，再返回原有 201 合同。
3. 异步上传：保存候选附件保持 `staging`；任务 3 的 job `ready`、目录 `ready` 和事件写入必须在**同一个 SQLite 事务**提交，再由轮询返回 ref。
4. 在既有 job store 增加窄的终态发布方法，复用目录仓储的会话内更新函数；job 服务只依赖领域协议，不直接导入表。保留同步 `upload` 外部行为，不改变 job 状态枚举、进度或 HTTP DTO。
5. 任务取消、deadline、revision 冲突或会话删除抢先发生时，禁止 ready；候选行转 `delete_pending`，按同一清理流程处理。即使删除文件失败，也不能留下可读的孤儿。
6. 进程崩溃遗留的 `staging` 由有界维护命令检查任务/租约和存储结果后收敛为待清理；不得仅按“启动时仍为 staging”误伤正在执行的 worker。

### 4.2 删除：先撤权，再清理，不宣称失败的物理删除已完成

1. 单附件删除：同事务验证 actor、现存会话和 revision，标记 `delete_pending` 并记录审计，然后提交。
2. 删除会话：在现有会话删除事务中，将所属附件（包括 staging）标记待清理，再删除消息、job 和会话。目录保留清理依据，job 继续使用已有级联规则。
   对尚未回填的合法旧附件，删除前先在事务外枚举该会话的兼容元数据，再在事务内复核会话/归属并登记清理候选；不能删除会话后才尝试通过“现存会话列表”查找文件。无法确认归属的坏记录留在隔离报告，不猜测归属后删除。
3. 所有内容、清单、索引读取，包括旧会话 API 和附件工具，都通过统一门面校验会话有效性及目录撤权状态。关闭新页面开关也不能跳过该校验。
4. 事务外删除原文件、派生内容和索引；全部缺失也视为清理成功。部分失败保留待清理状态和安全错误码，支持重复执行，不重新公开文件。
5. 原会话删除接口保持 204 合同；清理失败写入持久记录与日志。附件中心单条删除若返回 202，提示“已移除，文件清理待完成”，不显示“原文件已彻底删除”。
6. 复用同一清理服务提供手工有界重试命令，每批限制数量、输出成功/失败统计。首版不增加定时调度平台、队列或持续轮询的清理 worker。
7. 删除中已开始的文件传输可能已经发出部分字节，不能收回；要求删除提交后新请求和未完成发布立即被拒绝，前端同时释放预览 URL。

### 4.3 索引与文件故障

- 原文件存在但文本缺失：原文件仍能下载，分析内容读取明确失败；不现场静默重新解析。
- 检索索引失效：沿用既有绑定校验与受控重建/拒绝路径，不放宽 owner/session，不复制知识库索引。
- 文件系统适配器必须验证 ref/key、规范化后的根目录归属以及符号链接/Windows junction 越界；删除前验证最终目标，不允许任意路径或递归跟随链接。
- provider 不可用：返回安全故障，重试/回滚仍保持权限边界；不在数据库授权查询失败后直接读磁盘。

## 5. 分步执行顺序

以下为依赖顺序；每步先补能证明行为的最小用例，再实现、运行该步骤小测、检查局部差异。默认不自动提交或合并，不启动任务 5/6。

### Task 4.0：冻结实施基线与 ADR（检查点 A）

**文件：**读取本计划第 2 节所列现有文件；新增 [附件边界 ADR（拟建）](E:/TraeWorkStation/enterprise-rag-v2/docs/decisions/2026-09-08-chat-attachment-asset-boundary-v1.md) 和 [目录 API 合同（拟建）](E:/TraeWorkStation/enterprise-rag-v2/docs/api/chat_attachment_catalog_v1.md)。

1. 核对当前分支、工作区差异、任务 3 真实实现和唯一 Alembic head；记录已有失败，保护任务 1–3 未提交内容。
2. 将第 1 节负责人结论逐条写入 ADR；将第 3–4 节作为待实施技术契约，说明控制面归属、授权边界、故障和回滚。
3. 列出统一存储门面的全部调用点，确认上传、原会话列表、预览/下载、删除、scope resolver、full-text/targeted tool 都在覆盖内。
4. 只运行第 6 节 B0 作为附件基线。若存在与任务 4 无关的问题，记录并隔离，不扩大修复范围。

**通过标准：**保留规则无待决项；无新增业务语义；若实现需要改变两个运行时层的契约，先返回 ADR 评审，不擅自扩大范围。

### Task 4.1：目录类型、数据表与窄存储协议

**新增：**

- [领域目录与存储类型（拟建）](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/context/chat_attachment_catalog.py)
- [目录仓储（拟建）](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/persistence/sqlite_chat_attachment_catalog.py)
- [目录迁移（候选文件名）](E:/TraeWorkStation/enterprise-rag-v2/apps/api/alembic/versions/20260908_0037_chat_attachment_catalog.py)
- [目录仓储测试（拟建）](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/tests/test_chat_attachment_catalog_store.py)
- [迁移测试（拟建）](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/tests/test_chat_attachment_catalog_migration.py)

**修改：**[表定义](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/persistence/tables.py)、[schema 门槛](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/persistence/db.py)、[身份引用检查](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/persistence/identity_store.py)。

1. 为同账号多会话分页、跨账号 404、无会话孤儿隐藏、相同时间稳定排序写最小仓储测试。
2. 建表、索引、约束及条件状态更新；提供可加入调用方事务的方法，不在仓储内部嵌套独立提交。
3. 增加暂存发布、撤权、待清理重试、删除幂等测试；审计记录不得包含原文、密钥或物理路径。
4. 在独立临时 SQLite 验证升级和空表降级/重升。非空目录的破坏性 downgrade 明确拒绝，不能抹掉撤权标记。
5. 更新 required head 和真实受影响的 exact-head 断言；按具体 node id 运行，不把迁移验证扩为全后端回归。
6. 将新增附件引用纳入永久清除账号检查，并用本任务文件内的小用例验证仍沿用既有阻断规则。

**通过标准：**目录授权不依赖浏览器传入 owner；迁移只有一个 head，文件内容未搬迁，SQLite 写事务内无文件 I/O。

### Task 4.2：抽离文件和索引适配器（检查点 B）

**新增：**[文件系统适配器（拟建）](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/storage/chat_attachment_providers.py)、[目录存储门面（拟建）](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/storage/catalog_chat_attachment_store.py)、[存储契约测试（拟建）](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/tests/test_chat_attachment_storage_contract.py)。

**修改：**[现有文件存储](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/storage/chat_attachment_store.py)、[领域存储协议](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/context/chat_attachment.py)。

1. 提取已有原子文件读写和索引验证实现，建立窄 BlobStore / IndexStore；先保持目录布局、JSON 字段和 ref 格式兼容。
2. 新门面组合目录和两个适配器，继续实现 `ChatAttachmentStore`。旧文件读取适配器用于兼容和回填，不复制解析器、索引绑定判断或权限谓词。
3. 原文件读取与派生文本读取解耦；路径/归属/撤权检查集中在共同边界。
4. 用同一份接口用例运行文件系统适配器和内存 fake，验证写入后读取、重复删除、索引绑定拒绝和故障传播；fake 用来证明可替换，不实现第二种生产 provider。
5. 补齐损坏文本仍能下载原文件、越界 key 拒绝、索引失效不影响下载、撤权后旧接口也拒绝的用例。

**通过标准：**既有 `test_chat_attachments_v1.py` 存储行为小测通过；附件工具无需理解 SQLite 表、对象 key 或后端文件路径。

### Task 4.3：接通同步、异步发布与删除事务（检查点 C）

**修改：**[附件服务](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_attachment_service.py)、[job 服务](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_attachment_job_service.py)、[job 协议](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/context/chat_attachment_job.py)、[job 仓储](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/persistence/sqlite_chat_attachment_job_store.py)、[会话仓储](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/persistence/sqlite_session_message_store.py)、[会话 API](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/sessions.py)、[容器](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py)。

**新增测试：**[生命周期测试（拟建）](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/tests/test_chat_attachment_catalog_lifecycle.py)。

1. 用 fake provider 注入“文件写完、job 未 ready”的暂停点，证明目录、原接口和工具都不能读取 staging。
2. 完成第 4.1 节原子发布；测试同步成功、job 成功、取消/超时/CAS 冲突，以及目录事务失败时不发布 ref。
3. 将会话撤权加入原会话删除事务，单条删除与会话删除复用同一清理函数。
4. 注入文件删除失败，证明撤权已生效、待清理记录可重试，关闭目录开关也无法复活附件。
5. 验证会话删除与上传完成并发：删除后不能补写 ready；job 24 小时状态清理不影响已成功附件。
6. 调整容器中 SQLite 与附件存储的初始化顺序，让 API、scope resolver 和两个附件工具共用新门面；不重构其他容器模块。

**通过标准：**文件落盘失败、数据库提交失败、进程中断、并发删除均有明确收敛路径；同步上传和任务 3 公共 DTO 不变。

### Task 4.4：旧附件回填与清理命令

**新增：**[维护命令（拟建）](E:/TraeWorkStation/enterprise-rag-v2/scripts/maintenance/chat_attachment_catalog.py)、[回填测试（拟建）](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/tests/test_chat_attachment_catalog_backfill.py)。

1. 提供 `backfill` 和 `cleanup` 两个子命令，默认 dry-run；`--apply` 才写入，参数包含扫描根、输出报告、批次上限，运行前核对配置的 V2 根目录与数据库。
2. dry-run 按 ref 读取旧 metadata，校验文件名/ref 格式、owner、现存会话、文件大小/hash、manifest 绑定及可选 index 状态；报告不输出正文、绝对存储路径、凭据。
3. 正常记录回填；其他账号、不存在会话、归属不明、非法路径、缺失/损坏元数据、冲突 ref 分别统计，保持隔离且不进入用户列表。隔离只记录报告，不自动移动/删除真实文件。
4. 有 job 记录的附件必须验证成功发布；已知失败/取消任务的残留不导入。无法确认来历的记录不猜测成功，留作人工处理项。
5. 重跑相同输入不重复新增、不覆盖既有 owner/hash、不覆盖 `delete_pending/deleted`；每批提交前复核会话和目录 revision，避免扫描后删除又被回填。
6. 回填原文件元数据，不迁移或重建向量。索引失效单独统计，沿用既有重建路径；不复制知识库或 V1 派生数据。
7. 记录开始/结束时间、扫描/导入/跳过/冲突数量和继续扫描位置。全量首次扫描属于一次性迁移作业，不进入在线列表请求。
8. 切换前先在临时样本库验证，再对真实根目录 dry-run；正式 apply 前准备一致性备份，最终增量对账期间短暂停止附件写入和会话删除。不得靠关闭 flag 制造绕过维护限制的写入口。

命令接口示例（实施时建立该脚本后使用；仅示例 dry-run）：

```powershell
Set-Location E:/TraeWorkStation/enterprise-rag-v2
python scripts/maintenance/chat_attachment_catalog.py backfill --dry-run --limit 100 --report .tmp-task4-backfill-report.json
python scripts/maintenance/chat_attachment_catalog.py cleanup --dry-run --limit 20 --report .tmp-task4-cleanup-report.json
```

配置读取与应用一致；若无法解析唯一 V2 数据根或数据库，退出并报告，不能自行猜测路径。真实 apply 使用同一已核对参数，将 `--dry-run` 改成 `--apply`；脚本应拒绝两个选项同时出现。

**通过标准：**重复回填无变化，扫描与删除竞态不复活数据；清理按数量有界、失败可重试，工具运行不触碰 V1 或 legacy_backup。

### Task 4.5：目录 HTTP API 与共享类型

**新增：**[目录 DTO（拟建）](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/schemas/chat_attachment_catalog.py)、[目录服务（拟建）](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_attachment_catalog_service.py)、[目录 API（拟建）](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/chat_attachment_assets.py)、[API 测试（拟建）](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/tests/test_chat_attachment_catalog_api.py)。

**修改：**[API 注册](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/main.py)、[共享附件类型](E:/TraeWorkStation/enterprise-rag-v2/packages/shared-types/src/chat-attachments.ts)、[共享导出](E:/TraeWorkStation/enterprise-rag-v2/packages/shared-types/src/index.ts)、[web 类型](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/types/chatAttachments.ts)。

1. 落实第 3.3 节 DTO、参数边界、错误码、内容响应头；web 本地仅重导出共享 DTO。
2. 所有读取都从当前 principal 推导 actor。按 ref 查到来源会话后必须重验归属，不信任客户端 session；404 不泄漏他人是否有该文件。
3. 下载/预览/删除记录访问审计，复用项目的安全日志字段；request/trace 上下文有值时沿用，不伪造运行时 release 信息。
4. 给 filename 搜索、同时间游标分页、坏 cursor、foreign session/ref、删除后读取、provider outage 写定向 API 测试。
5. 检查新路由不会截获现有 job、capability、同步上传及会话附件路由。

**通过标准：**前端拿不到存储细节；分页、下载和删除均独立授权；不改变任务 3 upload capability。

### Task 4.6：“我的附件”页面与生命周期保护（检查点 D）

**新增：**[目录请求封装（拟建）](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/api/attachmentAssets.ts)、[页面（拟建）](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/views/MyAttachmentsView.vue)，以及各自 `.test.ts` 文件。

**修改：**[路由](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/router/index.ts)、[会话附件抽屉](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/dialogue/SessionAttachmentDrawer.vue)、[对话页](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/views/DialogueView.vue)。

1. 新增 `/attachments` 登录后页面；从会话附件抽屉提供“我的附件”入口，按 capability 显示。首版不改造整个主导航。
2. 页面由标题/范围说明、筛选栏、分页列表和预览区域组成；说明固定为“仅显示现存会话的附件，删除会话会同时删除附件”。
3. 首屏加载、查询中、没有附件、没有匹配、网络错误、原文件不可用、功能关闭都有明确状态和重试/返回入口。
4. 按实际需要从已有展示中抽取文件图标、大小/时间、预览格式判断，避免复制这些规则；不新增通用表格或全局文件管理框架。
5. 筛选变化重置游标并取消前次请求；翻页防重复触发，删除后刷新当前页，空页退回上一已知游标。
6. 预览/下载每次请求服务端；账号切换、退出、路由离开时取消请求，清空数据并 revoke object URL；用请求代次拒绝迟到响应。文件数据不存 localStorage。
7. 删除确认指出原会话将无法继续使用该附件；处理 204/202 与重复删除，不承诺尚未完成的物理清理。
8. 关联会话在其他页面被删除时，重新进入页面刷新；已开预览在 404 后关闭。沿用已有会话选择机制，不为跳转扩展新问答合同。

**通过标准：**四项首版操作完整，跨账号迟到响应被丢弃，键盘可操作且焦点可回到触发按钮；不增加跨会话提问按钮。

### Task 4.7：配置、对账、文档与交付（检查点 E）

**修改：**[FeatureFlags](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/core/config.py)、[本地环境](E:/TraeWorkStation/enterprise-rag-v2/.env)、[环境示例](E:/TraeWorkStation/enterprise-rag-v2/.env.example)、[本地配置镜像](E:/TraeWorkStation/enterprise-rag-v2/apps/api/config/application.local.yaml)、[示例镜像](E:/TraeWorkStation/enterprise-rag-v2/apps/api/config/application.example.yaml)、[运行手册](E:/TraeWorkStation/enterprise-rag-v2/docs/architecture/system_operating_guide.md)、本计划与任务包。

**新增测试：**[配置和回滚测试（拟建）](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/tests/test_chat_attachment_catalog_config.py)。

1. 增加 `FF_V2_CHAT_ATTACHMENT_CATALOG`，类型默认 false；依赖已有附件能力、SQLite、owned sessions 和迁移完成。异步 job flag 可以开或关，两种上传都能写目录。
2. 在 `.env` 与两份 YAML/示例补全中文注释，说明用途、依赖、账号/会话边界、关闭效果；示例 false。本地先 false，回填对账和定向验收通过后按负责人现有本地验证意图设 true。
3. 真实 flag 控制目录 API/页面启用：关闭时 capability 返回 false，新目录业务路由明确不可用，继续原会话附件操作。数据库迁移和撤权保护不随 flag 关闭撤销。
4. 新代码部署后，同步/异步上传和删除都保留目录生命周期登记；关闭页面入口不停止登记，避免重开后丢历史。旧未回填文件仅允许走带实时会话校验的原会话兼容读取；已有撤权记录始终优先，删除先物化清理候选，见第 4.2 节。
5. 新目录启用前要求回填完成并对账，开启后目录缺行不得静默扫描磁盘补读。数据库不可用不允许回退绕过授权。
6. 执行第 6 节小测及手工四操作；有新变更或失败才补跑相应测试，已通过的无关测试不重复运行。
7. 更新运行手册中的目录/文件/索引职责、数据位置、查询范围、删除与清理、迁移操作、开关和回滚。回填报告存受控位置，文档只记汇总。
8. 交付时记录新增文件、定向命令/通过数量、迁移 revision、回填统计、清理遗留、开关当前值、重启要求和回滚方法；未实际运行的项目标为“未执行”。

## 6. 定向测试方案：不做全量回归

### 6.1 必测矩阵

| 编号 | 有界场景 | 核心断言 |
| --- | --- | --- |
| T01 | 两账号各两现存会话 | 本人跨会话汇总可见，他人 list/detail/content/delete 均不可达 |
| T02 | 相同时间、同名文件、日期边界、分页中删除 | 游标稳定、筛选有界、不重复；不存在会话不出现 |
| T03 | 同步及异步上传成功/失败/取消 | 只有成功发布才可见，job ready 与目录 ready 原子一致 |
| T04 | 单附件删除、重复删除、会话删除 | 立即撤权，四种文件全部清理，旧 API/工具也无法读取 |
| T05 | 文件清理失败、重试、关闭再开启 flag | 待清理可恢复，不复活，不把物理清理失败报为成功 |
| T06 | 文件缺失、文本损坏、索引过期、provider 短暂失败 | 明确区分原文件与派生故障，无权限旁路和静默空结果 |
| T07 | job 发布与删除竞态、有效 worker、过期 job 清理 | 不能在删除后发布；不误删运行中任务；job 清理不删已成功附件 |
| T08 | 重复回填、坏 metadata、foreign owner、删除期间回填 | 不覆盖 owner/hash/tombstone，异常隔离，旧磁盘数据不被移动 |
| T09 | 临时 DB 升级、空库降级、非空降级阻断 | 唯一 head，旧任务 3 表正常，撤权记录不可无意丢失 |
| T10 | 新 API 与原路由并存、flag 默认关/本地开/回滚 | 契约一致、配置同步，访问控制不会随 flag 撤销 |
| T11 | 页面查找/分页/预览/下载/删除及账号切换 | 操作正确、迟到响应不回填、URL 被释放，无跨会话提问入口 |
| T12 | 账号停用/归档/永久清除引用检查 | 停用撤访问，归档不擅删文件，有附件引用时保持既有清除门槛 |

全部使用临时 SQLite、临时附件根目录、合成小文件和 fake provider；不调用真实 LLM/embedding，不复制用户真实正文进入测试，不扫描 V1。

### 6.2 命令与执行范围

以下命令供实施时使用；新增测试文件须先建立。根目录使用项目已有 Python 环境，避免为本任务安装另一套环境。每个命令预期所列用例通过，无未解释跳过或失败。

**B0：首次附件基线，仅运行一次。**

```powershell
Set-Location E:/TraeWorkStation/enterprise-rag-v2
pytest -q --basetemp=.tmp-task4-baseline apps/api/app/tests/test_chat_attachments_v1.py apps/api/app/tests/test_chat_attachment_jobs_v1.py
```

**B1：目录、持久化、回填和配置。可随对应步骤分文件运行，收尾不无条件重跑。**

```powershell
pytest -q --basetemp=.tmp-task4-catalog apps/api/app/tests/test_chat_attachment_catalog_store.py apps/api/app/tests/test_chat_attachment_catalog_migration.py apps/api/app/tests/test_chat_attachment_catalog_backfill.py apps/api/app/tests/test_chat_attachment_catalog_config.py apps/api/app/tests/test_database_revision_guard.py
```

**B2：存储边界、发布/删除与 API。**

```powershell
pytest -q --basetemp=.tmp-task4-lifecycle apps/api/app/tests/test_chat_attachment_storage_contract.py apps/api/app/tests/test_chat_attachment_catalog_lifecycle.py apps/api/app/tests/test_chat_attachment_catalog_api.py
```

**B3：实际被改动的已有相邻功能。**

```powershell
pytest -q --basetemp=.tmp-task4-compat apps/api/app/tests/test_chat_attachments_v1.py apps/api/app/tests/test_chat_attachment_jobs_v1.py apps/api/app/tests/test_temporary_attachment_scope_resolver.py apps/api/app/tests/test_temporary_attachment_full_text_tool.py apps/api/app/tests/test_temporary_attachment_targeted_tool.py apps/api/app/tests/test_owned_session_message_store.py::test_enabled_api_returns_404_for_every_cross_actor_operation
```

如只改迁移 head 断言，使用真实受影响测试的完整 node id；不得因某个断言涉及迁移而运行全部知识库、身份或报表测试。

**F1：前端附件页面与被修改入口。**

```powershell
Set-Location E:/TraeWorkStation/enterprise-rag-v2/apps/web
npm test -- src/api/attachmentAssets.test.ts src/views/MyAttachmentsView.test.ts src/views/DialogueView.lifecycle.test.ts src/api/chatAttachments.test.ts
```

若抽取共享展示辅助函数，将其实际测试文件补入 F1；不运行裸 `npm test`、全局 `npm run lint` 或 `npm run build`。只检查修改文件的格式/静态错误；确需 Vue 全局类型检查时单列为静态检查，不代称已完成全量回归。

### 6.3 一次小范围手工检查

使用两个人工测试账号、每账号两个测试会话，上传少量合成 TXT/PDF/图片文件：

1. 账号 A 能按名称找到其两个会话附件，账号 B 无法读取 A 的 ref；刷新仍一致。
2. 图片/PDF/纯文本可预览；其他受支持格式可下载；下载内容与上传文件校验值一致。
3. 删除一个附件后，本页和原会话均不可读；再删除一个来源会话，所属条目全部消失。
4. 模拟一次文件清理失败，确认已撤权、界面提示准确，维护重试后状态收敛。
5. 切换账号/离开页面期间返回的迟到响应不显示；关闭 flag 恢复原会话入口，重开后已删除附件不复活。

这不是正式上线或阶段 gate：本任务小测通过只说明受影响功能通过定向验收，不能宣称系统全量回归已绿。

## 7. 开启与回滚顺序

1. 在独立临时环境完成代码和定向验证；真实环境先备份 SQLite 与附件目录的一致性快照，记录 revision、目录根和时间，备份受既有访问控制保护。
2. 停止相关写入并等待/收敛任务 3 在途任务，升级 schema；部署包含兼容读取、目录生命周期登记和撤权保护的新代码，目录 flag 暂为 false。
3. dry-run → 核对隔离/冲突报告 → apply → 最终增量对账，再恢复相关写入；未解决归属冲突或发布状态异常的条目不启用访问。维护期间拒绝创建新上传任务，不能只停 worker 而继续接收附件。
4. 开启 `FF_V2_CHAT_ATTACHMENT_CATALOG=true` 并重启 API，前端重新读取 capability，完成第 6.3 节检查；记录实际开关值及前置开关状态。
5. 功能回滚：改为 false 并重启 API，撤去“我的附件”入口，保留原会话功能、目录登记、撤权检查和待清理重试。保留数据库表和原文件布局，不执行 downgrade。
6. 回滚后，目录中已有撤权标记仍具有约束力；任何磁盘兼容读取都必须验证实时会话且不能覆盖撤权状态。
7. 若必须回滚到完全不识别目录的旧代码，先停止附件访问/写入、处理完待清理并验证无可复活文件，再评估旧代码兼容性。不能把“关闭页面 flag”与“无条件退回旧二进制”视为同一件事。

## 8. 执行交付与完成清单

按 A（基线/契约）→ B（存储边界）→ C（生命周期）→ D（页面）→ E（对账/交付）推进。每个检查点提交进展说明和定向证据；无新业务决策时继续执行，不机械要求负责人逐项确认。

- [x] 负责人两项决定已落实到 ADR、页面和 API 行为。
- [x] SQLite 目录支持当前账号跨现存会话查询，在线列表不扫描整个文件目录。
- [x] BlobStore 与 IndexStore 可独立替换，当前文件布局和稳定 ref 保持兼容。
- [x] 同步上传及任务 3 异步发布一致，失败候选不会泄漏为可用附件。
- [x] 单附件/会话删除立即撤权，原文件与派生内容清理失败可恢复。
- [x] 账号生命周期沿用现有语义，目录引用已纳入永久清除门槛。
- [x] 回填重复执行安全，异常隔离，有统计和回滚说明，不复活已删除附件。
- [x] 四项页面功能及账号/页面切换保护通过定向验收。
- [x] flag 默认关、示例安全、本地值和 YAML 同步，关闭不绕过撤权。
- [x] 完成所需小范围测试，记录实际命令/数量；未运行全量回归。
- [x] 运行手册、API、ADR、任务包和本计划更新为真实完成状态。

### 本次计划编写交付记录

- 已完成：本地代码边界核对、负责人保留/复用决定记录、执行步骤、文件清单、定向测试、迁移与回滚方案。
- 本次未执行：任务 4 实现、数据库升级、真实文件回填/删除、配置开关变更、功能测试、全量回归、Git 提交。
- 进入实施的依据：负责人后续明确要求执行任务 4；届时按本计划重新核对工作区状态后继续。

## 9. 实际执行记录（2026-09-08）

### 9.1 已交付

- 新增“我的附件”页面与目录 API，入口为“智能对话 → 会话附件 → 我的附件”。只汇总本人现存会话，提供查找、预览、下载、删除；不新增跨会话提问。
- SQLite 目录 + 独立文件/索引端口已经接通。原存储实现抽取共享文件 I/O 与索引 I/O，旧查询工具继续调用同一协议，避免复制验证逻辑。
- 同步/异步上传都登记目录；正式 job 仓储要求目录候选存在，ready 通过同事务发布。会话删除同事务撤权，文件删除失败保留重试记录，关闭页面开关不能绕过撤权。
- 维护脚本默认 dry-run，支持有界回填和清理，重复回填保留 owner、hash 与删除标记。账号永久清除已纳入附件目录引用检查。
- 负责人确认的两项规则已落入 [ADR](E:/TraeWorkStation/enterprise-rag-v2/docs/decisions/2026-09-08-chat-attachment-asset-boundary-v1.md)、[API 合同](E:/TraeWorkStation/enterprise-rag-v2/docs/api/chat_attachment_catalog_v1.md) 和系统运行手册。

### 9.2 相对初始计划的精简与兼容调整

1. `attachment_ref` 直接作为不透明对象 key，不新增尚未使用的 provider 注册表和冗余地址列；文件系统与内存 fake 通过同一份端口行为检查。
2. 原子发布加入既有 `SqliteChatAttachmentJobStore.transition_owned` 事务，并由 `catalog_required` 防止缺行发布，没有增加第二套 job 终态实现或新 HTTP job 字段。
3. 多个计划测试文件合并为 `test_chat_attachment_catalog_v1.py`，回填、配置、迁移各保留一个独立文件；仍覆盖原定授权、生命周期、故障和回滚场景。
4. 删除标记使用空字符串清除文件名/hash，保留最小不可复活记录；不增加 nullable 展示字段的额外分支。
5. 实际旧数据中有 11 个早期附件缺少分析清单，但原文件、元数据和来源会话有效。回填允许这种历史形态，单独统计 `missing_derived`，不自动解析或重建索引；原文件保持可管理，派生内容读取仍明确失败。
6. 图片/文本使用受限预览；PDF 沿用原会话的新窗口原生查看器，清除 opener，账号变化时关闭受控窗口/撤销 URL，避免空 sandbox iframe 阻止 PDF 查看器。

### 9.3 数据与本地运行结果

| 项目 | 实测结果 |
| --- | --- |
| Alembic | 唯一 head `20260908_0037`；本地由 0036 升级成功 |
| 备份 | [任务 4 迁移前备份](E:/TraeWorkStation/enterprise-rag-v2/_backups/task4-catalog-20260908-105426)；包含 SQLite 一致性备份及原附件目录 |
| 迁移前检查 | 常用本地 API/前端端口未监听；没有未过 deadline 的在途附件 job |
| 回填预检 | 扫描 23，最终 eligible 23，隔离 0，缺派生清单 11，陈旧索引 0 |
| 正式回填 | imported 23；重复 apply 为 existing 23、imported 0 |
| 文件保护 | 原有 81 个原始/派生文件与备份逐文件校验一致，无搬迁、重建或删除 |
| 数据库 | `PRAGMA integrity_check = ok`；目录 ready 23 |
| 本地开关 | `FF_V2_CHAT_ATTACHMENT_CATALOG=true`；本地 YAML true；示例/default false |
| 正式装配 | 实际容器确认共用目录存储门面，关闭 legacy 磁盘兜底，job 原子发布强制要求目录候选 |
| 服务启用 | 本轮未启动常驻 API/前端进程；下次启动或重启 API、刷新前端后生效 |

回填机器报告位于仓库根目录 `.tmp-task4-backfill-dry-run.json`、`.tmp-task4-backfill-apply.json`、`.tmp-task4-backfill-repeat.json`。这些报告只含数量和安全诊断字段，不含正文。

### 9.4 实际测试记录：仅小范围

后端按已运行用例去重 **67 项通过**；前端按已运行用例去重 **28 项通过**。这些是分批定向运行的结果，不代表运行了全项目测试。最终 collection 核对后端范围为 67 项，没有扩大到整套 evaluation。

| 批次 | 实际范围与结果 |
| --- | --- |
| 附件基线 | 原同步附件 + 任务 3 job 两个文件；通过 |
| 主功能末次验证 | catalog v1、backfill、config、原附件、job 五个文件：45 passed；随后新增的账号引用门槛用例单独通过 |
| 派生/工具兼容 | scope resolver、full-text tool、targeted tool、会话跨账号 API 指定用例：12 passed |
| 迁移本体 | 目录升级/空表降级/非空降级阻断、required revision guard：通过 |
| 受影响迁移断言 | 指定 6 个 node id，覆盖 metadata/head、备份恢复、会话迁移及旧 schema round-trip：6 passed |
| 账号边界 | 新增目录引用阻止永久清除 + 原停用/归档凭据用例：2 passed |
| 故障补查 | 提供方短暂失败仍保持 ready、过期 staging 恢复和写入保护：指定 2 项通过 |
| 前端 | catalog 请求、页面生命周期、对话生命周期、原附件请求、会话 store：27 passed；增加 PDF 生命周期后页面单文件 6 passed，去重共 28 |
| 浏览器局部检查 | [脚本](E:/TraeWorkStation/enterprise-rag-v2/scripts/verify_attachment_catalog_visual.mjs) 使用合成数据验证查找/预览/下载/删除；桌面 1440px、手机 390px；无页面异常、无业务 API 请求 |
| 静态检查 | Vue TypeScript 检查、所改文件定向 Ruff/ESLint 通过 |

新增后端测试集合：

```powershell
Set-Location E:/TraeWorkStation/enterprise-rag-v2
pytest -o addopts='' -q -p no:cacheprovider --basetemp=.tmp-task4-catalog-check apps/api/app/tests/test_chat_attachment_catalog_v1.py apps/api/app/tests/test_chat_attachment_catalog_backfill.py apps/api/app/tests/test_chat_attachment_catalog_config.py apps/api/app/tests/test_chat_attachment_catalog_migration.py apps/api/app/tests/test_database_revision_guard.py
```

最终前端定向集合与单页浏览器检查：

```powershell
Set-Location E:/TraeWorkStation/enterprise-rag-v2/apps/web
npm test -- src/api/attachmentAssets.test.ts src/views/MyAttachmentsView.test.ts src/views/DialogueView.lifecycle.test.ts src/api/chatAttachments.test.ts src/stores/sessions.test.ts
Set-Location E:/TraeWorkStation/enterprise-rag-v2
node scripts/verify_attachment_catalog_visual.mjs
```

Python 3.12 的既有 SQLite datetime adapter 弃用警告出现在迁移测试中，未造成失败。未运行全量 pytest、全量 Vitest、全项目构建、整套 evaluation、真实 LLM/数据库问答或真实账号浏览器端到端测试。

### 9.5 回滚与后续界限

- 依赖：原附件能力、自有会话、SQLite 及原附件要求的聊天入口/QueryEnvelope/server session memory。
- 回滚：把 `.env` 的 `FF_V2_CHAT_ATTACHMENT_CATALOG` 改为 false，同步本地 YAML，并重启 API；目录页面停用，原会话功能、登记与删除撤权继续保留。
- 不降级非空目录表，不恢复备份覆盖现有数据库；完全退回旧代码须先按第 7 节验证清理与访问撤销。
- 本轮未提交、未合并、未发布，没有进入任务 5/6。缺清单旧文件的重新处理和跨会话复用属于后续范围。
