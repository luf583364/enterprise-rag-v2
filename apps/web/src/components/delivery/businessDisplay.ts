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
  "metric.shipment_count": "物流运单数",
  "metric.delivery_quantity_total": "实际出库吨数",
  "metric.period_absolute_change": "绝对变化",
  "metric.period_percent_change": "变化率",
  "dimension.sales_month": "销售月份",
  "dimension.shipment_leave_out_month": "出库月份",
  "analysis.p0_monthly_sales": "月度销售分析",
  "analysis.sales_order_count_by_month": "销售订单数月度趋势",
  "analysis.sales_amount_total_by_month": "销售总额月度趋势",
  "analysis.sales_actual_payable_total_by_month": "实际应付金额月度趋势",
  "analysis.shipment_count_by_month": "物流运单数月度趋势",
  "analysis.delivery_quantity_total_by_month": "实际出库吨数月度趋势",
};

const safeFallbacks: Record<string, string> = {
  metric: "受治理指标",
  dimension: "统计维度",
  analysis: "月度趋势",
};

export function businessDisplayLabel(value: string | null | undefined, fallback: string): string {
  const normalized = String(value ?? "").trim();
  if (!normalized) return fallback;
  const approved = businessLabels[normalized];
  if (approved) return approved;
  const namespace = normalized.match(/^(metric|dimension|analysis)\./)?.[1];
  return namespace ? safeFallbacks[namespace] : normalized;
}

export function businessDisplayValue(value: string, metricId: string): string {
  if (/^[-+]?\d+(?:\.\d+)? CNY$/.test(value)) {
    const [integer, fraction] = value.slice(0, -4).split(".");
    return `${integer.replace(/\B(?=(\d{3})+(?!\d))/g, ",")}${fraction === undefined ? "" : `.${fraction}`} 元`;
  }
  if (metricId === "shipment_count") return value.replace(/^([-+]?\d[\d,]*(?:\.\d+)?) count$/, "$1 票");
  if (metricId === "delivery_quantity_total") return value.replace(/^([-+]?\d[\d,]*(?:\.\d+)?) tonne$/, "$1 吨");
  return value;
}

export function compactMetricValue(item: { value: unknown; unit?: string | null; formatted_value: string; metric_id: string }): string {
  const full = businessDisplayValue(item.formatted_value, item.metric_id);
  if (item.unit !== "CNY") return full;
  const display = compactDecimal(item.value);
  return display.scale ? `${display.value} ${display.scale}元` : full;
}

export function businessDisplayUnit(unit?: string | null): string {
  return ({ CNY: "元", tonne: "吨", percent: "%" } as Record<string, string>)[unit ?? ""] ?? unit ?? "";
}
