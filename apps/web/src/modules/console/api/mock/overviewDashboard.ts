import type { OverviewDashboardModel } from "@/modules/console/components/overview/dashboardModel";

/** Visual-only fixture for the phase-one dashboard review. Never selected by the production API client. */
export const overviewDashboardFixture: OverviewDashboardModel = {
  generatedAt: "2026-07-02 14:32:18",
  rangeLabel: "06-26 00:00 至 07-02 14:32",
  coverageLabel: "部分覆盖 · 最多 1,000 条查询记录",
  statuses: [
    {
      id: "runtime",
      label: "基础运行时",
      status: "已就绪",
      detail: "/readyz 最近检查于 14:32",
      tone: "ready",
    },
    {
      id: "observability",
      label: "观测数据",
      status: "部分覆盖",
      detail: "查询记录达到读取上限，结果未归零",
      tone: "partial",
    },
    {
      id: "knowledge",
      label: "知识库运行",
      status: "需要关注",
      detail: "2 个可检索 · 1 个索引待处理",
      tone: "attention",
    },
  ],
  metrics: [
    {
      id: "requests",
      label: "今日请求",
      value: "1,284",
      comparison: "较昨日 +8.2%",
      definition: "按请求接收时间统计的请求总数",
    },
    {
      id: "non-refused",
      label: "非拒绝请求占比",
      value: "98.2%",
      comparison: "较昨日 +0.6%",
      definition: "未被权限或策略拒绝的请求数 ÷ 总请求数",
    },
    {
      id: "p95",
      label: "P95 延迟",
      value: "1.9s",
      comparison: "较昨日 -3.2%",
      definition: "95% 已完成请求的处理耗时不超过该值",
    },
    {
      id: "bad-cases",
      label: "待处理 Bad Case",
      value: "132",
      comparison: "较昨日 +12",
      definition: "当前仍处于待复核状态的 Bad Case",
    },
    {
      id: "denied",
      label: "权限拒绝",
      value: "3",
      comparison: "较昨日 -1",
      definition: "因授权或数据策略被明确拒绝的请求",
    },
  ],
  trend: [
    { date: "06-26", requests: 962, p95LatencyMs: 2140, averageLatencyMs: 1180 },
    { date: "06-27", requests: 1024, p95LatencyMs: 2080, averageLatencyMs: 1150 },
    { date: "06-28", requests: 889, p95LatencyMs: 2250, averageLatencyMs: 1240 },
    { date: "06-29", requests: 1150, p95LatencyMs: 1990, averageLatencyMs: 1090 },
    { date: "06-30", requests: 1198, p95LatencyMs: 1940, averageLatencyMs: 1060 },
    { date: "07-01", requests: 1246, p95LatencyMs: 1910, averageLatencyMs: 1030 },
    { date: "07-02", requests: 1284, p95LatencyMs: 1900, averageLatencyMs: 1010 },
  ],
  attentionRequests: [
    {
      id: "req-c18f2b",
      title: "查询知识库年休假规则",
      meta: "14:18 · 知识库检索",
      reason: "知识库执行链不可用",
    },
    {
      id: "req-9a73d1",
      title: "分析上月采购数据",
      meta: "13:46 · 混合路由",
      reason: "处理耗时 2.8 秒",
    },
    {
      id: "req-73b412",
      title: "查询项目成员联系方式",
      meta: "11:05 · 数据库查询",
      reason: "字段权限拒绝",
    },
  ],
  badCases: [
    {
      id: "case-0241",
      title: "知识库授权正常但未进入检索",
      meta: "路由与授权 · 2 小时前",
      reason: "待确认执行链路",
    },
    {
      id: "case-0238",
      title: "外部文件分析返回配置错误",
      meta: "文件分析 · 5 小时前",
      reason: "待补运行配置",
    },
    {
      id: "case-0235",
      title: "服务异常被表达为问题不明确",
      meta: "失败语义 · 昨日",
      reason: "待复核兜底文案",
    },
  ],
  routeShare: [
    { id: "doc", label: "知识库检索", value: 48, description: "文档与知识库问答" },
    { id: "db", label: "数据库查询", value: 27, description: "受治理业务数据查询" },
    { id: "hybrid", label: "混合路由", value: 16, description: "知识库与数据联合处理" },
    { id: "clarify", label: "澄清追问", value: 9, description: "缺少必要信息的受控追问" },
  ],
  knowledgeBases: [
    {
      id: "enterprise-default",
      name: "企业制度与通用知识",
      status: "可检索",
      tone: "ready",
      files: 128,
      detail: "2 小时前完成索引",
    },
    {
      id: "carbon-materials",
      name: "碳材料技术资料",
      status: "可检索",
      tone: "ready",
      files: 64,
      detail: "6 小时前完成索引",
    },
    {
      id: "logistics-sop",
      name: "物流 SOP",
      status: "需要关注",
      tone: "attention",
      files: 22,
      detail: "索引已超过 3 天未更新",
    },
  ],
};
