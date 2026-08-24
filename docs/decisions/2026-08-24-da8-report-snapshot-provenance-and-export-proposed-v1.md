# ADR: DA-8 报表快照 provenance 与四格式导出 v1

## 状态

`PROPOSED`。本 ADR 不启用运行时能力、不改变既有快照或导出行为；须经 owner
接受后才能按下述批次实现。

## 背景

DA-8 要把已受治理的分析交付为可预览、可下载、可审计的 HTML、PDF、XLSX 和 CSV。
当前唯一主链已经规定：Delivery 只消费 Verified Analysis 和 Evidence-owned citation
identity，不能检索、重算、扩展数据范围或生成新的事实。

仓库已有两个不同世代的快照：

- 旧 `ReportSnapshot` 包含 `period_start`、`period_end`、`created_by_role` 和为旧
  `ReportRenderModel` 准备的业务 JSON；它只能作为 compatibility 路径的输入。
- `ReportSnapshotV2` 已闭合 `AnswerViewModelV2`、Analysis、Evidence、Directive、
  runtime/data-profile/source-binding lineage，并校验内容哈希；但它没有规范的
  `reporting_period`，也没有来自认证授权上下文的创建者角色 provenance。

因此当前 V2 不能直接调用 `ReportRenderModelBuilder`：该 builder 的
`ReportHeaderModel` 要求统计起止日期和 `report_created_by_role`，而把 V2 强制降格
成 V1 会丢失其受治理的 artifact closure，或诱发从正文、data-as-of、冻结时间或调用者
文本猜测期间/角色。后者不符合审计要求，也违反 Delivery 不得改变事实和 scope 的边界。

现有四个 renderer 已经只接收同一个 `ReportRenderModel`，不执行 SQL、Analytics、
LLM 或 RAG；这个接口应复用，而不是重写四条导出管线。

当前工作树另有未落库的 `20260821_0029_user_account_lifecycle.py`，且
`tables.py`、`db.py` 已被其它工作修改。本 ADR 不预留迁移编号，也不创建快照持久化
迁移；任何下一份 Alembic revision 必须在 0029 合并、当前 head 与冲突状态复核后产生。

## 需求与约束

功能目标：冻结一个可重放的受治理报告、以同一展示模型输出四种格式、在授权后可检索
和下载，并为每次读取/导出保留审计线索。

非功能约束：内容和血缘不可变、无隐式补值、确定性渲染、最小化 PII、持久化加密、
幂等、可关闭、旧路径不受影响。跨越 Delivery 合同、持久化、REST 与 SSE 的变更必须
拆批并经过 owner gate；不得引入第二条业务分析或导出编排链。

## 决策

选择 **B：发布新的 `ReportSnapshotV3` 合同**，而不是把 V2 降格为 V1，也不是把
`ReportHeaderModel` 的关键字段改为可空。

`ReportSnapshotV3` 是对 V2 的增量版本化冻结对象，必须完整继承/验证 V2 的 artifact
closure 和 content hash 语义，并额外冻结以下 Delivery-owned、非分析字段：

- `reporting_period`：明确的 period type、起止日期、业务时区、period label 的确定性
  组成输入，以及它来自已授权 Route/Analysis/Delivery request 的引用；它不是
  `data_as_of`、`frozen_at` 或从 AnswerView 文本提取的替代品。
- `creator_provenance`：受认证主体的安全 actor reference、创建时的规范 role ID/role
  version（或授权快照引用）和创建时间。客户端给出的显示名或角色文本不得成为事实来源。
- `render_contract_ref`：所用 render template、renderer version 和渲染输入 hash 的可追溯
  绑定；导出文件可引用该冻结模型，不能携带自行改写的指标或 citation。

`ReportHeaderModel` 继续要求 period 和 role。新的纯 projection
`ReportSnapshotV3 -> ReportRenderModel` 只把已冻结字段映射为 header、lineage、限制、
表格、图表和 citation 安全展示；字段缺失、ref/hash/version 不匹配或 scope 不可验证时
必须拒绝生成，而非输出空值、`unknown` 或补推值。

HTML、PDF、XLSX、CSV 继续复用一个且仅一个 `ReportRenderModel`：HTML renderer 生成
展示 HTML，PDF renderer 只消费该 HTML，XLSX renderer 与 CSV renderer 只消费同一模型。
它们不得重新读取 `ReportSnapshotV3` 的原始 payload、重新查询源库、重算 KPI/比较值、
重新映射 Citation，或根据页面文本推断业务结构。

## 分批边界与迁移路径

### B1：合同与纯 projection

新增 V3 domain/API 文档、schema、codec 和 `ReportSnapshotV3 -> ReportRenderModel`
builder。保留 V1 builder/renderer 输入不变；禁止 V2-to-V1 适配。此批不接数据库、REST、
SSE 或 feature flag。

### B2：V2-family 持久化与审计

在现有 `ReportService` / `SqliteReportStore` / `SessionFactory` 边界内，增加 V3 的独立
store 方法和加密 payload 表；不改写 V1 表或复用其语义不同的 `is_latest` 规则。实现
幂等 snapshot identity、content-hash 冲突拒绝、原子 snapshot/receipt/outbox/audit 写入、
受控读取和下载审计。此批必须等待 0029 正式落地并重新确认 Alembic head；不得碰当前
其它会话的 dirty persistence 文件。

### B3：REST、下载与受控 Delivery effect

在同一 Delivery service 上增加 V3-only 的读、预览和导出端点；请求先经认证、RBAC、
workspace/source scope 及 artifact closure 校验，再解析受保护 payload。返回对象只含
安全投影、artifact ref、导出元数据和必要的 trace/audit correlation ID；不回传原始
Evidence、SQL、内部 policy、凭据或未授权 PII。失败使用明确的 typed refusal/degraded
outcome，绝不静默回退到旧 `ReportService.generate`。

### B4：SSE/Frontend 与开关切流

只有在 B1--B3 均通过后，才新增/版本化 AnswerView V2 的 report-ready/export receipt
事件和前端消费。事件变更严格遵守铁律 10：同一批更新
`apps/api/app/schemas/events.py`、`packages/shared-types/`、
`apps/web/src/types/events.ts`、`apps/web/src/utils/sseParser.ts` 和回归用例；不能只在
后端发事件或由前端从 Markdown 猜测报告结构。

真实入口必须受默认关闭的 `FF_V2_*` feature flag 保护，完整镜像到 `.env`、
`.env.example` 和两份 application YAML，并覆盖 default-off、local-on、enabled、disabled
rollback 测试。flag 关闭时仅回到已工作的旧交付路径，不能绕过 RBAC、binding、证据校验、
审计或加密；已创建的 V3 snapshot 保持不可变且不可借 flag 直接暴露。

## 失败、安全与 PII 语义

| 情况 | 必须结果 |
| --- | --- |
| reporting period 或 creator provenance 缺失/不闭合 | 拒绝冻结或渲染；不置空、不猜测 |
| snapshot/ref/hash/schema 不一致 | 拒绝读取、渲染和导出；记录安全审计 |
| scope、RBAC、workspace/source binding 失败或过期 | fail closed，不泄露存在性之外的信息 |
| 持久化、outbox、审计任一原子写失败 | 整体回滚或留下可重试的受控未完成 effect；不声称导出完成 |
| renderer/文件验证失败 | 不发布 artifact；保留安全错误和可重试 receipt |
| SSE 断连/重复投递 | 以 receipt/idempotency key 恢复，不重复导出或改变 snapshot |
| 可选格式不可用 | 明确该格式 degraded/refused；不伪造成功 |

快照 payload、导出文件和受限 replay 数据按现有受控存储原则加密；日志、SSE、错误和
preview 只输出允许字段。actor 标识优先使用不可逆或受控 reference，明文姓名、客户
明细、地址、电话、司机/车辆信息和原始业务行不得因为“报表 provenance”进入公开 DTO。
下载授权、审计、保留期与删除策略必须沿用/等待 Restricted Replay 与 Delivery effect 的
owner 决定，不能由本 ADR 暗中设定。

## 后果

正面结果：V3 把报告期间和角色来源作为不可变事实，能保持 V2 的治理闭包；四格式导出
保持一个展示模型和一条 Delivery 主链；V1 兼容路径无需被破坏。

代价：需要一个新 contract、独立持久化表/迁移、API/SSE 兼容测试和额外审计路径；在
B1--B4 完成前，V2 只能被冻结，不能被宣称为已可正式导出。

## 备选方案

### A：将 `ReportHeaderModel` 关键字段改为可空

拒绝。它把审计所需 provenance 退化为“可选展示信息”，允许外部 renderer 遇到 null
时自行降级或猜测，且无法区分“尚未冻结”与“历史上不存在”。它适合无审计的临时预览，
不满足本计划的正式报告要求。

### 将 `ReportSnapshotV2` 静默转换为 V1

拒绝。V1 的 JSON 业务结构、`created_by` 字段和 latest 规则不是 V2 artifact closure 的
等价表达；转换会建立第二个真相来源，并且让旧 builder 对新治理事实作未经授权的解释。

### 为 HTML/PDF/XLSX/CSV 各自实现 V2 renderer

拒绝。会复制布局、格式化、详情限额与 Citation 行为，违背一个 `ReportRenderModel` 的
确定性输入原则，且显著放大审计和回归成本。

## 验收与测试门

- V3 合同：schema/hash/ref closure、period/creator 来源、冻结时间、非法降格和 PII
  投影的单元及兼容测试。
- Projection/render：同一 V3 snapshot 只构建一个稳定的 `ReportRenderModel`；四种格式
  内容哈希/关键正文、限制、citation、时区及 header 一致性测试；renderer 无 SQL/LLM/
  Analytics 调用测试。
- Persistence/effects：加密、迁移升级、幂等、并发冲突、事务回滚、outbox 重试、审计、
  授权读取、过期 scope 和拒绝不泄露测试。
- API/SSE/Frontend：契约、parser、断连重放、旧客户端兼容、下载授权、enabled/disabled
  flag 及五文件同步回归测试。
- 完整回归：后端 `pytest`、前端 `vitest`、受影响 `tests/evaluation/`、格式/lint 与
  `git diff --check` 全绿后，才由 owner 判定 DA-8 phase gate。

## Owner acceptance

实施前必须逐项确认：

1. 接受方案 B，并确认新快照 schema 的版本名与 V1/V2 兼容策略；V2 不通过可空 header
   或降格途径获得导出资格。
2. 确认 `reporting_period` 以已授权的分析/交付请求为真相来源，明确 period type、时区、
   边界包含规则；它不等同于 `data_as_of` 或 `frozen_at`。
3. 确认 creator provenance 的授权真相来源、可向用户显示的最小字段，以及角色变更后的
   历史显示/下载语义。
4. 确认 V3 payload、导出 artifact、effect receipt/outbox/audit 的保留和删除策略，以及
   已接受命令在 scope expiry 与 cancellation/effect-commit 竞态下的处理规则。
5. 确认 0029 落地后才可发起独立迁移批，并审查 B2 的加密、审计和权限方案。
6. 确认 B4 的 SSE event 名称/版本、旧客户端策略和 feature-flag 切流/回滚窗口。

## 参考

- [五层运行时与 Delivery 边界](2026-07-26-five-layer-runtime-delivery-boundary-v1.md)
- [DA 销售物流五层主链 ADR](2026-08-21-sales-logistics-analytics-five-layer-primary-v1.md)
- [当前实现矩阵](../analytics/current_implementation_matrix.md)
- [Report Delivery Snapshot v1 合同](../api/report_delivery_snapshot_v1.md)
- [Delivery effects v3 合同](../api/delivery_effects_v3.md)
- [AgentRunState v3 合同](../api/agent_run_state_v3.md)
- [`ReportSnapshotV2`](../../apps/api/app/domain/reporting/snapshot_v2.py)
- [`ReportRenderModel`](../../apps/api/app/domain/reporting/render_model.py)
- [`ReportRenderModelBuilder`](../../apps/api/app/application/report_render_model_builder.py)
- [`ReportDeliveryExportServiceV1`](../../apps/api/app/application/report_delivery_export_v1.py)
