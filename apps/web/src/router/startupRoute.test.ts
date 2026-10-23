import { describe, expect, it } from "vitest";

import routerSource from "./index.ts?raw";
import viteConfigSource from "../../vite.config.ts?raw";

describe("frontend startup route", () => {
  it("opens the login page by default during dev startup", () => {
    expect(viteConfigSource).toContain('? false : "/login"');
    expect(viteConfigSource).toContain('VITE_DEV_NO_OPEN === "1"');
  });

  it("restores the database session and redirects authenticated users away from login", () => {
    expect(routerSource).toContain("await auth.initialize()");
    expect(routerSource).toContain('if (to.name === "login")');
    expect(routerSource).toContain("if (!auth.isAuthenticated) return true");
    expect(routerSource).toContain('auth.user?.must_change_password ? "/change-password" : loginRedirectTarget(to.query.redirect)');
    expect(routerSource).not.toContain("hasUsableApiKey");
  });

  it("uses server-issued capabilities for protected console routes", () => {
    expect(routerSource).toContain("requiredAnyCapabilities");
    expect(routerSource).toContain("auth.hasCapability(key)");
    expect(routerSource).not.toContain("auth.isAdmin");
    expect(routerSource).not.toContain("requiresAdmin");
  });

});
