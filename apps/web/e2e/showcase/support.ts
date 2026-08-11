import type { ShowcaseScene } from "./scenes";

export type RuntimeCheckStatus = "pass" | "warn" | "fail";

export interface RuntimeCheck {
  readonly name: string;
  readonly status: RuntimeCheckStatus;
  readonly detail: string;
}

export interface RuntimeDiagnostics {
  readonly ready: boolean;
  readonly summary: Readonly<Record<RuntimeCheckStatus, number>>;
  readonly checks: readonly RuntimeCheck[];
}

const HTML_ENTITIES: Readonly<Record<string, string>> = {
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
};

function escapeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (character) => HTML_ENTITIES[character] ?? character);
}

function safeSegment(value: string, fallback: string): string {
  const segment = value
    .normalize("NFKD")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 48);

  return segment || fallback;
}

export function safeScreenshotName(scene: ShowcaseScene, suffix?: string): string {
  const order = String(scene.order).padStart(3, "0");
  const route = safeSegment(scene.route, "home");
  const optionalSuffix = suffix ? `-${safeSegment(suffix, "capture")}` : "";

  return `${order}-${scene.track}-${route}${optionalSuffix}.png`;
}

export function buildExplanationCard(scene: ShowcaseScene): string {
  const trackLabel = scene.track === "main" ? "主片" : "附录";

  return [
    '<aside class="showcase-explanation" role="note">',
    `  <p class="showcase-explanation__track">${trackLabel}</p>`,
    `  <h2>${escapeHtml(scene.title)}</h2>`,
    `  <p>${escapeHtml(scene.explanation)}</p>`,
    "</aside>",
  ].join("\n");
}

export function buildRuntimeDiagnostics(checks: readonly RuntimeCheck[]): RuntimeDiagnostics {
  const summary: Record<RuntimeCheckStatus, number> = { pass: 0, warn: 0, fail: 0 };

  for (const check of checks) {
    summary[check.status] += 1;
  }

  return {
    ready: checks.length > 0 && summary.fail === 0,
    summary,
    checks: checks.map((check) => ({ ...check })),
  };
}

export function findUnsafeShowcaseContent(content: string): string[] {
  const rules: ReadonlyArray<readonly [label: string, pattern: RegExp]> = [
    ["Windows absolute path", /\b[a-zA-Z]:[\\/][^\s"']+/],
    ["UNC path", /\\\\[^\s\\/]+[\\/][^\s"']+/],
    ["file URL", /\bfile:\/\//i],
    ["bearer credential", /\bbearer\s+[a-z0-9._~+/-]{8,}/i],
    [
      "assigned credential",
      /\b(?:password|passwd|api[_-]?key|access[_-]?token|secret)\s*[:=]\s*["']?[^\s,"'}]{4,}/i,
    ],
  ];

  return rules.filter(([, pattern]) => pattern.test(content)).map(([label]) => label);
}
