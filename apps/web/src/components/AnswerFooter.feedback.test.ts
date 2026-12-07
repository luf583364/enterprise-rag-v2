import { effectScope, nextTick, reactive, type Ref } from "vue";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ChatMessage } from "@/stores/chat";
import type { MessageFeedbackState } from "@shared/message-feedback";
import { sessionsApi, SessionsApiError } from "@/api/sessions";

vi.mock("vue", async original => ({
  ...await original<typeof import("vue")>(),
  onBeforeUnmount: vi.fn(), useSSRContext: () => ({ modules: new Set() }),
}));
import AnswerFooter from "./AnswerFooter.vue";

interface Bindings {
  feedback: Ref<string | null>; feedbackMode: Ref<string>; feedbackError: Ref<string>;
  feedbackCorrection: Ref<string>; mark(value: "like" | "dislike"): Promise<void>;
  submitFeedback(value: "dislike"): Promise<void>;
}
const scopes: ReturnType<typeof effectScope>[] = [];
const state = (value: "like" | "dislike" | "withdrawn", revision = 1): MessageFeedbackState => ({
  enabled: true, feedback: { feedback_id: "f1", revision, value, reason: null, correction: "", updated_at: "2026-10-22T00:00:00Z" },
});
async function settle() { await nextTick(); await Promise.resolve(); await nextTick(); }
function mount() {
  const props = reactive({ sessionId: "s1", message: { id: "m1", persistedMessageId: "m1", requestId: "r1",
    role: "assistant", status: "complete", content: "Public synthetic answer", citations: [] } as ChatMessage });
  const scope = effectScope(); scopes.push(scope);
  const bindings = scope.run(() => (AnswerFooter as unknown as {
    setup(p: typeof props, context: { expose(): void }): Bindings;
  }).setup(props, { expose() {} }))!;
  return { props, bindings };
}
beforeEach(() => {
  vi.spyOn(sessionsApi, "feedback").mockResolvedValue({ enabled: true, feedback: null });
  vi.spyOn(sessionsApi, "saveFeedback");
  vi.spyOn(sessionsApi, "listMessages").mockResolvedValue([]);
});
afterEach(() => { scopes.splice(0).forEach(scope => scope.stop()); vi.restoreAllMocks(); });

describe("persisted employee feedback", () => {
  it("restores saved feedback and uses the current revision when withdrawing", async () => {
    vi.mocked(sessionsApi.feedback).mockResolvedValue(state("dislike", 3));
    vi.mocked(sessionsApi.saveFeedback).mockResolvedValue(state("withdrawn", 4));
    const { bindings: b } = mount(); await settle();
    expect(b.feedback.value).toBe("dislike");
    await b.mark("dislike");
    expect(sessionsApi.saveFeedback).toHaveBeenCalledWith("s1", "m1", {
      expected_revision: 3, value: "withdrawn", reason: null, correction: "",
    });
    expect(b.feedback.value).toBeNull();
  });
  it("keeps the last saved state on failed writes and restores concurrent edits on conflict", async () => {
    vi.mocked(sessionsApi.feedback).mockResolvedValue(state("like", 2));
    const { bindings: b } = mount(); await settle();
    vi.mocked(sessionsApi.saveFeedback).mockRejectedValueOnce(new SessionsApiError("unavailable", 503));
    await b.mark("dislike");
    expect(b.feedback.value).toBe("like"); expect(b.feedbackError.value).toContain("保存失败");
    vi.mocked(sessionsApi.feedback).mockResolvedValue(state("dislike", 3));
    vi.mocked(sessionsApi.saveFeedback).mockRejectedValueOnce(new SessionsApiError("conflict", 409));
    await b.mark("dislike");
    expect(b.feedback.value).toBe("dislike"); expect(b.feedbackError.value).toContain("其他页面更新");
  });
  it("does not apply a late response from a different session", async () => {
    let resolve!: (value: MessageFeedbackState) => void;
    vi.mocked(sessionsApi.feedback).mockReturnValueOnce(new Promise(done => { resolve = done; }));
    const { bindings: b, props } = mount();
    props.sessionId = "s2"; props.message.id = "m2"; props.message.persistedMessageId = "m2";
    await settle(); resolve(state("dislike")); await settle();
    expect(b.feedback.value).toBeNull(); expect(b.feedbackMode.value).toBe("saved");
  });
  it("retains explicit page-only marking when disabled, and never pretends network failures are saved", async () => {
    vi.mocked(sessionsApi.feedback).mockResolvedValueOnce({ enabled: false, feedback: null });
    const { bindings: b, props } = mount(); await settle(); await b.mark("like");
    expect(b.feedbackMode.value).toBe("local"); expect(b.feedback.value).toBe("like");
    expect(sessionsApi.saveFeedback).not.toHaveBeenCalled();
    vi.mocked(sessionsApi.feedback).mockRejectedValue(new Error("offline"));
    props.message.id = "m2"; await settle(); await b.mark("dislike");
    expect(b.feedbackMode.value).toBe("unavailable"); expect(b.feedback.value).toBeNull();
    expect(sessionsApi.saveFeedback).not.toHaveBeenCalled();
    expect(b.feedbackError.value).toContain("未提交");
    vi.mocked(sessionsApi.feedback).mockResolvedValue({ enabled: true, feedback: null });
    vi.mocked(sessionsApi.saveFeedback).mockResolvedValue(state("dislike"));
    await b.mark("dislike");
    expect(b.feedback.value).toBe("dislike");
    expect(sessionsApi.listMessages).not.toHaveBeenCalled();
  });
});
