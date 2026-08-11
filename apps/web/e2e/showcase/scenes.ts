export type ShowcaseTrack = "main" | "appendix";

export interface ShowcaseScene {
  readonly order: number;
  readonly track: ShowcaseTrack;
  readonly title: string;
  readonly explanation: string;
  readonly narration: string;
  readonly route: string;
  readonly expectedText: readonly string[];
  readonly minDwellMs: number;
}

/**
 * FDE 演示的唯一场景清单。
 *
 * main 的最短停留时间合计 11 分钟；appendix 只在追问或补录时使用。
 * 页面自动化只消费这里的路由、锚点和讲解，不在测试里复制第二份清单。
 */
export const SHOWCASE_SCENES = [
  {
    order: 10,
    track: "main",
    title: "登录与演示边界",
    explanation: "用预先准备的演示身份进入系统，录屏隐藏凭据输入过程。",
    narration:
      "先从登录边界开始。系统把业务工作台与管理控制台统一放在受认证入口之后，后续每一步都沿用同一身份与权限上下文。",
    route: "/login",
    expectedText: ["登录"],
    minDwellMs: 30_000,
  },
  {
    order: 20,
    track: "main",
    title: "首页任务入口",
    explanation: "展示用户以业务目标进入系统，而不是先记忆底层知识库位置。",
    narration:
      "首页承担任务入口和能力导航。普通用户可以直接描述目标，再由系统在授权边界内选择知识、数据与治理能力。",
    route: "/",
    expectedText: ["首页"],
    minDwellMs: 40_000,
  },
  {
    order: 30,
    track: "main",
    title: "智能对话主链",
    explanation: "演示一次可追溯问答，并说明路由、执行、证据、分析与交付五层快照。",
    narration:
      "这是主业务场景。用户提出经营或知识问题后，系统先判断资源范围，再执行检索或数据查询，治理证据，完成分析并交付带来源的答案。",
    route: "/dialogue",
    expectedText: ["智能对话"],
    minDwellMs: 150_000,
  },
  {
    order: 40,
    track: "main",
    title: "知识资源浏览",
    explanation: "只读查看有权限访问的知识资源；不在录制时上传、删除或重建索引。",
    narration:
      "知识库仍然存在，但它主要承担权限、生命周期和索引版本治理。用户可以查看资源，日常提问不必先选择底层库。",
    route: "/knowledge",
    expectedText: ["知识库"],
    minDwellMs: 40_000,
  },
  {
    order: 50,
    track: "main",
    title: "运行总览",
    explanation: "用总览指标建立系统健康、质量与治理状态的全局视角。",
    narration:
      "管理端先给出运行总览，帮助实施人员判断当前环境、请求量和质量信号，再进入单条请求诊断。",
    route: "/admin/overview",
    expectedText: ["运行总览"],
    minDwellMs: 35_000,
  },
  {
    order: 60,
    track: "main",
    title: "请求诊断与五层快照",
    explanation: "选择刚才的请求，核对每层状态、耗时、证据数量、版本来源和降级原因。",
    narration:
      "Trace 页面把一次回答拆成可诊断的运行快照。面试展示重点不是日志数量，而是能否从请求定位到具体层、具体证据和明确回退原因。",
    route: "/admin/traces",
    expectedText: ["线上 Trace 诊断", "请求诊断"],
    minDwellMs: 75_000,
  },
  {
    order: 70,
    track: "main",
    title: "执行链路对比",
    explanation: "在同一授权和数据边界下核对执行结果，不把旁路结果冒充正式答案。",
    narration:
      "执行链路对比用于判断新旧执行是否一致。它保留版本与数据来源信息，只有达到门禁的能力才进入主链。",
    route: "/admin/traces",
    expectedText: ["执行链路对比"],
    minDwellMs: 45_000,
  },
  {
    order: 80,
    track: "main",
    title: "答案质量复核",
    explanation: "复核事实、引用和交付质量；证据不足时展示限制，而不是补写无来源结论。",
    narration:
      "最后一层关注答案是否值得交付。系统把事实、引用和限制放在同一个复核视图里，便于人工判断并形成质量闭环。",
    route: "/admin/traces",
    expectedText: ["答案质量复核"],
    minDwellMs: 45_000,
  },
  {
    order: 90,
    track: "main",
    title: "问题闭环",
    explanation: "查看已记录问题从发现、归因到验证的闭环；录制期间不修改审核状态。",
    narration:
      "单次排错会沉淀为可跟踪的问题。这里连接线上坏案例、归因、修复验证和回归门禁，让质量改进不是一次性操作。",
    route: "/admin/bad-cases",
    expectedText: ["问题闭环"],
    minDwellMs: 45_000,
  },
  {
    order: 100,
    track: "main",
    title: "知识库运行状态",
    explanation: "检查知识库、文档与索引版本的运行状态，仅展示现有数据。",
    narration:
      "知识库管理关注的是可运营性：谁负责、当前版本是什么、数据是否就绪，以及出现问题时如何定位和回滚。",
    route: "/admin/knowledge-bases",
    expectedText: ["知识库运行状态"],
    minDwellMs: 35_000,
  },
  {
    order: 110,
    track: "main",
    title: "Query Catalog 治理目录",
    explanation: "展示查询能力、业务口径和授权边界如何被登记与复用。",
    narration:
      "Query Catalog 把自然语言请求连接到受治理的数据能力。它强调稳定能力标识、业务口径和访问范围，而不是让模型自由拼接数据库操作。",
    route: "/admin/query-catalog",
    expectedText: ["Query Catalog"],
    minDwellMs: 35_000,
  },
  {
    order: 120,
    track: "main",
    title: "权限策略",
    explanation: "展示角色、资源与能力策略，说明所有检索和工具调用都受同一授权边界约束。",
    narration:
      "企业 Agent 的关键不是多调用几个工具，而是每次调用都继承身份、租户、资源和字段边界。权限策略是不可绕过的控制面。",
    route: "/admin/policies",
    expectedText: ["权限策略"],
    minDwellMs: 40_000,
  },
  {
    order: 130,
    track: "main",
    title: "报告导出与交付",
    explanation: "查看并下载已有报告产物，不在录制时创建新的后台任务。",
    narration:
      "最终价值不止是一段聊天文本。交付中心把可追溯结论组织成可下载、可复核的报告产物，完成从提问到业务交付的闭环。",
    route: "/admin/exports",
    expectedText: ["报告导出"],
    minDwellMs: 45_000,
  },
  {
    order: 140,
    track: "appendix",
    title: "首次登录凭据更新",
    explanation: "只说明首次登录后的凭据更新入口，不执行提交操作。",
    narration:
      "该页面用于首次登录后的安全凭据更新。正式演示只说明边界，避免改变可重复使用的演示环境。",
    route: "/change-password",
    expectedText: ["密码"],
    minDwellMs: 10_000,
  },
  {
    order: 150,
    track: "appendix",
    title: "个人中心",
    explanation: "补充展示当前身份和个人设置入口，不修改账号信息。",
    narration: "个人中心帮助确认当前演示身份及其工作空间上下文。",
    route: "/admin/profile",
    expectedText: ["个人中心"],
    minDwellMs: 20_000,
  },
  {
    order: 160,
    track: "main",
    title: "检索质量评测",
    explanation: "查看已有检索评测结果，说明召回、引用与回归门禁。",
    narration: "检索质量页用于比较固定评测集上的效果，帮助团队在调整检索策略后识别真实提升和回归。",
    route: "/admin/evaluations?view=retrieval",
    expectedText: ["评测中心", "检索质量"],
    minDwellMs: 30_000,
  },
  {
    order: 170,
    track: "appendix",
    title: "模型实验",
    explanation: "只查看已有实验记录，不在录制时发起新的评测任务。",
    narration:
      "模型实验把版本、参数和结果放在可比较记录中，模型只是可替换执行引擎，切换仍需通过质量门禁。",
    route: "/admin/evaluations?view=model",
    expectedText: ["评测中心", "模型实验"],
    minDwellMs: 25_000,
  },
  {
    order: 180,
    track: "appendix",
    title: "数据源",
    explanation: "查看已有数据源及状态，不新增连接或暴露连接信息。",
    narration:
      "数据源页面展示企业数据能力的治理入口，包括状态、责任和边界；演示不会展示任何连接细节。",
    route: "/admin/datasources",
    expectedText: ["数据源"],
    minDwellMs: 25_000,
  },
  {
    order: 190,
    track: "appendix",
    title: "数据字典规划边界",
    explanation: "规划中能力：页面明确未连接字典 API，不展示虚构条目或无行为控件。",
    narration:
      "数据字典是未来企业语义层的一部分。当前页面只说明版本合同、权限、审计与回滚等接入条件，不计入已完成功能。",
    route: "/admin/dictionaries",
    expectedText: ["数据字典"],
    minDwellMs: 15_000,
  },
  {
    order: 200,
    track: "appendix",
    title: "人员管理",
    explanation: "查看现有人员与角色映射，不在录制期间创建、禁用或改权。",
    narration: "人员管理补充说明身份如何进入企业权限与审计链路。",
    route: "/admin/users",
    expectedText: ["人员管理"],
    minDwellMs: 20_000,
  },
  {
    order: 210,
    track: "appendix",
    title: "模型配置规划边界",
    explanation: "规划中能力：页面明确不影响当前模型调用，不展示虚构模型、密钥或健康度。",
    narration:
      "模型配置页只说明未来受治理的配置、密钥、健康检查与生效回滚边界，当前不作为已上线能力演示。",
    route: "/admin/model-config",
    expectedText: ["模型配置"],
    minDwellMs: 15_000,
  },
] as const satisfies readonly ShowcaseScene[];
