import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import ConsoleRefreshButton from "./ConsoleRefreshButton.vue";
import source from "./ConsoleRefreshButton.vue?raw";

describe("ConsoleRefreshButton", () => {
  it("renders one consistent accessible refresh action", async () => {
    const html = await renderToString(h(ConsoleRefreshButton));

    expect(html).toContain('class="console-refresh-button"');
    expect(html).toContain('aria-label="刷新"');
    expect(html).toContain("刷新");
  });

  it("blocks duplicate requests and exposes the loading state", async () => {
    const html = await renderToString(h(ConsoleRefreshButton, { loading: true }));

    expect(html).toContain("disabled");
    expect(html).toContain('aria-busy="true"');
    expect(html).toContain('aria-label="刷新中"');
    expect(html).toContain("刷新中");
    expect(html).toContain("spinning");
  });

  it("keeps focus visible and respects reduced-motion preferences", () => {
    expect(source).toContain(".console-refresh-button:focus-visible");
    expect(source).toContain("@media (prefers-reduced-motion: reduce)");
    expect(source).toContain("min-width: 88px");
    expect(source).toContain("min-height: 36px");
  });
});
