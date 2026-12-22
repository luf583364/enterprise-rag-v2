import { computed, onScopeDispose, ref, watch } from "vue";
import type { ChatMessage } from "@/stores/chat";
import { createTypewriter, type TypewriterOptions } from "@/utils/typewriter";

/** Pace the visible text without delaying SSE state, persistence, or error handling. */
export function useStreamingText(
  message: () => Pick<ChatMessage, "id" | "content" | "status">,
  enabled: () => boolean,
  revealInitial = false,
  pace?: TypewriterOptions,
) {
  const initial = message().content;
  const motionPreference = typeof window !== "undefined" ? window.matchMedia?.("(prefers-reduced-motion: reduce)") : undefined;
  const animateInitial = revealInitial && enabled() && motionPreference && !motionPreference.matches;
  const text = ref(animateInitial ? '' : initial);
  let received = initial;
  const desktop = typeof window !== "undefined" && window.matchMedia?.("(min-width: 900px)").matches;
  const writer = createTypewriter(chunk => { text.value += chunk; },
    pace ?? (desktop ? { adaptive: true, charsPerTick: 8, intervalMs: 32 } : undefined));
  // A network burst can finish before Vue mounts the streamed summary.
  if (animateInitial) writer.push(initial);

  watch(() => [message().id, message().content, message().status, enabled()] as const,
    ([id, content, status, allowed], [previousId, , previousStatus]) => {
      const continuing = status === "streaming" || previousStatus === "streaming" || text.value !== received;
      if (id !== previousId || !allowed || !continuing || status === "error" ||
          !motionPreference || motionPreference.matches ||
          !content.startsWith(received)) {
        writer.cancel();
        text.value = content;
      } else {
        writer.push(content.slice(received.length));
      }
      received = content;
    }, { flush: "sync" });

  function onMotionChange() {
    if (motionPreference?.matches) writer.finish();
  }
  const isRevealing = computed(() => text.value !== message().content);
  watch(isRevealing, (active, _, onCleanup) => {
    if (!active) return;
    motionPreference?.addEventListener?.("change", onMotionChange);
    onCleanup(() => motionPreference?.removeEventListener?.("change", onMotionChange));
  }, { immediate: true });
  onScopeDispose(() => writer.cancel());
  return { text, isRevealing };
}
