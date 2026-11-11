import { afterEach, describe, expect, it, vi } from "vitest";
import type { CitationItemV2, EvidenceSafeCitationV2 } from "@shared/answer-view-model";
import { runBusinessTurn } from "@/api/business";
import { SseParser } from "./sseParser";
import { citationSourceTitle, groupCitationSources } from "./citationSources";

const analytics: EvidenceSafeCitationV2 = {
  schema_version: "evidence-safe-citation.v2", citation_id: "analytics-citation",
  evidence_id: "analytics-evidence", source_type: "analytics", source_label_key: "sales_order_analytics",
};
const legacy = { citation_id: "document-citation", source_type: "chunk", file_id: "doc", file_name: "制度" };
const attachment: CitationItemV2 = {
  schema_version: "citation-item.v2", citation_id: "attachment-citation", evidence_id: "attachment-evidence",
  source_type: "temporary_attachment", file_id: "attachment", file_name: "material.docx", source_span: "paragraph:1",
};
const snapshot: CitationItemV2 = { schema_version: "citation-item.v2", citation_id: "snapshot-citation",
  evidence_id: "snapshot-evidence", source_type: "analytics_snapshot", source_span: "verified-snapshot:1" };
const frame = <T extends { type: string }>(event: T) => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`;
const start = { type: "start", request_id: "request", session_id: "s1", timestamp: "2026-11-05T00:00:00Z" };

afterEach(() => { vi.unstubAllGlobals(); });

describe("canonical analytics citation transport", () => {
  it("retains original mixed citation objects in parsing and business-turn results", async () => {
    const event = { type: "citations", items: [legacy, analytics, attachment, snapshot] };
    const stream = frame(start) + frame({ type: "answer_delta", content: "已验证结果。" }) + frame(event) +
      frame({ type: "done", request_id: "request", latency_ms: 1 });
    const parser = new SseParser();
    expect(parser.feed(stream).find(item => item.type === "citations")).toEqual(event);
    expect(parser.finish()).toEqual([]);
    vi.stubGlobal("fetch", vi.fn(async () => new Response(stream, { headers: { "Content-Type": "text/event-stream" } })));
    const result = await runBusinessTurn({ message: "查询并解释", sessionId: "s1", history: [] });
    expect(result.status).toBe("success");
    expect(result.citations).toEqual(event.items);
    expect(citationSourceTitle(result.citations![1])).toBe("销售订单数据");
    expect(groupCitationSources(result.citations!)).toHaveLength(4);
  });

  it.each([
    { schema_version: "citation-item.v3" }, { evidence_id: "" },
    { file_id: null }, { private_source_path: "/private" },
  ])("rejects malformed versioned attachment references instead of accepting them as legacy: %j", patch => {
    expect(() => new SseParser().feed(frame(start) + frame({ type: "citations", items: [{ ...attachment, ...patch }] })))
      .toThrow("Invalid legacy Citation item");
  });

  it.each([
    { schema_version: "evidence-safe-citation.v3" }, { evidence_id: "" },
    { source_label_key: "private_table" }, { source_span: "/private/database" },
  ])("rejects malformed or unrestricted analytics references: %j", patch => {
    expect(() => new SseParser().feed(frame(start) + frame({ type: "citations", items: [{ ...analytics, ...patch }] })))
      .toThrow("Invalid legacy Citation item");
  });
});
