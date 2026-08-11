import { defineConfig, devices } from "@playwright/test";

const baseURL = process.env.SHOWCASE_BASE_URL?.trim() || "http://127.0.0.1:5173";
const executablePath = process.env.PLAYWRIGHT_EXECUTABLE_PATH?.trim();
const browserChannel = process.env.SHOWCASE_BROWSER_CHANNEL?.trim() || "chrome";
const recordVideo = process.env.SHOWCASE_RECORD_VIDEO !== "0";

export default defineConfig({
  testDir: "./e2e/showcase",
  testMatch: "**/*.showcase.spec.ts",
  // Keep every generated browser artifact under the repository-level ignored
  // showcase directory instead of leaving videos inside apps/web.
  outputDir: "../../artifacts/showcase/raw",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 30 * 60_000,
  expect: {
    timeout: 15_000,
  },
  reporter: "line",
  use: {
    baseURL,
    headless: true,
    viewport: { width: 1920, height: 1080 },
    screenshot: "only-on-failure",
    // Login is intentionally part of the video. Keeping a trace for a failed
    // login can retain form values, so showcase diagnostics use screenshots,
    // bounded runtime events and response status metadata instead.
    trace: "off",
    video: recordVideo
      ? {
          mode: "on",
          size: { width: 1920, height: 1080 },
        }
      : "off",
  },
  projects: [
    {
      name: "showcase-chromium",
      use: {
        ...devices["Desktop Chrome"],
        // The device preset carries a 1280x720 viewport; override it after
        // spreading so the recorded page fills the 1080p video canvas.
        viewport: { width: 1920, height: 1080 },
        channel: executablePath ? undefined : browserChannel,
        launchOptions: executablePath ? { executablePath } : undefined,
      },
    },
  ],
  // Every recording starts from the real login page. No storageState or
  // credential value is persisted in the repository or test artifacts.
});
