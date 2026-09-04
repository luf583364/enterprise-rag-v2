import assert from "node:assert/strict";
import test from "node:test";

import { restoreWindowBounds } from "../src/desktop/window-state.mjs";

const displays = [{ x: 0, y: 0, width: 1920, height: 1040 }];

test("restores a visible saved window", () => {
  assert.deepEqual(
    restoreWindowBounds({ x: 120, y: 80, width: 1300, height: 820 }, displays),
    { x: 120, y: 80, width: 1300, height: 820 },
  );
});

test("recenters a window saved outside all current displays", () => {
  assert.deepEqual(
    restoreWindowBounds({ x: 9000, y: 5000, width: 1200, height: 800 }, displays),
    { x: 240, y: 70, width: 1440, height: 900 },
  );
});

test("falls back safely when saved state is malformed", () => {
  assert.deepEqual(restoreWindowBounds({ width: "wide" }, []), { width: 1440, height: 900 });
});

test("clamps a partially visible or oversized window into its display", () => {
  assert.deepEqual(
    restoreWindowBounds({ x: 1840, y: 960, width: 2200, height: 1400 }, displays),
    { x: 0, y: 0, width: 1920, height: 1040 },
  );
});
