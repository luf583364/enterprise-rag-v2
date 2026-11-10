// Owner-approved Delivery-only draft transport. Never a sealed AnswerViewModel.
import type {
  AnswerBlockV1,
  AnswerBlockV2,
  AnswerViewModel,
  BaseAnswerBlockV1,
  ChartBlockV1,
  ChartSeriesV1,
  ChartSeriesV2,
  DataTableBlockV1,
  DataTableRowV1,
  DataTableRowV2,
  MetricItemV1,
  MetricItemV2,
} from "./answer-view-model";

export type StreamBlock = Exclude<
  AnswerBlockV1 | AnswerBlockV2,
  { kind: "artifact" | "actions" }
>;
export type WholeStreamBlock = Extract<
  StreamBlock,
  { kind: "key_findings" | "limitations" | "citations" | "refusal" }
>;
export interface DeliveryBlockSlot {
  block_id: string;
  kind: StreamBlock["kind"];
  order: number;
  total_items: number;
}
export type DeliveryHeader =
  | (BaseAnswerBlockV1 & { kind: "summary"; headline?: string | null })
  | (BaseAnswerBlockV1 & {
      kind: "metric_grid";
      items: Pick<MetricItemV1, "metric_id" | "label" | "unit">[];
    })
  | Omit<DataTableBlockV1, "rows">
  | (Omit<ChartBlockV1, "series" | "accessible_summary"> & {
      series: (Omit<ChartSeriesV1, "values"> & {
        value_type?: ChartSeriesV2["value_type"] | null;
      })[];
    })
  | (BaseAnswerBlockV1 & { kind: WholeStreamBlock["kind"] });
export interface DeliveryBegin {
  operation: "begin";
  view_schema_version: AnswerViewModel["schema_version"];
  expected_content_hash: string;
  delivery_plan_ref: AnswerViewModel["delivery_plan_ref"];
  view_revision?: number | null;
  locale: string;
  timezone: string;
  data_as_of?: string | null;
  citations: AnswerViewModel["citations"];
  capabilities?: AnswerViewModel["capabilities"];
  blocks: DeliveryBlockSlot[];
}
export interface DeliveryPeriodValue {
  series_id: string;
  value: ChartSeriesV1["values"][number];
}
export type DeliveryPayload =
  | DeliveryBegin
  | { operation: "block_start"; header: DeliveryHeader }
  | { operation: "text"; block_id: string; content: string }
  | { operation: "metric"; block_id: string; item: MetricItemV1 | MetricItemV2 }
  | { operation: "row"; block_id: string; row: DataTableRowV1 | DataTableRowV2 }
  | {
      operation: "chart_period";
      block_id: string;
      index: number;
      values: DeliveryPeriodValue[];
    }
  | { operation: "block"; block: WholeStreamBlock }
  | {
      operation: "block_end";
      block_id: string;
      received_items: number;
      accessible_summary?: string | null;
    };
export interface DeliveryChunkEvent {
  type: "delivery_chunk";
  schema_version: "delivery-stream.v1" | "delivery-stream.v2";
  request_id: string;
  trace_id: string;
  view_model_id: string;
  sequence: number;
  payload: DeliveryPayload;
}
