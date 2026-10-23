import { afterEach, describe, expect, it, vi } from "vitest";
import { availableManagedSkills, downloadSkillArtifact, managedSkillsApi } from "./managedSkills";
import type { ManagedSkillRun, SkillRunArtifact } from "@/types/managedSkills";
import { runBusinessTurn } from "./business";

const pin = { skill_id: "minutes", revision: 2, skill_version: "1.1", content_hash: "a".repeat(64) };
const entry = { skillPin: pin, displayName: "会议纪要", safeDescription: "按本次资料整理", adapterKind: "meeting_minutes", available: true, reasonCodes: [] };
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.useRealTimers(); });

describe("managed skill client boundaries", () => {
  it.each(["pdf", "png"] as const)("requests an on-demand %s conversion through the same owner-scoped artifact endpoint", async output => {
    vi.useFakeTimers();
    const fetch = vi.fn().mockResolvedValue(new Response("fixture converted bytes", { headers: { "Content-Type": output === "pdf" ? "application/pdf" : "image/png" } }));
    const anchor = { href: "", download: "", click: vi.fn() };
    vi.stubGlobal("fetch", fetch);
    vi.stubGlobal("document", { createElement: () => anchor });
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:converted");
    const revoke = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
    await downloadSkillArtifact({ run_id: "run/1", session_id: "owner-session" } as ManagedSkillRun,
      { artifact_id: "verified-artifact", filename: "合成会议.docx" } as SkillRunArtifact, output);
    expect(fetch).toHaveBeenCalledWith(`/api/chat/managed-skills/runs/run%2F1/artifacts/verified-artifact?sessionId=owner-session&output=${output}`, { credentials: "include", cache: "no-store" });
    expect(anchor.download).toBe(output === "pdf" ? "合成会议.pdf" : "合成会议-首页.png");
    expect(anchor.click).toHaveBeenCalledOnce();
    await vi.runAllTimersAsync();
    expect(revoke).toHaveBeenCalledWith("blob:converted");
  });
  it.each([503, 200])("does not offer a fake preview when conversion fails or returns non-image content (%s)", async status => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("not an image", { status, headers: { "Content-Type": "application/json" } })));
    const create = vi.fn(); vi.stubGlobal("document", { createElement: create });
    await expect(downloadSkillArtifact({ run_id: "r", session_id: "s" } as ManagedSkillRun,
      { artifact_id: "a", filename: "fixture.docx" } as SkillRunArtifact, "png")).rejects.toThrow("首页预览生成失败");
    expect(create).not.toHaveBeenCalled();
  });
  it("reads only the current employee projection without administrative credentials or caches", async () => {
    const fetch = vi.fn().mockResolvedValue(reply({ contractVersion: "available-managed-skills.v1", entries: [entry] }));
    vi.stubGlobal("fetch", fetch);
    expect(await availableManagedSkills()).toEqual([entry]);
    expect(fetch).toHaveBeenCalledWith("/api/chat/managed-skills", expect.objectContaining({ credentials: "include", cache: "no-store", headers: {} }));
  });
  it("keeps unauthorized and disabled directories empty and never invents entries", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(reply({ contractVersion: "available-managed-skills.v1", entries: [] }))
      .mockResolvedValueOnce(reply({ detail: { code: "managed_skills_disabled" } }, 404))
      .mockResolvedValueOnce(reply({ detail: { code: "permission_denied" } }, 403)));
    expect(await availableManagedSkills()).toEqual([]);
    expect(await availableManagedSkills()).toEqual([]);
    await expect(availableManagedSkills()).rejects.toMatchObject({ status: 403 });
  });
  it.each([null, { ...entry, available: "yes" }, { ...entry, skillPin: { ...pin, content_hash: "latest" } }, { ...entry, reasonCodes: null }])("rejects malformed entries %j", async invalid => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(reply({ contractVersion: "available-managed-skills.v1", entries: [invalid] })));
    await expect(availableManagedSkills()).rejects.toThrow("格式不正确");
  });
  it("encodes owner scope and preserves the catalog CAS revision", async () => {
    const fetch = vi.fn().mockImplementation(() => Promise.resolve(reply({})));
    vi.stubGlobal("fetch", fetch);
    await managedSkillsApi.run("run/1", "session & two");
    expect(fetch.mock.calls[0][0]).toBe("/api/chat/managed-skills/runs/run%2F1?sessionId=session+%26+two");
    await managedSkillsApi.publish(pin, 8, 4);
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ skillPin: pin, expectedRevision: 8, expectedStateRevision: 4 });
  });
  it("sends an exact pin for one chat turn and leaves the next ordinary turn untouched", async () => {
    const fetch = vi.fn().mockImplementation(() => Promise.resolve(new Response([
      { type: "start", request_id: "request-1", session_id: "s1", timestamp: "2026-10-22T12:00:00Z" },
      { type: "done", request_id: "request-1", latency_ms: 1 },
    ].map(event => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`).join(""), { headers: { "Content-Type": "text/event-stream" } })));
    vi.stubGlobal("fetch", fetch);
    const selection = { pin, output_format: "docx" as const, title: "会议记录" };
    await runBusinessTurn({ message: "整理会议", sessionId: "s1", history: [], skillSelection: selection });
    await runBusinessTurn({ message: "一般问题", sessionId: "s1", history: [] });
    expect(JSON.parse(fetch.mock.calls[0][1].body).skill_selection).toEqual(selection);
    expect(JSON.parse(fetch.mock.calls[1][1].body)).not.toHaveProperty("skill_selection");
    expect(fetch.mock.calls.map(call => call[0])).toEqual(["/api/chat", "/api/chat"]);
  });
  it("preserves the full historical AnalysisOutput ref on trial and report chat requests", async () => {
    const analysisRef = { artifact_id: "verified-analysis", artifact_schema_version: "analysis-output-envelope.v2", revision: 3, artifact_hash: "d".repeat(64) };
    const fetch = vi.fn().mockResolvedValueOnce(reply({})).mockResolvedValueOnce(new Response([
      { type: "start", request_id: "report-request", session_id: "s1", timestamp: "2026-10-22T12:00:00Z" },
      { type: "done", request_id: "report-request", latency_ms: 1 },
    ].map(event => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`).join(""), { headers: { "Content-Type": "text/event-stream" } }));
    vi.stubGlobal("fetch", fetch);
    await managedSkillsApi.trial({ skillPin: pin, sessionId: "s1", message: "呈现分析", attachmentRefs: [], outputFormats: ["pptx"], idempotencyKey: "trial-1", requestedAnalysisOutputRef: analysisRef });
    await runBusinessTurn({ message: "呈现分析", sessionId: "s1", history: [], requestedAnalysisOutputRef: analysisRef, skillSelection: { pin, output_format: "pptx", title: "分析报告" } });
    expect(JSON.parse(fetch.mock.calls[0][1].body).requestedAnalysisOutputRef).toEqual(analysisRef);
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toMatchObject({ requested_analysis_output_ref: analysisRef, delivery_preference: "report" });
  });
});
