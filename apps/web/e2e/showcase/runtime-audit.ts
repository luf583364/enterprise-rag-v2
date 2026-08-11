import type { ConsoleMessage, Page, Request, Response } from "@playwright/test";

export type RuntimeIssueKind = "console" | "pageerror" | "http" | "request";

export interface RuntimeIssue {
  readonly kind: RuntimeIssueKind;
  readonly summary: string;
  readonly path?: string;
  readonly status?: number;
}

function safePath(rawUrl: string): string {
  try {
    const url = new URL(rawUrl);
    return url.pathname;
  } catch {
    return "unparseable-url";
  }
}

function concise(value: string): string {
  return value.replace(/\s+/g, " ").trim().slice(0, 240);
}

export function isExpectedConsoleNetworkError(path: string | undefined, message: string): boolean {
  return (
    path === "/api/auth/me" && /failed to load resource/i.test(message) && /\b401\b/.test(message)
  );
}

export class RuntimeAudit {
  readonly issues: RuntimeIssue[] = [];

  attach(page: Page): void {
    page.on("pageerror", (error) => this.capturePageError(error));
    page.on("console", (message) => this.captureConsole(message));
    page.on("response", (response) => this.captureResponse(response));
    page.on("requestfailed", (request) => this.captureFailedRequest(request));
  }

  private capturePageError(error: Error): void {
    this.issues.push({ kind: "pageerror", summary: concise(error.message) });
  }

  private captureConsole(message: ConsoleMessage): void {
    if (message.type() !== "error") return;
    const text = concise(message.text());
    if (!text) return;
    const location = message.location();
    const path = location.url ? safePath(location.url) : undefined;
    if (isExpectedConsoleNetworkError(path, text)) return;
    this.issues.push({
      kind: "console",
      summary: text,
      path,
    });
  }

  private captureResponse(response: Response): void {
    if (response.status() < 500) return;
    this.issues.push({
      kind: "http",
      summary: `HTTP ${response.status()}`,
      path: safePath(response.url()),
      status: response.status(),
    });
  }

  private captureFailedRequest(request: Request): void {
    const path = safePath(request.url());
    const failure = request.failure()?.errorText || "request failed";
    if (!path.startsWith("/api/") || /ERR_ABORTED/i.test(failure)) return;
    this.issues.push({ kind: "request", summary: concise(failure), path });
  }

  report(): { schema: string; ok: boolean; issues: readonly RuntimeIssue[] } {
    return {
      schema: "showcase-runtime-audit.v1",
      ok: this.issues.length === 0,
      issues: this.issues.map((issue) => ({ ...issue })),
    };
  }
}
