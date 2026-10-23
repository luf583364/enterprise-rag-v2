import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { effectScope, reactive, ref } from "vue";
import type { ChatMessage } from "@/stores/chat";
import { useStreamingText } from "./useStreamingText";

describe("streaming text presentation", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal("window", { matchMedia: () => ({ matches: false }) });
  });
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  function setup(content = "", status: ChatMessage["status"] = "streaming") {
    const message = reactive({ id: "answer-a", content, status });
    const enabled = ref(true);
    const scope = effectScope();
    const view = scope.run(() => useStreamingText(() => message, () => enabled.value))!;
    return { message, enabled, scope, ...view };
  }

  it("paces a burst and drains its tail after done without changing the stored answer", () => {
    const view = setup();
    view.message.content = "这是第一段正文。\n\n这是第二段正文。";
    view.message.status = "complete";
    expect(view.text.value).toBe("");
    expect(view.isRevealing.value).toBe(true);
    vi.advanceTimersByTime(20);
    expect(view.text.value).toBe("这是第");
    expect(view.message.content).toContain("第二段");
    vi.runAllTimers();
    expect(view.text.value).toBe(view.message.content);
    expect(view.isRevealing.value).toBe(false);
    view.scope.stop();
  });

  it("keeps multiple bursts ordered and complete", () => {
    const view = setup();
    view.message.content = "第一部分";
    vi.advanceTimersByTime(20);
    view.message.content += "第二部分";
    vi.runAllTimers();
    expect(view.text.value).toBe("第一部分第二部分");
    view.scope.stop();
  });

  it("renders restored history immediately without replay", () => {
    const view = setup("已保存的历史回答", "complete");
    expect(view.text.value).toBe(view.message.content);
    expect(vi.getTimerCount()).toBe(0);
    view.scope.stop();
  });

  it.each([true, false])("handles a completed burst before mounting; active=%s", active => {
    const message = { id: 'burst', content: '完整正文在首帧前已经接收', status: 'complete' as const };
    const scope = effectScope();
    const view = scope.run(() => useStreamingText(() => message, () => active, true))!;
    expect(view.text.value).toBe(active ? '' : message.content);
    expect(view.isRevealing.value).toBe(active);
    vi.advanceTimersByTime(20);
    if (active) expect(view.text.value).toBe('完整正');
    expect(message.content).toBe('完整正文在首帧前已经接收');
    vi.runAllTimers();
    expect(view.text.value).toBe(message.content);
    scope.stop();
  });

  it.each(["error", "replacement", "identity", "inactive"])("cancels stale text on %s", reason => {
    const view = setup();
    view.message.content = "原始回答内容正在逐字显示";
    vi.advanceTimersByTime(20);
    if (reason === "error") view.message.status = "error";
    if (reason === "replacement") view.message.content = "纠正后的安全说明";
    if (reason === "identity") Object.assign(view.message, { id: "answer-b", content: "其他会话的内容" });
    if (reason === "inactive") view.enabled.value = false;
    expect(view.text.value).toBe(view.message.content);
    vi.runAllTimers();
    expect(view.text.value).toBe(view.message.content);
    view.scope.stop();
  });

  it("honors reduced motion and cancels timers when unmounted", () => {
    const view = setup();
    view.message.content = "缓冲中的正文";
    view.scope.stop();
    expect(vi.getTimerCount()).toBe(0);
    vi.stubGlobal("window", { matchMedia: () => ({ matches: true }) });
    const reduced = setup();
    reduced.message.content = "直接显示正文";
    expect(reduced.text.value).toBe(reduced.message.content);
    expect(vi.getTimerCount()).toBe(0);
    reduced.scope.stop();
  });
});
