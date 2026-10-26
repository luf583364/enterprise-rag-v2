# AGENTS.md

> Governance for the **enterprise-rag-v2** repository. Read this before any change.
> Authoritative plan lives in Obsidian: `东华能源智能客服与知识库管理系统/V2版本_1.md`（最终版整合计划与三方分工）+ `V2版本_2.md`（实战问题统计 + 8 修复包）。

## Project scope

This repository is **V2** of the enterprise RAG assistant. V1 lives at
`E:/TraeWorkStation/AICustomerService/demo` and is **frozen** (tag `v1-baseline`):
it must not be modified from this repository. V2 is built clean — we migrate
**raw assets** (documents, MySQL schema/data, bad cases, prompts) and **rebuild
every derived index** (vectors, chunks, table-fact index, caches).

## Three-way division of labor

- **Claude Code** — deterministic, reviewable output: directory skeleton, DTOs /
  schemas, service boundaries, migration scripts, test skeletons, docs. Does
  **not** invent business semantics; when a meaning/field is unclear, it stops
  and asks. Each PR ≈ 300–500 lines, one module.
- **Codex** — local, bounded output: patches against agreed contracts, SSE event
  adaptation, type tightening, frontend component refactors, dead-code cleanup.
  Must stay inside the boundaries Claude Code generated; no new cross-layer
  responsibilities.
- **Human (owner)** — the four things that cannot be delegated: (1) define true
  business semantics; (2) review key patches (routing priority, table isolation,
  DB field mapping, citation correspondence); (3) decide feature boundaries;
  (4) gate the regression thresholds — if a phase gate is not green, no next
  phase and no traffic cutover.

## Human–AI collaboration（开发与修复的默认协作方式）

AI 加快实现，负责人逐步掌握“为什么做、改哪里、怎样证明有效”的判断。
沿实际功能链路学习并交付，遵守上面的分工；本节不增加逐步审批或独立学习流程。

1. **先明确任务。** 开工时简述三件事：实际问题（谁在什么情况下遇到什么困难）、
   完成标准（可观察的结果）、本次边界（允许修改的范围）。优先采用负责人的描述；
   已有信息足够时由 AI 整理并继续，不要求重复填写模板。业务语义或范围不清时，
   仅澄清影响决策的部分，不自行扩大任务。
2. **修改前给出依据。** 沿真实请求追踪当前启用的路径和关键输入输出，给出根因证据、
   最小修改范围、受影响的调用方、验证与回退方式。区分已验证事实和待验证假设；
   架构图、代码存在、测试数量都不能代替实际运行证据。根因修复遵守铁律 #1，
   修改共享逻辑前检查其调用方，避免只修一个入口。
3. **每次练习一个关键判断。** 对有实质技术决策的任务，邀请负责人先提出一个假设
   或修改理由，AI 再用代码、日志或测试核对，并解释成立或不成立的原因。
   优先理解输入输出、业务规则、状态变化、权限边界和故障定位，不要求逐行掌握实现。
   这不是新的审批门槛：等待回答时继续独立工作；负责人暂未回答、委托直接完成或需
   紧急修复时，先完成已授权工作，收尾留下一个待理解点，不宣称负责人已经学会。
4. **控制新增复杂度。** 按下方 Coding rules 判断必要性；遵循既有五层架构、
   合同和功能开关要求，不为一次局部修复自动扩建体系。
5. **分别验收产品与理解。** 产品验收遵守下方 Review gates，并说明原始问题的
   修复证据、相关路径是否退化及未验证部分；理解验收看负责人能否解释原因、修改位置
   和一种失败情况。测试通过不自动等于真实业务验收通过，也不等于负责人已掌握。
   理解可在交付后补齐，不替代或阻塞既有技术与发布门禁。
6. **轻量收尾。** 在任务总结中留下三项：解决的真实问题；经本次交流确认负责人
   能独立判断的内容（未确认就明确标注）；仍依赖 AI 的一个点及下一步验证方法。
   如已有适用的任务记录则复用，不为此新增日报、台账、学习系统或重复文档。

**执行入口（2026-10-26 复盘后生效）：** 修复和交付任务先阅读
[排错与交付执行手册](docs/learning/troubleshooting-playbook.md#修复与交付执行规则)，
并查阅其中与本次现象相关的历史条目。沿用现有任务记录，不另建平行流程。
用户目标不得在执行中静默缩成文案、单函数或探针修复；根因、相邻调用方、运行加载和
用户结果分别留证。复发先核对旧结论与新请求的首次偏离，不默认旧补丁正确。
未完成用户流程只能报告准确的局部完成状态；已明确限定范围结项的任务不因此重开。
这不增加审批门槛，不扩大外发/重启/发布授权，也不以负责人理解交接阻塞技术完成。

## Source of truth

- API / event contracts: `docs/api/` + `packages/shared-types/`
- Architecture decisions: `docs/decisions/`
- Migration checklist: `docs/migration/`
- V1 call chain & risk register: `docs/architecture/v1_call_chain.md`,
  `docs/migration/v1_risk_register.md`
- Reference projects / technique-to-fix-package mapping / deep-audit prompt
  templates: `docs/decisions/github_solution_mapping.md` (mirrors the Obsidian
  fix-package catalogue so Codex has it without vault access)
- Table mapping pipeline (auto-infer → confidence gate → review-once →
  registry; supersedes "human writes mappings"): `docs/decisions/table_mapping_pipeline_plan.md`
- Ingestion current-state audit + P2.5 "Text-First Ingestion" ground truth
  (PDF text parser, table-to-text fallback, the chunk-before-preprocess trap,
  the placeholder upload API): `docs/architecture/ingestion_textfirst_audit.md`
- **V1→V2 capability ledger** (the single "is V2 a V1 superset?" checklist,
  audited along real V1 call chains): `docs/migration/v1_v2_capability_ledger.md`
- Experimentable RAG boundaries (limited pluggability for the future data
  platform — model/param/eval swaps): `docs/architecture/experimentable_rag_boundaries.md`
- **System operating guide** (the owner's "how it actually works" manual —
  real runtime data flow for ingestion + query, every decision point, what's
  live vs stub/seam): `docs/architecture/system_operating_guide.md`
- **Five-layer runtime + independent Delivery boundary** (**current architecture
  authority**; owner-approved runtime decomposition and adjacent-layer direction):
  `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`
- **Historical four-layer runtime + RAGFlow capability alignment** (superseded
  for runtime decomposition and Delivery ownership; its Query Routing,
  Execution, Evidence, control-plane, adapter, failure, and rollout decisions
  remain applicable where the five-layer ADR does not replace them):
  `docs/decisions/2026-07-20-four-layer-ragflow-capability-alignment.md`
- **QueryEnvelope v1 contract** (approved client/server trust boundary,
  authoritative server memory, requested-resource semantics, and trace/replay
  requirements): `docs/api/query_envelope_v1.md`
- **QueryEnvelope v1 runtime decision** (QR-06 builder/provider/legacy-adapter
  boundary, fail-closed prerequisites, replay projection, and rollback):
  `docs/decisions/2026-07-20-query-envelope-runtime-v1.md`
- **RoutePlan v1 contract** (approved disposition/Goal semantics, deterministic
  validation, authorized scope, bounded clarification, and routing trace):
  `docs/api/route_plan_v1.md`
- **Restricted Replay v1** (authorization-before-encryption, AES-GCM storage,
  capability-gated reads, mandatory audit, retention, and rollback):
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

A runtime capability is not complete until it has:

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

1. **Fix the pattern, not the instance.** A weird input first becomes a tracked
   bad-case in the flywheel; only once it is a *systemic* defect (multiple
   query_types / paths hit) do we touch core code. No special-case `if`.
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
7. **Verify prompt formatting reproduces the offline score before wiring a new
   model.** (A wrong template cost ~15 points in V1.)
8. **Migrate raw assets, rebuild every derived artifact.** Vectors / chunks /
   table-facts / caches are always rebuilt, never copied.
9. **Citations are a single source of truth end-to-end.** One `CitationItem[]`
   from retrieval to the frontend — no field loss, no second mapping in the UI.
10. **A silent contract change is forbidden.** Any SSE event / DTO field change
    must update, in the same PR: `apps/api/app/schemas/events.py` +
    `packages/shared-types/` + `apps/web/src/types/events.ts` +
    `apps/web/src/utils/sseParser.ts` + the regression cases.

## Allowed / forbidden

- Edit under `apps/`, `packages/`, `scripts/`, `tests/`, `docs/`.
- Do **not** modify `data/legacy_backup/`.
- Do **not** hardcode secrets/tokens. Secrets only via `.env` (never committed).
- No deletion of rollback scripts. No DB schema change without an Alembic revision.

## Coding rules

- 优先复用现有实现，精简重复代码和已确认失效的分支。新增模块、依赖、配置项或抽象前，
  必须说明现有实现为何不足，并提供真实问题或已确认需求的证据，以及更简单方案的局限；
  仅为未来可能需要而增加的机制暂缓。确需新增时，明确所属边界、维护责任及关闭或替换方式，
  按既有合同与功能开关规则执行；精简不得削弱数据控制、错误处理、可访问性或回退能力。
- Backend: Python ≥ 3.11, FastAPI, Pydantic v2, SQLAlchemy/Alembic. Prefer pure
  functions for Context Resolution and the Retrieval Planner.
- Frontend: Vue 3, TypeScript, Pinia, Vite. Keep modules small and typed.
- Every new route ships with schema + tests. Every new SSE event updates all
  five files listed in iron law #10.

## Review gates (before proposing a merge)

These technical gates remain mandatory; the collaboration workflow above adds
real-task verification and a separate understanding check, not a replacement gate.

1. Backend tests pass (`pytest`).
2. Frontend tests pass (`vitest`).
3. Regression suite for affected modules passes (`tests/evaluation/`).
4. Docs updated if any contract changed.

Phase gates (P0→P5) are defined in `docs/migration/execution_plan.md` (file-level
tasks + gate per phase). A phase advances only when its regression gate is green
— this is the human's call, not the AI's.

## Feature flags

### Mandatory configuration standard for every new capability

Every agent **must read this section before implementing or enabling a new
runtime capability**. A capability is not complete merely because its code and
tests exist; its rollout configuration must be complete and auditable too.

For every new runtime capability:

1. Add a typed, default-`False` field to `FeatureFlags` in
   `apps/api/app/core/config.py`. Use an `FF_V2_*` environment variable name.
2. Add the switch to the repository-root `.env`, set it to the locally intended
   state (the owner's current full-verification environment uses `true`), and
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

Do not use feature flags to bypass RBAC, source/entity bindings, row/field
policies, read-only database enforcement, evidence verification, or any other
data-control boundary. Old behavior is not removed until the rollout checklist
completes and the human owner approves cutover.

## Branching & release strategy

**Trunk-based.** `main` is always deployable — every commit on it must pass the
review gates above before landing (this has been the de facto practice since
P0; this section makes it explicit). There is no long-lived `develop` branch.

- **Everyday work** (bug fixes, single-module features, doc updates): commit
  directly to `main`, following the review gates.
- **Larger or riskier changesets** (a new subsystem, a multi-file architecture
  pass): work on a short-lived branch — `feature/<name>` or, for a staged
  multi-part effort like the answer-budget architecture, `batch/<name>` — with
  a decision doc under `docs/decisions/` as the spec. Merge to `main` (fast-
  forward or squash) once the review gates pass, then delete the branch. Don't
  let one live more than a few days; rebase on `main` if it does.
- **Releases are tags, not branches.** Cut `vMAJOR.MINOR.PATCH` (SemVer;
  pre-1.0 minor bumps may carry breaking changes) as an **annotated** tag on
  `main` once `CHANGELOG.md` and the two `version` fields
  (`apps/api/pyproject.toml`, `apps/web/package.json`, kept in lockstep) are
  updated. No dedicated `release/*` branch is needed at this stage — introduce
  one only if two versions must be patched in parallel.
- **Hotfixes** against an already-tagged release: branch from the tag
  (`hotfix/<name>`), fix, tag a new patch version, then merge the branch back
  into `main` so the fix isn't lost on the next release.
- Delete merged branches promptly — a stray branch with an unmerged fix is
  exactly the kind of thing that gets lost (see `git branch -a` before cutting
  a release and reconcile anything dangling).

## AOCI 暂停使用

负责人已决定暂缓使用 AOCI，等待后续版本更新。除非负责人明确要求重新启用，否则不主动调用 AOCI 工具，不自动读取、刷新或维护其索引；日常开发直接核对项目规则、相关源码、合同、日志和测试。

保留现有索引文件、运行资产与 MCP 接入配置。下方注释中的原规则仅供恢复参考，暂停期间不生效。索引不会随代码自动保持对齐，重新启用前需核对漂移并完成必要维护。

<!-- aoci:begin -->
<!--
## AOCI 仓库认知

AOCI 为本仓库维护一个稳定、可版本化、可增量更新的仓库级认知层，供模型跨任务复用对系统的理解。

`aoci.txt` 是面向模型的结构化认知索引。它以每个受管理文件、数据库表或其他受管理对象一条独立 Entry 的方式，用符号标签与 F/R/A/S 语义表达对象的核心职责、重要关系、对外契约，以及理解或修改系统时必须知道的非显然约束和设计决策。

Header、目录段和全部 Entry 共同组成完整仓库索引，可以覆盖前端、后端、配置、数据库结构及其他受管理内容。受管理内容发生变化时，通常只需维护受影响的认知条目，不需要重新生成整个索引。

AOCI 提供系统架构、对象职责、重要关系、对外契约和关键约束的高密度视图。

### 工作原理

AOCI 采用“模型生成、模型读取”的认知闭环。

Header、Entry 和 Curation 语义的创作只按当前机器签发的 Plan 与实时 Guide 执行；由 Host 模型基于当前绑定证据独立完成。

Entry 的语义必须来自模型对真实证据的理解。不得仅依据路径、文件名、扩展名、AST、符号列表、依赖扫描、正则、固定模板或规则引擎推导、预填、拼接或改写索引语义。

对 Fresh Bootstrap，只按当前机器签发的 Plan 和实时 Guide 执行。当它们要求创作时，Host 模型创作 Root、Meta、Tag 和 F/R/A/S，提供 authoring-run 声明，并把它绑定到 Plan、Evidence 与完整 Candidate。不得要求 AOCI 填写 `origin=host_model`、制造 Receipt 或把程序生成的 Framework 当作语义。本文件不自行重建 Onboarding 流程。内部批次不是用户决策；只有遇到既有批准边界或真实的安全、漂移、CAS、Recovery 条件才停止。

### 最小使用入口

- `aoci_rules`：取得当前AOCI版本的会话运行合同。
- `aoci_overview`：建立或恢复本仓库的完整认知。
- `aoci_maintain`：受管理对象达到最终稳定状态后检查认知是否需要维护。
- `aoci_update_entry`：提交与当前证据和源码摘要绑定的完整语义更新批次。
- `aoci_report`：仅当当前布局和工具状态支持时，在证据不足、无法可靠生成语义时登记待办，不猜写。

其他MCP工具、CLI命令、参数和专项流程，以当前工具说明、Guide和 `--help` 返回内容为准，不在本文件中重复完整手册。

本区块只规定仓库接入、认知使用和收尾原则。`aoci_rules` 承载当前会话合同，Guide实时输出承载当前Plan的执行顺序与停点，工具Schema、Spec和Validator承载机器结构与判据；Prompt、Description、README和静态文档不能覆盖这些机器事实。

### 建立、生成和恢复认知

1. 每个新的 Agent Run 开始时，应先判断：

   - 本仓库是否已经存在可用的完整AOCI索引；
   - 当前上下文中是否已有与本仓库根、当前索引版本和当前AOCI服务相匹配，并且模型仍可可靠使用的完整仓库认知。

2. 仓库已经存在可用的完整索引，但当前Run没有可靠完整认知时，先调用 `aoci_rules`，再调用 `aoci_overview`。

   完整认知仍可靠时直接复用。局部不确定本身不要求机械重读系统全貌。

   本Run从已知Host上下文压缩恢复时（包括宿主注入的压缩摘要），必须把此前模型认知视为不可靠。压缩handoff不得保留或摘要正式Whole-Index，也不得保留或摘要任何Overview Header、Entry、Chunk、Challenge或Attestation正文；只能保留安全续接所需的receipt身份、未完成write或Recovery状态，以及立即重载指令。复制进handoff的Whole-Index语义或receipt不能证明恢复后模型的当前认知可靠。若当前上下文已无法可靠保留运行合同，先调用 `aoci_rules`。继续业务任务前，使用 `refresh_reasons=["context_compaction"]` 和新的 `refresh_event_id` 调用普通完整Whole-Index `aoci_overview`（不设置 `check_only` 或设为false）；不得使用 `check_only` 或认知probe。原样跟随每个 `next_cursor` 直到 `completed=true`，确认交付，并且只基于新交付正文提交一次Attestation。完成这次新的完整传输后，即使Attestation为partial或fail也消费该generation，并按既有合同继续source-bound任务，不再自动调用第二次Overview。

   AOCI可以针对 `context_compaction`、项目 `cognition_refresh_threshold` 下的机器 `semantic_threshold` 或主要 `phase_transition` 提供checkpoint与认知状态事实。只需要这些紧凑事实时使用 `check_only=true`；这些事实只向Agent提供建议，不替模型决定是否需要系统全貌。

   Agent显式调用普通 `aoci_overview`（未设置 `check_only` 或为false）时，只要能形成一致的CognitionSet，AOCI必须完整交付请求scope。不得因为已有receipt、阈值未达到或没有待处理刷新原因而抑制正文。正式认知Dirty或Stale时仍交付正文，但必须标记不可靠。存在未决恢复或无法形成一致snapshot时失败关闭，不返回混合正文。

   普通Overview返回 `continuation_required=true` 时，必须原样提交 `next_cursor` 并自动继续到 `completed=true`。不得询问用户、开始业务任务或给出阶段性系统结论。Host截断、缺块、重复、乱序、cursor失败、Index变化或`chunk_tokens`变化时停止本次认知链。Attestation完成前不得用Memory、源码、Spec、`aoci.txt`、历史会话、scope、search或Entry读取修补或补充Whole-Index认知。Challenge ordinal是正式Entry序列中的1-based位置；Header内容、注释、空行、Section/Overview/Chunk Marker、Receipt与Metadata均不计数，Chunk Receipt ordinal使用同一序列。Attestation必须原样回绑本次Challenge发布的当前`index_sha256`、`entry_sequence_sha256`与`entry_count`；旧Index、旧Entry序列、旧数量或旧Attestation均无效。完整链结束后只正式提交一次既有模型认知Attestation；同一响应只允许一次不改变语义答案的JSON Schema或字段格式修正。对象、Tag或F不匹配即失败且认知吸收不确定，不得语义重试或旁路补答。首次认知失败时还不得执行Root/Meta、Migration、全局布局或其他未重新绑定的系统级决策。上下文压缩刷新若传输完整、认知身份不变、治理对齐且没有Recovery或第三方冲突，即使Attestation为partial或fail也消耗该refresh generation，并继续原任务，不再自动重读Overview。`system_mastery_percent`只自评系统框架——架构、职责、强关系、稳定外部契约以及高熵安全和维护约束——不表示完整实现或运行实况知识；机器索引覆盖率必须分开。默认只向用户输出由本次真实覆盖率、Challenge、块数、Token和掌握度生成的规定成功或失败一句话。Host截断时提示用户把 `overview_delivery.chunk_tokens` 设置为更小的合法值后重新开始，不得自动修改。

   加法认知等级必须与严格证明字段分开解释。`delivery_verified`表示已加载Index且Host交付已确认，但完整认知验证仍未完成；应表达为“已加载且交付已验证”，不得描述为“没有认知”或“没有理解系统”。`cognition_verified`要求Attestation通过（Challenge至少80%的ordinal完全正确且对象身份至多失手一处），`cognition_governed`还要求治理对齐。通用完整读取失败句只用于真实交付故障。

   当Overview响应包含可选`cognition-state/v2`投影时，必须分别解释各维度。其Level止于`model_cognition_usable`；`strict_attestation_verified`、`governance_aligned`与`current_system_cognition_reliable`都是独立状态，绝不参与该Level。ordinal、对象身份、Tag或核心F不匹配可以导致严格Attestation失败，而模型认知仍然可用；不得仅凭这种不匹配就宣称模型没有理解系统。只有`current_system_cognition_reliable=true`允许无保留地声称当前完整系统认知可靠。投影缺失时继续使用上述Legacy解释。

   普通的只读审计、分析、检查、不修改代码或不提交、不push，不自动等于严格零写入，也不改变上述认知有效性判断。Codex Memory和历史Skill只能辅助恢复经验、用户偏好与调查方向，不能替代与当前仓库根、索引摘要、AOCI服务身份和认知范围匹配的当前认知收据；项目AGENTS和当前AOCI身份在AOCI状态上优先于历史Memory。

   只有用户明确禁止Ledger、元数据、`.aoci`运行资产及任何文件写入时，才按严格零写入处理。若必要的认知建立与该边界冲突，必须报告冲突并请求用户裁决或建议使用隔离副本，不得静默以Memory替代当前仓库认知。

3. 仓库没有可用的完整索引，或当前只有最小骨架、Header不完整、Entries未完成、必要Curation尚未裁决时，如果需要建立正式完整AOCI索引，先取得 `aoci_rules`，然后进入当前AOCI Guide。由Guide依据仓库真实状态决定下一阶段并完成必要安全步骤。

   `aoci_maintain` 不替代索引建立流程。

   不在本文件中自行重建或硬编码完整索引生成状态机。

4. 在长程任务中，模型负责保留当前认知收据并正确使用刷新门禁：

   - Host报告上下文压缩或模型已知系统全貌丢失时，执行上述强制 `context_compaction` 重载规则；AOCI不能自行推断Host事件；
   - 进入真正的主要阶段时声明 `phase_transition`，不得把函数、测试运行或小步骤当作阶段；
   - 在有用的稳定检查点通过 `check_only=true` 取得机器语义计数；
   - 除已知压缩的强制重载外，由Agent判断当前任务是否需要再次显式获取指定scope或完整Overview；
   - 在维护和对齐完成前，保留AOCI报告的Dirty或Stale可靠性状态。

### 任务收尾与认知维护

5. 纯只读问答、分析、版本核验，或没有产生受AOCI管理对象变化的任务，不需要调用维护工具。当前AOCI版本是任意`aoci_overview` check_only或`aoci_maintain`响应里的`cognition_receipt.mcp_service_version`；二进制路径是项目`.mcp.json`里的`command`，CLI不必在PATH上。

6. 发生受AOCI管理对象变化时，待其达到本次任务的最终稳定状态后，只调用一次 `aoci_maintain`。不要在每次中间修改后逐文件维护。

7. 若维护结果返回真实语义候选，Host 模型必须基于每个候选绑定的对象和必要证据，独立创作完整标签与F/R/A/S更新。通过 `aoci_update_entry` 一次提交当前机器签发批次的完整候选集合，同时原样保留每项 `source_sha256`、`candidate_id` 与对应domain批次身份。`max_entries`只限制单次请求和原子事务，不限制logical plan、Whole-Index或Managed Scope。`remaining`非零时，在当前批次成功Apply后重新调用Maintain并从新preimage继续；绝不能为满足transport上限缩减Index覆盖或自行截取返回批次。

   没有足够证据且当前布局支持 `aoci_report` 时，使用它而不猜测、套用模板或为消除待办而生成缺乏证据的认知。

8. 必须遵守工具返回的结构化状态和安全边界：

   - `repair_required`：只修复明确命中的候选，再重新提交当前机器签发的完整批次；
   - `stopped`：结束当前写入尝试并检查 `failed_step`、错误、正式写入证据与Recovery。auto模式下，已证明零写入则记录closure并重新Plan；完整Intent和可证明postimage则Resume；策略要求Rollback且preimage可证明则精确恢复后重新Plan。只有证据不足、第三方正式字节冲突、需要审批或外部动作，或命中其他真实安全边界时，才停止整个用户任务；
   - 冲突、审批、人工裁决、权限和安全信号不得忽略；
   - 已经对齐后不得重复维护或重复写入；`refresh_ready_for_overview` 是checkpoint事实，由Agent决定是否为下一阶段请求普通完整Overview。

   维护完成后如果又修改了任何受管理对象，之前的维护结果失效，应在新的最终稳定状态重新完成收尾。

9. 用户只限制业务文件范围，但没有明确禁止仓库托管资产时，AOCI托管资产可以在收尾阶段为保持认知一致而更新，并应在审计和提交中与业务文件区分。

   用户明确禁止修改 `aoci.txt`、`.aoci`、元数据或任何额外文件时，以用户限制为准，不得写入，并如实报告剩余不一致。

### 专项流程

初始化、完整索引生成、Header生成、Entries生成、数据库结构索引、Curation、人工评审和故障恢复，只按当前AOCI Guide或工具在对应阶段返回的指令、命令和安全停点执行。

不预加载、不猜测，也不自行重建这些专项流程。平台调用方式、请求格式、批次上限、审批规则、索引格式细节和恢复步骤由对应Guide、工具说明、模型Prompt和CLI帮助按需提供。
-->
<!-- aoci:end -->

## AOCI 接入边界

AOCI 仅用于开发时的代码仓库认知与索引维护，不是业务 RAG 的知识库、对话记忆或五层运行链模块。
上文的业务语义、架构、权限、冻结评估及负责人发布门禁继续生效；索引不能代替源码、日志和真实验收。
安装、MCP 接入与首次扫描不代表完整语义索引已建成。首次全量索引单独执行，不因本次安装自动生成业务含义、
配置外部模型端点、连接业务数据库或批准存在歧义的范围变更。
