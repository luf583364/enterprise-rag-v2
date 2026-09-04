export const DEFAULT_WEB_URL = "http://127.0.0.1:5173/login";
export const DEFAULT_WEB_ORIGIN = "http://127.0.0.1:5173";

export function classifyNavigation(rawUrl, allowedOrigin = DEFAULT_WEB_ORIGIN) {
  let target;
  try {
    target = new URL(rawUrl);
  } catch {
    return "blocked";
  }

  if (target.username || target.password) return "blocked";
  if (target.origin === allowedOrigin && ["http:", "https:"].includes(target.protocol)) {
    return "internal";
  }
  if (["http:", "https:"].includes(target.protocol)) return "external";
  return "blocked";
}

export function isTrustedLauncherUrl(rawUrl, expectedUrl) {
  try {
    const target = new URL(rawUrl);
    const expected = new URL(expectedUrl);
    return target.protocol === "file:" && target.href === expected.href;
  } catch {
    return false;
  }
}
