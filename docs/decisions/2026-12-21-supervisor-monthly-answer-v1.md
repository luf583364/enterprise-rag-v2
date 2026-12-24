# ADR｜单指标自然月分析的答复要求

2026-12-21 · 负责人批准限定实施，隔离验证。承接 [AnalysisBindingV1](2026-12-18-supervisor-analysis-binding-v1.md) 和 [RoutePlan v6](../api/route_plan_v6.md)。

## 问题与证据

固定单指标语义候选和合成回执，旧链路只能保留查询对象与时间。解析时间时，月份比较可能被区间、年份或请求时钟覆盖。续答只取指标片段时，原句中的月份会丢失。普通汇总目标在 Analysis 中由非空回执判定就绪，Delivery 固定列合计和月表。仅调整提示或改写展示文本不能核对计算及缺月。

## 决定

- 语义层在既有能力内提议计算和呈现。Query Routing 核对可用开关、目标、绑定、原文中的阈值与单位。交接沿用候选、原始加密上下文和 v6 目标，字段缺省时维持原序列化。要求随目标受原计划摘要和独立来源校验保护，不改变取数参数、执行权限或原绑定摘要。
- 相对月按请求时区确定，比较偏移基于已确定的主月。不能把请求年份直接填给孤立月份。只在原目标已绑定年度、已验证的唯一可见建议范围内或用户明确补充年份时解析相应省略。保留原授权、复核和有效期校验。系统没有新增全局报表年度或跨会话记忆。
- Analysis 依赖已有完整自然月和指标单位校验，按证据重算合计与月均、比较精确阈值。缺月时记录缺口，不声称完整结果。Delivery 核对目标、期间、要求和指标，只选择已验证的结果及既有引用。公开 API、SSE、Web 无新字段。
- 仅既有 FF_V2_SUPERVISOR_ANALYSIS_CLARIFICATION_V1 开启的语义分析路径生成新要求。关停时不提示新字段，拒绝携带新要求的首次候选，旧计划按其原合同读。先升级读取者，回退旧进程前排空新增字段的在途计划，禁止剥字段重放。没有新工具、额外模型调用、数据迁移或自动开启开关。
- 模型仍可能漏标或误判操作。保留无新字段的旧行为，不能把替身输入当作真实语义识别成绩。用户未明确要求的筛选、额外指标、计算方式、交付渠道均不扩展。

## 2026-12-24 补充决定 · 聊天内按指定指标汇总单月销售

负责人已批准[业务决策单](../reports/supervisor-baseline/2026-12-24-supervisor-business-decisions.md)中的聊天简报范围。原有标准月报模板固定查询三项并交付文件。用户明确选择聊天和指标时，沿用现有单指标自然月总计，在同一 v6 计划中有序组合。只在拿到每项的核验证据后按行展示。具体边界见[路由合同](../api/route_plan_v6.md#销售月报在聊天中按指标列出)。

- Query Routing 使用现有受控目录、自然月和原文校验生成目标。授权及计划校验重复核实同一原文来源。Execution、Evidence 与 Analysis 仍分别按原有逐目标合同运行。Delivery 以已校验的指标和单位格式化，不解析业务约束。未增加模型调用、运行能力 ID、协议字段或独立开关。
- 继续启用原有分析澄清开关时才允许签发新组合。关闭该开关也会停用其他依赖它的问答。单独回退本次支持时，一并撤回路由、来源核验和交付增量，保留固定三项月报限制。已有快照与历史不重写。

## 参照与核验

[DeepSeek Harness 687f282e](https://github.com/deepseek-ai/deepseek-harness/blob/687f282e8625c6b8d11ff58211a90524be2e4317/packages/core/tools/src/index.ts#L1268) 分离可见定义与执行许可。[项目固定版本审计](../reports/supervisor-baseline/2026-12-17-routing-rule-audit.md#L82) 记录了 [RAGFlow 641b3196 Categorize](https://github.com/infiniflow/ragflow/blob/641b319647a8c9f8f2de2f448b723480d6a061d3/agent/component/categorize.py#L60) 用候选类别说明约束分类。[官方流程说明](https://ragflow.io/docs/v1.1.0/flow_components)区分由模型分类的 Categorize 与按结构化条件执行的 Switch。借鉴的是限定选项和独立核验的分工。业务日历、单位、授权和证据校验以本项目合同为准。没有实跑两个上游产品。

独立合成回归见 [test_lf_answer_contract.py](../../apps/api/app/tests/test_lf_answer_contract.py)。已看过的演练样本不得作为新盲测成绩。
