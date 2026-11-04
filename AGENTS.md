# AGENTS.md

> Governance for the **enterprise-rag-v2** repository. Read this before any change.
> Authoritative plan lives in Obsidian: `东华能源智能客服与知识库管理系统/V2版本_1.md`（最终版整合计划与三方分工）+ `V2版本_2.md`（实战问题统计 + 8 修复包）。

## Project scope

This repository is **V2** of the enterprise RAG assistant. V1 lives at
`E:/TraeWorkStation/AICustomerService/demo` and is **frozen** (tag `v1-baseline`):
it must not be modified from this repository. V2 is built clean — we migrate
**raw assets** (documents, MySQL schema/data, bad cases, prompts) and **rebuild
every derived index** (vectors, chunks, table-fact index, caches).

## Task responsibilities

- **主执行者**对约定的用户结果、受影响模块接线和最终验收负责；在现有批准合同和授权内
  连续完成必要工作，不依赖某个品牌的模型先设计或接手。可按任务授权委派子任务，
  但子任务完成不证明整体完成，整合与证据核对仍由主执行者负责。
- **子任务执行者**按约定范围实现、验证并交接影响和限制，保留其它任务成果；发现接缝问题及时反馈。
- **负责人**决定真实业务语义、功能边界，审阅关键补丁（路由优先级、表隔离、字段映射、引用对应），
  决定回归阈值和阶段切换。仅确实缺少的业务决定、授权扩大或既定发布门禁交由负责人处理；
  已明确的决定和仍适用的授权不重复询问。门禁未通过不得推进阶段或切流。

## Human–AI collaboration（开发与修复的默认协作方式）

沿实际功能链路交付，不增加逐步审批或强制学习流程。

1. **先明确任务。** 开工时简述三件事：实际问题（谁在什么情况下遇到什么困难）、
   完成标准（可观察的结果）、本次边界（允许修改的范围）。优先采用负责人的描述；
   已有信息足够时由 AI 整理并继续，不要求重复填写模板。业务语义或范围不清时，
   仅澄清影响决策的部分，不自行扩大任务。
2. **修改前给出依据。** 运行缺陷沿真实请求核对启用路径及关键输入输出；非运行修改核对
   对应材料和影响。说明原因、最小范围、受影响调用方、验证与回退，区分事实和假设；
   架构图、代码存在、测试数量都不能代替实际运行证据。根因修复遵守铁律 #1，
   修改共享逻辑前检查其调用方，避免只修一个入口。
3. **按需讲解。** 用户主动要求讲解、复盘或培训时提供；普通任务不要求先回答技术假设，
   不评估人员能力，不以学会实现细节作为完成条件。必要业务确认和授权门禁仍有效。
4. **控制新增复杂度。** 按下方 Coding rules 判断必要性；遵循既有五层架构、
   合同和功能开关要求，不为一次局部修复自动扩建体系。
5. **按风险验证。** 日常修改按手册选择相关检查；合并、发布另遵守下方 Review gates。
   说明原问题的结果、受影响路径及未验证部分；测试通过不自动等于真实业务验收通过。
6. **轻量收尾。** 复用既有任务记录，按实际需要说明结果、关键证据和剩余事项；
   不强制输出固定七段模板，不新增学习台账或重复文档。

**文档分工与读取顺序（2026-10-27）：** 本文件是默认执行规则、责任及权威索引；
[排错手册当前执行区](docs/learning/troubleshooting-playbook.md#修复与交付执行规则)
说明排查、修复、验证和结束任务的方法，默认读该区，再按任务查相关专题；
[工程记忆](docs/learning/engineering-memory.md#主题索引)保留经验、历史和证据入口，
不要求简单任务通读全部历史。已读且仍适用的内容可复用。
用户目标不能静默缩成局部修复；源码、运行加载和用户结果分别留证。
限定结项后不自动扩项；与原目标相关的新证据可按手册重新检查，不以稳定复现为唯一条件。
批准合同决定边界，验收证据支持状态；日期较新本身不推翻合同。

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
