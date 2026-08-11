import { expect, type Page, type TestInfo } from "@playwright/test";

import { buildExplanationCard, safeScreenshotName } from "./support";
import type { ShowcaseScene } from "./scenes";
import type { RuntimeAudit } from "./runtime-audit";

export interface ShowcaseCredentials {
  readonly username: string;
  readonly password: string;
}

export interface AuthenticatedIdentity {
  readonly username: string;
  readonly role: string;
  readonly mustChangePassword: boolean;
}

export function credentialsFromEnvironment(
  environment: NodeJS.ProcessEnv = process.env,
): ShowcaseCredentials {
  const username = environment.SHOWCASE_USERNAME?.trim() || "";
  const password = environment.SHOWCASE_PASSWORD || "";
  if (!username || !password) {
    throw new Error("SHOWCASE_USERNAME and SHOWCASE_PASSWORD must both be provided");
  }
  return { username, password };
}

export async function loginThroughUi(
  page: Page,
  options: { navigate?: boolean } = {},
): Promise<AuthenticatedIdentity> {
  const credentials = credentialsFromEnvironment();
  if (options.navigate !== false) {
    await page.goto("/login", { waitUntil: "domcontentloaded" });
  }
  await expect(page.getByRole("heading", { name: "登录工作台" })).toBeVisible();

  const responsePromise = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/auth/login") && response.request().method() === "POST",
  );
  await page.getByPlaceholder("请输入账号").fill(credentials.username);
  await page.getByPlaceholder("请输入密码").fill(credentials.password);
  await page.getByRole("button", { name: "进入工作台" }).click();

  const response = await responsePromise;
  expect(response.status(), "showcase login must return HTTP 200").toBe(200);
  const payload = (await response.json()) as {
    user?: { username?: string; role?: string; must_change_password?: boolean };
  };
  const identity = {
    username: payload.user?.username || "",
    role: payload.user?.role || "",
    mustChangePassword: payload.user?.must_change_password === true,
  };
  expect(identity.username).toBe(credentials.username.trim().toLowerCase());
  expect(identity.role).toBe("admin");
  expect(identity.mustChangePassword).toBe(false);
  await expect(page).toHaveURL(/\/$/);
  return identity;
}

export async function logoutCurrentSession(page: Page): Promise<void> {
  const response = await page.request.post("/api/auth/logout");
  expect(response.status()).toBe(200);
}

export async function chooseAppSelect(
  page: Page,
  ariaLabel: string,
  option: string,
): Promise<void> {
  await page.getByRole("combobox", { name: ariaLabel }).click();
  await page.getByRole("option", { name: option, exact: true }).click();
  await expect(page.getByRole("combobox", { name: ariaLabel })).toContainText(option);
}

export async function presentScene(
  page: Page,
  scene: ShowcaseScene,
  options: { navigate?: boolean; dwell?: boolean } = {},
): Promise<void> {
  if (options.navigate !== false) {
    await page.goto(scene.route, { waitUntil: "domcontentloaded" });
  }
  for (const text of scene.expectedText) {
    await expect(page.getByText(text, { exact: false }).first()).toBeVisible();
  }
  const html = buildExplanationCard(scene);
  await page.locator("body").evaluate((body, cardHtml) => {
    document.getElementById("showcase-explanation-root")?.remove();
    const root = document.createElement("div");
    root.id = "showcase-explanation-root";
    root.innerHTML = cardHtml;
    root.style.cssText = [
      "position:fixed",
      "right:24px",
      "bottom:24px",
      "z-index:2147483647",
      "width:min(480px,calc(100vw - 48px))",
      "pointer-events:none",
      "font-family:'Microsoft YaHei','Noto Sans SC',sans-serif",
    ].join(";");
    const card = root.firstElementChild as HTMLElement | null;
    if (card) {
      card.style.cssText = [
        "border:1px solid rgba(47,109,85,.28)",
        "border-radius:16px",
        "background:rgba(255,254,250,.96)",
        "box-shadow:0 18px 56px rgba(31,35,32,.18)",
        "color:#252822",
        "padding:18px 20px",
      ].join(";");
      const track = card.querySelector(".showcase-explanation__track") as HTMLElement | null;
      if (track) {
        track.style.cssText =
          "margin:0 0 7px;color:#2f6d55;font-size:11px;font-weight:800;letter-spacing:.12em";
      }
      const title = card.querySelector("h2") as HTMLElement | null;
      if (title) title.style.cssText = "margin:0 0 8px;font-size:21px;line-height:1.35";
      const copy = card.querySelector("p:last-child") as HTMLElement | null;
      if (copy) copy.style.cssText = "margin:0;color:#686c64;font-size:14px;line-height:1.65";
    }
    body.append(root);
  }, html);
  if (options.dwell !== false) await page.waitForTimeout(scaledDwell(scene.minDwellMs));
}

export async function captureScene(
  page: Page,
  testInfo: TestInfo,
  scene: ShowcaseScene,
  suffix?: string,
): Promise<void> {
  await page.screenshot({
    path: testInfo.outputPath(safeScreenshotName(scene, suffix)),
    fullPage: false,
  });
}

export async function attachRuntimeAudit(
  testInfo: TestInfo,
  audit: RuntimeAudit,
  options: { assertClean?: boolean } = {},
): Promise<void> {
  const report = audit.report();
  await testInfo.attach("runtime-audit", {
    body: Buffer.from(JSON.stringify(report, null, 2), "utf8"),
    contentType: "application/json",
  });
  if (options.assertClean !== false) {
    expect(report.issues, JSON.stringify(report, null, 2)).toEqual([]);
  }
}

export function scaledDwell(baseMs: number): number {
  const raw = Number(process.env.SHOWCASE_DWELL_SCALE ?? "1");
  const scale = Number.isFinite(raw) ? Math.min(1, Math.max(0, raw)) : 1;
  return Math.max(150, Math.round(baseMs * scale));
}

export function sceneFor(title: string, scenes: readonly ShowcaseScene[]): ShowcaseScene {
  const scene = scenes.find((candidate) => candidate.title === title);
  if (!scene) throw new Error(`showcase scene is not defined: ${title}`);
  return scene;
}
