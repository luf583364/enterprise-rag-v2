# 任务 5：Query Routing 分批收敛 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 保持现有业务结果、授权与交付契约，确立唯一 RoutePlan 决策入口，去掉重复旧路由计算，拆清语义理解、确定性裁决、授权和执行选择的职责，并分能力缩小旧执行适配层。

**Architecture:** 沿用 `QueryEnvelope + ContextPacket -> RoutePlan + AuthorizedScopeGrant -> Execution -> Evidence -> Analysis -> Delivery`。先做行为等价的局部整理，再通过一个有版本、可回滚的 Execution 解析边界接入已有能力；不重建 Router、不另起执行链，不把任务 6 的动态规划提前塞进本任务。

**Tech Stack:** Python 3.11+、FastAPI、Pydantic v2、pytest；现有 Goal Registry、Scope Registry、ExecutionPlan、OrchestrationRuntime 和五层运行时。仅在前端兼容文件受影响时使用 TypeScript/Vitest；不新增模型、框架或第三方依赖。

---

## 1. 状态、范围与执行原则

- 编制日期：2026-09-08，Asia/Shanghai。
- 状态：**已于 2026-09-08 按负责人“执行任务 5”指令完成本任务的路由收敛与定向验证，未提交。** 实际边界调整、验证和兼容保留项见第 9 节；不表示任务 6 或生产切换已完成。
- 来源：[系统渐进式重构任务包](./2026-09-07-frontend-refactor-task-bundle.md)任务 5，负责人已选择“方案 2：分批收口新 Router”。
- 任务 1–4 的已有改动继续保留，任务 4 的附件规则继续有效：附件随来源会话删除，附件中心只汇总现存自有会话；本任务不增加跨会话附件提问。
- **测试只做当前批次涉及功能的小范围定向测试，不运行全量回归。** 不运行无路径的 pytest、全量 Vitest、整套 `tests/evaluation/`、全项目构建或完整端到端巡检。合并、上线和阶段切换门禁另行处理，不能以本计划的局部通过代替。
- 每批完成“固定现状用例 → 最小修改 → 同范围验证 → 记录差异与回滚”，再进入下一批；测试失败仅修当前受影响边界，不借机扩大重构。
- 当前分支核对为 `codex/security-remediation-20260905`，HEAD 为 `5d2e685c`。工作区有任务 1–4 以及 fixed-E0 等未提交改动，**HEAD 不代表全部运行现状**；开工必须以当时工作区为准重读，不重置、不清理、不覆盖其他改动，不把混合工作区直接整体提交。

## 2. 已核对的事实与真正需要改的地方

| 位置 | 当前事实 | 本任务处理 |
| --- | --- | --- |
| `apps/api/app/application/route_plan_service.py::RoutePlanService.plan` | 已负责 Goal 结果到不可变 RoutePlan、澄清续接及校验 | 保留为唯一正式计划组合边界，不另建顶层 Router |
| `apps/api/app/application/goal_routing_service.py::GoalRoutingService.route` | 一个服务内同时完成候选、确定性槽位、Goal、授权；仍导入 LF 执行选择及旧映射 | 先等价拆分，再移走执行选择依赖 |
| `apps/api/app/application/chat_service.py` | 有 `execution_intent` 时仍计算 `decide_route`，之后丢弃其决策；另有旧 preview helper | 去掉主路径重复计算；开关关闭的旧路径保留。未使用 helper 经引用确认后删除 |
| `apps/api/app/application/legacy_execution_intent_adapter.py` | 不只是标签映射，还校验请求/hash、grant、时效、身份、版本、Goal、能力、实体、资源和时间 | 先复用完整校验，再分能力移出；不能直接删除整个文件 |
| `apps/api/app/application/goal_routing_service.py::_execution_compatibility` | QR 为判断能力可用性调用旧五标签映射；附件 Goal 已单独支持 | 改为受控能力支持事实，QR 不调用执行实现；不能简单取消不可执行检查 |
| `apps/api/app/application/attachment_primary_dispatcher.py` 与 `chat_service.py` | 全文/定向附件已走原生路径并绕过旧适配器 | 纳入统一入口的调度核验，复用任务 3–4 的权限、会话与撤权规则 |
| `fixed_e0_chat_primary.py`、`fixed_e0_primary_runtime.py`、`fixed_e0_skill_plan_compiler.py`（均位于 application） | 固定 cockpit 已有正式路径，且有独立开关和正在变化的工作区改动 | 保留已工作的编译、执行、Evidence/Analysis/Delivery 边界；实施前重新核对，不能当成尚未实现 |
| `apps/api/app/api/workspace_routing.py` | `/api/workspace/route` 仍是实际注册且受认证保护的旧决策接口 | 首先登记兼容接口，外部使用情况未证实前不直接删除或更改返回语义 |
| `apps/web/src/api/workspaceRouting.ts` | 有请求封装，当前搜索只发现该封装的测试调用 | 普通 Vue 聊天未见调用，不等于外部客户端无人调用 |
| `apps/api/app/application/container.py` | 仍构造 WorkspaceIntentRouter、MainHierarchicalRouter、OperatingAnalysisService | 分清实际 API 服务与仅构造的预留对象，逐个清理，不连带删除仍有消费者的类 |
| `apps/api/app/core/config_autofill.py`、`app_config.py` | 仍读取并保存 `router_lora`；测试和 YAML 镜像也有字段，但未发现主链模型推理消费者 | 推荐清理无运行消费者的配置；不在本任务接入 LoRA，不宣称它原先参与主路由 |
| `tests/evaluation/test_route_plan_frozen_eval.py` | 10 个冻结样本验证 Goal 到旧标签映射和文件 hash，没有自然语言 query | 可用于迁移兼容检查，不能作为真实语义准确率证据；冻结文件保持不变 |

额外边界：`GoalRoutingService` 通过 LF `query_id` 得到 data-profile/source-binding 版本，并参与签发 grant。这意味着“把 LF 调用挪到 Execution”涉及授权快照闭合，不能只移动函数后在执行阶段重新签发、更换或放宽 grant。

现有旧路由比较观察器已经在当前 RoutePlan 测试夹具中标记退役；本次不为消除旧代码重新建立常驻双路由 shadow。等价比较使用离线定向夹具，不能重复执行真实工具。

## 3. 必须遵循的合同与不变条件

执行前重点重读：

- `docs/api/query_envelope_v1.md`、`docs/api/route_plan_v1.md`。
- `docs/decisions/2026-07-20-goal-routing-authorized-scope-v1.md`。
- `docs/decisions/2026-07-23-router-execution-boundary-and-runtime-kb-catalog.md`。
- `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`。
- `docs/decisions/2026-08-18-authorized-semantic-kb-routing-v1.md`、`docs/plans/2026-09-04-semantic-routing-primary-cutover-design.md`。
- `docs/api/enterprise_skill_runtime_v1.md`、`docs/api/five_layer_runtime_v3.md`，以及任务 2、任务 3、任务 4 的执行记录。

目标边界：

```text
已认证用户 + 服务端一次历史读取
  -> 唯一 ContextPacket / QueryEnvelope
  -> 语义候选（不可信）
  -> 确定性槽位、实体、时间、资源意图裁决
  -> Goal 构造 + 控制面授权 + RoutePlan 校验
  -> RoutePlanService 的 proceed / clarify / reject
       clarify / reject / failed -> 现有终态交付，零数据工具调用
       proceed -> Execution 解析边界（同一个 grant 与版本快照）
                    -> 已迁移能力：现有原生运行时
                    -> 尚未迁移能力：显式兼容适配器
                    -> 不支持或校验失败：受控终态，不能偷偷换路
  -> 既有 Evidence / Analysis / Delivery
  -> 原有 SSE（route 标签只作兼容展示）
```

始终成立：

1. 订单号等确定性业务槽位优先，模型不能覆盖；显式资源选择与业务槽位冲突沿用现有已验收策略，不新造优先级。
2. QR 可以表达指标含义、用户目标、语义依赖和交付意图；不得选择 SQL/query ID、物理表、连接器、执行方式或检索参数。Execution 可选择能力，不能重判用户意图或扩大 scope；Delivery 继续拥有布局与展示。
3. 来源授权仍属于控制面。移出的是具体执行实现选择，不是把 source/entity 授权、版本固定和数据隔离推迟到工具执行之后。
4. 同一请求保留 request/trace、actor/workspace、session、release、data-profile/source-binding、RoutePlan/grant hash 及时间范围；不得用客户端历史或另一会话重建它们。
5. 临时附件撤权、来源会话删除、KB 权限或版本失效，都必须在实际使用前阻止读取；路由曾经通过不是永久授权。
6. `RouteEvent.route`、CitationItem、澄清 token、错误可重试语义和终态事件序列保持兼容。不得用 route 字符串倒推正式 Goal 或执行权限。
7. 不支持的复合 Goal 不得丢掉其中一项来制造成功；既有 hybrid 兼容路径不因此变成正式多目标闭环。

## 4. 批次、顺序与完成门槛

| 批次 | 内容 | 依赖 | 完成证据 |
| --- | --- | --- | --- |
| A | 调用清单、基线与迁移合同 | 当前工作区核对 | 能力/入口/开关清单，待决事项与接口草案 |
| B | 清理主聊天重复旧路由 | A | 主路径旧 Router 零调用；关闭路径保持原行为 |
| C | GoalRoutingService 等价拆分 | B | 相同输入得到相同 Goal、scope、reason、disposition |
| D | Execution 解析边界；先接 conversation、document，核验附件与 fixed-E0 | C，合同定稿 | 统一调度入口、完整授权校验、on/off 和失败终态 |
| E | business/DB 的 LF 执行选择及版本绑定迁移 | D，授权版本方案完成审阅 | 原有业务槽位、指标和版本一致，QR 不再依赖 LF 执行选择 |
| F | 旧入口/配置收尾、交付与任务 6 交接 | 已迁移能力验证完成 | 删除依据、明确剩余兼容项、局部测试报告和回滚记录 |

顺序不按机械改名执行：附件与 fixed-E0 已原生，应复用；conversation/document 优先为新解析入口提供最窄接入。business/DB 最后迁移，因为涉及源、时间、指标和授权版本。通用 hybrid 的新 DAG、动态规划和新能力放在任务 6，不承诺在任务 5 自动解决。

### 批次 A：固定现状，形成可审阅的迁移边界

**文件：** 本计划；拟新增 `docs/decisions/2026-09-08-query-routing-consolidation-v1.md`、`docs/api/goal_execution_resolution_v1.md`。以第 2 节列出的实现与现有测试为只读依据。

1. 记录开工时分支、HEAD、任务相关 diff、已有失败和配置白名单值。尤其重读 container、chat_service、authorized_resource_routing_service 与 fixed-E0 三个文件的新变化。
2. 分别搜索旧 Router 的 import、实例构造、方法调用、API 注册、前端请求、脚本和测试；记录“有消费者 / 仅构造 / 兼容接口 / 无运行消费者”。不能把“搜索未命中”写成“外部调用已排除”。
3. 从当前测试固定一组最小基线：直接聊天、历史回忆、知识库问答、全文附件、定向附件、订单查询、LF 指标、固定报表、合法澄清、授权拒绝、不支持复合请求各至少一例；边界变体按第 6 节选择。
4. 在 ADR 写明唯一 QR 入口、一个 Execution 解析扩展点、调用方向和回滚；复用既有 `ExecutionScopeBinding`、`ExecutionPlan`、`OrchestrationRuntime`，不复制第二套执行上下文。
5. 写出 `goal-execution-resolution.v1` 最小合同草案：输入为已校验 RoutePlan、QueryEnvelope、同一 grant 和版本快照；输出为原生能力绑定、显式兼容绑定或不可执行结果，引用实际 goal_id、能力 ID、版本与授权绑定，不携带 SQL、正文或秘密。
6. QR 的“是否有支持能力”从容器注入的、请求固定版本的控制面能力声明取得；声明与 Execution 注册项使用同一来源。QR 只消费支持/不支持事实，不调用 resolver 或工具。保留现有 `ExecutionCompatibility` 的终态策略，避免新旧支持清单分叉。
7. ADR 必须覆盖能力 ID、所属层、接口版本、依赖、访问 scope、预算/超时、失败语义、可观测性、开关与回滚。解析只做有界本地校验和绑定，不联网、不读第二次会话；实际执行沿用能力自身预算、取消和超时。

**审阅节点：** 文档先完成到可审阅状态。既有合同内的 B/C 等价整理可以继续；若 D/E 最终需要修改 QR 与 Execution 两侧正式合同，依据仓库 AGENTS 的跨层合同规则，在进入该项运行时代码前提交具体 ADR/合同供负责人审阅。不能用“计划已批准”替代对新业务含义或权限版本变更的审阅，也不能因此停止其他已授权局部工作。

### 批次 B：去掉重复旧路由与无人使用的观察代码

**修改：** `apps/api/app/application/chat_service.py`。

**测试：** `apps/api/app/tests/test_route_plan_cutover.py`、`test_route_plan_rollback.py`、`test_route_event_sse_contract.py`（同目录）。

1. 在现有主路径夹具增加断言：有合法 RoutePlan/执行绑定时，将 `decide_route` 替换为“调用即失败”，该请求仍应走原定能力；先单独运行此用例，确认暴露现有重复调用。
2. 将旧路由调用移到明确的旧路径分支；主路径仅从已校验绑定产生兼容事件投影。保留实际需要的槽位提取、query 分类及其日志，不能把这些当成路由冗余一起删掉。
3. 删除经全仓引用检索确认无消费者的 `legacy_route_latency_ms` 和 `_legacy_route_preview`；有消费者则先迁移消费者。不开新 shadow 开关、不恢复已退役观察器。
4. 验证“主路由构建失败、grant 校验失败、clarify、reject”绝不调用旧 Router 或数据工具；失败不能因为 adapter 为 None 而掉入旧分支。
5. 在隔离测试配置中关闭 RoutePlan 主开关，验证原有旧路径。不直接关闭本地 `.env` 的底座开关，因为当前附件、文档及 fixed-E0 可能依赖它。

**完成门槛：** 新断言及原有受影响节点通过；输出 SSE/原因码一致，减少的是重复计算，不是删除用户功能。

### 批次 C：按职责等价拆分 GoalRoutingService

**修改：** `apps/api/app/application/goal_routing_service.py`；按需复用 `apps/api/app/domain/query_routing/goal_adjudication.py`、`query_handling_policy.py`。

**按实际复用需要新增：** `apps/api/app/application/goal_candidate_builder.py`、`goal_spec_builder.py`。若短私有函数已经足够，先保留在原模块，不为文件数或分层外观增加类。

**测试：** `apps/api/app/tests/test_goal_routing_service.py`、`test_route_model_failure_policy.py`、`test_query_routing_memory_boundary.py`、`test_relative_time_v1.py`。

1. 冻结时钟、ID 生成器、语义 provider 和 registry，捕获语义输出；比较排除纯运行时耗时，不能排除 scope、Goal、reason 或版本字段。
2. 依次抽取候选准备、确定性裁决、GoalSpec 构造。每次只移一个职责，运行对应节点；保留原业务优先级、复合意图保护、时区缺失行为和显式知识资源处理。
3. 让 `route` 清晰地串联现有 resolver、Goal 构造与 AuthorizedScopeService；不新增授权实现、不让纯函数读 DB、session store 或容器全局状态。
4. 此批暂保 LF 选择和旧兼容入口的行为，在代码/ADR 标明由 D/E 迁出；不在等价拆分时同时改语义策略。
5. 验证全文附件、定向附件、显式 KB 的业务词不会被错误带入 LF；验证单个订单槽位不能吞掉复合请求的其他 Goal。

**完成门槛：** 本批比较无未解释行为差异；服务仅是同一链上的职责整理，模型与历史读取次数不增加。

### 批次 D：建立窄的 Execution 解析入口，复用已运行的能力

**拟新增：** `apps/api/app/application/goal_execution_resolver.py`、`apps/api/app/domain/agent_run/goal_execution_resolution.py`、`apps/api/app/tests/test_goal_execution_resolver.py`、`apps/api/app/tests/test_goal_execution_resolution_contract.py`、`apps/api/app/tests/test_goal_execution_resolution_config.py`。

**修改：** `apps/api/app/application/container.py`、`chat_service.py`、`legacy_execution_intent_adapter.py`；按需修改 `attachment_primary_dispatcher.py`。正式合同同步 `docs/api/goal_execution_resolution_v1.md` 与 `packages/shared-types/src/index.ts`；如拆出 TS 文件，新增 `packages/shared-types/src/goalExecutionResolution.ts` 并由 index 导出。以上新增名称为计划目标，不是声称已有实现。

1. 从 legacy adapter 提取/复用整套授权绑定校验，列出原有各拒绝码与等价断言；旧 adapter 与新 resolver 调同一校验源，不能以新类替代旧类时漏掉校验。
2. 建立窄的版本化解析结果，不新增调度器：每个请求最多解析一次、调度一次；输入不能直接是模型 candidate 或旧 route 字符串。完整 Goal 集合必须被绑定或明确拒绝。
3. 对 conversation 优先接入原生零工具回答和历史回忆。历史回忆消费任务 2 已生成的 ContextPacket，不能读第二次存储；selected resources 不自动变成工具授权。
4. 对 document 接入已有 AuthorizedResourceRoutingService 与 DocumentRagPrimaryRuntime。保留授权交集、语义选库、Release/Profile 快照及其失败规则；不重新做一次选库，不复制检索/证据链。
5. 对 attachment 与 fixed-E0 复用其当前原生绑定和 dispatcher/compiler，保持现有触发条件与优先级。它们不得先执行一次，再被新 resolver/legacy adapter 执行第二次。
6. 未迁移的 business/DB/hybrid 使用显式兼容结果，调用现有 adapter；不能以“resolver 抛错”为触发条件回退。授权失效、契约错误、执行超时均走原终态，不尝试其他数据源。
7. 将 QR 对 `legacy_route_for_goal_types` 的能力可用性依赖改为 A 定义的支持事实。离线验证声明和真实注册项一致，包括 disabled 状态和不能完整承接的复合 Goal。
8. 用第 5 节的新开关独立启停此次接入。新开关关闭时保留任务 5 开工前已有的文档、附件和 fixed-E0 原生路径，不能把它们退回更老的标签路径。

**完成门槛：** 首批能力经 resolver 原生接入，未迁移项显式可辨；授权校验不弱化、重复调用为零、开关关闭回到本轮基线。此时只可标注“D 批完成”，不能声称全部路由已经收敛。

### 批次 E：迁出 business/DB 的执行选择，闭合授权版本

**修改候选：** `apps/api/app/application/goal_routing_service.py`、`goal_execution_resolver.py`、`lf_analytics_request.py`、`lf_runtime_closure.py`、`authorized_scope_service.py`；按需调整 `governed_sales_execution_plan.py`、`entity_execution_filter_compiler.py`。这些文件并非一律修改，只调整实际承接边界。

**合同依据：** `apps/api/app/domain/agent_run/execution_plan.py` 中的 scope/query-spec 类型、`apps/api/app/domain/entity_registry/execution_bindings.py`、现有 grant 与运行时版本合同。

**测试：** `apps/api/app/tests/test_lf_analytics_request.py`、`test_lf_runtime_closure.py`、`test_entity_execution_binding_resolver.py`、`test_goal_execution_resolver.py`，以及受影响的 GoalRoutingService、legacy adapter、fixed-E0 节点。

1. 对现有五个已批准 LF 指标及固定销售月报列出：语义指标/时间/实体 → 授权来源和版本 → 执行 query ID/输出能力。列出的定义直接来自当前代码与已批准登记，不扩充指标或解释新的业务字段。
2. 将纯业务含义与执行选择拆开：QR 保留用户要求的指标含义、时间槽位和交付意图；query ID、物理来源实现、查询执行方式由 Execution 在已授权范围内解析。展示布局仍由 Delivery 决定。
3. 在 ADR 给出逐字段版本流向：注册表/控制面在授权前固定请求可用来源及版本；Execution 只消费该快照与 grant，选择其子集，不能因选中某 query ID 再更换 Envelope 或重新签发 grant。
4. 先用旧样本验证新授权输入与现有 LF `lf_runtime_versions_for_query(...)` 形成的授权结果完全等价，再移动调用；若现有合同无法表达相同绑定，提交最小版本化合同修订并完成审阅后再接线，禁止直接删掉版本校验。
5. 顺序接入订单/运单确定性查询、受控 LF 分析、固定报表；显式文件范围的订单查询继续按既有文件能力处理，不能因为同属 order Goal 就强制查 DB。
6. 每接入一种能力，删除相应主路径的旧标签决策依赖，保留 SSE 投影与关闭开关的兼容分支。验证源绑定、行列策略、只读 DB 限制及不完整复合请求的稳定终态。
7. fixed-E0 已工作的 V2 binding/query-spec 不降级到旧 V1。若本批只需复用其 compiler，则不修改其内部执行、Evidence、Analysis 或 Delivery。

**完成门槛：** QR 不再导入 LF query-ID/执行选择模块，不依赖旧五标签映射决定语义输出；全部已迁移能力满足原授权版本绑定。若某项因已确认合同缺口待审，准确记录未完成项，不把兼容保留包装成完成。

### 批次 F：清理、兼容退出与交付记录

**修改候选：** `apps/api/app/application/container.py`、`apps/api/app/core/app_config.py`、`config_autofill.py`、配置镜像及对应定向测试。接口下线实际获准后才涉及 `apps/api/app/api/workspace_routing.py`、`apps/api/app/schemas/workspace_routing.py`、`apps/web/src/api/workspaceRouting.ts` 与共享类型。

1. 默认采用最小方案：移除已证实没有运行消费者的 LoRA 配置装载、字段及镜像，同步 `test_app_config.py`；记录旧配置来源和恢复方式。不存在的 `router_lora.yaml` 不需要新建，存在的本地文件只处理该配置段，不动模型资产或历史训练材料。
2. 删除只构造而未使用的 MainHierarchicalRouter/OperatingAnalysisService 容器字段前，重新搜索直接引用、getattr/依赖注入、API 和脚本。类仍有调用者就保留，不为清理扩大范围。
3. `/api/workspace/route` 本轮默认保持认证、DTO 与兼容行为，明确标注“非普通聊天权威入口”。不把信息不足的旧请求强行拼成正式 QueryEnvelope，也不让其决策控制新主聊天。
4. 在迁移清单给每个兼容项写明消费者、保留原因、替代路径、观测方式、退出条件和复核点。复核点为“E 批验收时、任务 6 首个能力接入前”，避免无限期保留；具体关闭日期待调用证据和负责人确认后填写，不编造日期。
5. 端点删除的条件为：仓内调用完成迁移、负责人确认外部使用情况及迁移窗口、定向 API/客户端测试通过、恢复方法可用。条件未齐只记录待退役，不在本任务先删。
6. `legacy_route_for_goal_types` 仍有冻结评测和 smoke 脚本消费者；即使主链不再调用，也不能直接删除或改写冻结样本。保留最小兼容 helper，直至消费者按独立迁移记录替换。
7. 更新 `docs/architecture/system_operating_guide.md`、迁移 ADR、本计划执行记录和任务包状态；记录真正删除的代码、剩余兼容面、实际测试数、开关状态和未完成项。未获指令不提交、合并或发布。

## 5. 开关、配置与回滚

2026-09-08 本轮只读核对：以下相关 `.env` 值为 `true`。这只代表本地配置意图，不代表已经重启或通过上线门禁：

- 基础链：`FF_V2_QUERY_ENVELOPE_V1`、`FF_V2_GOAL_ROUTING_V1`、`FF_V2_AUTHORIZED_SCOPE_GRANT`、`FF_V2_PENDING_ROUTE_STATE`、`FF_V2_ROUTE_PLAN_V1`。
- 资源与记忆：`FF_V2_AUTHORIZED_RESOURCE_ROUTING`、`FF_V2_DOCUMENT_RAG_PRIMARY_V1`、`FF_V2_SHARED_CONTEXT_TOOL`、`FF_V2_SERVER_SESSION_MEMORY`。
- 附件：`FF_V2_CHAT_ATTACHMENT_ASYNC_JOBS`、`FF_V2_CHAT_ATTACHMENT_CATALOG`、`FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1`、`FF_V2_CHAT_ATTACHMENT_TARGETED_RETRIEVAL_V1`。
- 固定能力：`FF_V2_SKILL_FIXED_E0_COMPILATION_V1`、`FF_V2_SKILL_FIXED_E0_PRIMARY_V1`、`FF_V2_SKILL_FIXED_E0_CHAT_PRIMARY_V1`。

B/C 只是等价整理，不新加开关。D/E 如按本计划新增解析能力，使用一个拟定的 `FF_V2_GOAL_EXECUTION_RESOLUTION_V1`（开工先查重），不为每个纯函数加开关：

1. `apps/api/app/core/config.py::FeatureFlags` 增加默认 False 的 typed 字段，并在容器实际接线处判断；前置 QR/授权能力缺失应明确报错，不能绕过。
2. 根 `.env` 写清紧邻的中文注释，说明用途、依赖、scope 和关闭效果。本地在相关批次定向验证后设为 true 并记录；`.env.example` 和 `apps/api/config/application.example.yaml` 保持 false，`application.local.yaml` 同步本地意图。
3. 接入 D 时仅其已经验证的能力可走新入口；E 逐项扩大已验证绑定，未迁移项继续显式兼容。不要一次启用尚未实现的能力，也不引入动态插件发现。
4. 测试覆盖默认关、本地镜像、前置依赖、新开关开/关、resolver 拒绝/异常、底座关闭的受控行为。关新开关应恢复开工基线，而非撤掉已有附件/fixed-E0 主链。
5. 运行态回滚：关闭这个新增开关并重启 API；不用整体关闭 RoutePlan 或授权开关做回滚。B/C 的纯整理回滚使用当批最小 diff；先核对当前文件，不能覆盖后来的任务 3/4/fixed-E0 修改。
6. 不做数据库迁移、不重建索引、不重写附件数据。若实施中发现必须改变持久化 schema，则作为新的范围变更记录，不能偷偷增加迁移。

## 6. 仅限本功能的小范围测试计划

以下是**按批次选择的命令菜单，不是全部顺序执行的全量清单**。从仓库根目录使用已有 Python 环境；新测试文件须先建立。每次只运行本次 diff 对应文件/节点，通过后不反复扩大范围。无明确测试路径的命令禁止使用。

### B：唯一权威与回滚

```powershell
python -m pytest apps/api/app/tests/test_route_plan_cutover.py -q -k 'main_cutover_uses or adapter_failure or main_route_plan_build_failure or clarification_stops or rejection_stops or authoritative_plan_skips_legacy_router'
python -m pytest apps/api/app/tests/test_route_plan_rollback.py apps/api/app/tests/test_route_event_sse_contract.py -q
```

`authoritative_plan_skips_legacy_router` 为拟新增用例名称，先验证其改动前失败、修改后通过；不接受因名称没匹配而漏测。其余现有节点验证终态和关闭路径。

### C：语义整理与记忆边界

```powershell
python -m pytest apps/api/app/tests/test_goal_routing_service.py -q -k 'deterministic_business_identifier or second_compound_goal or explicit_knowledge_does_not_bind_lf or fixed_sales_monthly or native_attachment_goal or top_level_effective_query'
python -m pytest apps/api/app/tests/test_query_routing_memory_boundary.py apps/api/app/tests/test_route_model_failure_policy.py -q
```

如调整日期相关函数，只补 `test_relative_time_v1.py` 和 `test_goal_routing_service.py` 中被影响的日期/时区节点，不因此运行所有业务测试。

### D：新绑定合同和已有原生路径

```powershell
python -m pytest apps/api/app/tests/test_goal_execution_resolver.py apps/api/app/tests/test_goal_execution_resolution_contract.py -q
python -m pytest apps/api/app/tests/test_goal_execution_resolution_config.py -q
python -m pytest apps/api/app/tests/test_legacy_execution_intent_adapter.py -q
python -m pytest apps/api/app/tests/test_route_plan_cutover.py -q -k 'attachment_full_text_primary or attachment_targeted_primary or targeted_primary_failure or fixed_e0_cockpit'
```

新 resolver 用 fake 相邻能力验证：重复调用、完整 Goal 集、陌生/过期 grant、hash/身份/版本错配、资源越界、只读限制、未知能力、缺依赖、关闭回滚、执行失败不换路。既有 adapter 文件只在提取其校验的批次运行，以证明拒绝条件未丢失。若改动附件 dispatcher/知识库绑定，再选其对应测试节点，不重复附件上传、目录回填等无关流程。

### E：LF 的单功能验证

```powershell
python -m pytest apps/api/app/tests/test_lf_analytics_request.py apps/api/app/tests/test_lf_runtime_closure.py -q
python -m pytest apps/api/app/tests/test_goal_execution_resolver.py -q -k 'business or lf or order or scope or version'
python -m pytest apps/api/app/tests/test_entity_execution_binding_resolver.py -q
```

需要修改 fixed-E0 compiler 时只选 `apps/api/app/tests/test_fixed_e0_skill_plan_compiler.py` 对应节点；保持其原生 V2 契约，不能靠更宽松测试掩盖版本不一致。使用 fake DB/provider 和临时存储，默认不访问真实 Oracle、不调用真实模型、不运行真实报表批处理。

### F：兼容清理与窄评测

```powershell
python -m pytest apps/api/app/tests/test_app_config.py -q
python -m pytest tests/evaluation/test_route_plan_frozen_eval.py -q
```

仅在 workspace 接口或封装实际变化时追加对应 API 节点，以及：

```powershell
npm --prefix apps/web run test -- src/api/workspaceRouting.test.ts
```

仅在 SSE 消费实际受影响时选 `apps/web/src/utils/sseParser.test.ts`。若修改 SSE 字段，必须同时同步 `apps/api/app/schemas/events.py`、`packages/shared-types/`、`apps/web/src/types/events.ts`、`apps/web/src/utils/sseParser.ts` 与受影响回归用例；默认方案不修改字段。

### 样本与通过标准

- 现有 frozen JSONL 和 hash 不变；上述窄评测只证明旧映射兼容，不证明自然语言准确率。
- 新增少量局部合成问句至拟新增 `apps/api/app/tests/fixtures/task5_routing_cases.json`，由 `apps/api/app/tests/test_goal_routing_service.py` 新增的参数化用例消费：直接聊天、历史回忆、显式 KB 与业务词、订单、缺时间、附件全文/定向、固定报表、复合目标未完全支持、模型失败。期望 Goal/槽位/终态依据现有已批准规则，不自动收集客户 query 或提升到训练集。新增节点命名为 `test_task5_routing_cases`，单独以 `python -m pytest apps/api/app/tests/test_goal_routing_service.py::test_task5_routing_cases -q` 运行。
- 用固定 candidate fake 验证下游确定性结果；不要把 fake 模型测试标作真实语义评测。需要真实模型准入时单独冻结负责人确认的自然语言样本、模型/提示版本及准确率指标，本次不默认启动。
- 成功条件：所选节点全部通过，无未解释失败/跳过；等价重构的 disposition、Goal、scope、reason 与事件语义不变；越权和重复执行为零。新增功能明确区分 enabled、disabled、失败和回滚路径。
- 可记录路由次数、provider 次数与本地耗时；不编造“准确率提升百分比”或速度目标，也不以扩大权限提高通过率。
- 静态检查只对改动文件运行 Ruff/ESLint；无前端改动就不跑前端检查。单页人工冒烟只覆盖本次接入入口和一次异常，不启动全站巡检。

## 7. 待决事项与默认处理

| 事项 | 当前可执行默认方案 | 需要确认的时点 |
| --- | --- | --- |
| LoRA 是否重新引入 | 不引入；仅清理已证实无运行消费者的历史配置，保留历史资产 | 将来单独提出 provider 能力时再立项，不阻塞等价整理 |
| `/api/workspace/route` 是否删除 | 保留兼容接口并完成消费者清单 | 真正删除/改变语义前，确认外部使用与迁移窗口 |
| LF 版本绑定 | 先做字段级等价证明，不改授权范围 | 如需变更正式跨层合同或业务映射，在该项实施前审阅具体 ADR |
| 复合 Goal 与自然语言准入指标 | 未支持项维持明确拒绝/兼容结果，记录而不伪造完成 | 开放新复合能力或流量切换前，由负责人确定门槛 |

以上不要求在写计划阶段反复确认；先完成调用清单、合同草案、测试设计和已授权局部整理。遇到真正待决的依赖只暂停该批次的相关项。

## 8. 最终验收与任务 6 交接

- [x] 普通聊天只有一个 RoutePlan 权威入口；启用路径无额外旧 Router 决策、无第二次历史读取。
- [x] GoalRoutingService 职责清晰，业务语义、时间、资源意图与授权优先级保持原样。
- [x] QR 不再选择 LF query ID/执行方式；Execution 绑定守住原 grant、版本、资源与只读边界。
- [x] conversation/document 完成原生接入；附件和 fixed-E0 复用现有原生路径；business/DB 按批次完成迁移并留有证据。
- [x] 兼容路径有清单、消费者、退出条件与复核点；剩余 hybrid 与外部旧端点状态如实披露。
- [x] 新开关默认关、配置镜像同步、实际接线和关闭回滚已验证；记录当前 `.env` 值与是否重启。
- [x] 仅完成本功能定向测试，记录命令、通过数、未运行项；没有把局部测试写成全量回归或上线批准。
- [x] 更新运行手册、ADR、合同、执行记录和任务包，不擅自提交。

任务 6 接收的是已验证 `RoutePlan + ScopeGrant + RuntimeSnapshot/Execution binding`，继续消费同一 ContextPacket。它负责固定/动态规划、DAG、LangGraph adapter、受控重规划和任务进度；不能让 LangGraph 再选一个顶层 Router、再读记忆或给被拒绝的 Goal 扩权。任务 5 保留的 hybrid 不等于任务 6 已获得正式闭环；应列入任务 6 的能力迁移清单。

**任务 5 的完成口径：** A–F 中可执行迁移全部达到相应门槛，剩余经明确约定的兼容项已登记。若 E 的版本/合同迁移尚待处理，必须写“部分完成”，不能只完成 B/C 就关闭整个任务。

## 9. 实际执行记录（2026-09-08）

| 批次 | 状态 | 实际改动 / 定向测试 / 回滚证据 |
| --- | --- | --- |
| A | 完成 | 已重核调用链、工作区和配置，新增 [迁移 ADR](../decisions/2026-09-08-query-routing-consolidation-v1.md) 与 [内部绑定合同](../api/goal_execution_resolution_v1.md) |
| B | 完成 | 先让主路径测试在调用旧 Router 时失败，再删除重复计算、无用耗时变量与无人调用 preview；相关主路径/终态/回滚通过 |
| C | 完成 | 抽出 `_prepare_candidate`，复用既有确定性裁决及 `_build_goals`，合并重复 resolver 构造；不为单一调用再建 builder 类 |
| D | 完成 | 新 GoalExecutionResolver 使用完整原授权校验，输出 typed target 与全部 goal_ids；普通聊天直接按 target 调度，旧 adapter 为兼容投影；原生附件/fixed-E0 守卫和一次调度通过 |
| E | 完成 | LF 指标含义移至 `domain/query_routing/lf_metric_intent.py`；query ID/输出能力留在 Execution，授权版本由同一 source policy 决定；五指标与月报精确版本一致性通过 |
| F | 完成 | 删除无消费者的容器实例与 V2 LoRA 配置装载/镜像/helper，保留实际旧 API、类和冻结映射；更新运行手册和兼容清单，未提交 |

### 实施中采用的最小方案

1. 不新建第二个执行器，也不为已经原生的附件、fixed-E0、sales/logistics primary 增加一层绕行。它们仍在同一个聊天主入口使用现有绑定、compiler 和失败守卫；新解析器接管原先由 legacy adapter 绑定的路径。新增测试证明新开关下原生路径仍不调用该适配族解析器、不重复执行。
2. `GoalExecutionResolution` 增加内部版本、target 和有序 goal_ids，复用既有绑定字段；没有更改 QueryEnvelope、RoutePlan、ScopeGrant 或 SSE 的对外字段。新旧入口共用一套 grant/身份/版本/实体/资源/时间校验。旧原因码与 route 展示投影保留，避免隐性 SSE/日志变更。
3. QR 只导入控制面可用性事实，不再导入旧 adapter、LF 执行 selector、query-ID 版本解析或 target selector。完整复合 Goal 不受支持时仍明确拒绝；hybrid 继续是已登记的兼容能力。
4. LF 没有新增指标或改动源策略。通过原查询与来源策略精确相等的验证，将授权前的版本固定留在控制面；Execution 不重签 grant，不改变原有 Envelope/grant 的版本含义。此次不需要新的跨层业务合同或人工业务映射决定。
5. 复用 `test_goal_routing_service.py` 已有的合成语义、模型失败、资源、附件、时间与复合用例，并增加六个 LF 版本用例；没有再建重复 JSON 样本文件，也没有把 fake provider 检查称作真实模型准确率评测。

### 实际验证

共 **181 个去重的任务 5 定向 pytest 节点通过**，统计来自本任务独立测试缓存；初始重复路由断言的预期红测已转绿，没有未解决失败。未运行全量 pytest、全量 Vitest、整套 evaluation、全项目构建或全站浏览器巡检。

| 范围 | 去重通过数 |
| --- | ---: |
| Goal 语义、附件/时间/复合边界、六个 LF 授权版本样例 | 65 |
| 新 resolver 与版本化合同、原生路径保护 | 20 |
| 新开关默认/依赖/镜像，以及真实容器开关接线 | 4 |
| 原 legacy adapter 授权与映射兼容 | 34 |
| RoutePlan 主路径、终态、关闭回滚、route SSE | 19 |
| LF query selector 与运行时闭合 | 12 |
| 单次记忆读取与模型失败策略 | 7 |
| 应用配置和 V1 配置导入清理 | 8 |
| 仅 `test_route_plan_frozen_eval.py`，冻结文件与 hash 未变 | 12 |

执行过的具体命令按第 6 节批次分开，均指定文件或 `-k`/单节点；额外采用独立 `-o cache_dir=.tmp-task5-cache` 与每批临时目录避免已有测试缓存权限干扰。新容器开关测试使用临时 SQLite 和测试模式，未访问真实 Oracle 或真实模型。

全部任务改动 Python 文件的 Ruff 检查通过；新增 TS 合同单文件 `tsc --noEmit --skipLibCheck` 通过；Python/TS 字段一致性用例通过；任务相关 diff 空白检查通过。未重跑附件目录回填、未修改应用数据库或原文件/索引。

### 配置与交接

- `FF_V2_GOAL_EXECUTION_RESOLUTION_V1`：本地 `.env=true`、本地 YAML=true；类型、`.env.example`、example YAML=false。
- 依赖 QueryEnvelope、GoalRouting、ScopeGrant、RoutePlan，以及 RoutePlan 原有 shared context、conversation memory、pending state/SQLite 前置条件。新开关不是授权开关。
- 本轮没有重启运行中的 API；**重启 API 后使用新配置**。不需要前端构建或数据库迁移。
- 回滚：只将新增开关改为 false 并重启 API，恢复旧绑定投影接线；附件、fixed-E0、LF 原生运行时与数据控制保留。纯代码整理如需恢复，按本批 diff 逐片还原，不能覆盖其他未提交工作。
- 仍保留 `/api/workspace/route` 的旧认证/DTO，外部消费者未知；保留被测试/脚本使用的旧类与冻结映射 helper。退出条件及 E 验收/任务 6 开工复核点见 ADR，不直接删除端点。
- 任务 6 的通用 hybrid/DAG/动态规划尚未实施；本任务不声明新的自然语言准确率、复合完成率或上线门禁通过。
