import sample from "./trade-sample.json";
import seed from "virtual:showcase-seed";
const labels = {
  sales_amount_total: "销售总额",
  sales_order_count: "销售订单数",
  shipment_count: "发货票数",
  delivery_quantity_total: "配送量",
  period_sales_volume: "销售量（按牌号）",
  period_sales_orders: "销售订单数",
  period_sales_amount: "销售额",
  period_logistics_overview: "发货票数与配送量",
};
export const rules = Object.entries(labels).map(([rule_id, display_name]) => ({
  ...seed.records["/api/data/query-rules"][0],
  rule_id,
  display_name,
  metric_id: rule_id,
}));
const sum = (nums) => nums.reduce((a, b) => a + b, 0);
function group(rows, key) {
  const groups = new Map();
  for (const item of rows) {
    const id = key(item);
    if (!groups.has(id)) groups.set(id, []);
    groups.get(id).push(item);
  }
  return groups;
}
const amount = (id) => id.includes("amount");
const count = (id) => id.includes("count") || id.includes("orders");
const unit = (id) => (amount(id) ? "CNY" : count(id) ? "count" : "tonne");
function value(rows, id) {
  return count(id)
    ? rows.length
    : sum(rows.map((item) => (amount(id) ? item.amount : item.tonnes)));
}
function inPeriod(input) {
  const freight = /logistics|shipment|delivery/.test(input.rule_id);
  const source = freight ? sample.shipments : sample.orders;
  return source.filter((item) => {
    const date = item.date ?? item.depart;
    return date >= input.period_start && date < input.period_end_exclusive;
  });
}
export function query(input) {
  const id = input.rule_id;
  const rows = inPeriod(input);
  const base = {
    ...input,
    source_id: rules[0].source_id,
    request_id: crypto.randomUUID(),
    trace_id: crypto.randomUUID(),
  };
  const label = labels[id];
  if (id.startsWith("period_")) {
    const freight = id === "period_logistics_overview";
    const isDay = input.granularity === "day";
    const groups = group(rows, (r) =>
      isDay
        ? (r.product ?? r.port)
        : (r.date ?? r.depart).slice(0, input.granularity === "month" ? 7 : 10),
    );
    const rank = [...groups].map(([key, items]) => ({
      label: key,
      score: value(items, id),
      cells: freight
        ? [String(items.length), String(value(items, id))]
        : [String(value(items, id))],
    }));
    rank.sort((a, b) => (isDay ? b.score - a.score : a.label.localeCompare(b.label)));
    const peak = Math.max(1, ...rank.map((r) => r.score));
    const at = sample.asOf + "T23:59:59+08:00";
    return {
      ...base,
      schema_version: "period-data-result.v1",
      receipt_id: base.request_id,
      content_hash: seed.sampleHash,
      data_version: "demo-2025",
      data_as_of: at,
      verified_at: at,
      expires_at: new Date(Date.now() + 86400000).toISOString(),
      snapshot_state: "created",
      title: label,
      summary: [
        `合成记录 ${rows.length} 条 · ${label} ${value(rows, id).toLocaleString("zh-CN")} ${amount(id) ? "元" : count(id) ? "笔" : "吨"}`,
      ],
      columns: [
        isDay ? (freight ? "目的地" : "牌号") : "期间",
        ...(freight ? ["票数", "配送量（吨）"] : [label]),
      ],
      rows: rank.map(({ label, cells, score }) => ({
        label,
        cells,
        bar_percent: (100 * score) / peak,
      })),
    };
  }
  const view = structuredClone(seed.template);
  const buckets = group(rows, (item) => (item.date ?? item.depart).slice(0, 7));
  const months = [];
  for (
    let d = new Date(input.period_start + "T00:00:00Z");
    d.toISOString().slice(0, 10) < input.period_end_exclusive;
    d.setUTCMonth(d.getUTCMonth() + 1)
  )
    months.push(d.toISOString().slice(0, 7));
  const values = months.map((m) => value(buckets.get(m) ?? [], id));
  const total = sum(values),
    avg = total / Math.max(months.length, 1);
  const grid = view.blocks.find((b) => b.kind === "metric_grid");
  const metric = grid.items[0];
  const metrics = [
    [id, label, total],
    ["monthly_summary.mean", "月均", Number(avg.toFixed(2))],
  ];
  if (values.length) {
    for (const [suffix, fn, title] of [
      ["peak", Math.max, "最高月份"],
      ["low", Math.min, "最低月份"],
    ]) {
      const v = fn(...values);
      metrics.push(["monthly_summary." + suffix, title + " · " + months[values.indexOf(v)], v]);
    }
    metrics.push(["monthly_summary.latest", "末月 · " + months.at(-1), values.at(-1)]);
  }
  grid.items = metrics.map(([metric_id, label, v]) => ({
    ...metric,
    metric_id,
    label,
    value: String(v),
    formatted_value: v.toLocaleString("zh-CN"),
    unit: unit(id),
  }));
  grid.label = label;
  const table = view.blocks.find((b) => b.kind === "data_table"),
    chart = view.blocks.find((b) => b.kind === "chart");
  table.label = chart.title = chart.label = "月度" + label;
  table.columns[1] = { ...table.columns[1], column_id: id, label };
  const cell = table.rows[0].cells;
  table.rows = months.map((m, i) => ({
    row_id: m,
    cells: [
      { ...cell[0], value: m, formatted_value: m },
      { ...cell[1], column_id: id, value: String(values[i]), formatted_value: String(values[i]) },
    ],
  }));
  table.row_count = table.preview_row_count = months.length;
  chart.categories = months;
  chart.series[0] = { ...chart.series[0], series_id: id, label, values: values.map(String) };
  chart.unit = unit(id);
  chart.accessible_summary = label + "的合成记录月度汇总";
  view.blocks = view.blocks.filter((b) => b.kind !== "limitations");
  view.status = "complete";
  view.request_id = base.request_id;
  view.trace_id = base.trace_id;
  return {
    ...base,
    schema_version:
      id.includes("shipment") || id.includes("delivery")
        ? "logistics-data-result.v1"
        : "sales-data-result.v1",
    answer_view: view,
  };
}
const monthCounts = (items) =>
  [...group(items, (r) => r.date.slice(0, 7))].map(([month, rows]) => ({
    month,
    records: rows.length,
  }));
export function tradeSnapshot() {
  const { snapshot } = structuredClone(seed.records["/api/data/foreign-trade/snapshot"]);
  const types = [
    "raw_material_candidate",
    "finished_product_candidate",
    "review_required",
    "outside_pp_default",
  ];
  const productCohorts = { "PP 注塑料": 0, "PP 编织制品": 1, "ABS 通用料": 2, "PE 薄膜料": 3 };
  snapshot.cohorts = snapshot.cohorts.map((cohort, i) => {
    const rows = sample.trades.filter((r) => productCohorts[r.product] === i);
    const buyers = [...group(rows, (r) => r.buyer)].map(([name, items], j) => ({
      key: types[i] + "-" + j,
      name,
      identity_basis: "name",
      logistics_hint: false,
      records: items.length,
      first_date: items[0].date,
      last_date: items.at(-1).date,
      active_months: monthCounts(items).length,
      months: monthCounts(items),
      supplier_count: 1,
      evidence: items
        .slice(-8)
        .reverse()
        .map((r) => ({
          record_id: r.id,
          source_index: sample.trades.indexOf(r),
          date: r.date,
          supplier: "演示出口供应方",
          product: r.product,
          description: r.product + " · " + r.tonnes + " 吨 · " + r.port,
          hs_code: "",
          bill: r.orderId,
        })),
    }));
    return {
      ...cohort,
      records: rows.length,
      buyer_count: buyers.length,
      repeat_buyers: buyers.filter((b) => b.records > 1).length,
      displayed_buyers: buyers.length,
      buyers,
      months: monthCounts(rows),
      countries: [...group(rows, (r) => r.market)].map(([country, items]) => ({
        country,
        records: items.length,
      })),
    };
  });
  return {
    request_id: "demo-trade",
    trace_id: "demo-trade",
    snapshot: {
      ...snapshot,
      source_file: "trade-sample.json",
      source_sha256: seed.sampleHash,
      rule_hash: seed.tradeRuleHash,
      snapshot_id: seed.sampleHash,
      records: sample.trades.length,
      period_start: sample.trades[0].date,
      period_end: sample.trades.at(-1).date,
      generated_at: sample.asOf + "T12:00:00Z",
      limitations: ["本页为合成出口订单样本，不能用于推断市场规模或客户需求。"],
    },
  };
}
