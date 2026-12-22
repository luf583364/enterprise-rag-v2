export interface TypewriterHandle {
  push(chunk: string): void;
  /** Wait until all buffered text has been revealed at the configured pace. */
  drain(): Promise<void>;
  finish(): void;
  cancel(): void;
}

export interface TypewriterOptions {
  charsPerTick?: number;
  intervalMs?: number;
  /** Short deltas appear one character at a time. Bursts catch up in bounded steps. */
  adaptive?: boolean;
}

const DEFAULT_CHARS_PER_TICK = 3;
const DEFAULT_INTERVAL_MS = 20;

/** Client-side reveal pacing for SSE answer_delta chunks.
 *
 * SSE frames may arrive in network-speed bursts. This reveals their text at
 * a steady pace; the queue keeps ticking after transport completion. Use
 * drain() to await that tail, finish() to show it immediately, or cancel()
 * when its owner is replaced or disposed. */
export function createTypewriter(
  onReveal: (text: string) => void,
  options: TypewriterOptions = {},
): TypewriterHandle {
  const charsPerTick = Math.max(1, options.charsPerTick ?? DEFAULT_CHARS_PER_TICK);
  const intervalMs = Math.max(1, options.intervalMs ?? DEFAULT_INTERVAL_MS);

  let queue = "";
  let timer: ReturnType<typeof setInterval> | null = null;
  let drainWaiters: Array<() => void> = [];

  function resolveDrainWaiters(): void {
    const waiters = drainWaiters;
    drainWaiters = [];
    for (const resolve of waiters) resolve();
  }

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
    // Never reveal half of a UTF-16 surrogate pair (for example an emoji).
    const count = options.adaptive ? Math.min(charsPerTick, Math.ceil(queue.length / 38)) : charsPerTick;
    const last = queue.charCodeAt(count - 1);
    const end = last >= 0xd800 && last <= 0xdbff ? count + 1 : count;
    const next = queue.slice(0, end);
    queue = queue.slice(end);
    onReveal(next);
    if (!queue) {
      stopTimer();
      resolveDrainWaiters();
    }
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
    drain(): Promise<void> {
      if (!queue) {
        stopTimer();
        return Promise.resolve();
      }
      ensureTimer();
      return new Promise((resolve) => drainWaiters.push(resolve));
    },
    finish(): void {
      stopTimer();
      if (queue) {
        const remaining = queue;
        queue = "";
        onReveal(remaining);
      }
      resolveDrainWaiters();
    },
    cancel(): void {
      stopTimer();
      queue = "";
      resolveDrainWaiters();
    },
  };
}
