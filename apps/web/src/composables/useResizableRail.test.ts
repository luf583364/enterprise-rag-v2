import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useResizableRail } from "./useResizableRail";

const unmount = vi.hoisted(() => [] as (() => void)[]);
vi.mock("vue", async load => ({
  ...await load<typeof import("vue")>(),
  onBeforeUnmount: (cleanup: () => void) => unmount.push(cleanup),
}));
let events: EventTarget;
let storage: Map<string, string>;
let resizing: Set<string>;
const base = { storageKey: "test-rail", cssVar: "--test-width", defaultWidth: 220, minWidth: 196, maxWidth: 300 };
function pointer(type: string, clientX = 0) {
  return Object.assign(new Event(type, { cancelable: true }), { clientX });
}
beforeEach(() => {
  events = new EventTarget(); storage = new Map(); resizing = new Set();
  vi.stubGlobal("window", {
    localStorage: { getItem: (key: string) => storage.get(key) ?? null, setItem: (key: string, value: string) => storage.set(key, value) },
    addEventListener: events.addEventListener.bind(events), removeEventListener: events.removeEventListener.bind(events),
  });
  vi.stubGlobal("document", { body: { classList: {
    add: (name: string) => resizing.add(name), remove: (name: string) => resizing.delete(name),
  } } });
});
afterEach(() => { unmount.splice(0).forEach(cleanup => cleanup()); vi.unstubAllGlobals(); });

describe("resizable rail", () => {
  it("uses the intended default for absent/invalid preferences and keeps non-collapsible callers bounded", () => {
    for (const value of [undefined, "", "NaN", "-10"]) {
      if (value === undefined) storage.delete(base.storageKey); else storage.set(base.storageKey, value);
      expect(useResizableRail(base).width.value).toBe(220);
    }
    const rail = useResizableRail(base);
    rail.startResize(pointer("pointerdown", 300) as PointerEvent);
    events.dispatchEvent(pointer("pointermove", 0)); events.dispatchEvent(pointer("pointerup"));
    expect(rail.visibleWidth.value).toBe(196); expect(rail.collapsed.value).toBe(false);
    expect(storage.has("test-rail:collapsed")).toBe(false);
  });
  it("snaps closed on drag, remembers expanded width, and restores both preferences after reload", () => {
    const rail = useResizableRail({ ...base, collapsedWidth: 64 });
    rail.startResize(pointer("pointerdown", 300) as PointerEvent);
    events.dispatchEvent(pointer("pointermove", 100)); events.dispatchEvent(pointer("pointerup"));
    expect(rail.visibleWidth.value).toBe(64); expect(rail.width.value).toBe(220);
    expect(rail.style.value[base.cssVar]).toBe("64px");
    const restored = useResizableRail({ ...base, collapsedWidth: 64 });
    expect(restored.collapsed.value).toBe(true);
    restored.toggleCollapsed(); expect(restored.visibleWidth.value).toBe(220);
    expect(storage.get("test-rail:collapsed")).toBe("false");
  });
  it("supports reversing a drag and reopening by dragging the compact edge", () => {
    const rail = useResizableRail({ ...base, collapsedWidth: 64 });
    rail.startResize(pointer("pointerdown", 300) as PointerEvent);
    events.dispatchEvent(pointer("pointermove", 100)); expect(rail.collapsed.value).toBe(true);
    events.dispatchEvent(pointer("pointermove", 350)); expect(rail.visibleWidth.value).toBe(270);
    events.dispatchEvent(pointer("pointerup")); rail.toggleCollapsed();
    rail.startResize(pointer("pointerdown", 100) as PointerEvent);
    events.dispatchEvent(pointer("pointermove", 300)); events.dispatchEvent(pointer("pointerup"));
    expect(rail.collapsed.value).toBe(false); expect(rail.visibleWidth.value).toBe(264);
  });
  it("supports keyboard collapse/restore and cleans up cancelled or unmounted drags", () => {
    const rail = useResizableRail({ ...base, defaultWidth: 196, collapsedWidth: 64 });
    rail.resizeBy(-16); expect(rail.visibleWidth.value).toBe(64);
    rail.resizeBy(16); expect(rail.visibleWidth.value).toBe(196);
    rail.startResize(pointer("pointerdown", 100) as PointerEvent);
    expect(resizing.has("is-resizing-rail")).toBe(true);
    events.dispatchEvent(pointer("pointercancel"));
    events.dispatchEvent(pointer("pointermove", 200)); expect(rail.visibleWidth.value).toBe(196);
    expect(resizing.size).toBe(0);
    rail.startResize(pointer("pointerdown", 100) as PointerEvent);
    unmount.splice(0).forEach(cleanup => cleanup());
    events.dispatchEvent(pointer("pointermove", 300)); expect(rail.visibleWidth.value).toBe(196);
    expect(resizing.size).toBe(0);
  });
});
