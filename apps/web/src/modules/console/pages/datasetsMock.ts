export type DatasetTab = "evaluation" | "candidates" | "imports";

export type Tone = "primary" | "info" | "success" | "warning" | "danger" | "purple" | "neutral";

export interface DatasetKpi {
  label: string;
  value: string;
  tag?: string;
  note?: string;
  tone?: Tone;
}

export interface EvaluationDataset {
  id: string;
  name: string;
  version: string;
  description: string;
  type: "Router" | "Retrieval" | "DB" | "Generation";
  target: string;
  samples: number;
  latestResult: string;
  latestNote: string;
  status: "published" | "draft";
  coverageTitle: string;
  coverageRoutes: string;
  composition: Array<{ label: string; value: number; tone: Tone }>;
  recentMetric: {
    label: string;
    value: string;
    note: string;
  };
  warning: string;
}

export interface TrainingCandidate {
  id: string;
  question: string;
  source: "Trace" | "Bad Case" | "Manual";
  sourceNote: string;
  suggestedLabel: string;
  reviewStatus: "pending" | "accepted" | "needs-evidence" | "ignored";
  destination: string;
  originalQuestion: string;
  modelPrediction: string;
  humanSuggestion: string;
  reason: string;
  warning: string;
}

export interface ImportRecord {
  id: string;
  batch: string;
  fileName: string;
  fileType: string;
  samples: number;
  passed: number;
  failed: number;
  status: "partial" | "success" | "needs-fix" | "archived";
  importedAt: string;
  importer: string;
  dataType: string;
  mappings: Array<{ from: string; to: string }>;
  failureReasons: Array<{ reason: string; count: number }>;
  warning: string;
}

export const tabs: Array<{ key: DatasetTab; label: string }> = [
  { key: "evaluation", label: "评测集" },
  { key: "candidates", label: "训练候选" },
  { key: "imports", label: "导入记录" },
];

export const evaluationKpis: DatasetKpi[] = [
  { label: "可用评测集", value: "5", tag: "全部已发布", tone: "success" },
  { label: "人工金标样本", value: "1,248", note: "已覆盖 Router / Retrieval / DB" },
  { label: "最近一次评测通过率", value: "86.4%", note: "↑ 3.1% vs 上次实验", tone: "primary" },
  { label: "待补充 Bad Case", value: "37", tag: "需要审核", tone: "warning" },
];

export const trainingKpis: DatasetKpi[] = [
  { label: "待审核候选", value: "128", tag: "本周新增 24", tone: "success" },
  { label: "已采纳训练样本", value: "436", note: "已进入 Router / Retrieval 训练池" },
  { label: "自动聚类主题", value: "18", note: "来自 Trace / Bad Case / 导入" },
  { label: "高风险样本", value: "12", tag: "优先审核", tone: "warning" },
];

export const importKpis: DatasetKpi[] = [
  { label: "累计导入批次", value: "26", tag: "近 30 天", tone: "success" },
  { label: "导入成功样本", value: "3,842", note: "评测 / 训练候选累计" },
  { label: "待修复异常", value: "19", tag: "字段校验失败", tone: "danger" },
  { label: "最近一次导入", value: "2026-07-05 16:40", note: "manual_import_router.csv" },
];

export const evaluationDatasets: EvaluationDataset[] = [
  {
    id: "router-baseline-v1",
    name: "路由评测基准集",
    version: "v1.0",
    description: "覆盖 doc / db / chat / hybrid / clarify",
    type: "Router",
    target: "人工金标",
    samples: 200,
    latestResult: "92.5%",
    latestNote: "已通过 · 07/05",
    status: "published",
    coverageTitle: "五类路由 + 澄清判断",
    coverageRoutes: "doc / db / chat / hybrid / clarify",
    composition: [
      { label: "人工审核", value: 168, tone: "primary" },
      { label: "历史回灌", value: 25, tone: "info" },
      { label: "边界样本", value: 7, tone: "neutral" },
    ],
    recentMetric: {
      label: "Router Accuracy",
      value: "92.5%",
      note: "高于发布门槛（90%）",
    },
    warning: "待处理：7 条澄清边界样本尚未覆盖，建议从 Bad Case 工作台直接加入候选池",
  },
  {
    id: "retrieval-gold-v12",
    name: "文档检索评测集",
    version: "v1.2",
    description: "关联期望文档、Chunk、关键词与引用",
    type: "Retrieval",
    target: "RAG 召回",
    samples: 480,
    latestResult: "81.7%",
    latestNote: "待优化 Rerank",
    status: "published",
    coverageTitle: "期望文档与引用校验",
    coverageRoutes: "doc / hybrid",
    composition: [
      { label: "人工金标", value: 290, tone: "primary" },
      { label: "Trace 回流", value: 148, tone: "info" },
      { label: "边界样本", value: 42, tone: "warning" },
    ],
    recentMetric: {
      label: "Recall@5",
      value: "81.7%",
      note: "低于目标 85%，优先排查 Rerank",
    },
    warning: "待处理：14 条引用证据缺失，建议补充文档页码和 Chunk 期望值",
  },
  {
    id: "db-query-v04",
    name: "数据库查询验证集",
    version: "v0.4",
    description: "正确意图、实体、表字段与安全约束",
    type: "DB",
    target: "业务查询",
    samples: 96,
    latestResult: "88.9%",
    latestNote: "06/28 · 回归通过",
    status: "draft",
    coverageTitle: "订单、车辆与客户字段",
    coverageRoutes: "db / hybrid",
    composition: [
      { label: "人工审核", value: 61, tone: "primary" },
      { label: "历史回灌", value: 22, tone: "info" },
      { label: "安全样本", value: 13, tone: "danger" },
    ],
    recentMetric: {
      label: "DB Intent",
      value: "88.9%",
      note: "草稿集，仅用于影子评测",
    },
    warning: "待处理：字段映射仍有 4 条未确认，不建议发布为线上门槛",
  },
  {
    id: "generation-review-v03",
    name: "回答质量人工评审集",
    version: "v0.3",
    description: "Groundedness / Completeness / Clarity",
    type: "Generation",
    target: "人工评分",
    samples: 72,
    latestResult: "—",
    latestNote: "尚未运行评测",
    status: "draft",
    coverageTitle: "答案完整性与可追溯性",
    coverageRoutes: "doc / chat",
    composition: [
      { label: "人工评分", value: 52, tone: "primary" },
      { label: "Bad Case", value: 12, tone: "warning" },
      { label: "边界问题", value: 8, tone: "neutral" },
    ],
    recentMetric: {
      label: "Groundedness",
      value: "未评测",
      note: "运行后生成可发布门槛",
    },
    warning: "提示：该集合缺少最近一次评测结果，运行评测后再进入发布评审",
  },
];

export const trainingCandidates: TrainingCandidate[] = [
  {
    id: "sample_20260705_019",
    question: "航空航天应用市场情况",
    source: "Trace",
    sourceNote: "线上 Trace 回流",
    suggestedLabel: "Route: doc（修正自 chat）\nQueryType: summary",
    reviewStatus: "pending",
    destination: "Router 候选池",
    originalQuestion: "航空航天应用市场情况",
    modelPrediction: "predicted_route = chat\npredicted_query_type = unknown",
    humanSuggestion: "manual_route = doc\nmanual_query_type = summary",
    reason: "需要产品资料支撑，属于文档总结类问题",
    warning: "建议补充同类问题 5 条，以增强 summary 类路由稳定性",
  },
  {
    id: "sample_20260704_087",
    question: "查询订单 AB2026032512345 的提货状态",
    source: "Bad Case",
    sourceNote: "Bad Case 工作台",
    suggestedLabel: "Route: db / 实体已识别",
    reviewStatus: "accepted",
    destination: "DB 训练池",
    originalQuestion: "查询订单 AB2026032512345 的提货状态",
    modelPrediction: "predicted_route = doc\nentity_order = AB2026032512345",
    humanSuggestion: "manual_route = db\nslot_order_no = AB2026032512345",
    reason: "明确订单号，应进入业务查询线路",
    warning: "已采纳：进入 DB 训练池，后续需验证脱敏字段",
  },
  {
    id: "sample_20260703_041",
    question: "某产品储存温度要求是什么？",
    source: "Manual",
    sourceNote: "人工导入",
    suggestedLabel: "Retrieval Gold / 需补证据",
    reviewStatus: "needs-evidence",
    destination: "Retrieval 候选池",
    originalQuestion: "某产品储存温度要求是什么？",
    modelPrediction: "top_doc = 产品手册\ncitation = missing",
    humanSuggestion: "manual_route = doc\nrequired_citation = storage section",
    reason: "答案依赖产品手册证据，但当前缺少金标 Chunk",
    warning: "待补证据：请补充期望文档、页码与 Chunk 片段",
  },
  {
    id: "sample_20260703_112",
    question: "这个产品怎么样？",
    source: "Trace",
    sourceNote: "线上 Trace",
    suggestedLabel: "Clarify / need_clarification=true",
    reviewStatus: "ignored",
    destination: "边界样本库",
    originalQuestion: "这个产品怎么样？",
    modelPrediction: "predicted_route = doc\nquery_type = qa",
    humanSuggestion: "manual_route = clarify\nmissing_slot = product",
    reason: "缺少明确产品对象，应该先追问",
    warning: "已忽略：保留为边界样本，不进入训练池",
  },
];

export const importRecords: ImportRecord[] = [
  {
    id: "import_20260705_1640",
    batch: "import_20260705_1640",
    fileName: "manual_import_router.csv",
    fileType: "CSV 导入",
    samples: 120,
    passed: 116,
    failed: 4,
    status: "partial",
    importedAt: "2026-07-05 16:40",
    importer: "admin",
    dataType: "Router 候选",
    mappings: [
      { from: "query", to: "问题" },
      { from: "expected_route", to: "路由标签" },
      { from: "notes", to: "备注" },
    ],
    failureReasons: [
      { reason: "缺少 route 标签", count: 2 },
      { reason: "重复 sample_id", count: 1 },
      { reason: "文本为空", count: 1 },
    ],
    warning: "建议先修复 4 条异常记录，再合并入 Router 候选池",
  },
  {
    id: "import_20260704_0915",
    batch: "import_20260704_0915",
    fileName: "retrieval_gold_v12.xlsx",
    fileType: "Excel 导入",
    samples: 480,
    passed: 480,
    failed: 0,
    status: "success",
    importedAt: "2026-07-04 09:15",
    importer: "admin",
    dataType: "Retrieval Gold",
    mappings: [
      { from: "query", to: "问题" },
      { from: "doc_id", to: "期望文档" },
      { from: "chunk", to: "证据片段" },
    ],
    failureReasons: [],
    warning: "导入成功：可直接加入检索评测集候选版本",
  },
  {
    id: "import_20260703_2012",
    batch: "import_20260703_2012",
    fileName: "db_cases_review.jsonl",
    fileType: "JSONL 导入",
    samples: 96,
    passed: 92,
    failed: 4,
    status: "needs-fix",
    importedAt: "2026-07-03 20:12",
    importer: "admin",
    dataType: "DB 训练候选",
    mappings: [
      { from: "query", to: "问题" },
      { from: "intent", to: "业务意图" },
      { from: "slots", to: "实体槽位" },
    ],
    failureReasons: [
      { reason: "槽位类型错误", count: 3 },
      { reason: "安全标签缺失", count: 1 },
    ],
    warning: "待修复：字段校验未通过，暂不进入训练池",
  },
  {
    id: "import_20260702_1011",
    batch: "import_20260702_1011",
    fileName: "trace_export_0702.csv",
    fileType: "Trace 回流",
    samples: 268,
    passed: 241,
    failed: 27,
    status: "archived",
    importedAt: "2026-07-02 10:11",
    importer: "system",
    dataType: "线上 Trace",
    mappings: [
      { from: "request_id", to: "请求 ID" },
      { from: "query", to: "用户问题" },
      { from: "route", to: "路由结果" },
    ],
    failureReasons: [
      { reason: "无用户问题", count: 11 },
      { reason: "重复请求", count: 9 },
      { reason: "日志缺字段", count: 7 },
    ],
    warning: "已归档：仅用于来源追踪，不再参与本轮候选合并",
  },
];
