import type {
  AnswerBlockV1,
  AnswerViewModelV1,
  CitationItemV2,
} from "@shared/answer-view-model";
import type { ContentBindingV1 } from "@shared/delivery";

const binding = (
  overrides: Partial<ContentBindingV1> = {},
): ContentBindingV1 => ({
  claim_ids: [],
  data_view_ids: [],
  comparison_matrix_ids: [],
  calculation_ids: [],
  limitation_ids: [],
  evidence_ids: [],
  ...overrides,
});

const citations: CitationItemV2[] = [
  {
    schema_version: "citation-item.v2",
    citation_id: "citation-order-row",
    evidence_id: "evidence-order-row",
    source_type: "db_row",
    table_id: "sales_orders",
    source_span: "order_no=RD3601803140042",
    preview_text: "订单 RD3601803140042 已完结，支付状态为已支付。",
  },
  {
    schema_version: "citation-item.v2",
    citation_id: "citation-standard-page",
    evidence_id: "evidence-standard-page",
    source_type: "chunk",
    file_id: "file-gbt-26752",
    file_name: "GB/T 26752-2020 聚丙烯腈基碳纤维.pdf",
    page: 7,
    preview_text: "表 2 给出了 GM3035 的线密度、拉伸强度、模量、伸长率、密度和含碳量。",
    score: 0.93,
  },
];

const readyBlocks: AnswerBlockV1[] = [
  {
    block_id: "summary-order",
    kind: "summary",
    label: "查询摘要",
    order: 10,
    binding: binding({ claim_ids: ["claim-order"], evidence_ids: ["evidence-order-row"] }),
    citation_ids: ["citation-order-row"],
    visibility: "primary",
    headline: "订单已完结，相关技术指标已核验",
    body: "订单 RD3601803140042 当前为已完结、已支付。与该产品关联的 GM3035 指标来自标准文件的受治理证据；缺少的产品与标准直接映射不会由交付层推断。",
  },
  {
    block_id: "findings-order",
    kind: "key_findings",
    label: "核心发现",
    order: 20,
    binding: binding({
      claim_ids: ["claim-order", "claim-standard"],
      evidence_ids: ["evidence-order-row", "evidence-standard-page"],
    }),
    citation_ids: ["citation-order-row", "citation-standard-page"],
    visibility: "primary",
    items: [
      {
        finding_id: "finding-order",
        text: "订单 RD3601803140042 已完结，支付状态为已支付。",
        statement_kind: "fact",
        claim_id: "claim-order",
        citation_ids: ["citation-order-row"],
      },
      {
        finding_id: "finding-standard",
        text: "GM3035 的拉伸强度范围为 3000～<3500 MPa。",
        statement_kind: "fact",
        claim_id: "claim-standard",
        citation_ids: ["citation-standard-page"],
      },
    ],
  },
  {
    block_id: "metrics-order",
    kind: "metric_grid",
    label: "指标概览",
    order: 30,
    binding: binding({
      data_view_ids: ["view-gm3035"],
      evidence_ids: ["evidence-standard-page"],
    }),
    citation_ids: ["citation-standard-page"],
    visibility: "primary",
    items: [
      {
        metric_id: "metric-strength",
        label: "拉伸强度",
        value: 3500,
        formatted_value: "3000～<3500",
        unit: "MPa",
        trend: "unknown",
        evidence_ids: ["evidence-standard-page"],
      },
      {
        metric_id: "metric-carbon",
        label: "含碳量",
        value: 98,
        formatted_value: "≥98",
        unit: "%",
        trend: "flat",
        comparison_text: "标准下限",
        evidence_ids: ["evidence-standard-page"],
      },
    ],
  },
  {
    block_id: "table-order",
    kind: "data_table",
    label: "订单与产品指标",
    order: 40,
    binding: binding({
      data_view_ids: ["view-order-standard"],
      evidence_ids: ["evidence-order-row", "evidence-standard-page"],
    }),
    citation_ids: ["citation-order-row", "citation-standard-page"],
    visibility: "primary",
    data_view_id: "view-order-standard",
    columns: [
      { column_id: "order_no", label: "订单号", value_type: "string", width_hint: "wide" },
      { column_id: "status", label: "订单状态", value_type: "status", width_hint: "normal" },
      { column_id: "product", label: "产品规格", value_type: "string", width_hint: "normal" },
      { column_id: "strength", label: "拉伸强度（MPa）", value_type: "string", width_hint: "wide" },
      { column_id: "modulus", label: "拉伸弹性模量（GPa）", value_type: "string", width_hint: "wide" },
      { column_id: "evidence", label: "证据说明", value_type: "string", width_hint: "wide" },
    ],
    rows: [
      {
        row_id: "row-order",
        cells: [
          { column_id: "order_no", value: "RD3601803140042", status: "supported", citation_ids: ["citation-order-row"] },
          { column_id: "status", value: "已完结 / 已支付", status: "supported", citation_ids: ["citation-order-row"] },
          { column_id: "product", value: "GM3035", status: "supported", citation_ids: ["citation-standard-page"] },
          { column_id: "strength", value: "3000～<3500", status: "supported", citation_ids: ["citation-standard-page"] },
          { column_id: "modulus", value: "350～<400", status: "supported", citation_ids: ["citation-standard-page"] },
          {
            column_id: "evidence",
            value: "订单字段来自只读业务查询；技术指标来自 GB/T 26752-2020 表 2。长文本默认完整换行，宽表仅在表格内部横向滚动。",
            status: "supported",
            citation_ids: ["citation-order-row", "citation-standard-page"],
          },
        ],
      },
    ],
    row_count: 1,
    preview_row_count: 1,
    overflow: "horizontal_scroll",
    wrap_cells: true,
    sticky_header: true,
  },
  {
    block_id: "chart-strength",
    kind: "chart",
    label: "指标图表",
    order: 50,
    binding: binding({
      data_view_ids: ["view-gm3035"],
      evidence_ids: ["evidence-standard-page"],
    }),
    citation_ids: ["citation-standard-page"],
    visibility: "secondary",
    chart_type: "bar",
    title: "GM3035 不同丝束规格线密度",
    unit: "g/km",
    categories: ["1K", "3K", "6K", "12K"],
    series: [
      {
        series_id: "series-density",
        label: "线密度",
        values: [61, 182, 364, 728],
        data_view_id: "view-gm3035",
        evidence_ids: ["evidence-standard-page"],
      },
    ],
    accessible_summary: "GM3035 线密度随丝束规格增加而上升：1K 为 61，3K 为 182，6K 为 364，12K 为 728 g/km。",
    accessible_table_block_id: "table-order",
  },
  {
    block_id: "limitations-order",
    kind: "limitations",
    label: "证据限制",
    order: 60,
    binding: binding({
      limitation_ids: ["limitation-product-map"],
      evidence_ids: ["evidence-order-row", "evidence-standard-page"],
    }),
    citation_ids: ["citation-order-row", "citation-standard-page"],
    visibility: "secondary",
    items: [
      {
        limitation_id: "limitation-product-map",
        code: "PRODUCT_STANDARD_BINDING_NOT_VERIFIED",
        message: "当前样例未提供订单产品与 GM3035 标准条目的直接映射，因此只并列展示已核验事实，不宣称二者存在确定关联。",
        severity: "warning",
      },
    ],
  },
  {
    block_id: "artifact-order",
    kind: "artifact",
    label: "报告制品",
    order: 70,
    binding: binding({ data_view_ids: ["view-order-standard"] }),
    citation_ids: [],
    visibility: "details",
    artifact_id: "artifact-order-report",
    artifact_kind: "report",
    title: "订单与技术标准核验报告",
    status: "ready",
    open_mode: "drawer",
  },
  {
    block_id: "actions-order",
    kind: "actions",
    label: "可用操作",
    order: 80,
    binding: binding(),
    citation_ids: [],
    visibility: "details",
    actions: [
      {
        action_id: "open-report",
        action_type: "open_artifact",
        label: "查看报告预览",
        enabled: true,
        target_artifact_id: "artifact-order-report",
      },
      {
        action_id: "export-xlsx",
        action_type: "export_xlsx",
        label: "导出 XLSX",
        enabled: false,
        disabled_reason: "D4 仅验证前端投影；真实导出由 D5 接入。",
        target_artifact_id: "artifact-order-report",
      },
      {
        action_id: "view-evidence",
        action_type: "view_evidence",
        label: "查看证据",
        enabled: true,
      },
    ],
  },
  {
    block_id: "citations-order",
    kind: "citations",
    label: "引用来源",
    order: 90,
    binding: binding({
      evidence_ids: ["evidence-order-row", "evidence-standard-page"],
    }),
    citation_ids: ["citation-order-row", "citation-standard-page"],
    visibility: "details",
    display: "capsules",
  },
];

function createViewModel(
  status: AnswerViewModelV1["status"],
  blocks: AnswerBlockV1[],
  reasonCodes: string[] = [],
): AnswerViewModelV1 {
  return {
    schema_version: "answer-view-model.v1",
    view_model_id: `preview-${status}`,
    delivery_plan_ref: {
      artifact_id: "delivery-plan-preview",
      revision: 1,
      artifact_hash: "sha256:delivery-plan-preview",
    },
    request_id: "preview-request-d4",
    trace_id: "preview-trace-d4",
    status,
    locale: "zh-CN",
    timezone: "Asia/Shanghai",
    data_as_of: "2026-07-27 10:30:00",
    blocks,
    citations,
    artifacts: [
      {
        artifact_id: "artifact-order-report",
        kind: "report",
        version: "1",
        title: "订单与技术标准核验报告",
        status: "ready",
        snapshot_ref: {
          artifact_id: "snapshot-order-report",
          revision: 1,
          artifact_hash: "sha256:snapshot-order-report",
        },
        available_formats: ["html", "pdf", "xlsx"],
        created_at: "2026-07-27T02:30:00Z",
      },
    ],
    capabilities: [
      { capability_id: "delivery.view_model.v1", enabled: true },
      {
        capability_id: "delivery.export.v1",
        enabled: false,
        disabled_reason: "D5 尚未接入真实制品导出。",
      },
    ],
    reason_codes: reasonCodes,
    created_at: "2026-07-27T02:30:00Z",
    content_hash: `sha256:preview-${status}-contract-fixture`,
  };
}

export const readyDeliveryPreview = createViewModel("ready", readyBlocks);

export const partialDeliveryPreview = createViewModel(
  "partial",
  readyBlocks.filter((block) => block.kind !== "chart"),
  ["PRODUCT_STANDARD_BINDING_NOT_VERIFIED", "OPTIONAL_CHART_OMITTED"],
);

export const refusedDeliveryPreview = createViewModel(
  "refused",
  [
    {
      block_id: "refusal-scope",
      kind: "refusal",
      label: "拒绝说明",
      order: 10,
      binding: binding(),
      citation_ids: [],
      visibility: "primary",
      title: "当前授权范围无法完成该请求",
      message: "请求需要访问未授权的数据范围。交付层不会隐藏绕过，也不会用模型补全缺失结果。",
      reason_code: "AUTHORIZED_SCOPE_INSUFFICIENT",
      recoverable: true,
      suggested_actions: ["缩小查询范围", "由管理员补充授权后重新发起"],
    },
  ],
  ["AUTHORIZED_SCOPE_INSUFFICIENT"],
);
