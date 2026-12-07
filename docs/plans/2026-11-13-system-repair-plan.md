# 系统修复计划：从架构取证到可验收

> 依据：[验收架构取证包 v1](../reports/architecture-audit-2026-11-12/2026-11-13-acceptance-architecture-evidence-v1.md)、[运行时身份证据](../reports/architecture-audit-2026-11-12/evidence/2026-11-13-runtime-identity.json)、[桌面端补充证据](../reports/architecture-audit-2026-11-12/2026-11-13-acceptance-evidence-check.json)。
>
> 状态：**计划，不是已实施**。本计划不授权发布、切流、重启共享服务、修改生产数据库或扩大权限范围。实施前需按任务确认授权与执行环境。

## 1. 目标

### 1.1 Goal

把当前“源码级架构基本成立、运行级验收未完成”的状态，推进到**一个明确范围内可签收的系统状态**：

1. 关闭已证缺陷 G01（SSE 注释心跳被前端解析器误判）；
2. 关闭 Gate 0（运行实例、源码、配置、版本无法绑定）；
3. 补齐桌面端核心链路的真实端到端证据；
4. 补齐权限反向测试、Office 生命周期、知识库发布/回退；
5. 对单机/多用户、SQLite、文档 ACL、outbox、数据库最小权限作出明确签收或明确排除；
6. 把验收报告从“0/12 与补充证据并存”改为单一、可追溯的当前结论。

### 1.2 验收锚点

本计划不先假定部署形态。先由负责人选择 A 或 B；未选择前，只执行不依赖形态的 P0 工作。

**A. 单机桌面验收（较窄）**

- 用户从 Electron 打开系统，使用现有会话登录；
- 普通对话、知识试检索、Office 任务、知识库上传/发布/查询可用；
- 刷新/重启后状态可恢复；
- 只要求本机单用户，不要求多实例、TLS、跨机并发；
- SQLite `journal_mode=delete`、进程内 Office 任务可被明确接受为限制。

**B. 多用户 Web 验收（较宽）**

- 两个真实账号，角色/资源授权隔离；
- 并发会话、权限撤销、跨用户 ID 交换、文件下载均被拒绝；
- 远程入口、TLS/反向代理、CORS/CSRF、会话安全有证据；
- SQLite 并发/恢复、Office 任务恢复、outbox 投递达到约定阈值；
- Oracle 使用最小权限只读账号。

### 1.3 不做什么

- 不重画或重建五层架构，不增加第二条编排主链；
- 不为通过验收放宽权限、来源绑定、行/字段策略、证据核验或文件 hash 检查；
- 不整体重构 96 张表或 152 个功能开关；
- 不修改 `data/legacy_backup/`，不删除用户数据或回滚资产；
- 不修改冻结评测，不为迎合实现改标准答案；
- 不在未批准时安装新基础设施、切换模型、发布知识库或重启共享服务；
- 不把“测试通过”“端口存在”“文件存在”单独当作业务验收通过。

### 1.4 完成定义

一个工作包只有同时满足以下条件才算完成：

1. 代码/配置/数据变更已落在声明范围内；
2. 有针对原失败或新边界的回归测试；
3. 有同版本的运行证据（不是旧日志、不是合成 trace）；
4. 有回退方式；
5. 验收报告记录了“已验证/未验证/明确排除”；
6. 没有把未执行项写成通过。

### 1.5 角色与责任

| 角色 | 责任 |
|---|---|
| 主执行者 | 代码/测试/运行证据/报告整合；对整体验收证据负责，不把子任务完成当整体完成 |
| 负责人 | 选择 A/B 范围；决定 D0–D5；批准重启/发布/权限口径；签署 Gate |
| 前端复核 | SSE/事件/DOM/浏览器链路；确认 parser 修复不破坏既有事件 |
| 后端复核 | 运行身份/权限/Office/KB 发布/DB 语义；确认没有第二套策略 |
| DBA | Oracle 账号最小权限导出与写/DDL 拒绝验证（如范围包含业务库） |

---

## 2. 当前事实与差距

| 项目 | 当前事实 | 差距/风险 |
|---|---|---|
| 分支/HEAD | `codex/enterprise-rag-v2-snapshot-20261026`，`266cb23bdbdde639aa4ca3643e7a3854909d46f2` | 工作区有大量未提交修改；HEAD 不是受审字节 |
| 运行进程 | API PID 13516，`app.main --no-reload`；Vite 5173；API 5100 | `--no-reload` 意味着改代码不会自动加载 |
| 健康版本 | `/health` 返回 `version: 0.0.0` | 无法回答“当前跑的是哪个构建” |
| 包版本 | `pyproject.toml` 为 `0.5.1`；venv 安装的 `enterprise-rag-v2-api` 为 `0.2.0` | 三处版本不一致 |
| 运行身份 | `runtime-identity.json` 明确 `gate_0: incomplete`；loaded module bytes/config/flags 均为 null | 运行实例与审计源码仍未绑定 |
| SSE 心跳 | `parseBlock` 跳过 `:` 注释后仍要求 `event` 非空；隔离探针已复现 | 已证缺陷；无回归测试；真实慢流未观察心跳 |
| 桌面端证据 | 普通写作对话 + 词法试检索有 DOM/SSE 证据 | 聊天不是 RAG；试检索只跑词法；无 Office/KB 发布 |
| 权限证据 | 匿名访问返回 401 | 无双账号 ID 交换、撤权、下载 IDOR 测试 |
| SQLite | `data/app.db` 为 `journal_mode=delete`，`busy_timeout=5000` | 单机可接受；多用户写阻塞风险未验收 |
| 报告一致性 | 正文写“认证端到端 0/12”，补充证据已有两条桌面成功 | 报告内部结论不一致，评审会拿旧数字 |
| 基线 | `baseline.json` 含大量删除/移动，像一次目录重构后的工作区 | 不是干净基线，不能直接当源码清单 |

---

## 3. 修复策略

1. **先结账，再修代码。** 先固定“当前构建、当前范围、当前证据”，否则修完也无法证明生效。
2. **先 Gate 0，再谈功能。** 运行身份不闭合时，SSE、权限、Office 的结论都可能是另一份字节。
3. **一次只改一个共享边界。** G01 修在 `SseParser` 共享入口；版本修在构建信息；权限修在统一策略点，不逐入口打补丁。
4. **证据优先于测试数量。** 每个 Gate 要一条同构建、同账号、同 request/run 的完整证据；测试是补充，不是替代。
5. **不扩大范围。** 单机验收不顺手做多用户重构；多用户验收不假设本机 SQLite 能直接扩展。
6. **报告只保留一个当前结论。** 历史报告保留，但新增 v2/附录，明确“截至某构建”的结论。

---

## 4. 工作包

### 4.0 优先级总览

| 波次 | 内容 | 说明 |
|---|---|---|
| Wave 1（必须） | R0 基线/口径；R1 运行身份；R2 SSE；R3-05 权限反向；R5 报告 | 没有这些，后续证据无法归属，系统不能签收 |
| Wave 2（核心链路） | R3-01 知识问答；R3-02 混合试检索；R3-03 Office；R3-04 KB 发布/回退 | 决定“业务功能是否真的可用”，按 D0 范围裁剪 |
| Wave 3（可靠性/安全） | R4-01～R4-06 | 单机可明确排除部分项；多用户必须签收 |
| Wave 4（结论） | R5-02 Gate 评审 | 只汇总证据，不补做功能 |

### WS0：基线与验收口径（P0，0.5–1 人日）

| ID | 任务 | 产出 | 验证 |
|---|---|---|---|
| R0-01 | 冻结当前工作区基线 | 受保护分支/checkpoint；相关文件 hash 清单；不 reset 用户改动 | `git status`、hash 清单、与审计基线对照 |
| R0-02 | 选择验收形态 A/B | 一页验收口径：入口、账号、数据范围、并发、SLA、排除项 | 负责人签字/确认 |
| R0-03 | 修订取证报告 | v2 或独立 addendum：把 0/12 改为“已执行/未执行”分列 | 报告内不再出现互相矛盾的当前结论 |

**R0-01 步骤**

1. 记录当前 `git status --short`、HEAD、分支、dirty diff hash；不清理用户改动。
2. 对 `apps/api`、`apps/web`、`packages/shared-types` 生成受审文件 hash 清单。
3. 确认本次修复分支/工作树，不与用户正在使用的服务混用。
4. 若负责人允许，创建一个干净 checkpoint 或 tag；否则保留当前工作区，但所有运行证据必须带 dirty hash。

**R0-02 步骤**

1. 明确是 A 单机桌面还是 B 多用户 Web；两者都做时拆成两个验收批次。
2. 明确本次是否包含 Office、知识库发布/回退、报告/导出、MCP。
3. 明确“通过”的量化阈值：p95 延迟、错误率、并发、恢复时间、任务成功率。
4. 明确“不签”的范围，避免后续用“没测”当“通过”。

**R0-03 步骤**

1. 保留 v1 报告，不覆盖历史。
2. 新增 v2/addendum，按“已验证/未验证/明确排除”重列 R1–R5、G01–G14。
3. 把 2026-11-13 桌面端补充证据纳入正文，不再让“0/12”单独出现。
4. 每条结论附构建/进程/账号/时间/证据路径。

**退出条件**：评审能回答“哪个构建、什么范围、哪些证据、哪些没做”。

---

### WS1：运行身份与版本（Gate 0，P0，1–2 人日）

| ID | 任务 | 文件/位置 | 验证 |
|---|---|---|---|
| R1-01 | 统一版本来源 | `apps/api/app/__init__.py`、`apps/api/pyproject.toml`、`apps/api/app/api/health.py` | 三处版本一致；不再硬编码 `0.0.0` |
| R1-02 | 记录运行构建身份 | `apps/api/app/core/build_info.py`、`scripts/verification/runtime_identity.py` | 本机清单包含 build ID、git SHA、dirty、启动时间和 migration revision。公开 `/health` 和 `/healthz` 仅返回 `status`、`version` |
| R1-03 | 运行身份清单脚本 | 新增 `scripts/verification/runtime_identity.py` | 输出 PID、启动命令、cwd、加载模块 hash、配置/开关快照、DB 路径 |
| R1-04 | 健康合同测试 | `apps/api/app/tests/test_health.py`、`apps/api/app/tests/test_build_info.py` | 验证源码版本和两个公开入口的最小响应。独立核验私有运行清单与同请求 span |

**R1-01 建议**

- `__version__` 不再手写常量，改为从包元数据读取；读取失败时回退到 `pyproject.toml` 的版本，而不是 `0.0.0`。
- 如果 editable install 的元数据滞后，构建/启动脚本应在启动时校验 `app.__version__ == pyproject.version`，不一致直接 fail fast 或记录明显告警。
- 将 `enterprise-rag-v2-api` 的安装版本与源码版本对齐；不在报告里继续保留三个版本。

**R1-02 已确认口径**

负责人选择保留 `/health` 和 `/healthz` 的公开响应合同。

```json
{
  "status": "ok",
  "version": "0.5.1"
}
```

完整运行身份由 `V2_RUNTIME_IDENTITY_FILE` 写入本机私有路径，再由 `scripts/verification/runtime_identity.py` 核验。按请求 ID 将清单的 Build ID 与服务端 span 对齐。

**R1-03 建议**

脚本输出至少包含：

- PID、父 PID、启动时间、完整命令行、cwd；
- git HEAD、branch、dirty tracked、dirty diff hash；
- `app.*` 已加载模块的文件路径 + SHA-256（启动后采集，不逐请求）；
- 当前生效的 `FF_V2_*` 快照（脱敏值）；
- 配置文件路径 + hash；DB 路径 + migration revision + `journal_mode`；
- 前端构建/服务端返回的 bundle hash；
- `process_binding_proven` 字段：脚本必须证明自己读到的是 API 进程实际使用的 DB/配置，而不是“候选路径”。

**退出条件**：

- `/health` 不再返回 `0.0.0`；
- 运行身份清单能绑定 PID、源码、配置、DB、前端 bundle；
- 一条请求的 trace 带 `build_id`；
- 评审不再需要问“这是哪份代码”。

---

### WS2：SSE 注释心跳修复（G01，P0，0.5–1 人日）

| ID | 任务 | 文件 | 验证 |
|---|---|---|---|
| R2-01 | 修复注释块处理 | `apps/web/src/utils/sseParser.ts` | 纯注释块被跳过，不抛 `missing event` |
| R2-02 | 增加回归测试 | `apps/web/src/utils/sseParser.test.ts` | 纯注释、跨 chunk、CRLF、多注释、comment-only、非法事件 |
| R2-03 | 真实慢流验收 | 本地流式 fixture/浏览器 | `start → 15s+ 静默 → : keep-alive → done` 正常 |

**R2-01 修复原则**

- 注释是传输层内容，不应进入业务事件解析。
- `parseBlock` 对“只有注释/空行”的块返回 `null`，由 `feed` 跳过；不要吞掉所有 parse 错误。
- 保持现有 `start`/`done` 顺序校验、事件名与 payload 类型一致性校验、非法业务事件拒绝。
- 不新增业务事件类型；`done` 仍然只表示传输结束。

**R2-02 必须覆盖**

1. 纯 `: keep-alive\n\n`；
2. 注释被拆到两个 chunk；
3. CRLF 注释；
4. 多个连续注释；
5. 注释出现在 `start` 前、`done` 后；
6. comment-only chunk 后再来正常事件；
7. 非法 `event`/错误 payload 仍然抛错；
8. `finish()` 在只有注释时仍要求 `done`，不把注释当完成。

**R2-03 真实慢流**

- 用本地 stub SSE 服务或测试代理发出 `start`，等待 ≥15 秒，发 `: keep-alive`，再发 `done`；
- 用真实前端 `SseParser` 消费，确认无 `sse_contract_invalid`，最终收到 `done`；
- 不用真实模型请求制造 15 秒延迟，避免随机性和成本。

**回退**：还原 `sseParser.ts` 即回到旧行为；该修复不涉及数据/配置，无迁移。

**退出条件**：单元回归全绿；真实慢流不再误判；原非法事件拒绝仍通过。

---

### WS3：桌面端业务链路与权限（P0/P1，3–5 人日）

| ID | 任务 | 优先级 | 产出 |
|---|---|---|---|
| R3-01 | 普通对话 + 知识问答 | P0 | 一条带引用/证据的完整桌面 trace |
| R3-02 | 试检索词法 + 混合 | P0/P1 | 两次同发布、同账号的 API/DOM/audit 对照 |
| R3-03 | Office 全生命周期 | P1 | queued→running→verifying→succeeded + 下载 hash |
| R3-04 | 知识库上传/发布/回退 | P1 | active release 前后、CAS 冲突、旧版本回退 |
| R3-05 | 双账号权限反向 | P0 | 跨 KB/document/run/artifact 全部拒绝 |

**R3-01 普通对话 + 知识问答**

- 现有桌面证据是“原创写作”，不触发检索；需补一条真实知识问题。
- 必须保留：用户原问、`request_id`/`trace_id`、runtime release、KB release、检索候选、Evidence、最终引用、DOM、刷新恢复。
- 不以“有回答”代替“引用与原文一致”；至少核对一条引用原文与文件页/段落。

**R3-02 试检索**

- 词法已有一条；补混合模式（embedding/rerank）一次。
- 固定账号、KB、`expected_release_id`；记录返回 8 条与 DOM 顺序。
- 检查 `audit.jsonl` 同 `request_id`、`release_id`、`method`、`row_count`。
- 如果混合模式的外发/模型未授权，明确写“未执行”，不要用词法结果代替。

**R3-03 Office**

> 以下步骤必须在隔离实例或负责人批准的窗口执行；不得直接对共享 API 发 kill，也不得影响用户正在使用的会话。

1. 创建任务，确认 HTTP 返回 `run_id`，SSE `done` 后任务仍为 queued/running；
2. 轮询到 `verifying`/`succeeded`；
3. 下载 artifact，核对 SHA-256、大小、类型、内容可打开；
4. `done` 后 UI 不显示“已完成”，只有 `succeeded` 才允许下载；
5. 执行中 kill API/重启，确认 `recover_interrupted` 将任务置 failed、无孤儿文件、可重试；
6. 取消/超时各一次，确认 worker 停止，不是只断前端等待。

**R3-04 知识库发布**

> 以下步骤必须使用隔离 KB/测试文件，或在负责人批准的发布窗口执行；不得用生产知识库做失败注入。

1. 上传小文件，记录 ChangeJob、content version、index build；
2. 构建失败时旧 active release 不变；
3. 激活成功，记录 CAS、activation event、outbox；
4. 新查询绑定新 release；旧查询/历史引用仍按旧 release 可解释；
5. 回退到上一 release，确认新查询绑定旧版本；
6. 两个并发发布，确认 CAS 冲突不覆盖。

**R3-05 权限反向**

- 两个真实账号 A/B，角色/资源授权不同；
- A 用 B 的 KB/document/run/artifact ID 读/下载，必须 403/404；
- 执行中撤销 A 的授权，结果不得交付；
- 下载前撤销，必须拒绝；
- 旧 release/旧索引/历史引用仍按当前权限判断；
- MCP API Key 只能访问目录/ChangeJob，不能越权到其它接口；
- 每条保留原始 HTTP 响应 + 服务端审计日志。

**退出条件**：四条链路有同构建、同账号、连贯证据；权限反向全部符合预期；未执行项单独列出。

---

### WS4：可靠性与安全加固（P1/P2，按 D0 决定）

| ID | 任务 | 触发条件 | 产出 |
|---|---|---|---|
| R4-01 | SQLite WAL/并发决策 | 多用户 Web | 备份、WAL、锁测试、恢复测试；单机则书面接受 `delete` |
| R4-02 | Office 持久性语义 | 验收含长任务 | 明确 at-most-once；重启置 failed 可重试；不伪造续跑 |
| R4-03 | outbox/死信 | 验收含审计/回放 | `trace_export` 接线或明确排除；失败/重试/处置证据 |
| R4-04 | Oracle 最小权限 | 验收含业务库 | DBA 导出角色/对象权限；写/DDL 被拒绝 |
| R4-05 | 文档 ACL 语义 | 验收含逐文档权限 | 业务决策；必要时 ADR/合同变更，不擅自加 `DOCUMENT` 资源 |
| R4-06 | MCP Key 范围 | 验收含 MCP | scope、轮换、撤销、审计；只读工具不能越权 |

**R4-01 SQLite**

- 单机桌面：`journal_mode=delete` + `busy_timeout=5000` 可作为明确限制签收；补一次备份/恢复。
- 多用户 Web：先备份，再评估 WAL；WAL 不是 schema 变更，但会改变文件行为和备份方式，需在隔离库演练。
- 不做“为了多用户，直接把 SQLite 换成 Postgres”的顺带重构；那是另一个架构决策。

**R4-02 Office**

- 当前 `recover_interrupted` 会把中断任务置 `failed`，不是续跑；这是可接受的 at-most-once 语义，但必须写进验收口径。
- 补重启、取消、超时、清理四个测试；不新增队列/Worker，除非负责人明确要求“断点续跑”。

**R4-03 outbox**

- `trace_export` 未接线是已知预留；如果本次验收依赖审计导出，必须接线并做失败注入。
- 当前没有 max-attempts 死信转移；如果要求“失败可处置”，增加尝试上限/死信表需 Alembic 和负责人批准；否则明确写“pending 保留，无 DLQ”。

**R4-04 Oracle**

- 应用层 `SET TRANSACTION READ ONLY` 不等于数据库账号最小权限。
- 需要 DBA 导出账号角色/对象权限，并验证写/DDL 被数据库拒绝；没有 DBA 证据就标 U，不签“只读已验收”。

**R4-05 文档 ACL**

- 现有 `ResourceType` 没有 `DOCUMENT`，但有 `document_ids` 范围控制。
- 先由负责人回答：业务是否要求“逐文档独立授权”？
  - 否：把 `document_ids`/KB scope 作为批准语义，补旧索引/撤权测试。
  - 是：另立 ADR，新增资源类型/授权合同，不在本修复计划里偷偷加。

**R4-06 MCP**

- API Key 只用于部署兼容，不是普通用户会话；补 scope、轮换、撤销、审计。
- 只读 MCP 也不能绕过 API 权限；测试 Key 不能访问非目录接口。

---

### WS5：报告与 Gate（P0，0.5–1 人日）

| ID | 任务 | 产出 |
|---|---|---|
| R5-01 | 出验收报告 v2 | 单一当前结论；按 Gate 列证据 |
| R5-02 | Gate 评审 | 通过/不通过/待验证；负责人签字 |

**R5-01 报告结构**

1. 构建与运行身份（`build_id`、PID、git、配置、DB migration）；
2. 验收范围（A/B、包含/排除）；
3. Gate 表：G0–G5，每项“证据/结论/未验证”；
4. 四条链路 + 权限反向的原始证据索引；
5. 已知限制与回退方式；
6. 与 v1 的差异（特别是 0/12 的更正）。

**R5-02 Gate 评审**

- 只有 G0–G3 全绿，才讨论“系统可验收”；
- G4 可以按 D0 明确排除，但不能用“没测”冒充通过；
- G5 由负责人签，不由执行者自签。

---

## 5. 执行顺序与里程碑

| 阶段 | 时间（人日） | 内容 | 出口 |
|---|---|---|---|
| M0 | 0.5–1 | R0 基线/口径/报告修订 | 构建与范围明确 |
| M1 | 1–2 | R1 运行身份 + R2 SSE 修复 | Gate 0/G1 |
| M2 | 1–2 | R3-01/02/05 桌面链路 + 权限 | Gate 2/3 部分 |
| M3 | 2–3 | R3-03/04 Office + KB 发布 | Gate 3 完整 |
| M4 | 1–3 | R4 可靠性/安全（按 D0） | Gate 4 或明确排除 |
| M5 | 0.5–1 | R5 报告/Gate | 验收结论 |

总计约 **6–12 人日**，不含 DBA、负责人决策、服务重启窗口和真实材料准备时间。

---

## 6. 测试与证据矩阵

| 层级 | 命令/方式 | 证据 | 不能替代 |
|---|---|---|---|
| 前端 parser | `pnpm --dir apps/web exec vitest run src/utils/sseParser.test.ts` | 红/绿用例、失败保留 | 真实慢流 |
| 后端定向 | `cd apps/api && pytest app/tests/test_health.py app/tests/test_managed_skill_runs.py -q` | JUnit/终端输出 | 真实桌面 |
| 知识发布 | `pytest app/tests/test_knowledge_base_release_activation.py app/tests/test_knowledge_base_release_concurrency.py -q` | 激活/CAS/回退 | 真实文件发布 |
| 权限 | 定向 `test_resource_authorization_v2.py`、`test_api_boundary_authorization_p0.py` + 双账号运行 | 403/404、审计 | 仅源码 guard |
| 前端全量 | `pnpm --dir apps/web test` | 全量结果 | 构建 |
| 前端构建 | `pnpm --dir apps/web build` | 构建产物/hash | 运行加载 |
| 后端全量 | `cd apps/api && pytest` | 全量结果 | 运行验收 |
| 桌面 E2E | 真实 Electron/浏览器，保留 SSE、DOM、trace、文件 hash | 同 run 证据 | 合成 trace |
| 失败注入 | kill/restart、timeout、cancel、revoke | 状态/清理/无重复副作用 | 正常路径 |

**证据保留规则**

- 原始 SSE、HTTP 头、trace、审计行、DOM、artifact hash 都保留；
- 不把截图当唯一证据；
- 不拼接不同 request/run/账号；
- 合成数据只用于测试，不进入验收结论。

---

## 7. 验收 Gate

| Gate | 通过标准 | 责任人 | 失败处理 |
|---|---|---|---|
| G0 运行身份 | 公开 `/health` 仅含 `status`、`version`。本机运行清单绑定 PID、源码、配置、DB 和前端，且同请求 span 的 Build ID 与清单一致 | 主执行者 | 停止该实例后续验收，先修身份 |
| G1 SSE 合同 | 注释心跳回归全绿；真实慢流收到 done；非法事件仍拒绝 | 前端/主执行者 | 回退 parser，保留失败样例 |
| G2 权限反向 | 双账号跨 ID/撤权/下载/旧版本全部拒绝并留审计 | 后端/负责人 | 不签权限，修策略点 |
| G3 业务链路 | 普通问答、试检索、Office、KB 发布有同构建连贯证据 | 主执行者 | 按链路拆开报“未完成” |
| G4 可靠性/安全 | D0 范围内的 SQLite/Office/outbox/DB/ACL/MCP 有证据或书面排除 | 负责人 | 明确排除，不冒充通过 |
| G5 报告 | v2 单一结论、无 0/12 矛盾、负责人签字 | 负责人 | 退回补证 |

**总原则**：G0–G3 是系统验收基线；G4 按范围裁剪；G5 是结论，不是补丁。

---

## 8. 风险与回退

| 风险 | 影响 | 缓解 | 回退 |
|---|---|---|---|
| 工作区脏/源码漂移 | 证据无法归属 | R0 冻结 + hash 清单；不改用户改动 | 保留原工作区，另建 checkpoint |
| `--no-reload` | 修了代码但进程未加载 | 记录 PID/启动命令；安排重启窗口 | 重启旧进程/旧配置 |
| SSE 修复影响所有流 | 聊天/Office/恢复同时受影响 | 只改注释块处理；全量 parser 回归 | 还原 `sseParser.ts` |
| 版本改动破坏 health 合同 | 监控/测试失败 | `/health` 和 `/healthz` 保持 `status`、`version` 两字段，运行身份由本机脚本核验 | 分别回退受影响的健康契约或本机身份变更 |
| WAL/备份 | 数据风险 | 先备份、`quick_check`、隔离库演练 | 恢复备份，`journal_mode=DELETE` |
| Office 重启 | 任务失败/孤儿文件 | 明确 at-most-once；清理测试 | 保留 run 记录，人工重试 |
| 权限测试暴露缺口 | 需改共享策略 | 在隔离库/两账号测试，不放开生产 | 还原授权策略，保留失败证据 |
| 范围膨胀 | 拖慢验收 | 按 D0 裁剪；G4 可排除 | 回到本计划范围 |

---

## 9. 配置、迁移与发布边界

- **不新增业务功能开关**：G01 是缺陷修复，R1 是观测/构建信息，不新增 `FF_V2_*` 业务能力。
- 如果 WS4 决定把 outbox/trace_export 或 WAL 作为可切换能力，按 AGENTS 的配置标准单独批准，不在本计划默认启用。
- 任何新表/字段/资源类型走 Alembic，不在 `init_db` 里用 `create_all` 代替迁移。
- WAL 不是 schema 变更，但需备份、隔离演练和回退说明。
- 修复后需要重启 API 才能加载；前端需要刷新/重建；共享服务重启需负责人批准。
- 报告采用 v1 + v2/addendum，不覆盖历史审计材料。

---

## 10. 待负责人决定

| 编号 | 决策 | 影响 |
|---|---|---|
| D0 | 负责人确认本轮仅验收 A 单机 Electron，B 多用户 Web 正式验收延期 | A 按本机、单用户、SQLite 口径取证，业务范围细项、容量和签收阈值待确认。B 的隔离材料保留，恢复验收时另核 B 适用门禁 |
| D1 | 是否要求逐文档独立 ACL？ | 决定是否新增 `DOCUMENT` 资源/ADR |
| D2 | Office 任务要求 at-most-once，还是断点续跑？ | 决定是否引入队列/恢复机制 |
| D3 | outbox `trace_export` 是否在验收范围？ | 决定是否接线/死信 |
| D4 | 是否现在启用 WAL？ | 决定备份/并发测试计划 |
| D5 | 已确认公开 `/health` 仅返回 `status`、`version`，完整运行身份由本机脚本读取 | 用本机清单、同请求 span 和公开响应契约测试关闭 G0 |

2026-11-14，负责人暂停 Office 开发、功能扩展及 R3-03、R4-02 验收，保持现有运行配置。已有 Office 证据留档，A 单机其余适用链路继续。

未决项按受影响的 Gate 保留。已获授权的隔离验证继续，涉及目标维护、外发、发布或生产权限及数据操作时按各自批准窗口执行。权限、数据隔离和审计为两批安全门禁。

---

## 11. 交付物

1. 本计划：`docs/plans/2026-11-13-system-repair-plan.md`
2. 运行身份脚本与测试：`scripts/verification/runtime_identity.py`、`apps/api/app/tests/test_build_info.py`
3. SSE 修复与回归：`apps/web/src/utils/sseParser.ts`、`apps/web/src/utils/sseParser.test.ts`
4. 验收证据：`docs/reports/architecture-audit-2026-11-12/2026-11-13-acceptance-architecture-evidence-v2.md`
5. 交接记录：`docs/migration/2026-11-13-system-repair-handoff.md`
6. Gate 评审记录：构建、范围、证据、结论、剩余限制

---

## 12. 本计划不授权

- 不授权提交/合并/推送；
- 不授权重启共享 API/Vite/Electron；
- 不授权修改 `data/app.db` 或生产数据；
- 不授权发布/激活知识库；
- 不授权调用真实模型或外部业务库；
- 不授权扩大任何账号权限；
- 不授权安装新基础设施或替换 SQLite。

执行前按任务逐项确认；已明确的授权不重复询问，未明确的边界不自行扩大。
