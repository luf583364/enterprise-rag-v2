export function loginRedirectTarget(target: unknown): string {
  if (
    typeof target === "string" &&
    target.startsWith("/") &&
    !target.startsWith("//") &&
    !target.includes("\\") &&
    !["", "/login", "/change-password"].includes(target.split(/[?#]/)[0].replace(/\/+$/, ""))
  ) {
    return target;
  }
  return "/dialogue?new=1";
}
