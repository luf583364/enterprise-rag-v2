import type { CitationItem } from "@/types/events";
import type { CitationItemV2, EvidenceSafeCitationV2 } from "@shared/answer-view-model";

export type SourceCitation = CitationItem | CitationItemV2 | EvidenceSafeCitationV2;

const ANALYTICS_CITATION_LABELS = new Set([
  "sales_order_analytics", "sales_order_item_analytics", "logistics_shipment_analytics", "order_shipment_bridge_analytics",
]);
const ANALYTICS_CITATION_FIELDS = new Set(["schema_version", "citation_id", "evidence_id", "source_type", "source_label_key"]);
const DELIVERY_CITATION_FIELDS = new Set([
  "schema_version", "citation_id", "evidence_id", "source_type", "file_id", "file_name", "page", "table_id", "source_span", "preview_text", "score",
]);

export function isDeliveryCitation(value: unknown, version: "answer-view-model.v1" | "answer-view-model.v2"): boolean {
  if (!value || typeof value !== "object") return false;
  const c = value as Record<string, unknown>;
  const hasId = (id: unknown) => typeof id === "string" && id.length > 0 && id.length <= 256;
  if (!hasId(c.citation_id) || !hasId(c.evidence_id)) return false;
  if (version === "answer-view-model.v2") return c.schema_version === "evidence-safe-citation.v2" && c.source_type === "analytics" &&
    ANALYTICS_CITATION_LABELS.has(String(c.source_label_key)) && Object.keys(c).every(key => ANALYTICS_CITATION_FIELDS.has(key));
  return c.schema_version === "citation-item.v2" && Object.keys(c).every(key => DELIVERY_CITATION_FIELDS.has(key)) &&
    ["table_fact", "chunk", "db_row", "analytics_snapshot", "temporary_attachment", "public_web"].includes(String(c.source_type)) &&
    (c.source_type !== "temporary_attachment" || hasId(c.file_id)) &&
    (c.source_type !== "public_web" || typeof c.file_name === "string" && Boolean(c.file_name.trim()) && typeof c.source_span === "string" && Boolean(safeCitationHttpsUrl(c.source_span)));
}

export function safeCitationHttpsUrl(value?: string | null): string | null {
  if (!value || value !== value.trim() || /\s/.test(value)) return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && Boolean(url.hostname) && !url.username && !url.password
      ? url.href
      : null;
  } catch {
    return null;
  }
}

export function citationWebUrl(item: SourceCitation): string | null {
  return item.source_type === "public_web" && "source_span" in item
    ? safeCitationHttpsUrl(item.source_span)
    : null;
}

// Group for presentation only; retain every original citation and its identity.
export function citationSourceKey(item: SourceCitation): string {
  const webUrl = citationWebUrl(item);
  if (webUrl) return `url:${webUrl}`;
  if ("file_id" in item && item.file_id) return `file:${item.source_type === "temporary_attachment" ? "attachment" : "document"}:${item.file_id}`;
  if ("file_name" in item && item.file_name) return `name:${item.source_type}:${item.file_name}`;
  if ("table_id" in item && item.table_id) return `table:${item.table_id}`;
  return `citation:${item.citation_id}`;
}

export function citationSourceTitle(item: SourceCitation): string {
  if ("file_name" in item && item.file_name) return item.file_name;
  if ("source_label_key" in item) return {
    sales_order_analytics: "销售订单数据",
    sales_order_item_analytics: "销售商品明细数据",
    logistics_shipment_analytics: "物流运单数据",
    order_shipment_bridge_analytics: "订单与运单关联数据",
  }[item.source_label_key];
  if ("table_id" in item && item.table_id) return "结构化业务数据";
  return { table_fact: "结构化知识数据", chunk: "知识库文档", db_row: "业务数据",
    analytics_snapshot: "已验证分析数据", temporary_attachment: "上传附件", public_web: "网页来源" }[item.source_type];
}

export function citationSourceLabel(item: SourceCitation): string {
  const page = "page" in item && item.page ? ` · p.${item.page}` : "";
  return citationSourceTitle(item) + page;
}

export function citationPreview(item: SourceCitation): string {
  return "preview_text" in item ? item.preview_text ?? "" : "";
}

export function groupCitationSources<T extends SourceCitation>(citations: T[]) {
  const groups = new Map<string, { key: string; title: string; items: T[] }>();
  for (const item of citations) {
    const key = citationSourceKey(item);
    const existing = groups.get(key);
    if (existing) existing.items.push(item);
    else groups.set(key, { key, title: citationSourceTitle(item), items: [item] });
  }
  return [...groups.values()];
}
