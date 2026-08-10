import { computed, onBeforeUnmount, ref } from "vue";

interface ResizableRailOptions {
  storageKey: string;
  cssVar: string;
  defaultWidth: number;
  minWidth: number;
  maxWidth: number;
}

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, Math.round(value)));
}

function readStoredWidth(options: ResizableRailOptions): number {
  if (typeof window === "undefined") return options.defaultWidth;
  const value = Number(window.localStorage.getItem(options.storageKey));
  return Number.isFinite(value)
    ? clamp(value, options.minWidth, options.maxWidth)
    : options.defaultWidth;
}

export function useResizableRail(options: ResizableRailOptions) {
  const width = ref(readStoredWidth(options));
  let removeListeners: (() => void) | null = null;

  const style = computed<Record<string, string>>(() => ({
    [options.cssVar]: `${width.value}px`,
  }));

  function persist(): void {
    window.localStorage.setItem(options.storageKey, String(width.value));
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
    const startWidth = width.value;
    document.body.classList.add("is-resizing-rail");

    const onMove = (moveEvent: PointerEvent) => {
      width.value = clamp(
        startWidth + moveEvent.clientX - startX,
        options.minWidth,
        options.maxWidth,
      );
    };
    const onUp = () => {
      persist();
      cleanup();
    };

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp, { once: true });
    removeListeners = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
  }

  function resizeBy(delta: number): void {
    width.value = clamp(width.value + delta, options.minWidth, options.maxWidth);
    persist();
  }

  onBeforeUnmount(cleanup);

  return {
    width,
    style,
    resizeBy,
    startResize,
  };
}
