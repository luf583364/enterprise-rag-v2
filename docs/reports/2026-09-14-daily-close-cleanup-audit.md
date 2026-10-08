# 2026-09-14 每日收尾清理审计

审查阈值：本地日期 2026-09-14 减 7 天，即目录日期早于或等于 2026-09-07；系统临时文件使用严格的 168 小时时间窗。所有路径先解析为绝对路径并确认位于允许根目录内。

## 已删除（低重要度）

- `.planning/2026-09-01-p1-e0-catalog`：计划明确完成；E0 Catalog 的设计、开关、验证与边界已进入 `docs/learning/daily/2026-09-01.md`、工程记忆及正式决策/后续运行文档。目录仅剩可替代的 `task_plan.md`、`findings.md`、`progress.md`。
- `.tmp-pytest-kb-hash-backfill`：可完整读取；仅含 pytest 生成的两个状态 JSON 和一个合成文本，共 3 个文件。
- `apps/.tmp-pytest-profile-agent-rerun`：可完整读取；仅含 pytest 生成的 8 个 SQLite 数据库和 6 个 JSON artifact，共 14 个文件。

以上为到期临时资产清理，不可恢复；没有删除仓库正式测试源码。

## 已保留（高重要度）

- `.planning/2026-08-31-report-snapshot-integrity-isolation`：是 `.planning/.active_plan` 当前指向，禁止清理。

## 已保留（中重要度）

以下 51 个计划目录含 Owner 决策、真实数据库/生产式验证、迁移/切流材料、未决项、唯一测试证据，或尚未逐项证明已完整迁移到正式文档与 Obsidian。按“拿不准就保留”处理：

- `2026-07-15-first-user-readiness-audit`
- `2026-08-10-acceptance-remediation`
- `2026-08-10-operational-control-plane-v1`
- `2026-08-10-project-acceptance`
- `2026-08-11-business-query-regression-fix`
- `2026-08-11-fde-interview-showcase`
- `2026-08-12-capability-redundancy-audit`
- `2026-08-12-document-normalizer-integration`
- `2026-08-13-query-understanding-brain-v1`
- `2026-08-21-da5-cancellation-token-sub-b`
- `2026-08-21-execution-cancellation-callback`
- `2026-08-21-operations-quality-restoration`
- `2026-08-21-sales-logistics-reporting`
- `2026-08-24-formal-data-source-audit`
- `2026-08-24-lf-chat-runtime`
- `2026-08-24-lf-five-layer-validation`
- `2026-08-24-lf-source-publication`
- `2026-08-25-authorization-control-plane-batch01`
- `2026-08-25-department-membership-batch3`
- `2026-08-25-legacy-role-security-convergence`
- `2026-08-25-rbac-batch2`
- `2026-08-25-sales-logistics-v1-final-acceptance`
- `2026-08-25-sales-monthly-v1-completion`
- `2026-08-26-batch4-resource-authorization-v2`
- `2026-08-26-batch5-1-cutover-readiness`
- `2026-08-26-batch5-scope-grant-v2-runtime-cutover`
- `2026-08-26-chat-streaming-experience`
- `2026-08-26-revised-batch3-department-membership`
- `2026-08-27-authorization-page-localization`
- `2026-08-28-kb-isolation-architecture-audit`
- `2026-08-28-kb-legacy-reprocess-release`
- `2026-08-29-kb-readable-resource-view`
- `2026-08-31-api-boundary-auth-hardening`
- `2026-08-31-bugfix-006-routing-diagnosis`
- `2026-08-31-chat-attachment-routing-fix`
- `2026-08-31-desktop-dev-client`
- `2026-09-01-archify-architecture`
- `2026-09-01-dsh-enterprise-skill-runtime-design`
- `2026-09-01-home-layout-adjustment`
- `2026-09-01-kb-no-result-diagnosis`
- `2026-09-01-p2-fixed-e0-compile`
- `2026-09-01-p3-fixed-e0-primary`
- `2026-09-02-p35-entry-gate-audit`
- `2026-09-02-p4-entry-and-first-effect`
- `2026-09-03-attachment-full-text-batch4`
- `2026-09-03-attachment-full-text-batch5`
- `2026-09-03-attachment-full-text-batch6`
- `2026-09-03-attachment-targeted-retrieval`
- `2026-09-03-primary-cutover-validation`
- `2026-09-03-session-attachment-library`
- `2026-09-03-v01-cockpit-integration`

## pytest 到期目录

- 删除 2 个已通过纯临时审查的精确目录。
- 剩余 74 个：59 个因 ACL/读取错误无法完整审查；15 个可读目录含非纯临时扩展名或其他无法证明可再生的资产。全部保留。
- 正式 `apps/**/tests/`、`tests/` 和任何 `test_*.py` 均不在清理范围。

## 根目录日报镜像

- `2026-09-10.md`、`2026-09-11.md`、`2026-09-14.md` 是正式日报镜像；保留。没有按“临时 Markdown”删除。

## 系统临时图片与磁盘

- `C:\Users\19161\AppData\Local\Temp`：超过 168 小时的直接图片候选为 0；未删除。
- `E:\CodexData\Data\temp`：指定目录不存在；未删除。
- C 盘可用空间审查前 `25,886,621,696` bytes，审查后 `25,886,412,800` bytes。仓库清理发生在 E 盘；C 盘约 204 KiB 的并发下降属于观察值，不能归因于本次清理。
