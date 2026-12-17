import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createTypewriter } from "./typewriter";

describe("createTypewriter", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("paces short replies and catches up on bursts without splitting emoji", async () => {
    const chunks: string[] = [];
    const writer = createTypewriter(chunk => chunks.push(chunk), { adaptive: true, charsPerTick: 8, intervalMs: 32 });
    writer.push("好🙂");
    vi.advanceTimersByTime(64);
    expect(chunks).toEqual(["好", "🙂"]);
    writer.push("文".repeat(400));
    const drained = writer.drain();
    vi.advanceTimersByTime(32);
    expect(chunks[2]).toHaveLength(8);
    vi.advanceTimersByTime(5000);
    await drained;
    expect(chunks.at(-1)).toBe("文");
    expect(chunks.join("")).toBe("好🙂" + "文".repeat(400));
  });

  it("reveals pushed text gradually, in order, without dropping characters", () => {
    const revealed: string[] = [];
    const typewriter = createTypewriter((text) => revealed.push(text), {
      charsPerTick: 2,
      intervalMs: 10,
    });

    typewriter.push("hello world");
    expect(revealed.join("")).toBe("");

    vi.advanceTimersByTime(10);
    expect(revealed.join("")).toBe("he");

    vi.advanceTimersByTime(1000);
    expect(revealed.join("")).toBe("hello world");
  });

  it("combines chunks pushed before the next tick in arrival order", () => {
    const revealed: string[] = [];
    const typewriter = createTypewriter((text) => revealed.push(text), {
      charsPerTick: 3,
      intervalMs: 10,
    });

    typewriter.push("ab");
    typewriter.push("cdef");
    vi.advanceTimersByTime(1000);

    expect(revealed.join("")).toBe("abcdef");
  });

  it("keeps emoji intact at the reveal boundary", () => {
    const chunks: string[] = [];
    const writer = createTypewriter(chunk => chunks.push(chunk), { charsPerTick: 1 });
    writer.push("😀中文");
    vi.runAllTimers();
    expect(chunks).toEqual(["😀", "中", "文"]);
  });

  it("drain() preserves the configured reveal pace until the buffer is empty", async () => {
    const revealed: string[] = [];
    const typewriter = createTypewriter((text) => revealed.push(text), {
      charsPerTick: 2,
      intervalMs: 10,
    });

    typewriter.push("hello");
    let drained = false;
    const completion = typewriter.drain().then(() => {
      drained = true;
    });

    await vi.advanceTimersByTimeAsync(10);
    expect(revealed.join("")).toBe("he");
    expect(drained).toBe(false);

    await vi.advanceTimersByTimeAsync(20);
    await completion;
    expect(revealed.join("")).toBe("hello");
    expect(drained).toBe(true);
  });

  it("finish() flushes the remaining buffer immediately and stops the timer", () => {
    const revealed: string[] = [];
    const typewriter = createTypewriter((text) => revealed.push(text), {
      charsPerTick: 2,
      intervalMs: 10,
    });

    typewriter.push("hello world");
    vi.advanceTimersByTime(10); // reveals "he", leaves "llo world" queued

    typewriter.finish();
    expect(revealed.join("")).toBe("hello world");

    const callsAfterFinish = revealed.length;
    vi.advanceTimersByTime(1000);
    expect(revealed.length).toBe(callsAfterFinish);
  });

  it("finish() on an empty queue is a no-op", () => {
    const revealed: string[] = [];
    const typewriter = createTypewriter((text) => revealed.push(text));
    typewriter.finish();
    expect(revealed).toHaveLength(0);
  });

  it("cancel() discards the remaining buffer and stops the timer", () => {
    const revealed: string[] = [];
    const typewriter = createTypewriter((text) => revealed.push(text), {
      charsPerTick: 2,
      intervalMs: 10,
    });

    typewriter.push("hello world");
    vi.advanceTimersByTime(10); // reveals "he"

    typewriter.cancel();
    vi.advanceTimersByTime(1000);

    expect(revealed.join("")).toBe("he");
  });

  it("push() after finish() starts a fresh reveal cycle", () => {
    const revealed: string[] = [];
    const typewriter = createTypewriter((text) => revealed.push(text), {
      charsPerTick: 2,
      intervalMs: 10,
    });

    typewriter.push("ab");
    typewriter.finish();
    expect(revealed.join("")).toBe("ab");

    typewriter.push("cd");
    vi.advanceTimersByTime(10);
    expect(revealed.join("")).toBe("abcd");
  });
});
