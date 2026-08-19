const PROFILE_TERM_SEPARATOR = /[,，、;；\n]+/;

export function parseProfileTerms(value: string): string[] {
  return value
    .split(PROFILE_TERM_SEPARATOR)
    .map((item) => item.trim())
    .filter(Boolean);
}

export function mergeProfileTerms(
  current: readonly string[],
  value: string,
  maxItems: number,
): string[] {
  const next = [...current];
  for (const term of parseProfileTerms(value)) {
    if (next.includes(term)) continue;
    if (next.length >= maxItems) break;
    next.push(term);
  }
  return next;
}

export function removeProfileTerm(current: readonly string[], term: string): string[] {
  return current.filter((item) => item !== term);
}

export function normalizedProfileTerms(current: readonly string[]): string[] {
  return [...new Set(current.map((item) => item.trim()).filter(Boolean))].sort();
}
