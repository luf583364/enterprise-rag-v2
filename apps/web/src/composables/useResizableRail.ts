import { computed, onBeforeUnmount, ref } from "vue";

interface ResizableRailOptions {
  storageKey: string;
  cssVar: string;
  defaultWidth: number;
  minWidth: number;
  maxWidth: number;
  collapsedWidth?: number;
}

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, Math.round(value)));
}

function readStoredWidth(options: ResizableRailOptions): number {
  if (typeof window === "undefined") return options.defaultWidth;
  const value = Number(window.localStorage.getItem(options.storageKey));
  return Number.isFinite(value) && value > 0
    ? clamp(value, options.minWidth, options.maxWidth)
    : options.defaultWidth;
}

export function useResizableRail(options: ResizableRailOptions) {
  const width = ref(readStoredWidth(options));
  const collapsedKey = `${options.storageKey}:collapsed`;
  const collapsed = ref(options.collapsedWidth !== undefined && typeof window !== "undefined" &&
    window.localStorage.getItem(collapsedKey) === "true");
  const visibleWidth = computed(() => collapsed.value ? options.collapsedWidth! : width.value);
  let removeListeners: (() => void) | null = null;

  const style = computed<Record<string, string>>(() => ({
    [options.cssVar]: `${visibleWidth.value}px`,
  }));

  function persist(): void {
    window.localStorage.setItem(options.storageKey, String(width.value));
    if (options.collapsedWidth !== undefined) {
      window.localStorage.setItem(collapsedKey, String(collapsed.value));
    }
  }

  function setWidth(next: number): void {
    if (options.collapsedWidth !== undefined && next < (options.minWidth + options.collapsedWidth) / 2) {
      collapsed.value = true;
      return;
    }
    collapsed.value = false;
    width.value = clamp(next, options.minWidth, options.maxWidth);
  }

  function toggleCollapsed(): void {
    if (options.collapsedWidth === undefined) return;
    collapsed.value = !collapsed.value;
    persist();
  }

  function cleanup(): void {
    removeListeners?.();
    removeListeners = null;
    document.body.classList.remove("is-resizing-rail");
  }

  function startResize(event: PointerEvent): void {
    event.preventDefault();
    cleanup();

    const startX = event.clientX;
    const startWidth = visibleWidth.value;
    document.body.classList.add("is-resizing-rail");

    const onMove = (moveEvent: PointerEvent) => {
      setWidth(startWidth + moveEvent.clientX - startX);
    };
    const onUp = () => {
      persist();
      cleanup();
    };

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp, { once: true });
    window.addEventListener("pointercancel", onUp, { once: true });
    removeListeners = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
  }

  function resizeBy(delta: number): void {
    if (options.collapsedWidth !== undefined &&
      ((collapsed.value && delta > 0) || (!collapsed.value && width.value === options.minWidth && delta < 0))) {
      toggleCollapsed();
      return;
    }
    if (collapsed.value) return;
    setWidth(width.value + delta);
    persist();
  }

  onBeforeUnmount(cleanup);

  return {
    width,
    visibleWidth,
    collapsed,
    toggleCollapsed,
    style,
    resizeBy,
    startResize,
  };
}
