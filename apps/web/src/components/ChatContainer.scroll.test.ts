import { effectScope, nextTick, reactive, type Ref } from "vue";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ChatMessage } from "@/stores/chat";

vi.mock("vue", async original => ({ ...(await original<typeof import("vue")>()),
  onMounted: vi.fn(), onBeforeUnmount: vi.fn(), useSSRContext: () => ({ modules: new Set() }) }));
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ user: null }) }));
import ChatContainer from "./ChatContainer.vue";

interface Bindings {
  scrollRef: Ref<HTMLElement | null>;
  updateScrollState(): void;
  pauseFollowing(): void;
  scrollToBottom(behavior?: ScrollBehavior): void;
  scrollToBottomIfNeeded(force?: boolean): Promise<void>;
  setMessageElement(id: string, element: Element | null): void;
}
const scopes: ReturnType<typeof effectScope>[] = [];
afterEach(() => { scopes.splice(0).forEach(scope => scope.stop()); vi.unstubAllGlobals(); });
function mounted() {
  vi.stubGlobal("window", { getSelection: () => null, matchMedia: () => ({ matches: true }), innerWidth: 1440 });
  const props = reactive({ sessionId: "session", messages: [{ id: "answer", role: "assistant", content: "answer",
    status: "streaming", citations: [] }] as ChatMessage[], submitting: true, readingPaused: false, focusMessageId: undefined as string | undefined });
  const scope = effectScope(); scopes.push(scope);
  const bindings = scope.run(() => (ChatContainer as unknown as {
    setup(props: object, context: { expose(): void; emit(): void }): Bindings;
  }).setup(props, { expose() {}, emit() {} }))!;
  const element = { scrollTop: 800, scrollHeight: 1000, clientHeight: 200,
    getBoundingClientRect: () => ({ top: 0 }), scrollTo: vi.fn() };
  bindings.scrollRef.value = element as unknown as HTMLElement;
  bindings.updateScrollState();
  return { props, bindings, element };
}
async function flush() { await nextTick(); await nextTick(); }

describe("manual reading position during streaming", () => {
  it("continues following after layout shrink clamps the position to the new bottom", async () => {
    const { props, bindings, element } = mounted();
    element.scrollHeight = 600;
    element.scrollTop = 400;
    bindings.updateScrollState();
    element.scrollHeight = 900;
    props.messages[0]!.content += " more output";
    await flush();
    expect(element.scrollTo).toHaveBeenLastCalledWith({ top: 900, behavior: "auto" });
  });
  it("locates a persisted notification target once and keeps later results from snapping back", async () => {
    const { props, bindings, element } = mounted();
    class Target { getBoundingClientRect() { return { top: 30 }; } }
    vi.stubGlobal("HTMLElement", Target);
    bindings.setMessageElement("answer", new Target() as unknown as Element);
    props.messages[0]!.persistedMessageId = "saved-answer";
    props.focusMessageId = "saved-answer";
    await flush();
    expect(element.scrollTo).toHaveBeenLastCalledWith({ top: 774, behavior: "auto" });
    element.scrollTo.mockClear();
    await bindings.scrollToBottomIfNeeded(true);
    props.messages.push({ id: "later", role: "assistant", content: "later", status: "complete", citations: [] });
    await flush();
    expect(element.scrollTo).not.toHaveBeenCalled();
    bindings.scrollToBottom("auto");
    expect(element.scrollTo).toHaveBeenCalledWith({ top: 1000, behavior: "auto" });
  });
  it("does not pull a small touch/scrollbar movement back to the bottom on progress or completion", async () => {
    const { props, bindings, element } = mounted();
    element.scrollTop = 770; bindings.updateScrollState();
    props.messages[0]!.content += " more output";
    await flush();
    props.messages[0]!.status = "complete";
    await flush();
    expect(element.scrollTo).not.toHaveBeenCalled();
    expect(element.scrollTop).toBe(770);
  });
  it("does not force a reader back down when history completion adds a message", async () => {
    const { props, bindings, element } = mounted();
    element.scrollTop = 300; bindings.updateScrollState();
    props.messages.push({ id: "next", role: "assistant", content: "done", status: "complete", citations: [] });
    await flush();
    expect(element.scrollTo).not.toHaveBeenCalled();
  });
  it("keeps an explicit process-reading pause until the reader requests the latest output", async () => {
    const { props, bindings, element } = mounted();
    bindings.pauseFollowing();
    props.messages[0]!.executionProgress = { schema_version: "execution-task-progress.v2", request_id: "request",
      agent_run_id: "run", sequence: 1, plan_revision: 0, status: "running", phase: "execution", nodes: [] };
    await flush();
    props.messages[0]!.executionProgress.sequence += 1;
    props.messages[0]!.status = "complete";
    props.messages[0]!.executionProgress.status = "completed";
    await flush();
    expect(element.scrollTo).not.toHaveBeenCalled();
    bindings.scrollToBottom("auto");
    expect(element.scrollTo).toHaveBeenCalledWith({ top: 1000, behavior: "auto" });
  });
  it("resumes following when the reader manually returns to the bottom", async () => {
    const { props, bindings, element } = mounted();
    element.scrollTop = 770; bindings.updateScrollState();
    element.scrollTop = 800; bindings.updateScrollState();
    props.messages[0]!.content += " new output";
    await flush();
    expect(element.scrollTo).toHaveBeenCalledWith({ top: 1000, behavior: "auto" });
  });
});
