# DSH 参考能力与现有工程审查

审查日期：2026-10-20，Asia/Shanghai。源码与日志观察窗口约 10:50–11:05；工作区 HEAD 为 `d4d1d486361fc8cd0e5d5df3d7e2ad0502dcaa64`，包含其他窗口尚未提交的修改。本文是时点审查，不覆盖后续运行变化。

范围：上轮 54 项“复用/打磨”与 17 项“候选增量”，共 71 项。其余 49 项保持原清单的后置、不迁入或未证实状态。本次不修改产品代码、配置、权限、数据库或运行服务，不提交、不部署。

执行任务统一归入 [现有 R0–R6 计划第 16 节](../plans/2026-10-19-enterprise-agent-integrated-execution-plan.md#16-dsh-参考能力工程化补充计划2026-10-20)，不建立第二份持续进度账本。第 15 节仍记录实际执行证据；第 16 节是本次建议的任务表，新增合同或业务范围不因写入计划自动获批。

## 1. 审查结论

现有系统已经有五层合同、工具注册、DAG 调度、预算、一次有界补查、会话持久化、证据/引用和交付投影。主要问题是**入口之间的语义衔接、已存在能力的真实运行证明，以及少数产品闭环缺口**。不建议复制 DSH 运行时、替换技术栈或再造同名模块。

17 项候选应重新分类为：

- **7 项已有基础，局部补齐/复验**：D004、D014、D038、D043、D101、D117、D118。只有 D014 的“发现机制”在本次已查到较完整链路；其余仍可能需要明确的小增量，不能统称已经完成。
- **4 项近期补齐候选**：D049、D094、D095、D120。截断/回查及诊断导出都有部分基础；用户反馈和版本差异提示需要明确交付边界。
- **6 项需求触发后做**：D045、D046、D081、D103、D104、D105。保留清晰启动条件，首版稳定性不依赖它们。

“54 项复用”也不是 54 项已验收：D040 不代表崩溃续跑，D051 不代表已有 fork，D055 不代表目录导入，D064 不代表任意本地应用打开，D086 不代表应导入第二套工作流。

### 优先发现

| 优先级 | 发现与证据 | 实际影响 | 最小处理 |
| --- | --- | --- | --- |
| P0 | 最新计划保留 request `24674ecd-38b5-419b-8c76-daad737209cb`：普通概括追问出现 `MULTI_GOAL_NO_EXECUTABLE_GOALS`，只有 `conversation.social_reply` 却收到 analysis_only 缺证据提示。根因仍待确认。[E1] | 三条成功合成例不足以证明同类多轮问题全部解决 | 在当前 R1 跟踪首次错误转换；保留原问题、当前动作、授权范围。不能放宽直接回答守卫兜底 |
| P0 | 旧管理导出 `build_export` 直接序列化记录；`TraceExportProjector.enabled/project` 仍抛 `NotImplementedError`。分类表存在不等于已接线。[E7] | 不能把现有导出直接包装为普通用户“安全诊断包” | 先区分管理导出与外发诊断的合同，明确最小字段与权限，再复用既有分类原则；不启动整个遥测平台 |
| P0 | 已完成对话刷新有真实记录；在途恢复尚未通过，当前 LangGraph adapter 明确 `checkpointer=False`，执行请求重放缓存是进程内字典。[E1/E5] | 页面刷新、断线、进程崩溃是三种不同保证 | 分别验收，先查原请求状态；不能自动重发或声称任意步骤持续恢复 |
| P1 | 模型远程发现已有 service/probe/API/UI 与失败保留目录测试。[E3] | 上轮“候选增量”容易造成重复开发 | 改为已有功能复验，补真实供应商验证与状态解释 |
| P1 | 点赞/点踩明确仅本页有效；自动 BadCase 候选主要覆盖拒绝、无命中、冲突、慢请求。[E8] | 流畅但错误的答案可能无法进入改进闭环 | 新反馈只关联本人真实消息/请求，进入待审；不直接晋升 train，不给员工管理员权限 |
| P1 | OperationSnapshot 已聚合五层记录，但只读最近窗口；公开 readyz 只证明容器构造，不测试外部工具。[E6] | “接口健康”不能解释特定用户为何调用失败 | 合并 D004/D101 做现有诊断面的增量，保留“未记录/过期/未就绪”区别 |
| P1 | 完整/部分附件证据及截断表预览已有约束；尚未确认通用完整工具结果回查链。[E4] | 不能把 Top-K、预览和截断结果当全量 | 先复验既有 Artifact 下载与覆盖语义，按真实缺口扩展回查，不另建无权限文件读取 |
| P1 | 数量追问真实例耗时约 29.6 秒，只证明该例能答对。[E1] | 内部员工体验仍可能不达标 | 先拆实际调用与排队耗时，再减少重复工作；不凭一次耗时宣称生产 P95 |

P0 表示当前稳定交付/新功能接入前应先处理，不表示已确认线上安全事件。导出观察没有证明匿名访问或外部泄漏；对应旧入口使用管理员会话或部署密钥兼容认证。

## 2. 17 项逐项复核

| 编号 | 当前工程证据 | 修订结论与需要完成的内容 | 归入计划 |
| --- | --- | --- | --- |
| D004 | health/readyz、RuntimeSnapshot、OperationSnapshot 已有。[E6] | 复用；诊断关联实际进程/请求版本、profile、用途和能力就绪。公开健康接口不暴露配置，不按次调用收费模型 | R0-D1 |
| D014 | `refresh()` 调用 `probe.discover()`；目录缓存绑定 connection/revision；unsupported/failed/stale 明确，未保存发现不发布。[E3] | 已实现，复验手填、刷新失败、权限撤销与目录过期；不要重建发现模块 | R3-M1 |
| D038 | 查询预览做电话/路径清理；Analysis 有 masked 字段；分类表存在。[E7] | 有局部保护，未证实聊天任意凭据自动掩码；先测日志/复制/导出边界，UI 遮挡不得替代服务端最小化。通用 DLP 不纳入本批 | R6-D1 |
| D043 | 语义提示声明用户/历史是数据，QueryEnvelope 由可信服务端构造；确定性校验独立。[E2] | 复用，补当前要求优先、历史不授权、附件/网页指令注入的端到端用例。不要增加可覆盖企业控制的项目指令系统 | R1-Q1、R2-E1 |
| D045 | 当前有本人会话读取；历史 Analysis 精确引用仅用于受管 report，不等于任意跨会话引用。[E2/E5] | 后置到确有跨任务引用需求。先展示用户选择，再由 Query 唯一读取；固定版本、当前授权、删除/撤权都必须定义 | R1-CX |
| D046 | sessions API 列表仅 session_type；本次检查的 SessionRail 没有正文搜索入口。[E5] | 尚未发现产品级全文搜索。先确认标题查找是否足够；有检索需求才新增，所有权过滤先于匹配，不能搜索后再隐藏 | R1-CX |
| D049 | 附件完整/partial/source_truncated、表预览 Artifact 约束和 resolver 已有。[E4] | 近期补齐覆盖一致性；只有现有下载/读取不能满足真实任务时才扩展同版本、同 Grant 的有界回查 | R2-E1 |
| D081 | 已有 typed plan、真实 progress 与受管 Effect approval 合同。[E4/E9] | 后置新增确认。长耗时只读任务可先展示真实步骤，不强制点击批准；付费/写操作需已有或新增批准的策略 | R2-PLAN |
| D094 | 管理导出存在；安全 trace 投影仍为 stub；OperationSnapshot 是 payload-free 投影。[E6/E7] | 近期补齐，但必须先收敛导出字段/用途合同。优先管理员按 request 导出最小诊断，不开放完整会话或 Restricted Replay 下载 | R6-D1 |
| D095 | AnswerFooter 本页状态；已有 BadCase pending、捕获/审核能力。[E8] | 近期产品增量：服务端确认消息归属、去重与撤销，反馈理由最小采集，审核后才可能进入训练 | R6-F1 |
| D101 | 已有管理端请求快照、查询日志、审计与 span。[E6] | 与 D004 合成同一项；补首错/未记录解释，禁止另建调试器平台或向员工暴露开发调试接口 | R0-D1 |
| D103 | 本仓库 MCP 是向 Codex 暴露现有 HTTP API 的服务端；扫描应用/基础设施未发现业务 Agent 通用 MCP 客户端宿主。[E10] | 后置到一个明确外部业务系统；优先受管直接 API，只有 MCP 提供实际收益才建 Execution adapter | R2-MCP |
| D104 | 当前 MCP 文档说明工具/API 输出，不构成通用资源读取客户端。[E10] | 与 D103 一起按真实资源需求做；URI 模板/分页不可扩授权，保留来源/版本 | R2-MCP |
| D105 | 既有 ToolResult/Evidence 可作目标合同；无已确认外部 MCP 客户端转换链。[E4/E10] | 接 MCP 时的必需子项，不能单独标完成：schema、isError、非文本结果、来源和取消映射 | R2-MCP |
| D117 | Composer 已有内网/云端/联网搜索标签、说明和接收方；回答模型有独立选择。[E9] | 复用现有入口，仅修文案/状态不一致；会话选模型仍限 answer，用途不可被 UI 暗改 | R3-M1、R4-U1 |
| D118 | DialogueView 已挂载证据抽屉、ChatEvidencePanel、附件预览。[E9] | 复用，在 PC 上联动会话、引用、原文/报告；关键证据默认、完整字段可展开。无需通用可拖拽 Dock 框架 | R4-U1 |
| D120 | SSE parser 校验版本；会话 revision/幂等冲突已有；未发现统一页面/API/任务版本差异的用户提示。[E5/E9] | 近期补齐诊断与恢复提示，先按原请求查终态；不能通过兼容提示忽略 DTO 错误或自动重发 | R4-C1 |

## 3. 54 项打磨范围完整映射

以下每个编号只归一个主组；组内是现有链路验收范围，不意味着每个细项都已实现。具体缺陷修复仍需复现及调用方证据。

| 主组 | 原清单编号 | 本地复用点 | 打磨重点 / 执行归属 |
| --- | --- | --- | --- |
| 模块装配与能力目录 | D001、D086、D099 | container、注册表、现有 Skill/DAG 合同 | 核对实际可用目录、禁用回退与用途，不加第二循环；R0-D1/R2-X1 |
| 意图、历史与澄清 | D039、D044、D048、D079、D111 | QueryEnvelope、semantic_task_context、working_memory、pending | 当前动作与原目标分开、只补缺项、话题切换、上下文预算、日期单源；R1-Q1 |
| 工具与恢复 | D022、D023、D024、D025、D026、D027、D029、D030 | PlanExecutor、ToolResult、DeltaReplanner | 可见/授权/就绪区别、参数忠实、依赖绑定、取消、无进展和累计预算；R2-X1 |
| 会话与任务连续性 | D002、D040、D041、D042、D051、D075、D080 | sessions、continuation、queue、草稿、execution_progress | 消息不串会话、排队不等于插话、过期追问不续用、刷新不重发；R4-C1 |
| 模型配置与预算 | D011、D012、D013、D015、D016、D017、D019、D020、D021 | ModelAccess、purpose/runtime、AnswerModelPicker | 可发现/可连接/可用/获准各自证明，answer-only 与 Embedding 隔离；R3-M1/R5-P1 |
| 附件、预览与产物 | D052、D053、D054、D055、D056、D057、D058、D063、D064、D066 | attachment、解析/证据、报告/导出 | 所有权、原件版本、OCR/表格定位、覆盖、删除撤权、真实文件可用；R2-E1/R4-U1 |
| 外部搜索 | D067、D068 | 已有 web_search Execution tool | 外部正文不可信、来源可核对、provider 失败与禁止外发不混淆；R2-X1/R3-M1 |
| 状态与 PC 交互 | D082、D092、D093、D096 | SSE、progress、快照、现有 UI | 真状态、未记录不冒充成功、可访问键盘、完整字段不丢；R0-D1/R4-U1 |
| 权限与版本 | D008、D035、D036、D112、D119 | 认证、Grant、网络策略、版本/CAS | 撤权立即生效、缓存/重试/代理不扩权、并发发布不漂移；R3-M1/R6-Q1 |
| 定时任务 | D090 | report_schedule_coordinator 与现有 schedule store | 时区、重复触发、失败重试、接收人当前权限；R4-C1/R6-Q1 |

## 4. 计划之外仍应明确的优化

1. **把意图与能力故障分开。** 用户说清了需求但工具未配置，应返回能力缺口；不要反复追问日期或让用户改写。Query 不替工具猜结果，Execution 不重解释原需求。
2. **保留任务语义的连续性。** “只说数量”“换成上个月”“再加采购单价”“取消，改问制度”需分别表示表达变化、条件变化、字段变化、目标替换；比较实际输入输出，不写固定措辞分支。
3. **交付诚实的覆盖与部分结果。** 现有销售 BI 为 partial，原因 `POLICY_FILTER_COUNTS_UNAVAILABLE`；用户表格/API 一致不等于财务对账、全量保证或限制已解除。
4. **恢复先确定语义。** 对本来允许后台继续的报告恢复结果；对普通请求按既有取消合同收口。确需崩溃后续跑时，先定义唯一状态存储、租约/幂等、版本与撤权，再判断是否扩展现有 LangGraph adapter。
5. **观测到首次错误位置。** terminal_stage 说明结束在哪，不自动说明根因在哪。复用既有 trace、受限 replay 与 BadCase；不能为追踪方便默认记录或外发正文。
6. **性能与容量是内部稳定性的组成部分。** 分别记录路由、工具等待、分析、交付及排队；按实际员工规模验多会话、慢模型、取消资源释放与队列公平性。现有信号量不等于容量已证明。
7. **门禁包含 skip/stub 和环境。** 未完成全量日志、未支持格式、待配置内网模型与真实恢复演练必须留在未完成列。方案不要求部署线上 A/B 或建立对照组；修前失败/修后回归是证明修复所需证据。

## 5. 证据索引与本次验证

路径均相对于仓库根。源码存在、测试存在、测试通过、进程已加载和真实业务验收是五种不同证据。

| 证据 | 已读取的主要位置 |
| --- | --- |
| E1 运行进度 | `docs/plans/2026-10-19-enterprise-agent-integrated-execution-plan.md` 第 15 节；`logs/integrated-agent-20261020/r1-live-after-reload.json`、`r4-live-transcript-refresh.json`、`r4-live-stream-route-trace.json`、`final-backend-3.log` |
| E2 Query | `apps/api/app/domain/query_routing/semantic_task_context.py`、`apps/api/app/domain/query_routing/query_envelope.py`、`apps/api/app/domain/context/working_memory.py`；`apps/api/app/application/query_envelope_service.py` |
| E3 模型 | `apps/api/app/application/model_access_service.py` 的 catalog/refresh；`apps/api/app/api/model_access.py`；`apps/web/src/modules/console/components/ModelConnectionDrawer.vue`；`apps/api/app/tests/test_model_access_api.py` 的目录失败与临时发现用例；`apps/api/app/tests/test_model_access_probe.py` |
| E4 执行/证据 | `apps/api/app/application/plan_executor.py`、`apps/api/app/application/execution_evidence_orchestrator.py`、`apps/api/app/domain/agent_run/delta_replanner.py`、`apps/api/app/domain/agent_run/execution_result.py`、`apps/api/app/domain/evidence/candidates.py`、`apps/api/app/domain/agent_run/answer_view_model.py`、`apps/api/app/application/artifact_resolver.py` |
| E5 连续性 | `apps/api/app/api/sessions.py`、`apps/web/src/stores/sessions.ts`、`apps/web/src/stores/chat.ts`、`apps/web/src/components/SessionRail.vue`、`apps/api/app/application/current_orchestration_runtime.py`、`apps/api/app/application/execution_progress.py`、`apps/api/app/infrastructure/orchestration/langgraph_five_layer_runtime.py` |
| E6 诊断 | `apps/api/app/api/health.py`、`apps/api/app/api/operations.py`、`apps/api/app/application/operation_snapshot_service.py`、`docs/api/operation_snapshot_v1.md` |
| E7 导出/清理 | `apps/api/app/api/console.py` 的 exports；`apps/api/app/api/auth.py` 的 require_api_key；`apps/api/app/application/governance_service.py` 的 build_export；`apps/api/app/application/trace_export.py`；`apps/api/app/domain/governance/classification.py`；`apps/api/app/domain/observability/models.py` |
| E8 反馈 | `apps/web/src/components/AnswerFooter.vue` 的 mark；`apps/api/app/api/observability.py` 的 _candidate_reason 与捕获/审核入口 |
| E9 UI/合同 | `apps/web/src/views/DialogueView.vue`、`apps/web/src/components/chat-home/ChatEvidencePanel.vue`、`apps/web/src/components/dialogue/DialogueComposer.vue`、`apps/web/src/components/dialogue/AnswerModelPicker.vue`、`apps/web/src/utils/sseParser.ts`、`apps/api/app/domain/agent_run/governed_effect.py` |
| E10 MCP | `docs/api/mcp_readonly_v1.md`、`apps/api/app/mcp_readonly.py`；应用/基础设施目录 MCP 客户端搜索未发现相应主链 |

对 E7 做了一次不连接 API/数据库/模型的纯函数合成断言：构造 QueryLogRecord，query/answer 均为 `SYNTHETIC_NOT_A_SECRET_AUDIT_MARKER`，调用现有 `build_export`，两字段均被保留；直接调用 `TraceExportProjector.project()` 得到 `NotImplementedError`。未读取凭据/真实记录、未请求诊断导出端点。它证明当前实现差异，不是渗透测试或泄漏事件证据。

本次只复核现有测试源码和他窗运行记录，没有重复执行产品测试。观察时 final-backend-3 到约 38%，没有最终结果；不能宣称 R6 通过。后续完成状态以第 15 节与完整退出码/XML 为准。

上游仍固定 `687f282e8625c6b8d11ff58211a90524be2e4317`。本次重新核对了 [DSH 架构](https://github.com/deepseek-ai/deepseek-harness/blob/687f282e8625c6b8d11ff58211a90524be2e4317/docs/architecture.md) 与 [工具合同](https://github.com/deepseek-ai/deepseek-harness/blob/687f282e8625c6b8d11ff58211a90524be2e4317/packages/core/tools/README.md)：借鉴作用域、规范工具结果和事件分工；71 项原始来源继续见 [120 项参考清单](2026-10-20-dsh-reference-adoption-checklist.md)。未声称逐条重审上游全部实现或最新版本。

本次解决的是重复建设与验收遗漏的计划风险。负责人已明确内部稳定使用、PC、复用五层；对“代码存在与实际运行”的独立判断尚未共同核验。下一步用一条失败 trace 复核首次偏离，再由对应工作包完成修复与真实验收。
