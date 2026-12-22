import { compactDecimal } from "./decimalDisplay";

const businessLabels: Record<string, string> = {
  "delivery.limitations": "数据范围与限制",
  "delivery.citations": "数据来源",
  "delivery.period_sum_metrics": "期间指标",
  "delivery.metrics.primary": "核心指标概览",
  "delivery.metrics.supplementary": "变化与补充统计",
  "delivery.metrics.quarters": "季度对照",
  category: "类别",
  requirement: "要求",
  "metric.sales_order_count": "销售订单数",
  "metric.sales_amount_total": "销售总额",
  "metric.sales_actual_payable_total": "实际应付金额",
  "metric.locked_sales_order_count": "已锁定订单数",
  "metric.locked_sales_amount_total": "已锁定销售额",
  "metric.locked_sales_actual_payable_total": "已锁定实际应付金额",
  "metric.shipment_count": "物流运单数",
  "metric.delivery_quantity_total": "实际出库吨数",
  "metric.period_absolute_change": "绝对变化",
  "metric.period_percent_change": "变化率",
  "dimension.sales_month": "销售月份",
  "dimension.shipment_leave_out_month": "出库月份",
  "analysis.p0_monthly_sales": "月度销售分析",
};

const monthlyViews: ReadonlyMap<string, string> = new Map([
  "sales_order_count", "sales_amount_total", "sales_actual_payable_total",
  "shipment_count", "delivery_quantity_total",
].map(id => [`analysis.${id}_by_month`, businessLabels[`metric.${id}`]] as const));

const safeFallbacks: Record<string, string> = {
  metric: "受治理指标",
  dimension: "统计维度",
  analysis: "月度趋势",
};

export function businessDisplayLabel(value: string | null | undefined, fallback: string, kind?: string): string {
  const normalized = String(value ?? "").trim();
  if (!normalized) return fallback;
  const subject = monthlyViews.get(normalized);
  if (subject) return subject + (kind === "data_table" ? "月度明细" : "月度趋势");
  const approved = businessLabels[normalized];
  if (approved) return approved;
  const namespace = normalized.match(/^(metric|dimension|analysis)\./)?.[1];
  if (namespace === "analysis" && kind === "data_table") return fallback;
  return namespace ? safeFallbacks[namespace] : normalized;
}

// Verified monthly and half-year formulas are restricted to sales metrics.
// A count in those series inherits the order unit, never a currency or rate.
function isSalesOrderSeries(metricId: string): boolean {
  return metricId === "sales_order_count" || metricId === "locked_sales_order_count"
    || metricId.startsWith("monthly_summary.") || metricId.startsWith("calendar_half.");
}

export function businessDisplayValue(value: string, metricId: string, columnUnit?: string | null): string {
  if (/^[-+]?\d+(?:\.\d+)? CNY$/.test(value)) {
    const [integer, fraction] = value.slice(0, -4).split(".");
    return `${integer.replace(/\B(?=(\d{3})+(?!\d))/g, ",")}${fraction === undefined ? "" : `.${fraction}`} 元`;
  }
  if (value.endsWith(" count")) {
    return value.replace(/^([-+]?\d[\d,]*(?:\.\d+)?) count$/, `$1 ${businessDisplayUnit("count", metricId)}`);
  }
  if (/^(?:locked_)?sales_(?:amount|actual_payable)_total$/.test(metricId)) {
    return value.replace(/^([-+]?\d[\d,]*(?:\.\d+)?) UNCONFIRMED$/, columnUnit === "UNCONFIRMED" ? "$1" : "$1（单位待确认）");
  }
  if (metricId === "delivery_quantity_total") return value.replace(/^([-+]?\d[\d,]*(?:\.\d+)?) tonne$/, "$1 吨");
  return value;
}

export function compactMetricValue(item: { value: unknown; unit?: string | null; formatted_value: string; metric_id: string }): string {
  const full = businessDisplayValue(item.formatted_value, item.metric_id);
  if (item.unit !== "CNY") return full;
  const display = compactDecimal(item.value);
  return display.scale ? `${display.value} ${display.scale}元` : full;
}

export function businessDisplayUnit(unit?: string | null, metricId?: string): string {
  if (unit === "count" && metricId) {
    if (isSalesOrderSeries(metricId)) return "单";
    if (metricId === "shipment_count") return "票";
  }
  if (unit === "UNCONFIRMED") return "单位待确认";
  return ({ CNY: "元", tonne: "吨", percent: "%" } as Record<string, string>)[unit ?? ""] ?? unit ?? "";
}

export function disclosureLabel(block: { kind: string; label?: string | null }): string {
  if (block.kind === "data_table" && block.label === "analysis.p0_monthly_sales") return "月度明细";
  return businessDisplayLabel(block.label, "查看详情", block.kind);
}

// The controlled V2 receipt carries no analysis. Hide it only alongside the signed report KPIs.
export function isReportReceipt(body: string, citationIds: string[]): boolean {
  return body === "已按批准口径生成分析结果。" && citationIds.length === 0;
}
