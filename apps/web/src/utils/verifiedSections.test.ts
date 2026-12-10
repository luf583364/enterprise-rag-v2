import { readFileSync } from "node:fs";
import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";
import type { AnswerViewModel } from "@shared/answer-view-model";
import { appendVerifiedSection } from "./verifiedSections";
import { SseParser } from "./sseParser";
import { sectionEvent } from "./__fixtures__/verifiedSection";
import VerifiedSectionsRenderer from "@/components/delivery/VerifiedSectionsRenderer.vue";
import MessageBubble from "@/components/MessageBubble.vue";

const wire = (event: { type: string }) => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`;
const cases = JSON.parse(readFileSync(new URL("./__fixtures__/delivery-stream-v1.json", import.meta.url), "utf8")) as { view: AnswerViewModel }[];
const view = cases[0].view;
function parser() {
  const p = new SseParser();
  p.feed(wire({ type: "start", request_id: view.request_id } as { type: string }));
  return p;
}

describe("verified sections", () => {
  it("keeps a knowledge section's table while the final answer is being prepared", async () => {
    const event = sectionEvent();
    event.section.analysis_input_ref.artifact_id = "goal-analysis-1";
    event.section.finding.text = "|类别|单位|\n|---|---|\n|事假|小时|";
    const html = await renderToString(h(VerifiedSectionsRenderer, { sections: [event] }));
    expect(html).toMatch(/<table\b/);
    expect(html).toContain("小时");
  });
  it("displays only the completed semantic sections while the answer is running", async () => {
    const html = await renderToString(h(VerifiedSectionsRenderer, { sections: [sectionEvent(), sectionEvent("request", 2)] }));
    expect(html).toContain('aria-label="已核验内容"');
    expect(html).not.toContain("已验证结论");
    expect(html).toContain("已核验的事实 1");
    expect(html).toContain("已核验的事实 2");
    expect(html).not.toContain("回答已完成");
  });

  it("accepts successive live SSE sections, then a final view and completion", () => {
    const p = parser();
    expect(p.feed(wire(sectionEvent(view.request_id)))[0].type).toBe("verified_section");
    expect(p.feed(wire(sectionEvent(view.request_id, 2)))[0].type).toBe("verified_section");
    p.feed(wire({ type: "answer_view", view_model: view } as { type: string }));
    p.feed(wire({ type: "done", request_id: view.request_id, latency_ms: 1 } as { type: string }));
    expect(p.finish()).toEqual([]);
  });

  it.each(["foreign request", "gap", "duplicate", "unknown version", "unverified kind", "missing citation", "foreign evidence"])("rejects %s", change => {
    const original = sectionEvent();
    const event = structuredClone(original);
    if (change === "foreign request") event.request_id = "foreign";
    if (change === "gap") event.sequence = 2;
    if (change === "unknown version") Object.assign(event, { schema_version: "unknown" });
    if (change === "unverified kind") event.section.finding.statement_kind = "inference";
    if (change === "missing citation") event.section.citations = [];
    if (change === "foreign evidence") event.section.citations[0].evidence_id = "foreign";
    const previous = change === "duplicate" ? [original] : [];
    expect(() => appendVerifiedSection(previous, event, "request")).toThrow();
  });

  it("accepts the existing multi-goal final text contract after verified sections", () => {
    const p = parser();
    p.feed(wire(sectionEvent(view.request_id)));
    p.feed(wire({ type: "answer_delta", content: "完整核验后的最终回答" } as { type: string }));
    p.feed(wire({ type: "done", request_id: view.request_id, latency_ms: 1 } as { type: string }));
    expect(p.finish()).toEqual([]);
  });

  it("preserves a distinct trace identity and rejects switching it mid-request", () => {
    const first = { ...sectionEvent(), trace_id: "trace-1" };
    expect(appendVerifiedSection([], first, "request")).toEqual([first]);
    expect(() => appendVerifiedSection([first], { ...sectionEvent("request", 2), trace_id: "trace-2" }, "request")).toThrow();
  });

  it("cannot finish successfully without a final result or emit after an error/final view", () => {
    const p = parser();
    p.feed(wire(sectionEvent(view.request_id)));
    expect(() => p.feed(wire({ type: "done", request_id: view.request_id } as { type: string }))).toThrow();
    const failed = parser();
    failed.feed(wire({ type: "error", code: "revoked", message: "访问已撤销" } as { type: string }));
    expect(() => failed.feed(wire(sectionEvent(view.request_id)))).toThrow();
    const finished = parser();
    finished.feed(wire({ type: "answer_view", view_model: view } as { type: string }));
    expect(() => finished.feed(wire(sectionEvent(view.request_id)))).toThrow();
  });

  it.each(["complete", "error"] as const)("never shows a stale partial panel after %s", async status => {
    const html = await renderToString(h(MessageBubble, { message: {
      id: "m", role: "assistant", status, content: "最终状态", citations: [], verifiedSections: [sectionEvent()],
    } }));
    expect(html).not.toContain("已核验的事实 1");
  });
});
