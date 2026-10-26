const MODULE_LABELS: Record<string, string> = {
  identity: "身份与账户",
  authorization: "授权管理",
  knowledge: "知识库与检索",
  report: "报告与交付",
  system: "系统治理",
  business: "业务数据",
  model_access: "模型接入",
  network: "网络与资料外发",
};

const RISK_LEVEL_LABELS: Record<string, string> = {
  LOW: "低风险",
  MEDIUM: "中风险",
  HIGH: "高风险",
  CRITICAL: "极高风险",
};

export function displayCapabilityModule(value: string): string {
  return MODULE_LABELS[value] ?? value;
}

export function displayCapabilityRiskLevel(value: string): string {
  return RISK_LEVEL_LABELS[value] ?? value;
}
