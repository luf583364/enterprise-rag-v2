import type {
  AnswerViewModel,
  DataTableRowV1,
  DataTableRowV2,
  MetricItemV1,
  MetricItemV2,
  ReportInlineSummaryV1,
} from "@shared/answer-view-model";
import type {
  DeliveryBegin,
  DeliveryChunkEvent,
  DeliveryHeader,
  DeliveryPeriodValue,
  WholeStreamBlock,
} from "@shared/delivery-stream";
import { isDeliveryCitation } from "./citationSources";

export interface DeliveryDraftBlock {
  header: DeliveryHeader;
  total: number;
  complete: boolean;
  body: string;
  metrics: (MetricItemV1 | MetricItemV2)[];
  rows: (DataTableRowV1 | DataTableRowV2)[];
  periods: DeliveryPeriodValue[][];
  whole: WholeStreamBlock | null;
  accessibleSummary: string | null;
}
export interface DeliveryDraft {
  // Already shown by report_summary. Never part of the sealed view or its actions.
  pendingReportSummary?: ReportInlineSummaryV1;
  streamVersion?: DeliveryChunkEvent["schema_version"];
  requestId: string;
  traceId: string;
  viewModelId: string;
  sequence: number;
  manifest: DeliveryBegin;
  blocks: DeliveryDraftBlock[];
}
const id = (value: unknown): value is string =>
  typeof value === "string" && value.length > 0 && value.length <= 256;
const strings = (value: unknown, max = 2048): value is string[] =>
  Array.isArray(value) &&
  value.length <= max &&
  value.every(id) &&
  new Set(value).size === value.length;
const scalar = (value: unknown) =>
  value === null ||
  ["string", "boolean"].includes(typeof value) ||
  (typeof value === "number" && Number.isFinite(value));
const kinds = [
  "summary",
  "metric_grid",
  "data_table",
  "chart",
  "key_findings",
  "limitations",
  "citations",
  "refusal",
];
const bindingKeys = [
  "claim_ids",
  "data_view_ids",
  "comparison_matrix_ids",
  "calculation_ids",
  "limitation_ids",
  "evidence_ids",
];
const baseKeys = ["block_id", "kind", "label", "order", "binding", "citation_ids", "visibility"];
const hash = (value: unknown) => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
const text = (value: unknown, max: number) =>
  typeof value === "string" && value.length > 0 && value.length <= max;
const exactKeys = (value: object, keys: string[]) =>
  Object.keys(value).every((key) => keys.includes(key));
function requireValid(value: unknown): asserts value {
  if (!value) throw new Error("Invalid delivery stream draft");
}
export function isGovernedDeliveryValue(value: unknown, type: string): boolean {
  if (["decimal", "percentage", "currency"].includes(type))
    return (
      typeof value === "string" && /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(value)
    );
  if (type === "integer") return typeof value === "number" && Number.isSafeInteger(value);
  if (type === "boolean") return typeof value === "boolean";
  return ["string", "date", "datetime", "status"].includes(type) && typeof value === "string";
}
function received(b: DeliveryDraftBlock): number {
  return b.header.kind === "summary"
    ? [...b.body].length
    : b.header.kind === "metric_grid"
      ? b.metrics.length
      : b.header.kind === "data_table"
        ? b.rows.length
        : b.header.kind === "chart"
          ? b.periods.length
          : b.whole
            ? 1
            : 0;
}
function validateHeader(h: DeliveryHeader, draft: DeliveryDraft): void {
  const base = ["block_id", "kind", "label", "order", "binding", "citation_ids", "visibility"];
  requireValid(
    h &&
      id(h.block_id) &&
      kinds.includes(h.kind) &&
      Number.isInteger(h.order) &&
      h.order >= 0 &&
      h.order < 32 &&
      ["primary", "secondary", "details"].includes(h.visibility),
  );
  requireValid(h.label == null || (typeof h.label === "string" && h.label.length <= 512));
  requireValid(
    strings(h.citation_ids) &&
      h.citation_ids.every((key) => draft.manifest.citations.some((c) => c.citation_id === key)),
  );
  requireValid(
    h.binding &&
      exactKeys(h.binding, bindingKeys) &&
      bindingKeys.every((key) => strings(h.binding[key as keyof typeof h.binding])),
  );
  if (h.kind === "summary")
    requireValid(
      exactKeys(h, [...base, "headline"]) &&
        (h.headline == null || (typeof h.headline === "string" && h.headline.length <= 1000)),
    );
  else if (h.kind === "metric_grid")
    requireValid(
      exactKeys(h, [...base, "items"]) &&
        Array.isArray(h.items) &&
        h.items.length > 0 &&
        h.items.length <= 64 &&
        strings(
          h.items.map((m) => m.metric_id),
          64,
        ) &&
        h.items.every(
          (m) =>
            text(m.label, 10000) &&
            (m.unit == null || typeof m.unit === "string") &&
            exactKeys(m, ["metric_id", "label", "unit"]),
        ),
    );
  else if (h.kind === "data_table")
    requireValid(
      exactKeys(h, [
        ...base,
        "data_view_id",
        "columns",
        "row_count",
        "preview_row_count",
        "overflow",
        "wrap_cells",
        "sticky_header",
        "artifact_id",
      ]) &&
        id(h.data_view_id) &&
        Array.isArray(h.columns) &&
        h.columns.length > 0 &&
        h.columns.length <= 256 &&
        strings(
          h.columns.map((c) => c.column_id),
          256,
        ) &&
        h.columns.every(
          (c) =>
            text(c.label, 10000) &&
            [
              "string",
              "integer",
              "decimal",
              "percentage",
              "currency",
              "date",
              "datetime",
              "boolean",
              "status",
            ].includes(c.value_type),
        ) &&
        Number.isInteger(h.row_count) &&
        h.row_count >= 0 &&
        Number.isInteger(h.preview_row_count) &&
        h.preview_row_count >= 0 &&
        h.preview_row_count <= 200 &&
        h.preview_row_count <= h.row_count &&
        h.overflow === "horizontal_scroll" &&
        h.wrap_cells === true &&
        typeof h.sticky_header === "boolean",
    );
  else if (h.kind === "chart")
    requireValid(
      exactKeys(h, [
        ...base,
        "chart_type",
        "title",
        "unit",
        "categories",
        "series",
        "accessible_table_block_id",
      ]) &&
        ["line", "bar", "stacked_bar", "donut"].includes(h.chart_type) &&
        (draft.manifest.view_schema_version !== "answer-view-model.v2" ||
          h.chart_type === "line") &&
        text(h.title, 10000) &&
        Array.isArray(h.categories) &&
        h.categories.length > 0 &&
        h.categories.length <= 2000 &&
        h.categories.every((c) => text(c, 10000)) &&
        Array.isArray(h.series) &&
        h.series.length > 0 &&
        h.series.length <= 64 &&
        strings(
          h.series.map((s) => s.series_id),
          64,
        ) &&
        h.series.every(
          (s) =>
            text(s.label, 10000) &&
            id(s.data_view_id) &&
            strings(s.evidence_ids) &&
            s.evidence_ids.length > 0 &&
            !Object.hasOwn(s, "values"),
        ) &&
        id(h.accessible_table_block_id),
    );
  else requireValid(exactKeys(h, base));
}

export function applyDeliveryChunk(
  previous: DeliveryDraft | null,
  event: DeliveryChunkEvent,
  requestId: string,
): DeliveryDraft {
  requireValid(
    exactKeys(event, [
      "type",
      "schema_version",
      "request_id",
      "trace_id",
      "view_model_id",
      "sequence",
      "payload",
    ]) &&
      ["delivery-stream.v1", "delivery-stream.v2"].includes(event.schema_version) &&
      id(event.request_id) &&
      id(event.trace_id) &&
      event.request_id === requestId &&
      event.trace_id === requestId &&
      id(event.view_model_id) &&
      Number.isInteger(event.sequence) &&
      event.sequence > 0 &&
      event.sequence <= 4096 &&
      event.payload,
  );
  const p = event.payload;
  if (p.operation === "begin") {
    requireValid(
      !previous &&
        event.sequence === 1 &&
        ["answer-view-model.v1", "answer-view-model.v2"].includes(p.view_schema_version) &&
        hash(p.expected_content_hash) &&
        text(p.locale, 128) &&
        text(p.timezone, 128),
    );
    requireValid(
      exactKeys(p, [
        "operation",
        "view_schema_version",
        "expected_content_hash",
        "delivery_plan_ref",
        "view_revision",
        "locale",
        "timezone",
        "data_as_of",
        "citations",
        "blocks",
        ...(event.schema_version === "delivery-stream.v2" ? ["capabilities"] : []),
      ]),
    );
    const ref = p.delivery_plan_ref;
    requireValid(event.schema_version !== "delivery-stream.v2" || Array.isArray(p.capabilities));
    requireValid(p.capabilities === undefined || (Array.isArray(p.capabilities)
      && p.capabilities.length <= 32 && new Set(p.capabilities.map(c => c?.capability_id)).size === p.capabilities.length
      && p.capabilities.every(c => c && text(c.capability_id, 256)
        && exactKeys(c, ["capability_id", "enabled", "disabled_reason"])
        && typeof c.enabled === "boolean" && (c.enabled ? c.disabled_reason == null : text(c.disabled_reason, 256)))));
    requireValid(
      ref &&
        id(ref.artifact_id) &&
        Number.isInteger(ref.revision) &&
        ref.revision > 0 &&
        hash(ref.artifact_hash),
    );
    if (p.view_schema_version === "answer-view-model.v2")
      requireValid(
        "schema_version" in ref &&
          ref.schema_version === "versioned-artifact-ref.v1" &&
          "artifact_schema_version" in ref &&
          ref.artifact_schema_version === "delivery-plan.v2" &&
          Number.isInteger(p.view_revision) &&
          p.view_revision! > 0,
      );
    requireValid(
      Array.isArray(p.citations) &&
        p.citations.length <= 2048 &&
        p.citations.every((c) => isDeliveryCitation(c, p.view_schema_version)) &&
        strings(p.citations.map((c) => c.citation_id)),
    );
    requireValid(
      Array.isArray(p.blocks) &&
        p.blocks.length > 0 &&
        p.blocks.length <= 32 &&
        strings(
          p.blocks.map((b) => b.block_id),
          32,
        ) &&
        p.blocks.every(
          (b, index) =>
            kinds.includes(b.kind) &&
            Number.isInteger(b.total_items) &&
            b.total_items >= 0 &&
            b.total_items <= 32000 &&
            Number.isInteger(b.order) &&
            b.order >= 0 &&
            b.order < 32 &&
            (index === 0 || p.blocks[index - 1].order < b.order),
        ),
    );
    return {
      streamVersion: event.schema_version,
      requestId,
      traceId: event.trace_id,
      viewModelId: event.view_model_id,
      sequence: 1,
      manifest: p,
      blocks: [],
    };
  }
  requireValid(
    previous &&
      event.schema_version === (previous.streamVersion ?? "delivery-stream.v1") &&
      event.sequence === previous.sequence + 1 &&
      event.view_model_id === previous.viewModelId,
  );
  const next = { ...previous, sequence: event.sequence, blocks: [...previous.blocks] };
  if (p.operation === "block_start") {
    requireValid(
      exactKeys(p, ["operation", "header"]) &&
        (!next.blocks.length || next.blocks.at(-1)!.complete),
    );
    const slot = next.manifest.blocks[next.blocks.length];
    requireValid(
      slot &&
        p.header?.block_id === slot.block_id &&
        p.header.kind === slot.kind &&
        p.header.order === slot.order,
    );
    validateHeader(p.header, next);
    if (p.header.kind === "metric_grid") requireValid(slot.total_items === p.header.items.length);
    if (p.header.kind === "data_table")
      requireValid(slot.total_items === p.header.preview_row_count);
    if (p.header.kind === "chart") requireValid(slot.total_items === p.header.categories.length);
    next.blocks.push({
      header: p.header,
      total: slot.total_items,
      complete: false,
      body: "",
      metrics: [],
      rows: [],
      periods: [],
      whole: null,
      accessibleSummary: null,
    });
    return next;
  }
  const prior = next.blocks.at(-1);
  requireValid(prior && !prior.complete);
  const b = { ...prior };
  next.blocks[next.blocks.length - 1] = b;
  const h = b.header;
  requireValid((p.operation === "block" ? p.block?.block_id : p.block_id) === h.block_id);
  if (p.operation === "text") {
    requireValid(
      exactKeys(p, ["operation", "block_id", "content"]) &&
        h.kind === "summary" &&
        text(p.content, 512),
    );
    b.body += p.content;
  } else if (p.operation === "metric") {
    requireValid(exactKeys(p, ["operation", "block_id", "item"]) && h.kind === "metric_grid");
    const item = p.item,
      slot = h.items[b.metrics.length];
    requireValid(
      item &&
        exactKeys(item, [
          "metric_id",
          "label",
          "value",
          "formatted_value",
          "unit",
          "trend",
          "comparison_text",
          "claim_id",
          "calculation_id",
          "evidence_ids",
          ...(next.manifest.view_schema_version === "answer-view-model.v2" ? ["value_type"] : []),
        ]) &&
        (item.comparison_text == null ||
          (typeof item.comparison_text === "string" && item.comparison_text.length <= 2000)),
    );
    requireValid(
      item &&
        slot &&
        item.metric_id === slot.metric_id &&
        item.label === slot.label &&
        (item.unit ?? null) === (slot.unit ?? null) &&
        text(item.formatted_value, 10000) &&
        item.value !== null &&
        scalar(item.value) &&
        ["up", "down", "flat", "unknown"].includes(item.trend) &&
        strings(item.evidence_ids) &&
        item.evidence_ids.length > 0 &&
        (id(item.claim_id) || id(item.calculation_id)),
    );
    if (next.manifest.view_schema_version === "answer-view-model.v2")
      requireValid("value_type" in item && isGovernedDeliveryValue(item.value, item.value_type));
    b.metrics = [...b.metrics, item];
  } else if (p.operation === "row") {
    requireValid(exactKeys(p, ["operation", "block_id", "row"]) && h.kind === "data_table");
    const row = p.row;
    requireValid(row && exactKeys(row, ["row_id", "cells"]));
    requireValid(
      row &&
        id(row.row_id) &&
        !b.rows.some((r) => r.row_id === row.row_id) &&
        Array.isArray(row.cells) &&
        row.cells.length === h.columns.length &&
        strings(
          row.cells.map((c) => c.column_id),
          256,
        ),
    );
    requireValid(
      row.cells.every(
        (c) =>
          h.columns.some((column) => column.column_id === c.column_id) &&
          ["supported", "missing", "conflicted", "masked"].includes(c.status) &&
          strings(c.citation_ids, 256) &&
          c.citation_ids.every((key) =>
            next.manifest.citations.some((citation) => citation.citation_id === key),
          ) &&
          scalar(c.value) &&
          (c.status !== "supported" ||
            (c.value !== null && typeof c.formatted_value === "string")) &&
          (!["missing", "conflicted"].includes(c.status) || c.value === null),
      ),
    );
    requireValid(
      row.cells.every((c) =>
        exactKeys(c, [
          "column_id",
          "value",
          "formatted_value",
          "status",
          "citation_ids",
          ...(next.manifest.view_schema_version === "answer-view-model.v2" ? ["value_type"] : []),
        ]),
      ),
    );
    if (next.manifest.view_schema_version === "answer-view-model.v2")
      requireValid(
        row.cells.every(
          (c) =>
            "value_type" in c &&
            typeof c.value_type === "string" &&
            c.value_type ===
              h.columns.find((column) => column.column_id === c.column_id)!.value_type &&
            (c.value === null || isGovernedDeliveryValue(c.value, c.value_type)),
        ),
      );
    b.rows = [...b.rows, row];
  } else if (p.operation === "chart_period") {
    requireValid(
      exactKeys(p, ["operation", "block_id", "index", "values"]) &&
        h.kind === "chart" &&
        p.index === b.periods.length &&
        Array.isArray(p.values) &&
        p.values.length === h.series.length &&
        strings(
          p.values.map((v) => v.series_id),
          64,
        ),
    );
    requireValid(
      p.values.every(
        (v) =>
          h.series.some((s) => s.series_id === v.series_id) &&
          scalar(v.value) &&
          exactKeys(v, ["series_id", "value"]),
      ),
    );
    if (next.manifest.view_schema_version === "answer-view-model.v2")
      requireValid(
        p.values.every(
          (v) =>
            v.value === null ||
            isGovernedDeliveryValue(
              v.value,
              h.series.find((s) => s.series_id === v.series_id)!.value_type ?? "",
            ),
        ),
      );
    b.periods = [...b.periods, p.values];
  } else if (p.operation === "block") {
    requireValid(
      exactKeys(p, ["operation", "block"]) &&
        ["key_findings", "limitations", "citations", "refusal"].includes(h.kind) &&
        p.block.kind === h.kind &&
        !b.whole,
    );
    requireValid(
      p.block.citation_ids.every((key) =>
        next.manifest.citations.some((c) => c.citation_id === key),
      ),
    );
    requireValid(
      canonical(
        Object.fromEntries(baseKeys.map((key) => [key, p.block[key as keyof typeof p.block]])),
      ) === canonical(h),
    );
    if (p.block.kind === "key_findings")
      requireValid(
        exactKeys(p.block, [...baseKeys, "items"]) &&
          Array.isArray(p.block.items) &&
          p.block.items.length > 0 &&
          p.block.items.length <= 12 &&
          strings(
            p.block.items.map((i) => i.finding_id),
            12,
          ) &&
          p.block.items.every(
            (i) =>
              text(i.text, 16000) &&
              id(i.claim_id) &&
              ["fact", "calculation", "comparison", "inference", "recommendation"].includes(
                i.statement_kind,
              ) &&
              strings(i.evidence_ids, 256) &&
              i.evidence_ids.length > 0 &&
              strings(i.citation_ids, 256) &&
              i.citation_ids.length > 0 &&
              i.citation_ids.every((key) =>
                next.manifest.citations.some((c) => c.citation_id === key),
              ),
          ),
      );
    if (p.block.kind === "limitations")
      requireValid(
        exactKeys(p.block, [...baseKeys, "items"]) &&
          Array.isArray(p.block.items) &&
          p.block.items.length > 0 &&
          p.block.items.length <= 64 &&
          strings(
            p.block.items.map((i) => i.limitation_id),
            64,
          ) &&
          p.block.items.every(
            (i) =>
              text(i.message, 32000) &&
              text(i.code, 10000) &&
              ["info", "warning", "blocking"].includes(i.severity),
          ),
      );
    if (p.block.kind === "refusal")
      requireValid(
        exactKeys(p.block, [
          ...baseKeys,
          "title",
          "message",
          "reason_code",
          "recoverable",
          "suggested_actions",
        ]) &&
          text(p.block.title, 10000) &&
          text(p.block.message, 32000) &&
          text(p.block.reason_code, 10000) &&
          typeof p.block.recoverable === "boolean" &&
          Array.isArray(p.block.suggested_actions) &&
          p.block.suggested_actions.length <= 8 &&
          p.block.suggested_actions.every((a) => text(a, 10000)),
      );
    if (p.block.kind === "citations")
      requireValid(
        exactKeys(p.block, [...baseKeys, "display"]) &&
          ["capsules", "numbered_list"].includes(p.block.display),
      );
    b.whole = p.block;
  } else if (p.operation === "block_end") {
    requireValid(
      exactKeys(p, ["operation", "block_id", "received_items", "accessible_summary"]) &&
        p.received_items === b.total &&
        received(b) === b.total,
    );
    requireValid(
      h.kind === "chart" ? text(p.accessible_summary, 32000) : p.accessible_summary == null,
    );
    b.accessibleSummary = p.accessible_summary ?? null;
    b.complete = true;
  } else requireValid(false);
  requireValid(received(b) <= b.total);
  return next;
}

export function draftBlockContent(b: DeliveryDraftBlock): object {
  const h = b.header;
  if (h.kind === "summary") return { ...h, body: b.body };
  if (h.kind === "metric_grid") return { ...h, items: b.metrics };
  if (h.kind === "data_table") return { ...h, rows: b.rows };
  if (h.kind === "chart")
    return {
      ...h,
      series: h.series.map((s) => ({
        ...Object.fromEntries(
          Object.entries(s).filter(([key, value]) => key !== "value_type" || value !== null),
        ),
        values: b.periods.map((period) => period.find((v) => v.series_id === s.series_id)!.value),
      })),
      accessible_summary: b.accessibleSummary,
    };
  return b.whole!;
}
const canonical = (value: unknown): string =>
  JSON.stringify(value, (_key, item) =>
    item && typeof item === "object" && !Array.isArray(item)
      ? Object.fromEntries(
          Object.keys(item)
            .sort()
            .map((key) => [key, item[key]]),
        )
      : item,
  );
export function requireDeliveryFinal(draft: DeliveryDraft, view: AnswerViewModel): void {
  requireValid(
    view.request_id === draft.requestId &&
      view.trace_id === draft.traceId &&
      view.view_model_id === draft.viewModelId &&
      view.schema_version === draft.manifest.view_schema_version &&
      view.content_hash === draft.manifest.expected_content_hash &&
      canonical(view.delivery_plan_ref) === canonical(draft.manifest.delivery_plan_ref) &&
      canonical(view.citations) === canonical(draft.manifest.citations)
      && (draft.manifest.capabilities === undefined
        || canonical(view.capabilities) === canonical(draft.manifest.capabilities)),
  );
  requireValid(
    draft.blocks.length === draft.manifest.blocks.length && draft.blocks.every((b) => b.complete),
  );
  requireValid(
    view.locale === draft.manifest.locale &&
      view.timezone === draft.manifest.timezone &&
      (view.data_as_of ?? null) === (draft.manifest.data_as_of ?? null) &&
      (view.schema_version !== "answer-view-model.v2" ||
        view.revision === draft.manifest.view_revision),
  );
  const blocks = view.blocks
    .filter((b) => !["artifact", "actions"].includes(b.kind))
    .sort((a, b) => a.order - b.order);
  requireValid(
    blocks.length === draft.blocks.length &&
      blocks.every((b, i) => canonical(b) === canonical(draftBlockContent(draft.blocks[i]))),
  );
}
