import { describe, expect, it } from "vitest";
import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import type { AgentFilesEvent } from "@shared/chat";
import type { AnswerViewModel } from "@shared/answer-view-model";
import { SseParser } from "./sseParser";
import { agentFilesFromStructuredResult, structuredResultFromMessage } from "./messageStructuredResult";
import MessageBubble from "@/components/MessageBubble.vue";

const files: AgentFilesEvent = { type: "agent_files", run_id: "run-1", session_id: "session-1",
  files: [{ artifact_id: "file-1", filename: "actions.xlsx", sha256: "a".repeat(64),
    url: "/api/chat/agent-runs/run-1/files/file-1" }] };
const frame = <T extends { type: string }>(event: T) => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`;
const start = frame({ type: "start", request_id: "request-1", session_id: "session-1", timestamp: "now" } as { type: string });

describe("agent file delivery", () => {
  it("accepts a bound download and round-trips optional history without Markdown inference", () => {
    const parser = new SseParser();
    expect(parser.feed(start + frame(files))[1]).toEqual(files);
    const saved = structuredResultFromMessage({ agentFiles: files });
    expect(agentFilesFromStructuredResult(saved, "session-1")).toEqual(files);
    expect(agentFilesFromStructuredResult(saved, "other")).toBeUndefined();
    expect(agentFilesFromStructuredResult(null, "session-1")).toBeUndefined();
  });
  it.each(["https://example.com/file", "/api/chat/agent-runs/other/files/file-1",
    "/api/chat/agent-runs/run-1/files/file-1?token=secret", "/api/chat/agent-runs/run-1/files/../file-1"])("rejects an unbound URL: %s", url => {
    const invalid = { ...files, files: [{ ...files.files[0]!, url }] };
    expect(() => new SseParser().feed(start + frame(invalid))).toThrow();
    expect(agentFilesFromStructuredResult({ version: "message-structured-result.v1", blocks: [], agent_files: invalid }, "session-1")).toBeUndefined();
  });
  it("rejects foreign sessions, conflicting manifests and manifests after an error", () => {
    expect(() => new SseParser().feed(start + frame({ ...files, session_id: "other" }))).toThrow();
    expect(() => new SseParser().feed(start + frame(files) + frame({ ...files, files: [{ ...files.files[0]!, filename: "changed.xlsx" }] }))).toThrow();
    expect(() => new SseParser().feed(start + frame({ type: "error" } as { type: string }) + frame(files))).toThrow();
  });
  it("shows the file beside a structured answer, independent of hidden Markdown", async () => {
    const html = await renderToString(h(MessageBubble, { sessionId: "session-1", message: {
      id: "m", role: "assistant", status: "complete", content: "hidden text", citations: [], agentFiles: files,
      answerView: { schema_version: "answer-view-model.v1", view_model_id: "view", request_id: "request-1",
        status: "ready", blocks: [], citations: [], artifacts: [], capabilities: [], reason_codes: [] } as unknown as AnswerViewModel,
    } }));
    expect(html).toContain('aria-label="生成的文件"');
    expect(html).toContain('href="/api/chat/agent-runs/run-1/files/file-1"');
    expect(html).toContain('download="actions.xlsx"');
  });
});
