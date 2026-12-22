# AGENTS.md

> Governance for the **enterprise-rag-v2** repository. Read this before any change.
> Authoritative plan lives in Obsidian: `东华能源智能客服与知识库管理系统/V2版本_1.md`（最终版整合计划与三方分工）+ `V2版本_2.md`（实战问题统计 + 8 修复包）。

## Project scope

This repository is **V2** of the enterprise RAG assistant. V1 lives at
`E:/TraeWorkStation/AICustomerService/demo` and is **frozen** (tag `v1-baseline`):
it must not be modified from this repository. V2 is built clean — we migrate
**raw assets** (documents, MySQL schema/data, bad cases, prompts) and **rebuild
every derived index** (vectors, chunks, table-fact index, caches).

## 职责与实施授权

- 主执行者负责约定结果、受影响调用链、证据核对和最终交接。获准委派时，子任务完成不等于整体完成。
- 负责人决定业务语义、架构及关键安全边界、重大变更和最终验收；阶段切换与发布继续遵守既有门禁。
- 开始任务时简述目标、完成标准及授权边界，并检查适用规则、相关源码、Git 状态和已有变更。
- 未获得当前任务的业务代码实施授权前，只进行获准的分析、验证和方案设计。明确允许修改业务代码或批准具体方案，均可构成实施授权；已授权范围内不逐步重复审批。
- 测试、临时文件、依赖安装、外部调用、数据操作、服务重启和发布分别遵守任务授权；分析或修复授权不自动包含这些操作。

## 工作方法与证据

1. **理解现状。** 沿真实入口核对调用链、状态和已有保护，说明涉及模块及未知项。不得凭文件名或架构描述推定实现，也不得静默缩小用户目标。
2. **诊断验证。** 提出可检验假设，说明触发条件、支持证据及可能推翻假设的检查。优先复用现有测试、保存响应和隔离替身；环境或测试设施失败与产品缺陷分别记录。
3. **设计最小方案。** 说明原因、已有保护为何不足、最小修改、受影响调用方、验证及回退。优先复用既有机制；新增复杂度按下方 Coding rules 说明必要性。证据不足时只能提出待验证方案，不得宣称根因已确认。
4. **授权后实施。** 保留并发成果，限定修改范围，不做无关重构。按风险执行定向检查及必要回归，遵守全部适用的合同、安全、测试和发布要求。

以上是工作步骤，不要求分别生成文档或逐阶段审批。可信复现或足以定位缺陷的请求链证据可以支持修复设计，不要求稳定复现或多个入口同时失败。

重要技术结论标明证据强度：

- 已运行验证：注明命令或记录、实际结果、版本及覆盖边界。
- 静态代码确认：注明路径、函数或类、行号及成立条件。
- 合理推断：注明依据、缺少的证据及验证方法。
- 未知：明确当前无法判断的内容。

运行证据还应说明结论属于缺陷、符合设计的行为或原判断被推翻。替身验证不等于真实外部系统验证；源码、实际加载和用户结果分别留证。模型解释或自评不能代替执行事实和质量验证。

## 交接与学习

交接按任务规模说明结果、原因与证据、实际改动、测试覆盖和未验证事项；不强制固定段数。未实施或未验证时说明原因，不以测试数量、服务健康或单个步骤成功代替用户验收。

重要任务可按负责人的长期学习偏好附简短讲解。学习互动、理解程度记录和面试准备不属于工程完成或发布门禁；紧急诊断及授权内止损不等待教学问答。

限定任务完成后停止，不自动进入修复、部署或扩大范围；相关新证据需要重新检查时，仍受当前授权约束。

## 文档分工

本文件维护执行边界、职责和权威索引。默认读取
[排错手册当前执行区](docs/learning/troubleshooting-playbook.md#修复与交付执行规则)，
再按任务查相关专题；[工程记忆](docs/learning/engineering-memory.md#主题索引)保存经验和历史证据。
已读且仍适用的内容可复用，不新增重复规则或强制学习台账。

批准合同决定边界，验收证据支持完成状态；较新的日期或历史授权本身不扩大当前授权。

## Source of truth

- API / event contracts: `docs/api/` + `packages/shared-types/`
- Architecture decisions: `docs/decisions/`
- Migration checklist: `docs/migration/`
- V1 call chain & risk register: `docs/architecture/v1_call_chain.md`,
  `docs/migration/v1_risk_register.md`
- Reference projects and fix-package mapping: `docs/decisions/github_solution_mapping.md`
- Table mapping pipeline (auto-infer → confidence gate → review-once →
  registry; supersedes "human writes mappings"): `docs/decisions/table_mapping_pipeline_plan.md`
- Text-First ingestion audit: `docs/architecture/ingestion_textfirst_audit.md`
- **V1→V2 capability ledger**: `docs/migration/v1_v2_capability_ledger.md`
- Experimentable RAG boundaries: `docs/architecture/experimentable_rag_boundaries.md`
- **System operating guide** (actual wiring and live/stub status): `docs/architecture/system_operating_guide.md`
- **Five-layer runtime + independent Delivery** (**current architecture authority**):
  `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`
- **Historical four-layer runtime + RAGFlow capability alignment** (superseded
  for runtime decomposition and Delivery ownership; its Query Routing,
  Execution, Evidence, control-plane, adapter, failure, and rollout decisions
  remain applicable where the five-layer ADR does not replace them):
  `docs/decisions/2026-07-20-four-layer-ragflow-capability-alignment.md`
- **QueryEnvelope v1** (trust, server memory, resources, trace/replay): `docs/api/query_envelope_v1.md`
- QueryEnvelope runtime (builder/provider/legacy adapter, fail-closed and rollback):
  `docs/decisions/2026-07-20-query-envelope-runtime-v1.md`
- **RoutePlan v1** (Goal/disposition, validation, scope, clarification and trace):
  `docs/api/route_plan_v1.md`
- Restricted Replay (authorization, AES-GCM, gated reads, audit, retention and rollback):
  `docs/decisions/2026-07-20-restricted-replay-v1.md`

## Five-layer modular runtime architecture

The owner-approved and current authoritative runtime architecture is one
five-layer main chain:

`Query Routing -> Execution -> Evidence -> Analysis -> Delivery`

The 2026-07-26 five-layer ADR supersedes the earlier four-layer decomposition
and the old placement of Delivery inside Analysis. Capability rollout status is
tracked separately: a path may still be compatibility-only, disabled, or not
yet fully cut over without changing the five-layer architecture authority.
Frontend is a consumer outside the five runtime layers, not a sixth layer.

Do not confuse these runtime responsibility layers with source-code dependency
layers or directory names such as API/Application/Domain/Infrastructure. Those
are implementation-organization concepts and do not redefine the runtime chain.

This is a mandatory boundary for all new runtime capabilities. Existing code
may be migrated incrementally behind feature flags, but no new feature may add
a second orchestration chain or silently couple two layers together. RAG,
business lookup, descriptive analytics, report generation, and future tools
must join the same main chain through typed extension points.

### Layer ownership

1. **Query Routing layer（用户 Query 路由层）**
   - Owns request normalization, the single shared short-term-memory read,
     semantic understanding, deterministic slot resolution, clarification,
     intent classification, and top-level route selection.
   - Produces a typed route/request plan; it does not retrieve documents,
     execute SQL, call business tools, assemble evidence, or generate the
     final answer.
   - Short-term memory is used once here. Retrieval and downstream analysis
     modules must consume the resulting context packet and must not maintain a
     second independent conversation-memory mechanism.
   - LLMs may interpret natural-language queries, but deterministic business
     slots, authorization results, and governed bindings cannot be overridden
     by model output.

2. **Execution layer（中间执行层）**
   - Owns single-versus-composite planning, DAG/step dependencies, execution
     budgets, plan validation, scheduling, timeouts, retries, cancellation, and
     invocation of registered capabilities/tools.
   - RAG retrieval, governed business lookup, descriptive analytics, and other
     data operations are execution capabilities, not alternate top-level
     pipelines.
   - Produces typed `ToolResultEnvelope`-style results with provenance and
     policy outcomes. It must not compose final narrative answers or fabricate
     citations.
   - A tool may access only the scope granted to that call. A retry or delta
     replan may change the method or query but must never broaden tenant, role,
     source, entity, row, or field scope.

3. **Evidence layer（Evidence 证据层）**
   - Owns normalization of tool results, deduplication, provenance retention,
     source/version binding, conflict detection, coverage calculation,
     evidence sufficiency, limitations, and evidence-safe citation references.
   - Converts heterogeneous tool output into one governed evidence contract;
     raw backend rows, unrestricted metadata, credentials, and internal policy
     details must not leak into answer-facing DTOs.
   - Produces an evidence bundle plus a typed sufficiency decision. It does not
     write the final management interpretation or report.
   - If evidence is insufficient, it may issue a bounded typed requirement to
     the Execution layer; it may not call a tool directly or expand data scope.

4. **Analysis layer（最终分析层）**
   - Owns calculations over approved evidence, candidate claims, claim-to-
     evidence verification, interpretation, limitations, and deliverability
     decisions.
   - Every factual claim and material number must resolve to evidence IDs or be
     removed/refused. The layer must distinguish facts, calculations,
     inferences, and recommendations.
   - It consumes evidence and cannot query a database, vector store, or tool
     directly. Missing evidence returns a typed replan/refusal outcome through
     the orchestrator rather than creating a hidden retrieval path.
   - Its formal output is a versioned verified analysis result. It does not own
     Vue components, CSS, HTML, Markdown layout, export implementations, or
     transport effects.

5. **Delivery layer（交付层）**
   - Owns deterministic reading order, delivery sections and blocks, Chat /
     Artifact / Report / Export surfaces, locale/timezone formatting, preview,
     explicit presentation degradation, and controlled delivery shapes.
   - It consumes verified Analysis output and Evidence-owned citation identity.
     It may select and present existing Claim, Calculation, Limitation,
     Evidence, and Citation IDs, but cannot create or change facts, numbers,
     scope, permissions, or citations.
   - It cannot retrieve, execute SQL/tools, perform hidden analysis, or request
     broader evidence. Frontend renders its typed view model and does not infer
     business structure from free-form text.

### Cross-cutting control plane（不可插拔绕过的数据控制面）

Authentication, RBAC, capability allowlists, source/entity bindings, row and
field policies, read-only database enforcement, runtime-data-profile isolation,
execution budgets, audit, trace, release/index provenance, and evidence verification are
cross-cutting mandatory controls. They are not optional plugins and no feature
flag may bypass them. Every layer transition must preserve `request_id`,
`trace_id`, actor/workspace identity, runtime data-profile binding, authorized
scope, and `release_id` or equivalent version provenance.

### Contract-first extension points

- Layers communicate only through typed DTOs/protocols published in the
  repository contract sources. They must not import another layer's concrete
  infrastructure implementation or reach into its database/session/global
  state.
- The canonical boundary concepts are: query/request envelope -> route plan ->
  execution plan -> tool result envelopes -> evidence bundle and sufficiency
  decision -> verified analysis result -> delivery plan/view model. Exact
  schemas and versions belong in `docs/api/`, `packages/shared-types/`, and an
  ADR under `docs/decisions/`.
- Every extension point must define: stable capability ID, owning layer,
  interface version, typed input/output, dependencies, data-access scope,
  timeout/budget, failure semantics, observability fields, feature flag, and
  rollback behavior.
- Implementations are selected through a registry/factory or dependency
  injection behind a protocol. Core orchestration depends on the protocol,
  never on a provider-specific implementation.
- A new branch capability must attach at one declared extension point. If it
  needs to change two layer contracts, the change requires an ADR and explicit
  owner review; hidden cross-layer callbacks and circular dependencies are
  forbidden.
- Optional-module failure must be explicit and deterministic: fail closed for
  authorization/data-control/evidence-verification failures; otherwise use the
  documented fallback or return a typed degraded/refusal outcome. Silent
  fallback is forbidden.
- RAG is intentionally decomposed across the five layers: query understanding
  belongs to Query Routing, retrieval belongs to Execution, retrieval results
  are governed in Evidence, grounded claims and interpretation belong to
  Analysis, and presentation/export/transport belong to Delivery. Do not
  rebuild a monolithic RAG service that owns all five stages.

### Modularity acceptance gate

A new independently enabled runtime capability is not complete until it has
the following. A defect repair restoring an existing approved contract reuses
its controls; verify the affected requirements without mechanically adding a
new flag, ADR or module:

1. An owner-approved layer assignment and one declared extension point.
2. Versioned typed contracts and contract/compatibility tests.
3. Unit tests with adjacent layers replaced by fakes, proving that the module
   can be changed or disabled without changing unrelated modules.
4. Enabled-path, disabled-path, timeout/failure, rollback, audit, and data-
   isolation tests; composite capabilities also require DAG partial-failure
   tests.
5. No hidden memory store, direct cross-layer database access, unbounded retry,
   provider-specific DTO leakage, or duplicate citation mapping.
6. A real runtime feature-flag boundary following the mandatory configuration
   standard below. Adding code without the complete `.env` and mirror
   configuration is incomplete.
7. Updated operating-guide and architecture-decision documentation showing
   where the module attaches, which contracts it consumes/emits, and how it is
   safely removed or replaced.

## The 10 iron laws (inherited from V1, paid for in real incidents)

1. **Fix the pattern, not the instance.** One credible reproduction or a request
   trace sufficient to locate the defect can justify fixing a shared mechanism.
   Preserve the failure; check causes, affected callers and necessary variants
   before changing it. No hardcoded patches for a sentence, filename or task ID.
   Legitimate business, version and protocol branches remain valid when supported
   by contracts and evidence; do not require multiple paths to fail first.
2. **Defense in depth + single source of truth.** Guards may stack across layers,
   but the deciding token/regex is one constant (cf. V1 `_PP_TERM_RE`,
   `ASPECT_TOKENS`). Never fork the predicate.
3. **Frozen eval is immutable; train/eval strictly isolated.** A/B runs the same
   frozen eval; new data entering `train` must pass isolation check (exact /
   normalized overlap + literal Jaccard ≥ 0.8 = BLOCK).
4. **The offline flywheel never touches the live path.** Only human-approved
   labels enter train / golden sets.
5. **Determinism / business slots outrank model output.** The LoRA router is
   always shadow, switched only behind a feature flag; order numbers
   (`RD\d{8,16}`) and business slots always escape and are never overridden.
6. **Time slot has a single source.** The time guard returns `missing_slots`
   only — it never rewrites the route.
7. **Validate model changes against their actual use.** For trained/router model
   or prompt-template migrations with an offline baseline, verify formatting and
   reproduce the applicable evaluation before wiring the change (a wrong template
   cost ~15 points in V1). Ordinary provider connections follow the approved
   [model-access contract](docs/api/model_access_v1.md): connection probes,
   capability/purpose checks and explicit publication. A successful probe does not
   prove complex-task quality; verify affected user outcomes within authorization.
8. **Migrate raw assets, rebuild every derived artifact.** Vectors / chunks /
   table-facts / caches are always rebuilt, never copied.
9. **Citations are a single source of truth end-to-end.** One `CitationItem[]`
   from retrieval to the frontend — no field loss, no second mapping in the UI.
10. **A silent contract change is forbidden.** For DTO/SSE changes, inspect actual
    producers, consumers, shared types, parsers and compatibility paths; update
    affected parts together and verify compatibility. Checkpoints include
    `apps/api/app/schemas/events.py`, `packages/shared-types/`,
    `apps/web/src/types/events.ts`, `apps/web/src/utils/sseParser.ts` and regression
    cases. These are discovery hints, not a requirement to edit unaffected files.

## Allowed / forbidden

- Edit under `apps/`, `packages/`, `scripts/`, `tests/`, `docs/`.
- Do **not** modify `data/legacy_backup/`.
- Do **not** hardcode, commit or expose secrets/tokens. Use approved environment
  configuration or the [model-access encrypted credential store](docs/api/model_access_v1.md#5-发布一致性凭据与回退),
  preserving scope, version and access checks. Do not move approved managed
  credentials into `.env` merely to satisfy the old environment-only rule.
- No deletion of rollback scripts. No DB schema change without an Alembic revision.

## Coding rules

### 控制实现复杂度，保留必要防护

采用满足当前需求和既有合同的最小完整实现，优先复用现有机制，精简重复代码和已确认失效的分支。

同一信任边界内，对已经验证且未变化的条件，避免重复判空和重复校验；对外部输入、模型输出，
以及权限、版本或状态变化，保留必要检查。跨层防护遵循铁律 #2，复用判定依据，不复制互相漂移的规则。

异常处理应有明确的恢复、错误转换、记录或资源清理职责，避免无意义的层层捕获、重复记录、
吞错和伪装成功。

函数拆分、兼容分支、重试及并发机制，应有清晰职责、当前需求或具体风险依据。不得仅为假设的
未来场景增加框架，也不得仅因函数只调用一次就禁止合理拆分。新增模块、依赖、配置项或抽象前，
说明现有实现为何不足及更简单方案的局限；确需新增时，明确所属边界、维护责任及关闭或替换方式，
按既有合同与功能开关规则执行。精简不得削弱数据控制、必要错误处理、可访问性或回退能力。

普通实现取舍在既有授权内自主完成，不因“低概率风险”另设审批；涉及授权扩大、业务口径变化等
事项，继续按现有规则处理。

### 实现约定

- Backend: Python ≥ 3.11, FastAPI, Pydantic v2, SQLAlchemy/Alembic. Prefer pure
  functions for Context Resolution and the Retrieval Planner.
- Frontend: Vue 3, TypeScript, Pinia, Vite. Keep modules small and typed.
- Every new route ships with schema + tests. SSE/DTO changes follow iron law #10
  according to their actual impact.

## 文件命名、目录归属与部署边界

本节是新增代码和目录调整的统一规则。借鉴 DSH 的职责分组、明确入口和消费者同步原则，
按本项目 Python / Vue / TypeScript 技术栈落实；不照搬其包名、目录层数或插件运行机制。
具体存量盘点和迁移批次见 [目录治理规划](docs/plans/2026-11-09-code-organization-plan.md)。
规范现在适用于新增内容；迁移状态以规划和映射清单的明确记录为准。
用户已授权的目录整理应同步完成搬迁、消费者修正和验证；规范本身不额外授权删除或发布。
沿用本文件 `AGENTS.md`，不另建 `agent.md`、`agents.md` 或重复的规则来源。

### 命名

| 文件/目录类型 | 规则 | 示例 |
| --- | --- | --- |
| Python 模块、包目录 | 小写 `snake_case`，可被合法导入 | `query_envelope_service.py`、`query_routing/` |
| Python 测试 | `test_<被测模块或行为>.py` | `test_data_service_hub.py` |
| Vue 组件、页面 | `PascalCase.vue`；页面沿用所在模块的 `View` 或 `Page` 后缀 | `MessageBubble.vue`、`DataServicesPage.vue` |
| Web 普通 TS 模块 | `camelCase.ts`；composable 为 `useXxx.ts` | `deliveryStream.ts`、`useChatScroll.ts`（命名示例） |
| Web 单元测试 | 与被测模块同目录，`<原文件名>[.<行为>].test.ts` | `MessageBubble.test.ts`、`chat.lifecycle.test.ts` |
| Web E2E | `apps/web/e2e/` 下 `kebab-case.spec.ts` | `home-layout.spec.ts` |
| Web 业务目录、CSS、静态资源 | 小写 `kebab-case`；已有公共资源 URL 不仅因命名而变更 | `chat-home/`、`chat-reading.css`（命名示例） |
| Desktop JS 模块与测试 | `kebab-case.mjs`、`kebab-case.test.mjs`；仅确需 CommonJS 时 `.cjs` | `launcher-process.mjs` |
| 运维/验证脚本 | Python 用 `snake_case.py`；新增 JS / Shell / PowerShell 用 `kebab-case` | `rebuild_indexes.py`、`verify-theme-suite.mjs`（目标命名示例） |
| 共享包 | 复用 `packages/<package>/`；新增 JS 包用 `@enterprise-rag-v2/<kebab-name>` | `packages/shared-types/` |
| 新计划、报告、决策文档 | `YYYY-MM-DD-kebab-topic.md`；常设合同/指南沿用其目录现有命名 | 本节链接的规划文件 |

- 文件名表达业务对象与实际职责，避免泛化的 `helper`、`manager`、`misc`、`new`、`final`、`copy`。
  不因现有文件名包含这些词就自动改名或删除；先读实现和调用方。
- `service` 表示用例协调，`repository`/`store` 表示持久化，`registry` 表示注册与查找，
  `adapter` 表示边界转换，`executor` 表示执行，`projector` 表示已有数据的确定性投影。
  文件夹归属由实际职责和依赖决定，不能只按前缀、后缀或行数移动文件。
- `_v1`、`_v2` 仅用于有依据的合同/实现版本并存；不得为一次修补新建 `_v3`、`_fixed` 或日期版生产代码。
  已发布协议、Alembic revision、冻结评测、第三方文件、框架约定文件名保留原规则。
- `index.ts` 只作为必要的公共导出入口；`__init__.py` 不触发外部连接或运行任务。
  `types.ts` 只放类型声明，实际校验、转换或 I/O 放到明确职责的模块。
- 文件路径用英文可移植字符；禁止仅大小写不同的同名文件，导入大小写必须与磁盘一致。
  现有中文用户启动入口可以保留，不把展示名称强行用作模块名。

### 放置位置与职责

| 目录 | 应放内容 | 不应放内容 |
| --- | --- | --- |
| `apps/api/app/api/` | HTTP 路由、依赖注入、请求/响应适配 | SQL、模型提示编排、最终分析实现 |
| `apps/api/app/application/` | 用例协调、现有主链装配；按[职责子包](apps/api/app/application/README.md)组织 | 新的全局杂物文件、数据库驱动实现 |
| `apps/api/app/domain/<领域>/` | 领域规则、值对象、协议、确定性算法 | FastAPI/Vue 逻辑、基础设施实例、隐藏 I/O |
| `apps/api/app/infrastructure/<能力>/` | DB、模型、存储、渲染等协议实现 | 路由决策、权限放宽、第二编排主链 |
| `apps/api/app/schemas/` | API/事件序列化模型 | 与既有领域合同重复且独立演化的事实定义 |
| `apps/api/app/core/` | 全局配置、日志等基础配置 | 特定业务功能、各领域通用杂物 |
| `apps/api/app/cli/`、`apps/api/scripts/` | 后端命令与薄管理入口 | 可复用的生产业务算法、执行后留下的产物 |
| `apps/api/app/tests/` | 后端测试及最小合成夹具；按迁移批次再分组 | 工作区副本、真实数据库、测试输出 |
| `apps/api/alembic/`、`apps/api/config/` | 数据迁移；配置模板及本地镜像 | 更名后的旧 revision、凭据或第二配置权威 |
| `apps/web/src/views/`、`modules/<功能>/pages/` | 路由页面、页面组合 | 可跨页复用组件的大段副本 |
| `apps/web/src/modules/<功能>/` | 功能专属页面、组件、适配和样式 | 无关功能；复制全局 auth/chat 状态 |
| `apps/web/src/components/<功能>/`、`components/ui/` | 共享功能组件；无业务依赖的基础 UI | 页面级查询编排、后端业务推断 |
| `apps/web/src/api/`、`stores/`、`composables/` | 类型化 API 客户端；共享状态；Vue 逻辑复用 | 第二路由/证据权威；重复 HTTP 客户端 |
| `apps/web/src/utils/`、`types/`、`styles/` | 跨功能纯工具；前端专用类型/合同转出；全局样式 | 某一功能整条流程、第二份引用映射 |
| `apps/desktop/src/` | Electron 主进程、preload、启动器界面 | 后端业务代码副本、生产凭据 |
| `packages/shared-types/` | 共享 TS 合同和明确公共出口 | Vue/Pinia、数据库访问、应用实例 |
| `packages/report-skills/` | 已治理报告方法资源 | 后端通用模块、未经批准的动态插件 |
| `scripts/<用途>/` | 开发、验证、审计、维护、发布工具 | 无归属的长期根目录脚本、运行结果 |
| `tests/evaluation/`、`tests/agent_acceptance/` | 跨模块回归、受控验收入口及批准夹具 | vendored Python 环境、`ws/` 源码克隆、输出 DB |
| `deploy/` | 镜像定义、Compose、反向代理及部署模板 | 用户数据、环境密钥、测试截图 |
| `docs/` | 合同、架构、规划、脱敏报告和使用说明 | 作为生产运行的隐式代码/数据依赖 |

- 根目录只保留仓库治理、工具配置和已公开的少量启动入口。新日报归档到文档目录，
  不继续在根目录放截图、脚本副本、测试日志或临时 XML。
- 新建目录前先找已有归属；仅当存在独立职责及实际文件时建目录，不预造空目录树。
  创建新包须说明消费者、公开入口、依赖与构建方式，不为每个类建立一个包。
- 后端按 Python 包组织，前端优先复用已有 `modules/console` 和组件分组。
  五层运行职责不等于必须新建五个部署服务；同一业务名下的 Routing / Evidence / Analysis /
  Delivery 不得因此混成一个全能服务。权限等控制面保持独立归属和原有检查。
- 新增一次性验证工作区、缓存、数据库副本放到已忽略的 `.tmp/verification/<task>/<run>/`；
  可分享的脱敏证据放 `docs/reports/<task>/`。正式数据仍用配置的存储路径。
  不把忽略规则当清理授权，不删除原始数据、冻结评测或回滚资产。

### 迁移与部署验收

1. 移动/更名前列出原路径、目标路径、职责、直接调用方、字符串导入/patch 路径、配置、测试、
   资源定位及打包影响。一个批次同步修复消费者、公共导出、fixture 和相关操作文档。
2. 保留外部入口与协议身份，包括 `app.main:app`、根启动脚本、API/SSE、能力 ID、引用 ID、
   schema version、Alembic revision、发布资源 hash。改变这些属于另一个合同或发布动作。
3. 不整仓按文件名前缀自动搬迁。不删除 `legacy`、`shadow`、`current` 或版本文件来消除“重复”；
   先核对启用路径、回退、合同与消费者。确需临时兼容入口时指定移除条件，禁止永久双份实现。
4. 新生产模块不能依赖 `.tmp/`、`tests/`、`docs/reports/` 或开发者机器绝对路径。
   现有运行时依赖脚本、模板、字典、Skill 资源须列入部署清单，不能因目录叫 `scripts` 就漏包。
5. 部署按明确输入清单构建，分别声明程序、静态资源、配置模板、迁移及持久化挂载；
   `.env`、真实数据、日志、回放副本、虚拟环境不随源码复制进镜像。`.gitignore` 不等于 `.dockerignore`。
6. 验证迁移影响的导入、测试发现、类型/构建、模板与资源加载，涉及跨平台时检查 Linux 大小写，
   涉及打包时检查干净环境的构建产物内容及启动。源码改完不等于部署完成。
   回退应能整体恢复本批路径与消费者，不回退或删除用户数据。

## Review gates (before proposing a merge)

These are merge/release gates, not a demand to run every suite after every edit.
Daily validation follows the playbook's risk and impact guidance; it does not
waive applicable merge/release gates. Record unrelated failures and their scope
without automatically expanding the task into a full repair campaign.

1. Backend tests pass (`pytest`).
2. Frontend tests pass (`vitest`).
3. Regression suite for affected modules passes (`tests/evaluation/`).
4. Docs updated if any contract changed.

Phase gates (P0→P5) are defined in `docs/migration/execution_plan.md` (file-level
tasks + gate per phase). A phase advances only when its regression gate is green
— this is the human's call, not the AI's.

### 持续干净环境验证与整合门禁

- **开发期间持续验证。** 每批行为修改同步更新受影响的调用方、合同、夹具和测试，在隔离配置下运行定向功能测试及相关静态检查。纯文档等低影响修改按排错手册做内容核对；不要求每次编辑运行全量测试。用户要求本地小规模测试时，保留该节奏，完整整合检查由获准的远端 CI 执行。
- **验证环境必须可重建。** 干净环境从明确提交检出，按仓库声明的依赖、锁文件和 CI 工具版本安装，并使用受控合成数据、临时数据库及显式测试配置。测试不得隐式依赖开发者的 `.env`、未提交 YAML、真实数据库、历史产物或已有服务；依赖缓存须与声明的版本一致。必要配置和资源须有可提交的脱敏夹具或可复现的生成方式。
- **维护回放覆盖。** 私有历史材料缺失时，仅允许对应的历史回放用例明确跳过并报告原因，核心合同仍须由可入库的合成用例覆盖。材料存在但内容异常或断言失败时必须失败；不得通过批量跳过、放宽断言或上传真实业务记录消除 CI 失败。依赖真实外部系统的验收另行记录，替身或回放通过不能冒充真实验证。
- **验证最终整合版本。** 多批代码整合时，核对目标 `main`、全部待合入提交和冲突解决后的组合，不能用各分支单独通过代替组合验证。记录候选提交及目标基线；冲突解决、追加修复或目标基线变化后，重新核对组合并重验受影响检查。
- **先通过 CI，再合入 `main`。** 在已有整合授权内，通过工作分支和 PR 触发干净环境检查。当前工作流仅对 PR 或 `main`、`release/**` 的推送触发，普通工作分支推送不构成已执行 CI。代码整合须确认最终候选对应的 `ci-api`、`ci-web`、`ci-e2e` 及适用回归检查实际通过，涵盖工作流定义的测试、lint 和格式校验。不得将 pending、cancelled、未触发或应执行却 skipped 的检查视为通过，也不得先推 `main` 再用 CI 试错。若确需例外，须由负责人明确批准并记录未通过项及影响。
- **失败先定位再修复。** 区分产品缺陷、测试与合同漂移、环境依赖及测试设施故障，保留首次失败并按授权修复。测试预期调整须有合同或业务依据；冻结评测沿用既有变更规则。无关失败记录范围，不自动扩大修复任务；适用门禁仍未通过时保持待整合状态。
- **交接可核验。** 报告候选与实际合入提交、CI 链接及结果、必要跳过项和未验证事项。核对实际合入内容与已验证组合一致，并跟进合并后的 CI；发现回归时按已有授权修复或回退。文档规则不代替 GitHub 分支保护，也不额外授权提交、推送、合并、真实数据访问或部署。

## Feature flags

### Mandatory configuration standard for new independently enabled capabilities

Read this section before adding or enabling an independently enabled runtime
capability. Repairs restoring existing contracts should reuse existing controls;
they do not automatically require a new flag. New rollout configuration must be
complete and auditable, not merely present in code and tests.

For each such new capability:

1. Add a typed, default-`False` field to `FeatureFlags` in
   `apps/api/app/core/config.py`. Use an `FF_V2_*` environment variable name.
2. Add the switch to the repository-root `.env`, using the state authorized for
   this task and environment (safe default `false` if enabling is not authorized), and
   place a clear **Chinese comment immediately above it** explaining its purpose,
   dependencies, data-access boundary, and rollback effect. `.env` is the
   runtime source of truth; do not rely on an invisible code default.
3. Add the same switch to `.env.example` with a Chinese purpose/dependency
   comment and a safe default of `false`. Never put credentials or customer
   connection values in `.env.example`.
4. Mirror the complete switch set in both
   `apps/api/config/application.local.yaml` (local verification intent) and
   `apps/api/config/application.example.yaml` (safe defaults). YAML is an audit
   mirror only; changing it alone must not silently enable a capability.
5. Wire the switch into a real runtime boundary. A flag that is only displayed
   by `/health`, or exists only in configuration without guarding behavior, is
   incomplete. Turning it off must preserve the previous working path, logs,
   SSE contracts, and data controls.
6. Add tests covering at least: default-off, intended local-on configuration,
   enabled behavior, and disabled rollback/compatibility behavior. Verify that
   the flag names in `FeatureFlags`, `.env.example`, and both YAML mirrors stay
   synchronized.
7. In the completion handoff, state the switch name, current `.env` value,
   prerequisites, restart requirement, rollback method, and tests run.

Historical all-on `.env` settings or a past maintenance approval do not authorize
future enabling, restarts or releases. Preserve authorizations that remain
applicable; do not repeat approval requests within their established scope.

Do not use feature flags to bypass RBAC, source/entity bindings, row/field
policies, read-only database enforcement, evidence verification, or any other
data-control boundary. Old behavior is not removed until the rollout checklist
completes and the human owner approves cutover.

## Branching & release strategy

**Trunk-based.** Keep `main` deployable and retain the applicable review gates.
This strategy is not authorization to mutate Git state.

- Inspect the current branch, worktree and existing changes; preserve concurrent
  work. Commit, push, switch/create branches, merge, rebase or delete branches
  only within the task's authorization. Never infer permission from branch age,
  a previous task or the fact that this is an everyday fix.
- For larger/riskier changes, choose isolation and integration according to the
  current worktree and approved task; use the required decision doc for contract
  changes. Do not overwrite unrelated edits or automatically reconcile branches.
- **Releases are tags, not branches.** Cut `vMAJOR.MINOR.PATCH` (SemVer;
  pre-1.0 minor bumps may carry breaking changes) as an **annotated** tag on
  `main` once `CHANGELOG.md` and the two `version` fields
  (`apps/api/pyproject.toml`, `apps/web/package.json`, kept in lockstep) are
  updated. No dedicated `release/*` branch is needed at this stage — introduce
  one only if two versions must be patched in parallel.
- **Authorized hotfixes** against an already-tagged release: branch from the tag
  (`hotfix/<name>`), fix, tag a new patch version, then merge the branch back
  into `main` so the fix isn't lost on the next release.
- Before an authorized release, check for unmerged work and report it; cleanup,
  history rewriting and deletion are separate from read-only inspection.

<a id="aoci-paused"></a>
## AOCI 暂停使用

负责人已决定暂缓使用 AOCI，等待后续版本更新。除非负责人明确要求重新启用，否则不主动调用 AOCI 工具，不自动读取、刷新或维护其索引；日常开发直接核对项目规则、相关源码、合同、日志和测试。

保留现有索引文件、运行资产与 MCP 接入配置。[已暂停旧说明的完整归档](docs/learning/archive/aoci-instructions-paused-2026-10-27.md)
仅供历史查阅，不是当前指令。只有负责人明确要求恢复后，才按届时工具合同核对漂移、兼容及必要维护；不能因归档引用或历史授权自行激活。

### AOCI 接入边界

AOCI 仅用于开发时的代码仓库认知与索引维护，不是业务 RAG 的知识库、对话记忆或五层运行链模块。
上文的业务语义、架构、权限、冻结评估及负责人发布门禁继续生效；索引不能代替源码、日志和真实验收。
安装、MCP 接入与首次扫描不代表完整语义索引已建成。首次全量索引单独执行，不因本次安装自动生成业务含义、
配置外部模型端点、连接业务数据库或批准存在歧义的范围变更。
