# 任务 6 局部执行记录

日期：2026-09-08。任务 6 **部分实施**：固定知识问答宏观适配、三个既有入口的真实进度已实现；动态 Planner、组合编译和新版补充计划尚未实施。只记录本任务定向验证，不代表全系统验收。

**启动环境更正（同日 14:05）**：最初定向测试使用系统 Python，未验证桌面启动器实际使用的项目虚拟环境。用户随后启动时缺少 LangGraph，`/healthz=200` 但 `/readyz=503`。现已在 `apps/api/.venv` 补齐依赖，20 项启动/宏观执行定向检查通过，API、前端和启动流程均恢复就绪。详见本文末尾修复记录。

## 已实现的行为

- 固定知识问答继续使用 `knowledge.answer-policy@1.1.0` 和原 selected-scope 编译器。容器可选择 LangGraph 宏观运行器，复用原阶段守卫、版本化 patch、授权、工件解析以及唯一 PlanExecutor；固定请求没有新增 Planner 调用。
- 既有知识问答、附件全文分析、附件定向检索共用请求局部进度观察器。节点来自执行校验后的计划，执行状态来自原执行器，分析/交付阶段来自原服务。只有明确协商的客户端收到新事件。
- 聊天消息显示当前阶段及可折叠步骤。步骤完成后仍须核验回答；完整、局限、拒绝、失败和取消分别呈现。切会话、取消和身份变化后不接受旧进度。
- 关闭聊天流会显式关闭内部进度流，并取消、等待其异步任务结束。收尾检查先在两个真实聊天入口复现关闭未立即传递的问题，再修复并验证。同步模型调用已在工作线程运行时不能强杀，仍受原有期限约束。
- 没有新的 Skill 调度器、数据库、长期记忆、checkpoint、自动重放或嵌套补充循环。附件归属、删除规则和引用身份保持既有合同。

## 初始基线

- `test_knowledge_skill_selected_scope.py` 与 `test_attachment_full_text_primary_runtime.py`：31 个用例通过。
- 涵盖当前选库、固定执行、权限/版本约束、附件全文原生路径；使用现有测试中的合成资料和替代 provider，未调用真实业务库或真实模型。
- 当前固定多库模板：1–3 KB，至多 3 次 Tool 调用，共享 10 秒；全文模板：1 次 Tool 调用、60 秒。Tool 次数不代表 Analysis 内部模型次数。
- 已安装环境：Python 3.12.8，Pydantic 2.11.7，LangGraph 1.0.4，langchain-core 1.0.0，langsmith 0.4.59。复用已安装依赖，无依赖升级。

## 宏观适配首轮

- 新适配测试预期红测：模块尚未存在，收集失败。
- 实现后 `test_langgraph_five_layer_runtime.py`、`test_five_layer_runtime.py`、`test_five_layer_runtime_v3.py`：25 个用例通过。
- 证明相同阶段结果/顺序、转换次数硬限制、授权过期、取消、请求身份与原协议兼容；不把阶段 fake 的结果当作真实模型端到端验证。

## 最终定向验证

后端累计 **152 个当前有效、去重的 pytest 用例通过**，前端 **62 个用例通过**。分批验证；只在改动触及相关边界或发现新问题时重跑。初始基线和首轮宏观测试已包含在下表，不另行相加；被后续参数化替换的旧节点也不重复计数。当前选集见 [机器可读记录](./task6-scoped-pytest-selection.json)。

| 后端测试文件（`apps/api/app/tests/`） | 有效用例数 | 重点 |
| --- | ---: | --- |
| `test_knowledge_skill_selected_scope.py` | 27 | 固定 1–3 KB、授权/版本、失败边界 |
| `test_attachment_full_text_primary_runtime.py` | 4 | 全文原生路径兼容 |
| `test_attachment_targeted_primary_runtime.py` | 4 | 定向检索原生路径兼容 |
| `test_langgraph_five_layer_runtime.py` | 7 | Current/Graph 阶段对照、过期、取消、次数限制 |
| `test_five_layer_runtime.py` | 6 | 原 V2 宏观协议 |
| `test_five_layer_runtime_v3.py` | 12 | 受影响的原 V3 协议；不代表 Graph V3 已切流 |
| `test_plan_executor.py` | 9 | 原调度、依赖与取消 |
| `test_plan_executor_v2.py` | 14 | 原 V2 结果/授权调度 |
| `test_execution_budget_controller.py` | 8 | 原预算约束 |
| `test_fixed_e0_primary_contract.py` | 14 | 固定入口合同兼容 |
| `test_execution_evidence_orchestrator_v1.py` | 3 | 既有 Evidence 编排 |
| `test_execution_task_progress_v2.py` | 6 | 真实执行器/附件进度、请求隔离、单槽合并、终态、异步取消 |
| `test_execution_task_progress_sse.py` | 25 | 显式协商、开关组合、交付终态、错误投影、关闭真实聊天流 |
| `test_execution_planning_config.py` | 6 | 默认关闭、中文说明/镜像、真实容器接线及回滚 |
| `test_route_plan_cutover.py` 的原生入口子集 | 7 | 只选 fixed-E0/附件相关节点，未运行整文件 |

前端定向文件：`ExecutionTaskProgress.test.ts` 2、`chat.execution-progress.test.ts` 3、`sseParser.progress.test.ts` 6、`sseParser.test.ts` 30、`chat.test.ts` 6、`chat.lifecycle.test.ts` 13、`MessageBubble.test.ts` 2。组件测试复用现有 Vue SSR，不安装 jsdom。

验证使用的命令形式：

```powershell
$env:PYTHONPATH = 'E:/TraeWorkStation/enterprise-rag-v2/apps/api'
# 每批只传该批文件或具体节点；下列为最后受影响的 SSE 检查。
python -m pytest apps/api/app/tests/test_execution_task_progress_sse.py -q -o cache_dir=.tmp-task6-cache --basetemp=.tmp-task6-stream-close-fixed
npm --prefix apps/web test -- src/components/ExecutionTaskProgress.test.ts src/stores/chat.execution-progress.test.ts src/utils/sseParser.progress.test.ts src/utils/sseParser.test.ts
npm --prefix apps/web test -- src/stores/chat.test.ts src/stores/chat.lifecycle.test.ts src/components/MessageBubble.test.ts
node apps/web/node_modules/typescript/bin/tsc --noEmit --strict --target ES2022 --moduleResolution Bundler --module ESNext --skipLibCheck packages/shared-types/src/events.ts packages/shared-types/src/chat.ts
node scripts/verify_execution_progress_visual.mjs
```

共享 TypeScript 合同检查、改动 Python 文件的 Ruff、相关差异空白检查通过。未运行全项目类型构建、无路径 pytest、全量 Vitest、全量 evaluation 或全站端到端测试。

## 单页浏览器检查

`scripts/verify_execution_progress_visual.mjs` 使用真实 MessageBubble、Pinia chat store 和进度组件，以合成事件驱动；API/外部请求均拦截。启动临时本地预览后关闭，不重启共享 API，不访问真实业务材料。

已检查步骤折叠、工具完成但答案仍在核验、交付完成、取消后迟到事件、切会话后旧事件及窄屏溢出。桌面和移动宽度均通过，截图已人工查看：

- [桌面截图](./task6-execution-progress.desktop.png)
- [窄屏截图](./task6-execution-progress.mobile.png)

这是合成单页检查，不能代替真实模型提问、真实附件解析或生产会话验收。此次没有真实模型端到端结果，也没有稳定时延/成本样本，不发布 p50/p95 或性能提升比例。

## 配置、重启和回滚

| 开关 | 类型/示例 | 根 `.env` / local YAML | 依赖与回滚 |
| --- | --- | --- | --- |
| `FF_V2_EXECUTION_LANGGRAPH_V1` | false | true / true | 依赖 fixed-E0 chat primary 及原授权链。关闭并重启恢复 Current，Tool 调度不变 |
| `FF_V2_EXECUTION_PROGRESS_SSE_V1` | false | true / true | 依赖上述三个原生聊天入口至少一个。客户端还须协商版本；关闭并重启恢复原事件 |
| `FF_V2_EXECUTION_DYNAMIC_PLANNING_V1` | 未创建 | 未创建 | 仍是计划中的名字，没有可开启的动态实现 |

两个实际开关均同步 `.env`、`.env.example`、local/example YAML，并有紧邻中文说明。YAML 只作镜像。**本次未重启 API；本地配置不代表运行中服务已加载。** 后续启动/重启 API 并更新前端资源、刷新页面后使用。回滚先停新进度，再按需恢复 Current；在途请求按既有生命周期排空或取消，不换运行器重跑。无需数据库迁移，不删除原 Runtime。

最初实施时 LangGraph 1.0.4 只确认存在于系统 Python，依赖声明写入 `apps/api/pyproject.toml`，没有安装到桌面启动器的项目虚拟环境。原记录“项目 venv 也可导入”的判断错误，已更正；实际环境安装与验证见下文。宏观调用禁用 LangSmith tracing，不配置 checkpoint/store。无需重建索引或重新上传附件。

## 文件与待完成边界

主要新增代码为 `infrastructure/orchestration/langgraph_five_layer_runtime.py`、`application/execution_progress.py`、`domain/agent_run/task_progress_v2.py`、`ExecutionTaskProgress.vue` 及对应定向测试。容器和固定入口做可回滚接线；执行器/原生附件仅增加观察通知；SSE 后端、共享合同、前端导出/解析/消息展示同步更新。详见 [进度合同](../api/execution_task_progress_v2.md)、[ADR](../decisions/2026-09-08-controlled-execution-planning-v1.md) 和 [计划执行表](../plans/2026-09-08-task-6-controlled-execution-planning.md)。

动态部分仍需一条固定模板不能完整处理的实际提问，明确授权材料和预期输出，再落实 Goal/Scope、组合 Skill、证据和分析合同。当前目录只有正式知识问答 Skill，多 KB 已有固定覆盖，多附件本身不能证明需要动态组合。尚未新增 PlanDraft、组合覆盖判定、模型 Planner、组合预算或动态补充节点，不宣称任务 6 已全部完成。

本次只修改本任务所需部分，保留任务 1–5 及其他既有未提交工作。未提交、未合并、未生产切流；没有运行全量回归。

## 桌面启动故障修复（2026-09-08 14:05）

- 原日志：`logs/desktop-runtime/20260908T055552Z-18992/`。API 进程已经启动；`get_container()` 在装配新宏观运行器时抛出 `ModuleNotFoundError: langgraph`，因此 `/readyz` 持续返回 503，启动器最终报告 30 秒超时。
- 桌面脚本使用 `apps/api/.venv/Scripts/python.exe`，与初始测试的系统 Python 不同。修复前该 venv 缺少 langgraph、langchain-core 和 langsmith；Pydantic 为 2.13.4。
- 在该 venv 安装 `langgraph==1.0.4`、`langchain-core==1.0.0`、`langsmith==0.4.59` 及解析器选出的依赖；packaging 按 core 的 `<26` 约束从 26.2 调整为 25.0。Pydantic 未变。`pip check` 通过，无依赖冲突。安装明细位于根目录 `.tmp-task6-startup-dependency-install.json`。
- 使用同一 venv 运行 `test_health.py` 5 项、`test_langgraph_five_layer_runtime.py` 7 项、`test_execution_task_progress_v2.py` 6 项和真实容器开关选择 2 项，共 **20 项定向通过**。这些是不同环境下的复验，不与前文 152 项相加；有一条既有 TestClient/httpx 弃用提示，不影响本次结果。
- 安装后原 API 进程的 `/readyz` 恢复 200。启动前端并重新运行桌面脚本的 LauncherMode，复用现有 API，数据库迁移已由用户原启动流程完成，本次使用 SkipMigrations，不再次迁移。
- 最终 `http://127.0.0.1:5100/readyz=200`、`http://127.0.0.1:5173/login=200`，启动事件 `READY/success`。日志：`logs/desktop-runtime/20260908T060323Z-task6-startup-repair/verification.log`。
- 故障修复没有修改业务代码、放宽健康检查、增加超时时长或关闭两个新开关。未做全量回归、真实模型提问或动态 Planner 验收。

今后新增运行依赖后，必须用桌面脚本声明的 venv 完成安装、`pip check`、实际容器初始化及 `/readyz` 检查；系统 Python 中的测试通过不能作为桌面环境就绪的证据。
