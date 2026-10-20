# agency-agents 对照 enterprise-rag-v2 能力审查

审查日期：2026-10-20。面向公司内部真实用户稳定使用。范围：定向阅读上游角色定义、集成转换脚本、本地五层调用入口和已有验收计划；本轮不改业务代码、权限、配置或索引，不安装/执行上游脚本。

上游版本：`4e3ac3ca6604c75113f52c695dbddcc7af928b46`，提交时间 2026-10-19 16:47:34 UTC（北京时间 10 月 20 日 00:47）。用公开 GitHub API 固定版本，临时源码保存在 `.tmp/agency-agents-audit-20261020/`。不是对所有角色、示例代码或工具集成的逐文件安全审计。

本地读取起点 HEAD：`d4d1d486`，共享工作区还有正在修改的聊天/语义理解/测试等文件，不能把 HEAD 或本次局部测试等同于完整运行版本。复用既有[综合执行计划](../plans/2026-10-19-enterprise-agent-integrated-execution-plan.md)，本文是审查补充，不创建第二份实施计划，也不执行其他聊天正在推进的任务。

## 1. 核心结论

最值得借鉴的是把专业任务写成明确的输入、约束、工作步骤、交付物和验收条件，并按真实失败定位到具体环节。继续沿既有 Query Routing → Execution → Evidence → Analysis → Delivery 落地即可。

agency-agents 的主要内容是角色提示词、专业检查清单、流程及多工具适配；没有依据把角色描述当成已经实测的精准识意图能力，或可以直接替换本项目的企业 RAG 后端。其 [DSH 转换入口](https://github.com/msitarzewski/agency-agents/blob/4e3ac3ca6604c75113f52c695dbddcc7af928b46/scripts/convert.sh#L186) 把角色正文生成 SKILL.md；Codex 入口把正文放进 developer_instructions。运行循环、工具执行和授权依赖宿主及具体实现。两者的“记住经验”表述也不能证明实现了记忆存储。

你已有语义候选、目标和授权解析、澄清续接、DAG 调度、反馈/恢复/结果绑定开关、证据核验、Analysis 候选与独立验证、版本化报告和审计，不能重新列为“从零缺少”。更需要完成的是这些机制在真实问题中的正确接线、质量验证和用户可理解的交付。

项目已在 `.agents/skills/agency-ui-designer/SKILL.md:8` 记录从上游 UI Designer 适配，说明可以采用“少量定向适配”的方式。开发助手的 Skill 文件存在，不自动等于产品 Agent 已接入；本轮未发现该具体 Skill 的业务运行时调用点。consulting-analysis 的 NOTICE 则来自 deer-flow，不能把已有全部 Skill 都归因于 agency-agents。

## 2. 哪些角色值得学，接到哪里

以下是方法对照和建议，不代表批准新增运行能力。优先级沿原 R0–R6 工作包安排。

| 上游角色及源码 | 值得提取的方法 | 本地已有承接点 | 建议与优先级 |
| --- | --- | --- | --- |
| [Prompt Engineer](https://github.com/msitarzewski/agency-agents/blob/4e3ac3ca6604c75113f52c695dbddcc7af928b46/engineering/engineering-prompt-engineer.md) | 先定义输出与成功标准；正常、边界、失败用例；实际模型/参数复验及版本记录 | `intent_taxonomy.py`、`semantic_task_context.py`、`goal_routing_service.py`、冻结 Query 理解评测 | **高，R0/R1/R6**：重点测来源依赖、否定、数量、字段、主体和上下文续接，区分模型语义错与接线错；不再叠加一个理解 Agent |
| [Support Responder](https://github.com/msitarzewski/agency-agents/blob/4e3ac3ca6604c75113f52c695dbddcc7af928b46/support/support-support-responder.md) | 用用户能采取行动的方式说明问题；清楚的解决步骤、必要追问和闭环 | `route_clarification_service.py`、普通零工具回答、消息状态和 Delivery | **高，R1/R2/R4**：已知条件继续保留，只问影响执行的缺项；失败说明缺什么及能做什么。不能用客服套话或假进度替代真实状态 |
| [Search Relevance Engineer](https://github.com/msitarzewski/agency-agents/blob/4e3ac3ca6604c75113f52c695dbddcc7af928b46/engineering/engineering-search-relevance-engineer.md) | 先判正确文档是否召回，再查排序；编号、名称与改写分别验证；检查零命中及长尾问法 | `retrieval_service.py`、现有词法/向量/重排及文档授权过滤 | **高，R2-A**：精确名称和允许的文档集合必须贯穿检索；改写不能丢主体/编号/时间/否定。无需因此迁移到 Elasticsearch |
| [RAG Pipeline Engineer](https://github.com/msitarzewski/agency-agents/blob/4e3ac3ca6604c75113f52c695dbddcc7af928b46/engineering/engineering-rag-pipeline-engineer.md) | 区分召回、上下文装配与回答质量；分块保结构；用质量和耗时决定是否调整检索参数 | 现有入库、检索、Evidence 充分性、Bounded Delta 和 tests/evaluation | **高到中，R2-A/R5**：沿失败链定位后再改。受管范围与来源元数据必须保留，不照搬其 LangGraph、Embedding、分块数值或新评测平台 |
| [Multi-Agent Systems Architect](https://github.com/msitarzewski/agency-agents/blob/4e3ac3ca6604c75113f52c695dbddcc7af928b46/engineering/engineering-multi-agent-systems-architect.md) | 结构化交接、上下文限额、有限恢复、幂等、逐步可观测；识别多角色协同的额外成本 | `PlanExecutor`、版本化 DTO、ScopeGrant、Execution/Evidence orchestrator、参数/结果绑定 | **中，R2/R4**：复验现有工具链而非另建总管；每个真实组合任务核对上游字段、下游参数、结果引用和失败终态 |
| [Research Synthesist](https://github.com/msitarzewski/agency-agents/blob/4e3ac3ca6604c75113f52c695dbddcc7af928b46/research/research-synthesist.md) | 按问题/主题综合资料；区分一致、冲突、缺失；追溯原始来源，避免重复来源冒充独立证据 | Evidence 来源/版本/冲突、`knowledge_semantic_analysis.py` 的候选及验证、文档分组交付 | **高，R2-A**：验收多文档归纳/比较覆盖和引用对应；新增可读组织规则不能改变事实或引入另一引用映射 |
| [Analytics Reporter](https://github.com/msitarzewski/agency-agents/blob/4e3ac3ca6604c75113f52c695dbddcc7af928b46/support/support-analytics-reporter.md) 与 [Executive Summary Generator](https://github.com/msitarzewski/agency-agents/blob/4e3ac3ca6604c75113f52c695dbddcc7af928b46/support/support-executive-summary-generator.md) | 先检查数据质量、范围和假设；按管理者问题展示结论、依据、限制及适当下一步 | 受管分析、VerifiedSnapshot、`report_snapshot_v4_projection.py`、Delivery 和 V4 报告 | **高，R2-D**：当前重点是普通分析/报表同期间同口径与真实对账。描述统计不能包装因果；没有预测合同与数据时不启用预测 |
| [Data Visualization Engineer](https://github.com/msitarzewski/agency-agents/blob/4e3ac3ca6604c75113f52c695dbddcc7af928b46/engineering/engineering-data-visualization-engineer.md) | 按问题选图，坐标/单位真实、无夸张比例，图表有可读表格替代 | 既有 ECharts、冻结 ChartSpec、HTML/PDF/XLSX/CSV 导出 | **中，R2-D/R6**：核对图表、表格、摘要同值及未知单位；复用现有前后端图表组件，不另加可视化栈 |
| [Reality Checker](https://github.com/msitarzewski/agency-agents/blob/4e3ac3ca6604c75113f52c695dbddcc7af928b46/testing/testing-reality-checker.md)、[Evidence Collector](https://github.com/msitarzewski/agency-agents/blob/4e3ac3ca6604c75113f52c695dbddcc7af928b46/testing/testing-evidence-collector.md)、[Test Results Analyzer](https://github.com/msitarzewski/agency-agents/blob/4e3ac3ca6604c75113f52c695dbddcc7af928b46/testing/testing-test-results-analyzer.md) | 完整用户旅程、复现证据、失败分组、实现与声明交叉检查 | 原 Bad Case 人审、trace、pytest/Vitest/evaluation 和 PC 浏览器检查 | **最高，R0/R6**：在同一运行版本完成高频任务验收；不把模拟候选、截图或测试数量等同于模型正确率，不引入第二个质量平台 |
| [UI Finish-Gate Reviewer](https://github.com/msitarzewski/agency-agents/blob/4e3ac3ca6604c75113f52c695dbddcc7af928b46/design/design-ui-finish-gate-reviewer.md) 与 [Persona Walkthrough](https://github.com/msitarzewski/agency-agents/blob/4e3ac3ca6604c75113f52c695dbddcc7af928b46/design/design-persona-walkthrough.md) | 按真实岗位任务审查完成流程，检查空/错/等待/部分数据状态，消除无意义的卡片与装饰 | 已适配 agency-ui-designer、现有 tokens/共享组件、气泡与报表 | **中，R4/R6**：只做 PC；管理者看趋势、销售查单、员工查制度分别走查。Persona 是定性假设，不冒充真实用户统计 |
| [Privacy Engineer](https://github.com/msitarzewski/agency-agents/blob/4e3ac3ca6604c75113f52c695dbddcc7af928b46/engineering/engineering-privacy-engineer.md) | 最小数据暴露、用途/生命周期与缓存/日志/外发边界的代码检查 | 原身份、ScopeGrant、模型外发授权、历史结果当前权限复核 | **持续项，R2/R3/R4**：检验换模型、换身份、撤权、重试与恢复。已有控制面必须复用，不能改成“让角色自己判断能不能看” |

## 3. 当前已核实的事实与具体缺口

### 3.1 普通回答、企业资料依赖和业务分析已有区分；还要证明真实模型遵守

`intent_taxonomy.py:34` 的共享规则明确：公开知识、文字改写、数量/表格形式不自动要求企业资料；内部合同/制度必须走证据，混合请求保留不同目标。`semantic_task_context.py:146` 发布受限语义目录与 schema，适配时还校验目标注册与原文 span。路由不是仅靠一句“猜用户意图”。

本次复验普通请求 8 类、私有资料请求 5 类，共 13 个脚本候选接线案例通过。它们证明既有语义候选到目标/入口的接线，不证明真实模型准确率。应继续原 R1/R6 的真实模型和历史回忆验收，不把这些近期修复重新列为“尚未开发”。

建议金样覆盖：新普通问题不继承旧企业主题；“20 条”不丢数量；指定内部文档归纳不误认成业务比较；多目标追问只修改目标条件；明确不要报表不被历史改写覆盖。使用既有冻结集合及人审流程，不改旧标签换分数，不需要部署流量对照组。

### 3.2 精确文档集合的检索路径仍有明确限制

`retrieval_service.py:937` 的 `_with_authorized_document_filter` 在同一绑定中只有一个文档时转换成 file_id；`len(documents) != 1` 会拒绝，代码见约 956 行。用两个均在 grant 内的合成文档 ID 调用该纯 helper，本轮复现 `KNOWLEDGE_BASE_DOCUMENT_SCOPE_CARDINALITY_UNSUPPORTED`。

这是某个精确集合过滤入口的能力限制；不是所有多文档比较均失效，也不是应当删除的授权检查。优化时先确认真实请求是否命中此路径；如果命中，让连接器在召回前精确实施授权集合，不能改成全库召回再让模型挑选，也不能删 guard 假装支持。

与 Search Relevance/RAG 角色相比，值得补的是这类可执行范围的完整性和分阶段诊断，不是继续增加检索技术名词。

### 3.3 新滚动期间目前仍主要接在报告增量，普通 inline 不应被算成已泛化

`report_request_resolver.py:145` 及已批准销售交互 ADR，将 V2 期间挂到标准销售报告请求。普通 inline 的所有滚动期间泛化尚未因此完成。主期覆盖、币种、客户/产品字段与分摊也须遵守原批准绑定。

应在原 R2-D 中用同一来源/期间/指标验证“对话看数据 → 转成报告 → 打开/导出”是否一致。没有币种或产品金额依据时明确缺失，不照抄 Analytics Reporter 的收入、利润、预测 SQL 示例。

### 3.4 工具执行已有骨架，应验收真实组合任务的参数和结果流

`plan_executor.py:163` 是已有 DAG 调度器，约 173–175 行有 feedback/adaptive recovery/result binding 边界；`execution_evidence_orchestrator.py:102` 保留证据判断与有界补查。`route_clarification_service.py:1182` 起有 pending/recovery/token 续接。

新增角色不应持有独立记忆、越过授权直接查数据、互相自由派生新工具。优化点是每条已登记能力的输入字段、返回类型、上游结果引用、预算耗尽、部分失败、取消及当前权限复核是否接通；没有合同的业务字段不猜绑定。

### 3.5 早期 Stop 的任务登记顺序值得专项复现，暂不写成已验证故障

`chat_service.py:2459` 先向客户端发 `report_task=true`，随后才运行 `_primary_progress_events(run_primary)`；`governed_standard_report_coordinator.py:264` 在 generate 开头登记真实任务。源码顺序存在 UI 已收到报告信号、任务尚未登记的窗口；此时前端取消请求可能早于登记并得到 404。

本轮没有浏览器复现该竞态，不声称发生率或已确认用户故障。原 R4/R6 应覆盖“收到路由事件立即 Stop”、正常 Stop、断线继续、刷新恢复、服务重启，并核对同一个 request_id 的终态和副作用，而不仅检查按钮是否变灰。

### 3.6 用户反馈尚不是自动闭环，且这是当前明确设计

`AnswerFooter.vue:48` 保存页面内 like/dislike；约 73 行明确“不提交到后台”。后端 `api/observability.py` 已有 capability-gated Bad Case/标签审核。不能声称当前点赞已经训练模型或自动改善答案。

先使用现有管理员 Bad Case 与 trace 做真实失败分组即可；如果后续确认员工可提交“主体错/时间错/没答全”等原因，再把反馈接到已有待审核入口。用户点踩不能自动变成训练真值，也不能由模型自行批准标签。

## 4. 不适合原样采用的内容

- **整套 Agents Orchestrator 开发总管**：它的正文面向 PM→开发→QA 工程交付，不等于产品内的业务 Router。现有 PlanExecutor/五层主链不需要第二个总管。
- **Data Consolidation 的始终最新**：其角色定义要求最新 metric_date，与指定历史期间和不可变报告冲突。地域、销售代表、配额、漏斗等不是本项目已确认的默认指标。
- **Sales Data Extraction 的模糊字段匹配和默认值**：只能作为映射候选；不能凭字段名把销售额当收入、成本当采购价，也不能静默跳过未匹配行后称完整。
- **Executive Summary 的固定英文词数、强制风险概率/责任人/期限**：只吸收结论优先、证据和限制。没有相应批准事实就不输出；普通聊天不套五段咨询模板。
- **Analytics Reporter 对所有结论一律显著性检验**：确定性的全量订单合计不需要伪造置信区间；统计推断需要相应样本与方法合同。
- **Prompt Engineer 的 thinking 标签、角色间私有记忆**：不把隐藏思考过程放进产品回答，不引入第二套会话历史。保留必要的结构化决定原因与可审计输入输出。
- **Reality Checker 的固定 Laravel 命令、移动端/暗色主题门禁和主观评分**：提取可观察旅程与证据，按本项目 FastAPI/Vue、PC 范围执行；不能把截图视为数值/权限证明。
- **Persona 的营销转化与稀缺感套路**：管理者和销售人员要完成工作，不需要营销 CTA 或拟人的性格表演。
- **批量安装、框架/搜索引擎迁移、自动外发或增加大量岗位角色**：当前没有必要性证据。角色中的目标百分比、耗时或“生产经验”描述不是实测保证。

## 5. 建议继续原计划的顺序

1. **先完成 R0/R1/R6 当前门禁与真实高频闭环**：同一运行版本、实际发布模型、已有授权来源，对照正确主体/期间/字段/数量/终态；不以源码或测试总量宣布上线。
2. **R2-A：修有真实命中的理解/检索边界**：多文档精确集合、名称/编号/主体保留、召回与排序分开定位；先保留失败证据，再改共享入口。
3. **R2-D：补齐同结果的分析与交付体验**：普通分析、报告与导出同口径；按问题组织结论和引用，缺数据和不支持原因有下一步。
4. **R4：恢复/取消和 PC 任务旅程**：验证真实任务状态、早期 Stop、身份变化与撤权；UI 复用气泡、tokens、共享组件和适配过的设计 Skill。
5. **R5 仅在失败和净收益依据充分时投入**：检索参数、模型/提示词、性能优化不靠盲调；不增加新平台或对照流量要求。

若某项要同时改两个层合同，仍需具体 ADR 和负责人审查；本审查不授予字段语义、外发、权限扩大、提交发布等额外授权。既有批准范围内的工作继续沿原计划，不重复申请同一授权。

## 6. 本次验证与边界

- 定向 pytest **16 passed**：普通零工具路由 8、内部资料依赖 5、文档过滤不可实施时拒绝 1、主体澄清保留原目标并一次消费 token 1、金额/部分期间限制保留 1。独立临时目录，不访问真实模型或业务库。
- 纯函数检查复现双文档集合的具体拒绝码；只用了合成 ID。第一次探针因异常类导入路径写错未执行到 helper，修正导入后复现成功，不能把第一次导入失败当作产品缺陷。
- 本轮没有新做业务登录、当前模型准确率评测、真实数据对账、UI 截图、压力测试或全量 pytest；不引用昨日数量冒充今日结果。未重启 API、未改业务代码、未安装/执行上游项目。
- 上游仅作为方法与源码证据，不作为实际 SaaS 性能或本系统专业度的排名依据。MIT 许可证允许在保留其要求的版权/许可信息后适配；本轮只做审查，无新增角色安装。

解决的实际问题：把“很多 Agent 里该学什么”收敛为现有五层中可复用的方法、已具备能力和具体缺口。负责人技术理解尚未独立确认。仍需依赖工程核验的点是“角色提示词已安装”和“业务能力真实可用”的区别；下一步用一条真实请求的原输入、结构化 Goal、实际工具、核验证据和最终交付引用逐段对齐。
