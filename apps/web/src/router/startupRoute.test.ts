import { describe, expect, it } from "vitest";

import routerSource from "./index.ts?raw";
import viteConfigSource from "../../vite.config.ts?raw";

describe("frontend startup route", () => {
  it("opens the login page by default during dev startup", () => {
    expect(viteConfigSource).toContain('open: "/login"');
  });

  it("keeps /login as a visible page even when an API key already exists", () => {
    expect(routerSource).toContain("if (isLogin) return true;");
    expect(routerSource).not.toContain('return safeRedirect(to.query.redirect) ?? "/";');
  });
});
