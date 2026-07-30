# 上下文预算质量闭环与受控切换交接

> 状态：第三步实现已完成；本地配对质量采样与 Owner Primary 门禁待执行
> 日期：2026-07-30
> 工作分支：`codex/d3-d6-mainline-integration`
> 适用范围：上下文预算观测、预算驱动装配、质量门禁与受控切换
> 权威顺序：`AGENTS.md` → 本文 → 本文直接链接的契约与 ADR。不要依赖旧对话恢复计划。

## 1. 为什么需要这份交接

当前 Codex 对话已经包含大量已完成、被否决和后来修订的工作。继续依赖聊天历史，容易把旧计划误认为当前计划。

本文固定以下事实：

1. 第一、二步已经实现。
2. 第三步尚未完成。
3. 第三步只能是“质量闭环与受控切换”，不能替换成新的 Evidence 打包、提示词改造或架构迁移工作。
4. 本阶段固定为三步，不新增第四步。
5. LangGraph 迁移属于后续 D7，不在本阶段执行。

## 2. 冻结后的三步计划

### 第一步：Shadow 预算观测——已完成

只计算以下预算及溢出原因，不改变正式答案：

- Query
- Memory
- Evidence
- Output

实现要求与现状：

- 预算计划是结构化契约，不携带原始对话或证据正文。
- 在正式链路旁路计算，失败不应破坏现有回答。
- 通过安全数值字段与 reason code 进入 QueryLog / Trace。
- 关闭开关后完全保留旧行为。

### 第二步：预算驱动的上下文装配——已完成

系统依据预算计划装配上下文：

- 保留系统指令和当前问题。
- 历史消息以完整用户/助手轮次为原子单位选择。
- Evidence 使用完整 EvidenceItem 作为原子单位。
- 给 Evidence 预留预算。
- 超预算时淘汰低价值上下文。
- 不截断表格行、引用或关键证据。
- 保留旧装配器作为回滚路径。

### 第三步：质量闭环与受控切换——实现已完成，Owner Gate 待执行

本阶段唯一剩余目标：

1. 对比旧链路和新链路的：
   - 检索/证据召回表现
   - 答案完整性
   - 引用正确率
   - 延迟
2. 在 Trace 中展示：
   - Query / Memory / Evidence / Output 的预算分配
   - 实际使用量
   - 被淘汰的原子块数量
   - 淘汰原因代码
   - 最终采用旧装配还是新装配
3. 实现受控状态：
   - `Shadow`
   - `Canary`
   - `Primary`
4. 未达到人工批准的质量门禁时：
   - 正式答案继续使用旧链路
   - 新链路只能观测或进入受控小流量
   - 任何异常必须回退旧链路

## 3. 已完成实现的代码位置

### 3.1 第一步：预算计划与 Shadow 观测

- 契约与纯函数：
  - `apps/api/app/domain/context/budget.py`
- 应用层适配器：
  - `apps/api/app/application/context_budget_shadow.py`
- 正式链路接入：
  - `apps/api/app/application/chat_service.py`
- QueryLog / Trace 安全字段：
  - `apps/api/app/domain/observability/models.py`
- Token 预算基础：
  - `apps/api/app/domain/tokens/budget.py`
- 契约文档：
  - `docs/api/context_budget_plan_v1.md`
- ADR：
  - `docs/decisions/2026-07-30-context-budget-compiler-v1.md`

能力开关：

```text
FF_V2_CONTEXT_BUDGET_COMPILER
```

代码默认值为 `false`。

### 3.2 第二步：原子化上下文装配

- 装配契约与算法：
  - `apps/api/app/domain/context/assembly.py`
- 历史消息完整轮次选择：
  - `apps/api/app/domain/context/working_memory.py`
- EvidenceItem 完整选择：
  - `apps/api/app/application/answer_service.py`
- 依赖注入与开关接线：
  - `apps/api/app/application/container.py`
- 契约文档：
  - `docs/api/context_assembly_plan_v1.md`
- ADR：
  - `docs/decisions/2026-07-30-context-assembly-v1.md`

能力开关：

```text
FF_V2_CONTEXT_BUDGET_ASSEMBLY
```

代码默认值为 `false`。关闭后必须继续走旧装配路径。

## 4. 当前验证结果

2026-07-30 已执行聚焦测试：

```powershell
$env:PYTHONPATH='apps/api'
pytest -q `
  apps/api/app/tests/test_context_budget_compiler_v1.py `
  apps/api/app/tests/test_context_assembly_v1.py `
  apps/api/app/tests/test_answer_budget_foundations.py
```

结果：

```text
31 passed
```

同时执行过：

```text
git diff --check
```

未发现空白字符错误。

这只能证明第一、二步的聚焦测试通过，不代表第三步质量门禁已经完成，也不代表全量后端、前端和 evaluation 测试已通过。

## 5. 当前配置状态与启动阻塞

已确认示例配置存在：

- `.env.example`
  - `FF_V2_CONTEXT_BUDGET_COMPILER=false`
  - `FF_V2_CONTEXT_BUDGET_ASSEMBLY=false`
- `apps/api/config/application.example.yaml`
  - 两个镜像配置均为安全默认关闭

当前 worktree 中未发现：

- 根目录 `.env`
- `apps/api/config/application.local.yaml`

因此，在本 worktree 做本地运行验证前，必须先确认实际运行环境的配置来源。不能因为代码存在就宣称能力已经在本地启用。

按照 `AGENTS.md` 的配置规范，完成第三步时还必须同步：

1. `FeatureFlags` 中的类型字段与安全默认值。
2. 根目录 `.env` 的本地意图值及紧邻的中文说明。
3. `.env.example` 的安全默认值及中文说明。
4. `application.local.yaml` 的本地审计镜像。
5. `application.example.yaml` 的安全默认镜像。
6. 开启、关闭、回滚和配置同步测试。

## 6. Git 与工作区风险

当前工作区不是干净状态。已有的上下文预算工作与其他已存在修改同时位于工作树中。

已观察到的相关未提交文件包括：

- `apps/api/app/application/context_budget_shadow.py`
- `apps/api/app/domain/context/assembly.py`
- `apps/api/app/domain/context/budget.py`
- `apps/api/app/tests/test_context_assembly_v1.py`
- `apps/api/app/tests/test_context_budget_compiler_v1.py`
- `docs/api/context_assembly_plan_v1.md`
- `docs/api/context_budget_plan_v1.md`
- `docs/decisions/2026-07-30-context-assembly-v1.md`
- `docs/decisions/2026-07-30-context-budget-compiler-v1.md`

工作树中还包含业务路由、表格交付和前端 API 等其他修改。新任务开始后必须重新执行：

```powershell
git status --short
git log --oneline main..HEAD
git diff --stat
```

禁止：

- 对整个工作树执行 reset、checkout 或批量覆盖。
- 把所有修改一次性加入暂存区。
- 把无关修改混入第三步。
- 未经所有者要求直接提交。

近期需要核对的分支提交：

- `8932e42 feat(runtime): land d3-d6 integration baseline`
- `bb20522 fix(delivery): infer verified table views end to end`
- `3da46ba feat(web): paginate bad case workbench lists`

在合并或发布前，必须重新核对它们与 `main` 的真实包含关系，不能只依据聊天记录判断。

## 7. 第三步允许修改的边界

第三步可以新增或修改：

1. 版本化的质量对比结果契约。
2. 版本化的门禁决定契约。
3. rollout 模式与确定性 Canary 分桶。
4. 对现有 Comparison Store / Trace 的复用接入。
5. 预算、安全计数和 reason code 的 Trace 展示。
6. Shadow、Canary、Primary、回滚与失败路径测试。
7. 对应 ADR、API 契约和系统运行手册。

设计约束：

- 编排器只能依赖协议与类型契约，不能直接依赖具体存储或 UI。
- rollout 决策必须是显式、确定、可审计的。
- Shadow 中正式答案始终来自旧链路。
- Canary 中新链路异常时必须回退旧链路。
- Primary 仍保留显式回滚能力。
- Canary 不能扩大租户、知识库、角色、数据源、行或字段授权范围。
- Trace 只记录预算、计数和 reason code，不记录原始敏感文本。
- 人工批准是 Primary 切换的必要条件，模型不能自行批准。
- 设计应保持框架中立，未来可以映射到 LangGraph state/node/edge，但本阶段不引入 LangGraph。

## 8. 第三步明确禁止事项

以下事项已经被否决或不属于本阶段：

- 把 Evidence 结构化打包当作第三步。
- 新建第二条上下文装配或 RAG 主链。
- 直接进入 D7 / LangGraph 架构迁移。
- 新增第四步。
- 用关键词硬匹配决定所有输出形态。
- 为了展示诊断而把原始对话、原始 Evidence 或敏感字段写入 Trace。
- 没有质量门禁便把新装配器直接设为 Primary。
- 偷偷改变 SSE 或持久化消息契约。

若确需改变 SSE / DTO，必须遵守铁律 10，同时更新：

1. `apps/api/app/schemas/events.py`
2. `packages/shared-types/`
3. `apps/web/src/types/events.ts`
4. `apps/web/src/utils/sseParser.ts`
5. 对应回归测试

没有明确必要性时，优先复用现有 Trace 查询 DTO，避免扩大协议变更。

## 9. 第三步完成门禁

第三步只有同时满足以下条件才能宣称完成：

1. Shadow、Canary、Primary 三种状态均有真实运行边界。
2. 默认关闭和旧链路回滚测试通过。
3. Canary 分桶可复现，同一请求/主体不会随机漂移。
4. 对比数据来自同一请求或可审计的配对请求。
5. 至少覆盖召回、答案完整性、引用正确率和延迟。
6. Trace 可看到预算分配、实际使用、淘汰数量与原因。
7. 新链路失败不会破坏旧链路正式答案。
8. 权限与数据隔离测试通过。
9. 聚焦测试、后端测试、前端测试和受影响 evaluation 测试均通过。
10. 人工所有者审核质量阈值并明确批准 Primary；AI 不得代替批准。

## 10. 新任务的第一轮动作

新任务开始后只做以下动作：

1. 完整阅读根目录 `AGENTS.md`。
2. 完整阅读本文。
3. 只读检查当前 Git 状态，不清理、不暂存。
4. 复核第一、二步代码与测试是否仍与本文一致。
5. 检查现有 Comparison Store、Trace 查询 DTO 和前端 Trace 页面，确定可以复用的最小接入点。
6. 先提交第三步 ADR 与契约修改方案给所有者审阅。
7. 获得批准后，再分批实现第三步；不得顺手扩张范围。

## 11. 新 Codex 任务启动提示词

复制以下内容到一个新任务：

```text
请先完整阅读仓库根目录 AGENTS.md，以及
docs/handoffs/2026-07-30-context-quality-cutover-handoff.md。

不要依赖旧 Codex 对话恢复计划，也不要修改或清理当前脏工作树。

当前上下文优化固定为三步：
1. Shadow 预算观测：已完成。
2. 预算驱动的原子化上下文装配：已完成。
3. 质量闭环与受控切换：未完成，是本任务唯一范围。

请先做只读审计，核对当前 Git 状态、第一二步实现、现有
Comparison Store、Trace DTO 和 Trace 前端，然后给出第三步的
ADR/契约最小修改清单。第三步必须覆盖旧/新链路质量比较、
预算诊断展示、Shadow→Canary→Primary、确定性分桶、失败回滚和
人工质量门禁。

不要做 Evidence 新打包，不要新增第四步，不要进入 D7/LangGraph
迁移，不要改业务语义，不要提交代码。先把审计结论和固定批次计划
交给我审批。
```

## 12. 最终判断

当前困难不是第一、二步没有代码，而是：

- 第一、二步尚未通过第三步形成可证明的质量闭环。
- 新装配器缺少受控发布状态机与人工门禁。
- Trace 尚未完整呈现预算分配和淘汰原因。
- 当前 worktree 缺少可确认的本地运行配置源。
- 工作树混有其他修改，必须小范围、可审计地继续。

后续任务只解决这些缺口，不再扩张上下文优化范围。

## 13. 2026-07-30 第三步实现回填

本任务已补齐：

- `ContextQualityComparisonV1`：同一请求或可审计配对请求的 Evidence recall、
  答案完整性、引用正确率与延迟；
- `ContextQualityGateDecisionV1`：指标门禁与人工批准分离，AI 不能批准自身结果；
- `ContextRolloutDecisionV1`：Shadow、确定性 Canary、Primary 与 Legacy 回退；
- QueryLog v5、`context.quality.cutover` Span 和 Trace 前端四区预算诊断；
- Memory 与 Evidence 共用一次 rollout 决策；新装配/生成异常在答案可见前回退；
- 默认关闭、配置镜像、三态、稳定分桶、门禁、回退、安全 Trace 和前端测试。

实现完成不等于 Primary 已获批准。当前合并后的安全测试意图必须保持：

```text
FF_V2_CONTEXT_QUALITY_CUTOVER=true
CONTEXT_BUDGET_ROLLOUT_MODE=shadow
CONTEXT_QUALITY_GATE_PASSED=false
CONTEXT_QUALITY_GATE_OWNER_APPROVED=false
CONTEXT_BUDGET_PRIMARY_APPROVED=false
```

下一动作只是在主工作区运行真实配对质量测试并由 Owner 审核阈值；未签字前
Canary/Primary 均不得成为正式答案来源。
