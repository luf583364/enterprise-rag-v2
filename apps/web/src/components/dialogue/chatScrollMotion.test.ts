import { afterEach, describe, expect, it, vi } from "vitest";
import { createChatScrollMotion } from "./chatScrollMotion";

function viewport() {
  let now = 0;
  let id = 0;
  const frames = new Map<number, FrameRequestCallback>();
  vi.stubGlobal("requestAnimationFrame", (fn: FrameRequestCallback) => {
    frames.set(++id, fn);
    return id;
  });
  vi.stubGlobal("cancelAnimationFrame", (key: number) => frames.delete(key));
  const el = { scrollTop: 0, scrollHeight: 1000, clientHeight: 500 };
  function advance(n = 1) {
    for (let i = 0; i < n; i++) {
      now += 16;
      const callbacks = [...frames.values()];
      frames.clear();
      callbacks.forEach(fn => fn(now));
    }
  }
  return { el, node: el as HTMLElement, frames, advance, motion: createChatScrollMotion() };
}

describe("desktop chat scroll", () => {
  afterEach(() => { vi.unstubAllGlobals(); });

  it("retargets a single frame and settles without overshoot", () => {
    const { el, node, frames, advance, motion } = viewport();
    motion.follow(node);
    advance(3);
    expect(el.scrollTop).toBeGreaterThan(0);
    expect(el.scrollTop).toBeLessThan(500);
    for (let i = 0; i < 100; i++) {
      const previous = el.scrollTop;
      if (i < 10) {
        el.scrollHeight += 10;
        motion.follow(node);
        expect(frames.size).toBe(1);
      }
      advance();
      expect(el.scrollTop).toBeGreaterThanOrEqual(previous);
      expect(el.scrollTop).toBeLessThanOrEqual(el.scrollHeight - 500);
    }
    expect(el.scrollTop).toBe(600);
    expect(frames.size).toBe(0);
  });

  it("cedes to the wheel, reverses immediately and cancels all pending writes", () => {
    const { el, node, frames, advance, motion } = viewport();
    motion.follow(node);
    advance(12);
    const before = el.scrollTop;
    motion.scrollBy(node, -100);
    motion.scrollBy(node, -100);
    expect(motion.following).toBe(false);
    advance(2);
    const reading = el.scrollTop;
    expect(reading).toBeLessThan(before);
    motion.scrollBy(node, 40);
    advance();
    expect(el.scrollTop).toBeGreaterThan(reading);
    motion.stop();
    const stopped = el.scrollTop;
    advance(100);
    expect(el.scrollTop).toBe(stopped);
    expect(frames.size).toBe(0);
  });
});
