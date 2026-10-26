import { afterEach, describe, expect, it, vi } from "vitest";
import { availableManagedSkills, downloadSkillArtifact, managedSkillsApi, skillReason } from "./managedSkills";
import type { ManagedSkillRun, SkillRunArtifact } from "@/types/managedSkills";
import { runBusinessTurn } from "./business";
import type { OfficeWorkbookPlanV1 } from "@shared/chat";

const pin = { skill_id: "minutes", revision: 2, skill_version: "1.1", content_hash: "a".repeat(64) };
const entry = { skillPin: pin, displayName: "会议纪要", safeDescription: "按本次资料整理", adapterKind: "meeting_minutes", available: true, reasonCodes: [] };
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.useRealTimers(); });

describe("managed skill client boundaries", () => {
  it.each([
    ["skill_instruction_empty", "技能正文"],
    ["skill_instruction_reference_missing", "不在包内"],
    ["skill_instruction_reference_invalid", "相对链接"],
    ["skill_instruction_reference_cycle", "循环引用"],
    ["skill_instruction_chat_api_required", "对话入口"],
    ["skill_instruction_model_access_v1_required", "模型访问控制"],
    ["skill_instruction_query_envelope_v1_required", "统一请求校验"],
    ["skill_instruction_network_modes_v1_required", "模型网络模式控制"],
    ["skill_instruction_shared_context_tool_required", "共享请求上下文"],
    ["skill_instruction_primary_memory_required", "服务端会话上下文"],
    ["skill_instruction_route_plan_required", "统一路由规划"],
    ["skill_authorization_unavailable", "技能授权检查"],
  ])("explains instruction readiness failure %s with a corrective action", (code, reason) => {
    expect(skillReason(code)).toContain(reason);
    expect(skillReason(code)).toContain("请");
    expect(skillReason(code)).not.toContain(code);
  });
  it("does not describe unverified meeting items as no action items", () => {
    expect(skillReason("skill_meeting_review_required")).toContain("尚待核对");
    expect(skillReason("skill_meeting_review_required")).toContain("不表示没有行动项");
  });
  it.each(["skill_input_unavailable", "skill_input_changed", "skill_conversion_content_changed"])("explains input and delivery refusal %s", code => {
    expect(skillReason(code)).not.toBe(code);
    expect(skillReason(code)).toMatch(/请|可下载/);
  });
  it.each(["skill_table_processing_disabled", "skill_workbook_plan_required", "skill_workbook_plan_invalid", "skill_workbook_input_invalid", "skill_workbook_format_unsupported", "skill_workbook_scope_invalid", "skill_workbook_plan_not_applicable"])("explains %s without exposing internal identifiers", code => {
    expect(skillReason(code)).not.toBe(code);
    expect(skillReason(code)).toContain("表格");
    expect(skillReason(code)).not.toContain("/");
  });
  it("preserves exact workbook selection on admin trial and employee chat", async () => {
    const workbookPlan: OfficeWorkbookPlanV1 = { schema_version: "office-workbook-plan.v1", operation: "concat", output_mode: "new_values", write_mode: "append", normalization: "none", keys: [], columns: [],
      inputs: ["a", "b"].map(source_id => ({source_id, role: "source", sheet:"原表", header_row:1, first_row:2, last_row:7, first_column:1, last_column:3})),
    };
    const fetch = vi.fn().mockResolvedValueOnce(reply({})).mockResolvedValueOnce(new Response([
      { type: "start", request_id: "r", session_id: "s", timestamp: "2026-10-23T12:00:00Z" },
      { type: "done", request_id: "r", latency_ms: 1 },
    ].map(event => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`).join(""), {headers:{"Content-Type":"text/event-stream"}}));
    vi.stubGlobal("fetch", fetch);
    await managedSkillsApi.trial({skillPin:pin, sessionId:"s", message:"合成合并", attachmentRefs:["a","b"], outputFormats:["xlsx"], idempotencyKey:"table-trial", workbookPlan});
    await runBusinessTurn({message:"合成合并",sessionId:"s",history:[],attachmentRefs:["a","b"],skillSelection:{pin,output_format:"xlsx",title:"合并",workbook_plan:workbookPlan}});
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toMatchObject({workbookPlan,attachmentRefs:["a","b"],outputFormats:["xlsx"]});
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toMatchObject({skill_selection:{workbook_plan:workbookPlan,output_format:"xlsx"},attachment_refs:["a","b"]});
  });
  it("explains task budget exhaustion without suggesting a budget increase", () => {
    expect(skillReason("skill_run_budget_exceeded")).toBe("本次办公任务已达到模型调用次数上限，未生成可下载文件。请减少任务内容或拆分为多个任务。");
    expect(skillReason("skill_input_limit_exceeded")).toContain("减少附件");
  });
  it.each(["source_report", "table_processing", "instruction"])("accepts the explicit %s adapter while rejecting unknown adapters", async adapterKind => {
    const fetch = vi.fn().mockResolvedValueOnce(reply({ contractVersion: "available-managed-skills.v1", entries: [{ ...entry, adapterKind }] }))
      .mockResolvedValueOnce(reply({ contractVersion: "available-managed-skills.v1", entries: [{ ...entry, adapterKind: "unknown_report" }] }));
    vi.stubGlobal("fetch", fetch);
    expect((await availableManagedSkills())[0].adapterKind).toBe(adapterKind);
    await expect(availableManagedSkills()).rejects.toThrow("格式不正确");
  });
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
  it("distinguishes an empty catalog from disabled and unauthorized directories", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(reply({ contractVersion: "available-managed-skills.v1", entries: [] }))
      .mockResolvedValueOnce(reply({ detail: { code: "managed_skills_disabled" } }, 404))
      .mockResolvedValueOnce(reply({ detail: { code: "permission_denied" } }, 403)));
    expect(await availableManagedSkills()).toEqual([]);
    await expect(availableManagedSkills()).rejects.toMatchObject({ status: 404, code: "managed_skills_disabled" });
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
  it("only sends instruction model use approval when explicitly supplied", async () => {
    const fetch = vi.fn().mockImplementation(() => Promise.resolve(reply({})));
    vi.stubGlobal("fetch", fetch);
    await managedSkillsApi.publish(pin, 8, 4, "intranet_only");
    await managedSkillsApi.publish(pin, 8, 4, "configured_models");
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ skillPin: pin, expectedRevision: 8, expectedStateRevision: 4, modelUseScope: "intranet_only" });
    expect(JSON.parse(fetch.mock.calls[1][1].body).modelUseScope).toBe("configured_models");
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
