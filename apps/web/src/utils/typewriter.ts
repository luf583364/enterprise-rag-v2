export interface TypewriterHandle {
  push(chunk: string): void;
  finish(): void;
  cancel(): void;
}

export interface TypewriterOptions {
  charsPerTick?: number;
  intervalMs?: number;
}

const DEFAULT_CHARS_PER_TICK = 3;
const DEFAULT_INTERVAL_MS = 20;

/** Client-side reveal pacing for SSE answer_delta chunks.
 *
 * The backend computes the full answer before it ever starts sending, so
 * chunks land in a few network-speed bursts rather than a steady trickle
 * (see chat_service._stream_text). This smooths that bursty delivery into a
 * steady per-tick character reveal so the UI reads as real-time typing
 * regardless of how the chunks actually arrived. `finish()` must be called on
 * every stream exit (done/error/abort) or the tail of the answer stays
 * buffered and never renders. */
export function createTypewriter(
  onReveal: (text: string) => void,
  options: TypewriterOptions = {},
): TypewriterHandle {
  const charsPerTick = Math.max(1, options.charsPerTick ?? DEFAULT_CHARS_PER_TICK);
  const intervalMs = Math.max(1, options.intervalMs ?? DEFAULT_INTERVAL_MS);

  let queue = "";
  let timer: ReturnType<typeof setInterval> | null = null;

  function stopTimer(): void {
    if (timer !== null) {
      clearInterval(timer);
      timer = null;
    }
  }

  function tick(): void {
    if (!queue) {
      stopTimer();
      return;
    }
    const next = queue.slice(0, charsPerTick);
    queue = queue.slice(charsPerTick);
    onReveal(next);
  }

  function ensureTimer(): void {
    if (timer === null) {
      timer = setInterval(tick, intervalMs);
    }
  }

  return {
    push(chunk: string): void {
      if (!chunk) return;
      queue += chunk;
      ensureTimer();
    },
    finish(): void {
      stopTimer();
      if (queue) {
        const remaining = queue;
        queue = "";
        onReveal(remaining);
      }
    },
    cancel(): void {
      stopTimer();
      queue = "";
    },
  };
}
