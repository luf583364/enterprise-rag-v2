import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(fileURLToPath(new URL("./LoginView.vue", import.meta.url)), "utf-8");

describe("LoginView", () => {
  it("submits an actual username/password login and never asks for an API key", () => {
    expect(source).toContain("auth.login(username.value.trim(), password.value)");
    expect(source).toContain('autocomplete="username"');
    expect(source).toContain('autocomplete="current-password"');
    expect(source).not.toContain("X-API-Key");
    expect(source).not.toContain("sessionStorage");
  });

  it("uses the supplied brand seal in the left-side masthead", () => {
    expect(source).toContain('import brandSealUrl from "@/assets/dhe-brand-seal-transparent.png"');
    expect(source).toContain('<img :src="brandSealUrl" alt="东华能源标识">');
  });

  it("keeps the approved desktop brand and login composition", () => {
    expect(source).toContain("gap: clamp(64px, 5.2vw, 96px)");
    expect(source).toContain("h1 { max-width: 636px");
    expect(source).toContain("font-size: clamp(40px, 2.7vw, 48px)");
  });

  it("keeps the brand statement on two lines with the accent on the second line", () => {
    const heading = source.match(/<h1>([\s\S]*?)<\/h1>/)?.[1] ?? "";
    expect(heading.match(/<br\s*\/?>/g)).toHaveLength(1);
    expect(heading).toBe("让经营数据与企业知识，<br>在同一个工作台<em>协同。</em>");
  });

  it("shares the palette picker and capability icons while preserving forced password change", () => {
    expect(source).toContain("<ThemePicker />");
    for (const icon of ["BarChart3", "BookOpen", "ShieldCheck"]) {
      expect(source).toContain(`<${icon} :size="24" aria-hidden="true" />`);
    }
    expect(source).toContain('user.must_change_password ? "/change-password" : loginRedirectTarget(route.query.redirect)');
    expect(source).toContain("await router.replace(");
    expect(source).toContain("color: var(--c-on-brand, white)");
  });

  it("defaults to white and restores decorative motion only in the alternate background", () => {
    expect(source).toContain('const gradientBackground = ref(false)');
    expect(source).toContain("background: var(--c-surface)");
    expect(source).toContain(':aria-pressed="gradientBackground"');
    expect(source).toContain('v-if="gradientBackground" class="login-background" aria-hidden="true"');
    expect(source).toContain("@media (prefers-reduced-motion: reduce)");
    expect(source).toContain("animation: none !important");
  });
});
