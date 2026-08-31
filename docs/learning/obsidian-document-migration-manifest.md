# 2026-08-28｜当前 Markdown 文档到 Obsidian 的迁移清单

> 本清单只覆盖 2026-08-28 当前磁盘仍存在的文件，不追溯已经删除的历史文件。它记录“源文档为什么有用、汇总到哪张 Obsidian 笔记、哪些内容只引用不复制”。

## 1. 盘点范围

| 范围 | 当前数量 | 处理方式 |
|---|---:|---|
| `docs/**/*.md` | 363 | 主题聚合、保留源路径和形成时间 |
| `.planning/*/{task_plan,findings,progress}.md` | 113 | 仅作为执行证据与状态线索，不直接复制正文 |
| `docs/learning/**/*.md` | 49 | 已由 Daily Retrospective / Obsidian Journal 覆盖，不重复迁移 |
| 根目录 `README.md` / `CHANGELOG.md` / `DESIGN.md` / `AGENTS.md` | 4 | 汇总到技术栈、文档地图、前端和门禁知识 |
| `tests/evaluation/README.md` / `scripts/showcase/README.md` | 2 | 汇总到测试验收与展示门禁 |
| `data/quarantine/.../README.md` | 1 | 只记录隔离边界，不复制原始知识文档 |

不迁移：`.claude/`、`.agents/` 的工具/Skill 指令，`node_modules/`、`.venv/`、pytest/Playwright 临时输出，`data/raw_documents`、备份、验证副本和任何原始客户/产品文档正文。

## 2. 文档权威顺序

1. `docs/architecture/system_operating_guide.md`：当前运行真值与能力状态。
2. 当前 accepted ADR：职责、边界和取舍。
3. `docs/api/`：版本化合同。
4. `docs/architecture/`：实现结构、调用链和审计事实。
5. `docs/runbooks/`：操作、切流、回滚与故障处置。
6. `docs/migration/`、`docs/reports/`：兼容、交接、Gate 与验证证据。
7. `docs/plans/`、`.planning/`：方案和执行过程；不得仅凭存在或 status 字段推断已完成。
8. `docs/showcase/`：演示和求职表达资产，不是生产运行权威。

## 3. 路由规则

| 文档性质 | Obsidian 位置 | 规则 |
|---|---|---|
| 当前技术栈、数据流、功能链路、使用说明、测试方法 | `06_工程知识` | 生成知识卡，按主题合并设计/合同/测试/手册 |
| 已证实根因、通用修复、验证、防复发 | `03_问题与解决方案` | 只在已有问题卡缺失时新增；未证实用 investigating |
| Accepted/Proposed/Superseded 架构选择 | `04_架构与决策` | 保留原日期、状态、替代关系和回滚边界 |
| 执行计划、迁移阶段和当前状态 | `05_任务与计划` | 生成时间线索引，不把历史计划全部变成活跃任务 |
| 日报、工程记忆、排错手册 | existing daily/knowledge/issue | 标记 covered，禁止重复迁移 |

## 4. 主题迁移映射

| 主题 | 主要源文件/目录 | 目标笔记 | 类型 |
|---|---|---|---|
| 当前技术栈与工程工具链 | `README.md`、`apps/api/pyproject.toml`、`apps/web/package.json`、`packages/shared-types/package.json`、deploy/config | `enterprise-rag-v2 当前技术栈与工程工具链` | knowledge |
| 文档资产地图与阅读顺序 | 本清单、`AGENTS.md`、`README.md`、`docs/**` | `enterprise-rag-v2 文档资产地图与阅读顺序` | knowledge |
| 五层运行时与合同 | operating guide、五层 ADR、`docs/api/*`、runtime audits | `五层运行时主链、合同与能力状态地图` | knowledge |
| Query Routing 与上下文 | query envelope/route plan/context assembly、QR plans/checklist、entity registry | 并入五层地图并链接现有 QR/Entity Registry 知识卡 | merge/reference |
| Execution / Evidence / Analysis / Delivery | EE handoff、evidence/analysis/delivery contracts、AgentRun、report snapshot | 并入五层地图和企业报表交付时间线 | merge/reference |
| 知识库摄取到语义路由 | ingestion audit、Markdown/normalization ADR、Release/Snapshot、semantic routing、KB plans/handoffs/reports | `知识库摄取、发布、快照与语义路由时间线` | knowledge |
| Profile 自动草稿 | 2026-08-28 ADR/API | `知识库画像自动草稿与人工发布门禁 v1` | decision |
| 历史失败文件重处理 | 2026-08-28 plan、quarantine README、legacy import contract | `历史知识库失败文件重处理与隔离边界` | knowledge |
| 身份、组织与授权 | auth/RBAC/membership/resource auth/ScopeGrant docs、plans、runbooks | `身份、组织、角色与资源授权控制面时间线` | knowledge |
| 销售物流分析 | `docs/analytics/*`、DA ADR/contracts/plans、Business Workspace reports | `销售物流受治理分析与报表交付时间线` | knowledge |
| 企业报表与多格式 Delivery | report/delivery contracts、report rendering R1–R4、Report Skill/visual audit | `企业报表、快照与多格式交付工程时间线` | knowledge |
| 前端与会话体验 | `DESIGN.md`、frontend plans、chat/session/SSE/navigation docs | `前端控制台、流式会话与可访问性交互时间线` | knowledge |
| 测试、回归与门禁 | `tests/evaluation/README.md`、migration checklist/ledger、reports、showcase acceptance | `测试、验收、回归与发布门禁体系` | knowledge |
| 运维与负责人接管 | operating guide、runbooks、system-review、deployment、BLOCKERS | `运行维护、故障处置与项目负责人接管索引` | knowledge |
| 架构决策演进 | 66 个 `docs/decisions/*.md` | `当前权威架构决策时间线` | decision |
| 执行方案演进 | 94 个 `docs/plans/*.md`、113 个 `.planning` Markdown、handoffs/reports | `仓库执行方案时间线与当前状态索引` | task |

## 5. 时间线规则

- 文件名含 `YYYY-MM-DD` 时，以该日期作为原始形成时间。
- ADR 内的 Accepted/Proposed/Superseded 状态优先于文件修改时间。
- 无日期文件使用 Release/CHANGELOG 或首次 Git 形成日期；无法可靠确认时标“日期待确认”。
- 本批迁移卡统一以 `2026-08-28` 作为整理日期，并在正文按 `2026-07 → 2026-08` 展开源文件时间线。
- 同主题已有知识卡时使用双向链接或“Codex 更新”，不创建仅标题不同的重复卡。

## 6. 问题卡去重结论

- `docs/learning/troubleshooting-playbook.md` 当前已经同步为 41 张 Obsidian 问题卡，覆盖 Windows ACL/tzdata、Oracle、SSE、授权依赖、FeatureFlag、SQLite 时区等证实问题。
- `conversational_analytics_incident.md`、backup/cutover runbook 是处置流程，进入工程知识索引，不冒充单一根因问题。
- `docs/reports/BLOCKERS.md` 与计划中的“未决项”只作为状态证据；未证实根因不新建 resolved 问题卡。

## 7. 增量维护规则

- 新增/修改 ADR：更新决策时间线及对应主题知识卡。
- 新增功能 design/implementation：先找同主题卡追加；只有责任边界独立时才新建。
- 新增测试报告：追加到主题卡的“验证证据”，不独立复制整个报告。
- 新增 runbook：加入运行维护索引，并在相关功能卡建立双向链接。
- 新增证实问题：更新仓库排错手册并同步 issue；未证实时标 investigating。
- 每次迁移后重建 `00_项目知识库导航.md`，回读目标文件并记录总数。
